# -*- coding: utf-8 -*-
"""核心库离线单元测试：common / discover / config / plan / runner / ledger / report。"""

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

try:
    from tests.helpers import command_adapter, make_skill, read_json, write_config, write_json
except ImportError:  # pragma: no cover
    from helpers import command_adapter, make_skill, read_json, write_config, write_json  # type: ignore

from checkin_hub_lib import catalog as catalog_mod
from checkin_hub_lib import common, discover as discover_mod, ledger as ledger_mod, runner as runner_mod
from checkin_hub_lib.catalog import (
    empty_config,
    known_ids,
    load_catalog,
    load_config,
    resolve_home,
    set_enabled,
    validate_catalog,
    validate_config,
    validate_cross_refs,
)
from checkin_hub_lib.common import (
    ConfigError,
    HubError,
    InputError,
    NEEDS_ATTENTION,
    STATUSES,
    atomic_write_text,
    clean_text,
    detect_secret_kind,
    format_amount,
    parse_amount,
    validate_date,
    validate_reward_pair,
)
from checkin_hub_lib.discover import (
    discover,
    match_adapter,
    parse_frontmatter,
    render_discover_markdown,
    resolve_skill_roots,
    scan_roots,
)
from checkin_hub_lib.ledger import (
    build_report,
    load_ledger,
    make_record,
    render_report_markdown,
    write_record,
)
from checkin_hub_lib.runner import (
    ResultRejected,
    build_child_env,
    build_plan,
    parse_command_stdout,
    render_plan_markdown,
    render_run_markdown,
    run_commands,
    run_one_command,
)

PY = sys.executable


def mini_adapter(aid, platform, names, aliases, tier="recommended"):
    return {
        "id": aid,
        "platform": platform,
        "display_name": platform.title() + " 签到",
        "adapter_mode": "agent-skill",
        "skill_names": list(names),
        "aliases": list(aliases),
        "tier": tier,
    }


def mini_catalog():
    return {
        "schema": "checkin-hub.catalog/v1",
        "snapshot_date": "2026-12-26",
        "adapters": [
            mini_adapter("alpha-skill", "alpha", ["alpha-checkin"], ["alpha-skill", "alpha-alt"]),
            mini_adapter("beta-skill", "beta", ["beta-checkin"], ["beta-repo"], tier="optional"),
        ],
    }


def write_script(tmp_path, name, body):
    p = Path(tmp_path) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8", newline="\n")
    return p


ECHO_JSON = (
    "import json, sys\n"
    "data = json.loads(sys.argv[1])\n"
    "sys.stdout.buffer.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))\n"
)


class CommonTests(unittest.TestCase):
    def test_validate_date_accepts_real_dates(self):
        self.assertEqual(validate_date("2026-12-26"), "2026-12-26")
        self.assertEqual(validate_date("2024-02-29"), "2024-02-29")

    def test_validate_date_rejects_bad_formats_and_dates(self):
        for bad in ("2026-02-30", "2026-2-3", "20261226", "2026-13-01", "2026-12-26/../x", "../2026-12-26", "", None, 20261226, "2026-12-26 "):
            with self.subTest(bad=bad):
                with self.assertRaises(InputError):
                    validate_date(bad)

    def test_parse_amount_accepts_nonnegative_numbers(self):
        self.assertEqual(parse_amount(0), 0)
        self.assertEqual(parse_amount(10), 10)
        self.assertEqual(parse_amount(2.5), 2.5)
        self.assertEqual(parse_amount("10", allow_string=True), 10)
        self.assertEqual(parse_amount("2.50", allow_string=True), 2.5)
        self.assertEqual(parse_amount("1e2", allow_string=True), 100)
        self.assertEqual(parse_amount("0", allow_string=True), 0)

    def test_parse_amount_rejects_negative_bool_nonfinite_and_strings_by_default(self):
        for bad in (-1, -0.01, True, False, float("nan"), float("inf"), float("-inf"), "10", None, [1], {"a": 1}):
            with self.subTest(bad=bad):
                with self.assertRaises(InputError):
                    parse_amount(bad)
        for bad in ("-1", "abc", "", "NaN", "Infinity", "1_000", "0x10"):
            with self.subTest(bad=bad):
                with self.assertRaises(InputError):
                    parse_amount(bad, allow_string=True)

    def test_validate_reward_pair_rules(self):
        self.assertEqual(validate_reward_pair(None, None), (None, None))
        self.assertEqual(validate_reward_pair(10, " 京豆 "), (10, "京豆"))
        for amount, unit in ((10, None), (10, ""), (10, "   "), (None, "积分"), (None, ""), (10, "x" * 33), (-1, "积分"), (10, 5)):
            with self.subTest(amount=amount, unit=unit):
                with self.assertRaises(InputError):
                    validate_reward_pair(amount, unit)

    def test_format_amount_avoids_scientific_notation(self):
        self.assertEqual(format_amount(10), "10")
        self.assertEqual(format_amount(0.1 + 0.2), "0.30000000000000004")
        self.assertEqual(format_amount(2.5), "2.5")
        self.assertEqual(format_amount(1e-7), "0.0000001")
        self.assertEqual(format_amount(0), "0")
        self.assertEqual(format_amount(Decimal("100.00")), "100")

    def test_atomic_write_replaces_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "sub" / "data.json"
            atomic_write_text(target, "first\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "first\n")
            atomic_write_text(target, "第二版\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "第二版\n")
            leftovers = [p.name for p in target.parent.iterdir() if p.name != "data.json"]
            self.assertEqual(leftovers, [])

    def test_atomic_write_failure_preserves_existing_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "data.json"
            target.write_text("old", encoding="utf-8")
            with mock.patch("checkin_hub_lib.common.os.replace", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    atomic_write_text(target, "new")
            self.assertEqual(target.read_text(encoding="utf-8"), "old")
            leftovers = [p.name for p in Path(td).iterdir() if p.name != "data.json"]
            self.assertEqual(leftovers, [])

    def test_atomic_write_rejects_lone_surrogate_before_touching_target(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "data.json"
            with self.assertRaises(UnicodeEncodeError):
                atomic_write_text(target, "bad\ud800text")
            self.assertFalse(target.exists())
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_detect_secret_kind_patterns(self):
        secrets = [
            "Cookie: SESSION=abc123; uid=1",
            "Set-Cookie: a=b",
            "Authorization: Bearer abcdefgh12345678",
            "bearer abcdefgh12345678",
            "password=hunter2",
            "token: xyz123",
            "api_key=sk-123456789",
            "session_id=abcdef123456",
            "验证码：123456",
            "密码: mypass",
            "TOKEN=abc123",
            "ghp_" + "a" * 30,
            "github_pat_" + "b" * 30,
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop",
            "-----BEGIN RSA PRIVATE KEY-----\nabc",
        ]
        for text in secrets:
            with self.subTest(text=text[:24]):
                self.assertIsNotNone(detect_secret_kind(text), text)
        benign = [
            "今日签到成功，获得 10 京豆，已核实到账",
            "登录已失效，需要验证码",
            "token 已过期，请重新登录",
            "页面显示今日已签，连续签到 7 天",
            "签到日历显示今日已签",
            "password manager unavailable",
        ]
        for text in benign:
            with self.subTest(text=text):
                self.assertIsNone(detect_secret_kind(text), text)

    def test_clean_text_controls_truncation_and_surrogates(self):
        self.assertEqual(clean_text("  a\x00b\x1bc\td\ne  ", field="x", max_len=50), "a b c\td\ne")
        out = clean_text("x" * 20, field="x", max_len=10, truncate=True)
        self.assertEqual(len(out), 10)
        self.assertTrue(out.endswith("…"))
        with self.assertRaises(InputError):
            clean_text("x" * 11, field="x", max_len=10)
        with self.assertRaises(InputError):
            clean_text("bad\ud800", field="x", max_len=10)
        with self.assertRaises(InputError):
            clean_text(123, field="x", max_len=10)


class DiscoverTests(unittest.TestCase):
    def test_parse_frontmatter_plain_quoted_and_block(self):
        text = (
            "---\n"
            "name: alpha-checkin\n"
            "description: >-\n"
            "  第一行说明\n"
            "  第二行说明\n"
            "\n"
            "  新段落\n"
            "metadata:\n"
            "  author: someone\n"
            "  tags: [a, b]\n"
            "license: MIT # 行内注释\n"
            "---\n"
            "# 正文\n"
        )
        fm = parse_frontmatter(text)
        self.assertEqual(fm["name"], "alpha-checkin")
        self.assertEqual(fm["description"], "第一行说明 第二行说明\n新段落")
        self.assertEqual(fm["license"], "MIT")
        self.assertNotIn("author", fm)
        self.assertNotIn("tags", fm)

    def test_parse_frontmatter_literal_and_quotes(self):
        text = (
            "---\n"
            "name: 'it''s-checkin'\n"
            'description: "带 \\"引号\\" 的说明 # 不是注释"\n'
            "notes: |\n"
            "  line1\n"
            "  line2\n"
            "plain: value # comment\n"
            "---\n"
        )
        fm = parse_frontmatter(text)
        self.assertEqual(fm["name"], "it's-checkin")
        self.assertEqual(fm["description"], '带 "引号" 的说明 # 不是注释')
        self.assertEqual(fm["notes"], "line1\nline2")
        self.assertEqual(fm["plain"], "value")

    def test_parse_frontmatter_missing_or_unclosed_returns_none(self):
        self.assertIsNone(parse_frontmatter("no frontmatter here"))
        self.assertIsNone(parse_frontmatter("---\nname: x\n"))
        self.assertIsNone(parse_frontmatter(""))
        self.assertIsNone(parse_frontmatter(" ---\nname: x\n---\n"))

    def test_parse_frontmatter_bom_and_crlf(self):
        text = "\ufeff---\r\nname: alpha-checkin\r\ndescription: 测试\r\n---\r\nbody\r\n"
        fm = parse_frontmatter(text)
        self.assertEqual(fm["name"], "alpha-checkin")
        self.assertEqual(fm["description"], "测试")

    def test_match_adapter_variants(self):
        adapter = mini_catalog()["adapters"][0]
        self.assertEqual(match_adapter({"name": "ALPHA-checkin", "directory_name": "x"}, adapter), "frontmatter.name")
        self.assertEqual(match_adapter({"name": "", "directory_name": "alpha-alt"}, adapter), "directory.alias")
        self.assertEqual(match_adapter({"name": "alpha-skill", "directory_name": "x"}, adapter), "frontmatter.alias")
        self.assertIsNone(match_adapter({"name": "other", "directory_name": "other-dir"}, adapter))

    def test_discover_matches_frontmatter_name_alias_directory_and_unmatched(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "skills"
            make_skill(root, "alpha-alt", "---\nname: Totally Different\ndescription: dir alias match\n---\n")
            make_skill(root, "alpha-checkin-dir", "---\nname: alpha-checkin\ndescription: frontmatter match\n---\n")
            make_skill(root, "beta-repo", "---\nname: beta-checkin\ndescription: beta\n---\n")
            make_skill(root, "unrelated-skill", "---\nname: Some Random Skill\ndescription: not in catalog\n---\n")
            (root / "not-a-skill-dir").mkdir()
            (root / "loose-file.md").write_text("x", encoding="utf-8")
            cat = mini_catalog()
            cfg = {"schema": "checkin-hub.config/v1", "enabled": ["beta-skill"], "adapters": {}}
            result = discover(cat, cfg, [root])
            self.assertEqual(result["schema"], "checkin-hub.discover/v1")
            self.assertEqual(result["summary"]["skills_found"], 4)
            self.assertEqual(result["summary"]["detected_adapters"], 2)
            self.assertEqual(result["summary"]["detected_enabled"], 1)
            self.assertEqual(result["summary"]["unmatched_skills"], 1)
            by_id = {d["id"]: d for d in result["detected"]}
            self.assertEqual(by_id["alpha-skill"]["matched_by"], "directory.alias")
            self.assertEqual(by_id["alpha-skill"]["directory_name"], "alpha-alt")
            self.assertEqual(len(by_id["alpha-skill"]["other_paths"]), 1)
            self.assertTrue(by_id["alpha-skill"]["other_paths"][0].endswith("alpha-checkin-dir" + os.sep + "SKILL.md"))
            self.assertFalse(by_id["alpha-skill"]["enabled"])
            self.assertEqual(by_id["beta-skill"]["matched_by"], "frontmatter.name")
            self.assertTrue(by_id["beta-skill"]["enabled"])
            self.assertEqual(result["unmatched"][0]["name"], "Some Random Skill")
            md = render_discover_markdown(result)
            self.assertIn("检测到的内置目录适配器", md)
            self.assertIn("不会自动启用", md)
            json.dumps(result, ensure_ascii=False)  # 可序列化

    def test_discover_first_root_wins_and_records_other_roots(self):
        with tempfile.TemporaryDirectory() as td:
            r1, r2 = Path(td) / "r1", Path(td) / "r2"
            p1 = make_skill(r1, "alpha-alt", "---\nname: x\n---\n")
            p2 = make_skill(r2, "alpha-checkin", "---\nname: alpha-checkin\n---\n")
            result = discover(mini_catalog(), {"enabled": [], "adapters": {}}, [r1, r2])
            det = result["detected"][0]
            self.assertEqual(det["path"], str(p1))
            self.assertEqual(det["other_paths"], [str(p2)])

    def test_discover_bounded_depth_symlink_oversize_and_bad_frontmatter(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "root"
            # 嵌套两层，不应被发现
            make_skill(root / "pack", "deep-skill", "---\nname: alpha-checkin\n---\n")
            # 超大且没有结束分隔线 → 不解析
            big = root / "oversized"
            big.mkdir(parents=True)
            (big / "SKILL.md").write_text("---\nname: alpha-checkin\ndescription: " + "x" * 70000 + "\n---\n", encoding="utf-8")
            # 无 frontmatter
            bad = root / "bad-skill"
            bad.mkdir()
            (bad / "SKILL.md").write_text("# just markdown\n", encoding="utf-8")
            # 合法
            make_skill(root, "alpha-checkin", "---\nname: alpha-checkin\ndescription: ok\n---\n")
            # 符号链接目录（若平台允许）
            outside = Path(td) / "outside-skill"
            outside.mkdir()
            (outside / "SKILL.md").write_text("---\nname: beta-checkin\n---\n", encoding="utf-8")
            symlink_made = False
            try:
                os.symlink(outside, root / "linked-skill", target_is_directory=True)
                symlink_made = True
            except (OSError, NotImplementedError):
                pass
            result = discover(mini_catalog(), {"enabled": [], "adapters": {}}, [root])
            ids = [d["id"] for d in result["detected"]]
            self.assertEqual(ids, ["alpha-skill"])
            self.assertEqual(result["detected"][0]["directory_name"], "alpha-checkin")
            if symlink_made:
                self.assertNotIn("beta-skill", ids)
            self.assertTrue(any("无法解析 frontmatter" in n for n in result["notes"]))

    def test_resolve_skill_roots_priority(self):
        with tempfile.TemporaryDirectory() as td:
            a, b, c = Path(td) / "a", Path(td) / "b", Path(td) / "c"
            env = {"CHECKIN_HUB_SKILL_ROOTS": os.pathsep.join([str(a), str(b)])}
            self.assertEqual(resolve_skill_roots(None, env), [a, b])
            self.assertEqual(resolve_skill_roots([str(c)], env), [c])
            defaults = resolve_skill_roots(None, {})
            self.assertEqual(len(defaults), 4)
            self.assertTrue(str(defaults[1]).replace("\\", "/").endswith(".claude/skills"))
            # 去重
            self.assertEqual(resolve_skill_roots([str(a), str(a)], env), [a])

    def test_discover_does_not_create_or_modify_config(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            root = Path(td) / "skills"
            make_skill(root, "alpha-alt", "---\nname: alpha-checkin\n---\n")
            cfg = load_config(home)
            result = discover(mini_catalog(), cfg, [root])
            self.assertFalse(home.exists())
            self.assertEqual(cfg["enabled"], [])
            self.assertFalse(result["detected"][0]["enabled"])

    def test_scan_missing_root_and_file_root_are_harmless(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing"
            afile = Path(td) / "file.txt"
            afile.write_text("x", encoding="utf-8")
            scan = scan_roots([missing, afile])
            self.assertEqual(scan["skills"], [])
            self.assertTrue(any("不是目录" in n for n in scan["notes"]))
            self.assertFalse(scan["root_stats"][0]["exists"])


class ConfigAndPlanTests(unittest.TestCase):
    def test_shipped_catalog_loads(self):
        cat = load_catalog()
        self.assertEqual(cat["schema"], "checkin-hub.catalog/v1")
        self.assertGreaterEqual(len(cat["adapters"]), 8)
        ids = catalog_mod.catalog_ids(cat)
        self.assertEqual(len(ids), len(set(ids)))

    def test_default_config_is_empty_and_all_disabled(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            cfg = load_config(home)
            self.assertEqual(cfg["enabled"], [])
            self.assertEqual(cfg["adapters"], {})
            cat = load_catalog()
            empty_root = Path(td) / "empty"
            empty_root.mkdir()
            disc = discover(cat, cfg, [empty_root])
            plan = build_plan(cat, cfg, disc, home)
            self.assertTrue(all(not i["enabled"] for i in plan["items"]))
            self.assertTrue(all(i["ready_label"] == "disabled" for i in plan["items"]))
            self.assertEqual(plan["summary"]["enabled"], 0)
            self.assertEqual(plan["summary"]["command_ready"], 0)
            self.assertFalse(home.exists())

    def test_config_rejects_invalid_command_specs(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            base = {"schema": "checkin-hub.config/v1", "enabled": [], "adapters": {}}
            bad_specs = [
                {"mode": "shell", "command": ["echo", "hi"]},
                {"mode": "agent-skill", "command": ["echo", "hi"]},
                {"mode": "command"},
                {"mode": "command", "command": []},
                {"mode": "command", "command": "echo hi"},
                {"mode": "command", "command": ["echo", 1]},
                {"mode": "command", "command": ["echo", ""]},
                {"mode": "command", "command": ["echo", "a\x00b"]},
                {"mode": "command", "command": ["echo"], "timeout_seconds": 0},
                {"mode": "command", "command": ["echo"], "timeout_seconds": True},
                {"mode": "command", "command": ["echo"], "timeout_seconds": 3601},
                {"mode": "command", "command": ["echo"], "env_allow": "PATH"},
                {"mode": "command", "command": ["echo"], "env_allow": ["BAD-NAME"]},
                {"mode": "command", "command": ["echo"], "env_allow": ["1ABC"]},
                {"mode": "command", "command": ["echo"], "env_allow": [123]},
                {"mode": "command", "command": ["echo"], "cwd": "/etc"},
                {"mode": "command", "command": ["echo"], "cwd": "../outside"},
                {"mode": "command", "command": ["echo"], "cwd": "a/../../outside"},
                {"mode": "command", "command": ["echo"], "cwd": ""},
                {"mode": "command", "command": ["echo"], "cwd": 5},
                {"mode": "command", "command": ["echo"], "unknown_key": 1},
                {"mode": "command", "command": ["echo"], "display_name": ""},
                {"mode": "command", "command": ["echo"], "timeout_seconds": "10"},
            ]
            for idx, spec in enumerate(bad_specs):
                with self.subTest(idx=idx, spec=spec):
                    raw = dict(base)
                    raw["adapters"] = {"my-cmd": spec}
                    with self.assertRaises(ConfigError):
                        validate_config(raw, home)

    def test_config_rejects_bad_top_level(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            for raw in (
                [],
                {"schema": "wrong"},
                {"enabled": "jd"},
                {"enabled": ["Bad ID!"]},
                {"enabled": [1]},
                {"adapters": []},
                {"unknown": 1},
                {"adapters": {"BadID!": {"mode": "command", "command": ["x"]}}},
            ):
                with self.subTest(raw=raw):
                    with self.assertRaises(ConfigError):
                        validate_config(raw, home)

    def test_config_accepts_valid_custom_command_and_cwd_inside_home(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            raw = {
                "schema": "checkin-hub.config/v1",
                "enabled": ["my-cmd"],
                "adapters": {
                    "my-cmd": {
                        "display_name": "我的命令",
                        "platform": "my-platform",
                        "mode": "command",
                        "command": [PY, "-c", "print('{}')"],
                        "timeout_seconds": 30,
                        "env_allow": ["MY_VAR", "MY_VAR"],
                        "cwd": "work/sub",
                        "description": "本地脚本",
                    }
                },
            }
            cfg = validate_config(raw, home)
            spec = cfg["adapters"]["my-cmd"]
            self.assertEqual(spec["command"][0], PY)
            self.assertEqual(spec["env_allow"], ["MY_VAR"])
            self.assertEqual(spec["cwd"], "work/sub")
            self.assertEqual(spec["timeout_seconds"], 30)
            self.assertEqual(spec["display_name"], "我的命令")
            self.assertEqual(spec["platform"], "my-platform")
            # 默认值
            cfg2 = validate_config({"adapters": {"a-cmd": {"mode": "command", "command": ["x"]}}}, home)
            self.assertEqual(cfg2["adapters"]["a-cmd"]["timeout_seconds"], 120)
            self.assertEqual(cfg2["adapters"]["a-cmd"]["env_allow"], [])
            self.assertIsNone(cfg2["adapters"]["a-cmd"]["cwd"])

    def test_collision_with_catalog_id_and_unknown_enabled_rejected(self):
        cat = load_catalog()
        cid = cat["adapters"][0]["id"]
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            cfg = validate_config({"adapters": {cid: {"mode": "command", "command": ["x"]}}}, home)
            with self.assertRaises(ConfigError):
                validate_cross_refs(cat, cfg)
            cfg2 = validate_config({"enabled": ["no-such-adapter"]}, home)
            with self.assertRaises(ConfigError):
                validate_cross_refs(cat, cfg2)
            validate_cross_refs(cat, validate_config({"adapters": {"my-cmd": {"mode": "command", "command": ["x"]}}, "enabled": ["my-cmd"]}, home))

    def test_enable_disable_persist_and_are_idempotent(self):
        cat = load_catalog()
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            cfg = load_config(home)
            a, b = cat["adapters"][0]["id"], cat["adapters"][1]["id"]
            self.assertTrue(set_enabled(cat, cfg, home, a, True))
            self.assertTrue(set_enabled(cat, cfg, home, b, True))
            saved = read_json(home / "config.json")
            self.assertEqual(saved["enabled"], sorted([a, b]))
            self.assertEqual(saved["schema"], "checkin-hub.config/v1")
            cfg = load_config(home)
            self.assertFalse(set_enabled(cat, cfg, home, a, True))
            self.assertTrue(set_enabled(cat, cfg, home, a, False))
            self.assertEqual(read_json(home / "config.json")["enabled"], [b])
            self.assertFalse(set_enabled(cat, cfg, home, a, False))
            with self.assertRaises(InputError):
                set_enabled(cat, cfg, home, "no-such-id", True)

    def test_enable_custom_command_adapter_preserves_definition(self):
        cat = mini_catalog()
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            write_config(home, enabled=[], adapters={"my-cmd": command_adapter([PY, "-c", "print(1)"])})
            cfg = load_config(home)
            validate_cross_refs(cat, cfg)
            self.assertTrue(set_enabled(cat, cfg, home, "my-cmd", True))
            saved = read_json(home / "config.json")
            self.assertEqual(saved["enabled"], ["my-cmd"])
            self.assertEqual(saved["adapters"]["my-cmd"]["command"], [PY, "-c", "print(1)"])
            self.assertEqual(known_ids(cat, load_config(home)), ["alpha-skill", "beta-skill", "my-cmd"])

    def test_plan_states_agent_ready_missing_command_ready(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            work = home / "work"
            work.mkdir(parents=True)
            root = Path(td) / "skills"
            installed = make_skill(root, "alpha-checkin", "---\nname: alpha-checkin\ndescription: installed\n---\n")
            write_config(
                home,
                enabled=["alpha-skill", "beta-skill", "my-cmd"],
                adapters={"my-cmd": command_adapter([PY, "-c", "print(1)"], cwd="work", timeout_seconds=5)},
            )
            cat = mini_catalog()
            cfg = load_config(home)
            validate_cross_refs(cat, cfg)
            disc = discover(cat, cfg, [root])
            plan = build_plan(cat, cfg, disc, home)
            self.assertEqual(plan["schema"], "checkin-hub.plan/v1")
            by_id = {i["id"]: i for i in plan["items"]}
            self.assertEqual([i["id"] for i in plan["items"]], ["alpha-skill", "beta-skill", "my-cmd"])
            alpha = by_id["alpha-skill"]
            self.assertTrue(alpha["enabled"] and alpha["ready"])
            self.assertEqual(alpha["ready_label"], "agent-skill ready")
            self.assertEqual(alpha["skill_path"], str(installed))
            self.assertEqual(alpha["matched_by"], "frontmatter.name")
            beta = by_id["beta-skill"]
            self.assertTrue(beta["enabled"])
            self.assertFalse(beta["ready"])
            self.assertEqual(beta["ready_label"], "missing")
            cmd = by_id["my-cmd"]
            self.assertTrue(cmd["enabled"] and cmd["ready"])
            self.assertEqual(cmd["ready_label"], "command ready")
            self.assertEqual(cmd["command"], [PY, "-c", "print(1)"])
            self.assertEqual(cmd["timeout_seconds"], 5)
            self.assertEqual(plan["summary"], {"total": 3, "enabled": 3, "disabled": 0, "ready": 2, "missing": 1, "agent_skill_ready": 1, "command_ready": 1})
            md = render_plan_markdown(plan)
            self.assertIn("agent-skill ready", md)
            self.assertIn("command ready", md)
            self.assertIn("missing", md)
            json.dumps(plan, ensure_ascii=False)

    def test_plan_disabled_does_not_leak_not_ready(self):
        cat = mini_catalog()
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            cfg = validate_config(
                {"adapters": {"my-cmd": {"mode": "command", "command": [PY, "-c", "print(1)"]}}},
                home,
            )
            plan = build_plan(cat, cfg, {"detected": [], "roots": []}, home)
            by_id = {i["id"]: i for i in plan["items"]}
            self.assertEqual(by_id["my-cmd"]["ready_label"], "disabled")
            self.assertFalse(by_id["my-cmd"]["ready"])
            self.assertEqual(plan["summary"]["disabled"], 3)

    def test_resolve_home_priority(self):
        self.assertEqual(str(resolve_home(None, {})), str(Path("~/.checkin-hub").expanduser()))
        self.assertEqual(resolve_home(None, {"CHECKIN_HUB_HOME": "/tmp/env-home"}), Path("/tmp/env-home"))
        self.assertEqual(resolve_home("/tmp/cli-home", {"CHECKIN_HUB_HOME": "/tmp/env-home"}), Path("/tmp/cli-home"))


class RunnerTests(unittest.TestCase):
    def _setup(self, td, adapter_spec, extra_adapters=None, enabled=None):
        home = Path(td) / "home"
        home.mkdir(parents=True, exist_ok=True)
        adapters = {"my-cmd": adapter_spec}
        if extra_adapters:
            adapters.update(extra_adapters)
        write_config(home, enabled=enabled if enabled is not None else ["my-cmd"], adapters=adapters)
        cfg = load_config(home)
        cat = mini_catalog()
        validate_cross_refs(cat, cfg)
        return home, cfg, cat

    def test_run_success_verified_writes_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(td, "ok.py", ECHO_JSON)
            payload = {"status": "verified", "message": "签到成功", "reward_amount": 10, "reward_unit": "京豆", "evidence": "签到日历显示今日已签"}
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script), json.dumps(payload, ensure_ascii=False)]))
            summary = run_commands(cat, cfg, home, "2026-12-26")
            self.assertEqual(summary["counts"]["executed"], 1)
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "verified")
            self.assertEqual(ex["reward_amount"], 10)
            self.assertEqual(ex["reward_unit"], "京豆")
            self.assertEqual(ex["exit_code"], 0)
            self.assertTrue(ex["changed"])
            led = read_json(home / "ledger" / "2026-12-26.json")
            rec = led["records"]["my-cmd"]
            self.assertEqual(rec["status"], "verified")
            self.assertEqual(rec["source"], "command")
            self.assertEqual(rec["exit_code"], 0)
            self.assertEqual(rec["message"], "签到成功")
            self.assertEqual(rec["evidence"], "签到日历显示今日已签")
            self.assertEqual(led["updated_at"], rec["recorded_at"])
            md = render_run_markdown(summary)
            self.assertIn("my-cmd", md)
            self.assertIn("已核实", md)

    def test_run_never_executes_agent_skill_or_disabled_or_unselected(self):
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td) / "marker.txt"
            script = write_script(
                td,
                "mark.py",
                "import json, pathlib, sys\npathlib.Path(sys.argv[1]).write_text('ran', encoding='utf-8')\n"
                "sys.stdout.buffer.write(json.dumps({'status': 'verified', 'message': 'ok'}).encode('utf-8'))\n",
            )
            spec = command_adapter([PY, str(script), str(marker)])
            home, cfg, cat = self._setup(
                td,
                spec,
                extra_adapters={"other-cmd": command_adapter([PY, str(script), str(marker)])},
                enabled=["alpha-skill", "my-cmd", "other-cmd"],
            )
            summary = run_commands(cat, cfg, home, "2026-12-26", only=["my-cmd"])
            self.assertEqual([e["id"] for e in summary["executed"]], ["my-cmd"])
            self.assertEqual(summary["agent_pending"], [])
            self.assertEqual(summary["excluded_by_only"], ["alpha-skill", "other-cmd"])
            self.assertTrue(marker.exists())
            led = read_json(home / "ledger" / "2026-12-26.json")
            self.assertEqual(list(led["records"].keys()), ["my-cmd"])
            # 不带 --only：agent-skill 进入 pending，仍不执行
            summary_all = run_commands(cat, cfg, home, "2026-12-26")
            self.assertEqual([e["id"] for e in summary_all["executed"]], ["my-cmd", "other-cmd"])
            self.assertEqual([a["id"] for a in summary_all["agent_pending"]], ["alpha-skill"])
            led = read_json(home / "ledger" / "2026-12-26.json")
            self.assertNotIn("alpha-skill", led["records"])
            self.assertNotIn("beta-skill", led["records"])
            # --only 指向 agent-skill：只进 pending，不执行
            marker.unlink()
            summary_agent = run_commands(cat, cfg, home, "2026-12-27", only=["alpha-skill"])
            self.assertEqual(summary_agent["executed"], [])
            self.assertEqual([a["id"] for a in summary_agent["agent_pending"]], ["alpha-skill"])
            self.assertFalse(marker.exists())
            self.assertFalse((home / "ledger" / "2026-12-27.json").exists())
            with self.assertRaises(InputError):
                run_commands(cat, cfg, home, "2026-12-26", only=["no-such-id"])

    def test_run_nonzero_exit_records_safe_error_without_raw_output(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(
                td,
                "fail.py",
                "import sys\n"
                "sys.stdout.write('{\"status\":\"verified\",\"message\":\"Cookie: SESSION=supersecret\",\"reward_amount\":999,\"reward_unit\":\"积分\"}')\n"
                "sys.stderr.write('password=topsecret123\\n')\n"
                "sys.exit(3)\n",
            )
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script)]))
            summary = run_commands(cat, cfg, home, "2026-12-26")
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "error")
            self.assertEqual(ex["exit_code"], 3)
            self.assertIsNone(ex["reward_amount"])
            self.assertEqual(ex["evidence"], "")
            self.assertIn("非零退出码 3", ex["message"])
            ledger_text = (home / "ledger" / "2026-12-26.json").read_text(encoding="utf-8")
            for secret in ("supersecret", "topsecret123", "Cookie", "999"):
                self.assertNotIn(secret, ledger_text)
            self.assertNotIn("supersecret", json.dumps(summary, ensure_ascii=False))
            self.assertNotIn("topsecret123", render_run_markdown(summary))

    def test_run_timeout_records_error_and_does_not_persist_output(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(
                td,
                "slow.py",
                "import sys, time\nsys.stdout.write('ghp_' + 'a'*30)\nsys.stdout.flush()\nsys.stderr.write('Bearer abcdefgh12345678')\nsys.stderr.flush()\ntime.sleep(30)\n",
            )
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script)], timeout_seconds=1))
            started = time.monotonic()
            summary = run_commands(cat, cfg, home, "2026-12-26")
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 15)
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "error")
            self.assertIsNone(ex["exit_code"])
            self.assertIn("超时", ex["message"])
            ledger_text = (home / "ledger" / "2026-12-26.json").read_text(encoding="utf-8")
            self.assertNotIn("ghp_", ledger_text)
            self.assertNotIn("Bearer", ledger_text)

    def test_run_bad_json_records_error_without_raw_stdout(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(td, "bad.py", "print('not json SECRET_MARKER_XYZ')\n")
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script)]))
            summary = run_commands(cat, cfg, home, "2026-12-26")
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "error")
            self.assertEqual(ex["exit_code"], 0)
            self.assertIn("JSON", ex["message"])
            ledger_text = (home / "ledger" / "2026-12-26.json").read_text(encoding="utf-8")
            self.assertNotIn("SECRET_MARKER_XYZ", ledger_text)
            self.assertNotIn("SECRET_MARKER_XYZ", json.dumps(summary, ensure_ascii=False))

    def test_parse_command_stdout_rejects_bad_shapes(self):
        bad_payloads = [
            b"",
            b"[]",
            b'"verified"',
            b"not json",
            b'{"message":"missing status"}',
            b'{"status":"done"}',
            b'{"status":"VERIFIED"}',
            b'{"status":"verified","message":123}',
            b'{"status":"verified","evidence":{"a":1}}',
            b'{"status":"verified","reward_amount":-1,"reward_unit":"\xe7\xa7\xaf\xe5\x88\x86"}',
            b'{"status":"verified","reward_amount":"10","reward_unit":"x"}',
            b'{"status":"verified","reward_amount":true,"reward_unit":"x"}',
            b'{"status":"verified","reward_amount":10}',
            b'{"status":"verified","reward_amount":10,"reward_unit":""}',
            b'{"status":"verified","reward_unit":"x"}',
            b'{"status":"verified","reward_amount":NaN,"reward_unit":"x"}',
            b'{"status":"verified","reward_amount":Infinity,"reward_unit":"x"}',
            b'{"status":"verified","reward_amount":1e999,"reward_unit":"x"}',
        ]
        for raw in bad_payloads:
            with self.subTest(raw=raw[:60]):
                with self.assertRaises(ResultRejected):
                    parse_command_stdout(raw)

    def test_parse_command_stdout_accepts_valid_and_truncates_long_text(self):
        payload = {"status": "already_done", "message": "m" * 600, "evidence": "e" * 1200, "reward_amount": 0, "reward_unit": "积分"}
        parsed = parse_command_stdout(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(parsed["status"], "already_done")
        self.assertEqual(len(parsed["message"]), 500)
        self.assertEqual(len(parsed["evidence"]), 1000)
        self.assertEqual(parsed["reward_amount"], 0)
        self.assertEqual(parsed["reward_unit"], "积分")
        # GB18030 编码的输出也能被解码（Windows 子进程默认代码页的容错）
        gb = json.dumps({"status": "skipped", "message": "中文说明"}, ensure_ascii=False).encode("gb18030")
        self.assertEqual(parse_command_stdout(gb)["message"], "中文说明")
        # UTF-8 BOM
        bom = b"\xef\xbb\xbf" + json.dumps({"status": "unavailable"}).encode("utf-8")
        self.assertEqual(parse_command_stdout(bom)["status"], "unavailable")

    def test_parse_command_stdout_rejects_secret_like_message_or_evidence(self):
        for payload in (
            {"status": "verified", "message": "Cookie: SESSION=abc123; uid=1"},
            {"status": "verified", "evidence": "password=hunter2"},
            {"status": "verified", "message": "验证码：123456"},
            {"status": "verified", "evidence": "Bearer abcdefgh12345678"},
            {"status": "verified", "evidence": "ghp_" + "a" * 30},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(ResultRejected) as ctx:
                    parse_command_stdout(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
                self.assertNotIn("hunter2", str(ctx.exception))
                self.assertNotIn("abc123", str(ctx.exception))

    def test_run_secret_in_output_becomes_error_without_storing_values(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(td, "leak.py", ECHO_JSON)
            payload = {"status": "verified", "message": "Cookie: SESSION=abc123; uid=1", "evidence": "password=hunter2"}
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script), json.dumps(payload, ensure_ascii=False)]))
            summary = run_commands(cat, cfg, home, "2026-12-26")
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "error")
            self.assertEqual(ex["exit_code"], 0)
            self.assertIn("凭据", ex["message"])
            self.assertIsNone(ex["reward_amount"])
            ledger_text = (home / "ledger" / "2026-12-26.json").read_text(encoding="utf-8")
            for secret in ("abc123", "hunter2", "SESSION"):
                self.assertNotIn(secret, ledger_text)

    def test_build_child_env_whitelist_windows_and_posix(self):
        parent = {
            "PATH": "/usr/bin",
            "SystemRoot": "C:\\Windows",
            "ComSpec": "C:\\Windows\\System32\\cmd.exe",
            "TEMP": "C:\\Temp",
            "TMP": "C:\\Temp2",
            "ALLOWED": "yes",
            "SECRET_TOKEN": "ghp_should_not_leak",
            "CHECKIN_HUB_HOME": "/home/u/.checkin-hub",
            "HOME": "/home/u",
            "PYTHONPATH": "/evil",
        }
        env_nt = build_child_env(["ALLOWED", "MISSING", "allowed"], parent=parent, os_name="nt")
        self.assertEqual(set(env_nt.keys()), {"PATH", "SystemRoot", "ComSpec", "TEMP", "TMP", "ALLOWED"})
        self.assertEqual(env_nt["ALLOWED"], "yes")
        self.assertNotIn("SECRET_TOKEN", env_nt)
        self.assertNotIn("CHECKIN_HUB_HOME", env_nt)
        env_posix = build_child_env(["ALLOWED", "MISSING"], parent=parent, os_name="posix")
        self.assertEqual(env_posix, {"PATH": "/usr/bin", "ALLOWED": "yes"})
        env_posix2 = build_child_env(["allowed", "SystemRoot"], parent=parent, os_name="posix")
        self.assertEqual(env_posix2, {"PATH": "/usr/bin", "SystemRoot": "C:\\Windows"})

    def test_run_env_isolation_with_real_subprocess(self):
        with tempfile.TemporaryDirectory() as td:
            dump = Path(td) / "env_dump.json"
            script = write_script(
                td,
                "dump.py",
                "import json, os, sys\n"
                "with open(sys.argv[1], 'w', encoding='utf-8') as f:\n"
                "    json.dump(dict(os.environ), f, ensure_ascii=True)\n"
                "sys.stdout.buffer.write(json.dumps({'status': 'verified', 'message': 'env-ok'}).encode('utf-8'))\n",
            )
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script), str(dump)], env_allow=["ALLOWED_VAR"]))
            parent = {"PATH": os.environ.get("PATH", ""), "ALLOWED_VAR": "visible-value", "SECRET_PARENT_VAR": "should-not-leak", "CHECKIN_HUB_HOME": str(home)}
            for key in ("SystemRoot", "ComSpec", "TEMP", "TMP"):
                if key in os.environ:
                    parent[key] = os.environ[key]
            summary = run_commands(cat, cfg, home, "2026-12-26", parent_env=parent)
            self.assertEqual(summary["executed"][0]["status"], "verified")
            child_env = read_json(dump)
            self.assertEqual(child_env.get("ALLOWED_VAR"), "visible-value")
            self.assertNotIn("SECRET_PARENT_VAR", child_env)
            self.assertNotIn("CHECKIN_HUB_HOME", child_env)
            self.assertNotIn("GITHUB_TOKEN", child_env)
            allowed = {"PATH", "ALLOWED_VAR"}
            if os.name == "nt":
                allowed |= {"SystemRoot", "ComSpec", "TEMP", "TMP"}
            else:
                # Python may add LC_CTYPE during C-locale coercion on POSIX; it is
                # interpreter locale state, not an inherited secret or env_allow leak.
                allowed.add("LC_CTYPE")
            got_upper = {k.upper() for k in child_env.keys()}
            allowed_upper = {k.upper() for k in allowed}
            self.assertTrue(got_upper.issubset(allowed_upper), got_upper - allowed_upper)

    def test_shell_metacharacters_are_passed_literally_not_executed(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "argv.json"
            script = write_script(
                td,
                "echo_argv.py",
                "import json, sys\n"
                "with open(sys.argv[1], 'w', encoding='utf-8') as f:\n"
                "    json.dump(sys.argv[2:], f, ensure_ascii=True)\n"
                "sys.stdout.buffer.write(json.dumps({'status': 'verified', 'message': 'argv-ok'}).encode('utf-8'))\n",
            )
            evil = ["a & echo pwned > pwned.txt", "$(echo hacked)", "; rm -rf nonexistent", "`whoami`", "a | b"]
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script), str(out), *evil], cwd="work"))
            (home / "work").mkdir(parents=True, exist_ok=True)
            summary = run_commands(cat, cfg, home, "2026-12-26")
            self.assertEqual(summary["executed"][0]["status"], "verified")
            self.assertEqual(read_json(out), evil)
            self.assertFalse((home / "work" / "pwned.txt").exists())
            self.assertFalse((Path.cwd() / "pwned.txt").exists())

    def test_cwd_missing_or_outside_is_handled(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(td, "ok.py", ECHO_JSON)
            payload = {"status": "verified", "message": "ok"}
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script), json.dumps(payload)], cwd="missing-dir"))
            summary = run_commands(cat, cfg, home, "2026-12-26")
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "error")
            self.assertIn("工作目录", ex["message"])
            # 合法 cwd 在 home 下生效
            work_script = write_script(td, "cwd.py", "import json, os, sys\nsys.stdout.buffer.write(json.dumps({'status': 'verified', 'message': os.getcwd()}).encode('utf-8'))\n")
            home2, cfg2, cat2 = self._setup(str(Path(td) / "b"), command_adapter([PY, str(work_script)], cwd="work"))
            (home2 / "work").mkdir(parents=True)
            s2 = run_commands(cat2, cfg2, home2, "2026-12-26")
            self.assertEqual(Path(s2["executed"][0]["message"]).resolve(), (home2 / "work").resolve())

    def test_command_not_found_and_invalid_executable_record_error(self):
        with tempfile.TemporaryDirectory() as td:
            home, cfg, cat = self._setup(td, command_adapter(["definitely-not-a-real-executable-xyz-12345"]))
            summary = run_commands(cat, cfg, home, "2026-12-26")
            ex = summary["executed"][0]
            self.assertEqual(ex["status"], "error")
            self.assertIsNone(ex["exit_code"])
            self.assertIn("无法启动命令", ex["message"])

    def test_run_is_idempotent_for_identical_output(self):
        with tempfile.TemporaryDirectory() as td:
            script = write_script(td, "ok.py", ECHO_JSON)
            payload = {"status": "already_done", "message": "今日已签"}
            home, cfg, cat = self._setup(td, command_adapter([PY, str(script), json.dumps(payload, ensure_ascii=False)]))
            s1 = run_commands(cat, cfg, home, "2026-12-26")
            self.assertTrue(s1["executed"][0]["changed"])
            first_bytes = (home / "ledger" / "2026-12-26.json").read_bytes()
            s2 = run_commands(cat, cfg, home, "2026-12-26")
            self.assertFalse(s2["executed"][0]["changed"])
            self.assertEqual((home / "ledger" / "2026-12-26.json").read_bytes(), first_bytes)
            led = read_json(home / "ledger" / "2026-12-26.json")
            self.assertEqual(len(led["records"]), 1)

    def test_source_never_uses_shell_true(self):
        scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
        for path in list(scripts_dir.glob("*.py")) + list((scripts_dir / "checkin_hub_lib").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("shell=True", text, path.name)
            self.assertNotIn("os.system", text, path.name)


class LedgerAndReportTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.home = Path(self.td.name) / "home"
        self.cat = load_catalog()
        self.ids = catalog_mod.catalog_ids(self.cat)
        self.cfg = empty_config()

    def tearDown(self):
        self.td.cleanup()

    def test_all_statuses_accepted_and_unknown_rejected(self):
        for status in STATUSES:
            rec, _ = write_record(self.home, "2026-12-26", platform=self.ids[0], status=status, message="状态 " + status)
            self.assertEqual(rec["status"], status)
        with self.assertRaises(InputError):
            make_record(self.ids[0], "done")
        with self.assertRaises(InputError):
            make_record("Bad ID!", "verified")
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", source="other")

    def test_record_validation_amounts_and_length_limits(self):
        base = dict(platform=self.ids[0], status="verified")
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", reward_amount=-1, reward_unit="积分", **base)
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", reward_amount=10, **base)
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", reward_unit="积分", **base)
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", reward_amount=10, reward_unit="x" * 33, **base)
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", message="m" * 501, **base)
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", evidence="e" * 1001, **base)
        rec, _ = write_record(self.home, "2026-12-26", message="m" * 500, evidence="e" * 1000, **base)
        self.assertEqual(len(rec["message"]), 500)
        self.assertEqual(len(rec["evidence"]), 1000)
        self.assertFalse((self.home / "ledger").exists() and list((self.home / "ledger").glob("*.tmp")))
        with self.assertRaises(InputError):
            write_record(self.home, "2026-02-30", **base)
        with self.assertRaises(InputError):
            write_record(self.home, "../2026-12-26", **base)

    def test_record_rejects_secret_like_text_without_echoing_value(self):
        base = dict(platform=self.ids[0], status="verified")
        samples = ["Cookie: SESSION=abc123", "password=hunter2", "验证码：123456", "Bearer abcdefgh12345678", "ghp_" + "a" * 30]
        for sample in samples:
            with self.subTest(sample=sample[:20]):
                with self.assertRaises(InputError) as ctx:
                    write_record(self.home, "2026-12-26", evidence=sample, **base)
                self.assertNotIn("hunter2", str(ctx.exception))
                self.assertNotIn("abc123", str(ctx.exception))
                with self.assertRaises(InputError):
                    write_record(self.home, "2026-12-26", message=sample, **base)
        self.assertFalse((self.home / "ledger" / "2026-12-26.json").exists())

    def test_record_overwrites_latest_per_platform_and_is_idempotent(self):
        r1, c1 = write_record(self.home, "2026-12-26", platform=self.ids[0], status="claimed_unverified", reward_amount=5.5, reward_unit="积分", message="第一版")
        self.assertTrue(c1)
        r2, c2 = write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", reward_amount=10, reward_unit="京豆", message="第二版", evidence="到账明细")
        self.assertTrue(c2)
        led = read_json(self.home / "ledger" / "2026-12-26.json")
        self.assertEqual(list(led["records"].keys()), [self.ids[0]])
        self.assertEqual(led["records"][self.ids[0]]["status"], "verified")
        self.assertEqual(led["records"][self.ids[0]]["message"], "第二版")
        self.assertEqual(led["records"][self.ids[0]]["reward_amount"], 10)
        before = (self.home / "ledger" / "2026-12-26.json").read_bytes()
        r3, c3 = write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", reward_amount=10, reward_unit="京豆", message="第二版", evidence="到账明细")
        self.assertFalse(c3)
        self.assertEqual(r3["recorded_at"], r2["recorded_at"])
        self.assertEqual((self.home / "ledger" / "2026-12-26.json").read_bytes(), before)
        write_record(self.home, "2026-12-26", platform=self.ids[1], status="already_done")
        led = read_json(self.home / "ledger" / "2026-12-26.json")
        self.assertEqual(list(led["records"].keys()), sorted([self.ids[0], self.ids[1]]))
        self.assertEqual(led["schema"], "checkin-hub.ledger/v1")
        self.assertEqual(led["date"], "2026-12-26")

    def test_record_sanitizes_controls_and_keeps_utf8(self):
        rec, _ = write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", message="\x1b[31m红\x00字\n第二行", evidence="到账\t明细")
        self.assertNotIn("\x1b", rec["message"])
        self.assertNotIn("\x00", rec["message"])
        self.assertIn("第二行", rec["message"])
        raw = (self.home / "ledger" / "2026-12-26.json").read_bytes()
        decoded = raw.decode("utf-8")
        self.assertIn("红 字", decoded)
        self.assertIn("到账", decoded)
        with self.assertRaises(InputError):
            write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", message="bad\ud800")

    def test_atomic_write_failure_keeps_old_ledger_and_no_temp_leftovers(self):
        write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", reward_amount=3, reward_unit="积分")
        path = self.home / "ledger" / "2026-12-26.json"
        old_bytes = path.read_bytes()
        with mock.patch("checkin_hub_lib.ledger.atomic_write_text", side_effect=OSError("disk full")):
            with self.assertRaises(HubError):
                write_record(self.home, "2026-12-26", platform=self.ids[1], status="verified")
        self.assertEqual(path.read_bytes(), old_bytes)
        self.assertEqual([p.name for p in path.parent.iterdir()], ["2026-12-26.json"])

    def test_corrupt_ledger_raises(self):
        path = self.home / "ledger" / "2026-12-26.json"
        path.parent.mkdir(parents=True)
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(HubError):
            load_ledger(self.home, "2026-12-26")
        write_json(path, {"schema": "checkin-hub.ledger/v1", "date": "2026-12-26", "records": {self.ids[0]: {"status": "bogus"}}})
        with self.assertRaises(HubError):
            load_ledger(self.home, "2026-12-26")
        write_json(path, {"schema": "checkin-hub.ledger/v1", "date": "2026-12-26", "records": {self.ids[0]: {"status": "verified", "reward_amount": -5}}})
        with self.assertRaises(HubError):
            load_ledger(self.home, "2026-12-26")

    def test_report_empty(self):
        report = build_report(self.cat, self.cfg, self.home, "2026-12-26")
        self.assertEqual(report["schema"], "checkin-hub.report/v1")
        s = report["summary"]
        self.assertEqual(s["known"], len(self.ids))
        self.assertEqual(s["recorded"], 0)
        self.assertEqual(s["unrecorded_known"], len(self.ids))
        self.assertEqual(s["by_status"], {st: 0 for st in STATUSES})
        self.assertFalse(s["strict_failed"])
        self.assertEqual(report["verified_rewards"], [])
        self.assertEqual(report["claimed_rewards"], [])
        self.assertEqual(len(report["platforms"]), len(self.ids))
        self.assertTrue(all(p["status_label"] == "未记录" and not p["recorded"] for p in report["platforms"]))
        md = render_report_markdown(report)
        self.assertIn("今日暂无记录", md)
        self.assertIn("## 全部平台", md)
        self.assertIn("暂无已核实的奖励", md)

    def test_report_verified_vs_claimed_separated_and_decimal_sum(self):
        ids = self.ids
        write_record(self.home, "2026-12-26", platform=ids[0], status="verified", reward_amount=10, reward_unit="京豆", evidence="账单")
        write_record(self.home, "2026-12-26", platform=ids[1], status="verified", reward_amount=0.1, reward_unit="积分")
        write_record(self.home, "2026-12-26", platform=ids[2], status="verified", reward_amount=0.2, reward_unit="积分")
        write_record(self.home, "2026-12-26", platform=ids[3], status="claimed_unverified", reward_amount=100, reward_unit="积分", message="页面显示已领")
        write_record(self.home, "2026-12-26", platform=ids[4], status="already_done", reward_amount=50, reward_unit="京豆")
        write_record(self.home, "2026-12-26", platform=ids[5], status="verified", message="无奖励记录")
        report = build_report(self.cat, self.cfg, self.home, "2026-12-26")
        verified = {g["unit"]: g for g in report["verified_rewards"]}
        self.assertEqual(verified["京豆"]["amount"], 10)
        self.assertEqual(verified["京豆"]["platforms"], [ids[0]])
        self.assertEqual(verified["积分"]["amount"], 0.3)
        self.assertEqual(verified["积分"]["platforms"], sorted([ids[1], ids[2]]))
        claimed = report["claimed_rewards"]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["unit"], "积分")
        self.assertEqual(claimed[0]["amount"], 100)
        self.assertEqual(claimed[0]["platforms"], [ids[3]])
        # claimed/already_done 的奖励绝不出现在已确认列表
        confirmed_platforms = [p for g in report["verified_rewards"] for p in g["platforms"]]
        self.assertNotIn(ids[3], confirmed_platforms)
        self.assertNotIn(ids[4], confirmed_platforms)
        self.assertEqual(report["summary"]["by_status"]["verified"], 4)
        self.assertEqual(report["summary"]["by_status"]["claimed_unverified"], 1)
        self.assertEqual(report["summary"]["by_status"]["already_done"], 1)
        self.assertEqual(report["needs_attention"]["claimed_unverified"], [ids[3]])
        self.assertEqual(report["summary"]["needs_attention_count"], 1)
        self.assertTrue(report["summary"]["strict_failed"])
        md = render_report_markdown(report)
        self.assertIn("## 已确认奖励", md)
        self.assertIn("## 待核实奖励", md)
        self.assertIn("不计入已确认", md)
        self.assertIn("0.3 积分", md)
        self.assertIn("100 积分", md)
        json.dumps(report, ensure_ascii=False, allow_nan=False)

    def test_report_needs_attention_only_for_four_statuses(self):
        ids = self.ids
        statuses = ["login_required", "risk_control", "error", "claimed_unverified", "unavailable", "skipped", "already_done", "verified"]
        self.assertGreaterEqual(len(ids), len(statuses))
        for pid, status in zip(ids, statuses):
            write_record(self.home, "2026-12-26", platform=pid, status=status, message="m-" + status)
        report = build_report(self.cat, self.cfg, self.home, "2026-12-26")
        self.assertEqual(report["needs_attention"]["login_required"], [ids[0]])
        self.assertEqual(report["needs_attention"]["risk_control"], [ids[1]])
        self.assertEqual(report["needs_attention"]["error"], [ids[2]])
        self.assertEqual(report["needs_attention"]["claimed_unverified"], [ids[3]])
        self.assertEqual(report["summary"]["needs_attention_count"], 4)
        self.assertTrue(report["summary"]["strict_failed"])
        md = render_report_markdown(report)
        self.assertIn("触发风控", md)
        self.assertIn("立即停止", md)
        self.assertIn("需要登录", md)
        # 另一天只有不需要 strict 命中的状态
        write_record(self.home, "2026-12-27", platform=ids[0], status="verified", reward_amount=1, reward_unit="积分")
        write_record(self.home, "2026-12-27", platform=ids[1], status="already_done")
        write_record(self.home, "2026-12-27", platform=ids[2], status="unavailable")
        write_record(self.home, "2026-12-27", platform=ids[3], status="skipped")
        r2 = build_report(self.cat, self.cfg, self.home, "2026-12-27")
        self.assertFalse(r2["summary"]["strict_failed"])
        self.assertEqual(r2["summary"]["needs_attention_count"], 0)

    def test_report_isolation_by_date_and_unknown_platform_preserved(self):
        write_record(self.home, "2026-12-26", platform=self.ids[0], status="verified", reward_amount=2, reward_unit="积分")
        r2 = build_report(self.cat, self.cfg, self.home, "2026-12-27")
        self.assertEqual(r2["summary"]["recorded"], 0)
        write_record(self.home, "2026-12-26", platform="removed-adapter", status="verified", reward_amount=7, reward_unit="积分")
        report = build_report(self.cat, self.cfg, self.home, "2026-12-26")
        self.assertEqual(report["summary"]["recorded"], 2)
        self.assertEqual(report["summary"]["known_recorded"], 1)
        self.assertEqual(report["summary"]["unknown_recorded"], 1)
        unknown = [p for p in report["platforms"] if not p["known"]]
        self.assertEqual(len(unknown), 1)
        self.assertEqual(unknown[0]["platform"], "removed-adapter")
        self.assertIn("不在当前目录", unknown[0]["display_name"])
        self.assertEqual({g["unit"]: g["amount"] for g in report["verified_rewards"]}, {"积分": 9})
        md = render_report_markdown(report)
        self.assertIn("removed-adapter", md)

    def test_report_markdown_escapes_table_metacharacters_and_controls(self):
        write_record(
            self.home,
            "2026-12-26",
            platform=self.ids[0],
            status="error",
            message="ok | injected\nsecond line\x1b[31m",
            evidence="evi|dence\x07bell",
        )
        report = build_report(self.cat, self.cfg, self.home, "2026-12-26")
        md = render_report_markdown(report)
        self.assertIn("ok \\| injected second line", md)
        self.assertIn("evi\\|dence", md)
        self.assertNotIn("\x1b", md)
        self.assertNotIn("\x07", md)
        self.assertNotIn("ok | injected", md)


if __name__ == "__main__":
    unittest.main()
