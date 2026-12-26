# -*- coding: utf-8 -*-
"""Skill 契约与仓库卫生测试：frontmatter、SKILL.md 硬规则、目录真实性、文档/CI/许可、零第三方依赖。"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

try:
    from tests.helpers import REPO_ROOT
except ImportError:  # pragma: no cover
    from helpers import REPO_ROOT  # type: ignore

from checkin_hub_lib.catalog import load_catalog
from checkin_hub_lib.common import STATUSES
from checkin_hub_lib.discover import parse_frontmatter

SKILL_PATH = REPO_ROOT / "SKILL.md"
README_PATH = REPO_ROOT / "README.md"
CATALOG_PATH = REPO_ROOT / "adapters" / "catalog.json"
CATALOG = load_catalog()


def read(path):
    return Path(path).read_text(encoding="utf-8")


class SkillContractTests(unittest.TestCase):
    def test_skill_frontmatter_has_only_name_and_description(self):
        text = read(SKILL_PATH)
        self.assertTrue(text.startswith("---\n"), "SKILL.md 必须以 frontmatter 开头")
        fm = parse_frontmatter(text)
        self.assertIsNotNone(fm)
        self.assertEqual(set(fm.keys()), {"name", "description"})
        self.assertEqual(fm["name"], "daily-checkin-hub")
        self.assertTrue(fm["description"].startswith("Use when"))
        body = text.split("---", 2)[2]
        self.assertGreater(len(body.strip()), 500)

    def test_skill_description_has_required_triggers_purpose_and_non_goals(self):
        fm = parse_frontmatter(read(SKILL_PATH))
        desc = fm["description"]
        for trigger in ("每日签到", "聚合签到", "一键签到", "查今天漏签", "多平台积分"):
            self.assertIn(trigger, desc, trigger)
        for phrase in ("目的", "不用于", "考勤", "航班", "习惯", "不代登录", "不保存", "验证码", "风控", "虚拟定位"):
            self.assertIn(phrase, desc, phrase)

    def test_skill_body_workflow_and_hard_rules(self):
        body = read(SKILL_PATH).split("---", 2)[2]
        for cmd in ("discover", "adapters", "enable", "plan", "run", "record", "report --date", "--strict", "scripts/checkin_hub.py"):
            self.assertIn(cmd, body, cmd)
        for rule in (
            "不代登录",
            "不绕验证码或风控",
            "不虚拟定位",
            "考勤",
            "航班",
            "不保存凭据",
            "不虚报到账",
            "触发风控立即停",
            "risk_control",
            "claimed_unverified",
            "verified",
            "已安装",
            "已登录",
            "用户明确",
            "自动安装第三方 Skill",
            "不要自动创建定时任务",
            "不打包",
            "references/adapter-protocol.md",
        ):
            self.assertIn(rule, body, rule)
        lower = body.lower()
        for word in ("cookie", "token"):
            self.assertIn(word, lower)
        self.assertIn("references/adapter-protocol.md", body)
        self.assertLess(len(body.splitlines()), 260)

    def test_skill_mentions_command_protocol_and_no_credentials(self):
        body = read(SKILL_PATH)
        self.assertIn("shell=False", body)
        self.assertIn("最小环境白名单", body)
        self.assertIn("默认 120s", body)
        self.assertIn("不会自动启用", body)
        self.assertIn("上游", body)
        self.assertIn("硬规则优先", body)
        self.assertIn("只读盘点", body)


class CatalogContractTests(unittest.TestCase):
    REQUIRED = (
        "id", "platform", "display_name", "adapter_mode", "skill_names", "aliases", "upstream_repo", "upstream_url",
        "license", "tier", "auth", "mechanism", "verification", "risk_notes", "reuse_note", "last_reviewed",
    )

    def test_catalog_shape_and_counts(self):
        cat = load_catalog()
        self.assertEqual(cat["schema"], "checkin-hub.catalog/v1")
        self.assertEqual(cat["snapshot_date"], "2026-12-26")
        adapters = cat["adapters"]
        self.assertGreaterEqual(len(adapters), 8)
        self.assertLessEqual(len(adapters), 14)
        modes = [a["adapter_mode"] for a in adapters]
        self.assertEqual(modes.count("agent-skill"), 7)
        self.assertEqual(modes.count("command"), 3)
        self.assertEqual(modes.count("agent-skill") + modes.count("command"), len(adapters))
        self.assertEqual(len({a["id"] for a in adapters}), len(adapters))
        for a in adapters:
            for key in self.REQUIRED:
                self.assertIn(key, a, (a["id"], key))
                if isinstance(a[key], str):
                    self.assertTrue(a[key].strip(), (a["id"], key))
            self.assertEqual(a["last_reviewed"], "2026-12-26")
            self.assertEqual(a["upstream_url"], "https://github.com/" + a["upstream_repo"])
            self.assertIsInstance(a.get("upstream_stars"), int)
            self.assertRegex(a["upstream_pushed_at"], r"^\d{4}-\d{2}-\d{2}T")
            self.assertIn(a["tier"], ("recommended", "optional", "experimental"))
            if a["adapter_mode"] == "agent-skill":
                self.assertTrue(a["skill_names"], a["id"])
            else:
                self.assertEqual(a["skill_names"], [], a["id"])

    def test_catalog_primary_choices_match_snapshot_decisions(self):
        by_id = {a["id"]: a for a in CATALOG["adapters"]}
        jd = by_id["jd-qiandao"]
        self.assertEqual((jd["upstream_repo"], jd["license"], jd["tier"], jd["adapter_mode"]), ("uppercrusteve/jd-qiandao-skill", "MIT", "recommended", "agent-skill"))
        self.assertEqual(jd["upstream_stars"], 2)
        self.assertEqual(jd["upstream_pushed_at"], "2026-12-25T18:57:53Z")
        wb = by_id["workbuddy-checkin"]
        self.assertEqual((wb["upstream_repo"], wb["license"], wb["upstream_stars"], wb["adapter_mode"]), ("Coco-katarina/workbuddy-checkin", "MIT", 60, "agent-skill"))
        alt_repos = {x["repo"] for x in wb["alternatives"]}
        self.assertIn("88lin/workbuddy-auto-signin", alt_repos)
        self.assertIn("oracis/workbuddy-checkin", alt_repos)
        trae = by_id["trae-daily-checkin"]
        self.assertEqual((trae["upstream_repo"], trae["license"], trae["upstream_stars"], trae["adapter_mode"], trae["tier"]), ("bluechonk/trae-daily-checkin", "MIT", 13, "command", "recommended"))
        self.assertIn("auphaser/trae-work-checkin-plus", {x["repo"] for x in trae["alternatives"]})
        dsh = by_id["dsh-checkin-all"]
        self.assertEqual((dsh["upstream_repo"], dsh["license"], dsh["upstream_stars"], dsh["adapter_mode"]), ("AIcivilization/dsh-checkin-all", "MIT", 27, "command"))
        self.assertEqual(dsh["upstream_pushed_at"], "2026-12-22T16:26:48Z")
        for platform in ("qoder", "wps-lingxi", "minimax-code", "doubao", "baidu-dumate", "workbuddy"):
            self.assertIn(platform, dsh["platforms"])
        self_ck = by_id["self-checkin"]
        self.assertEqual((self_ck["upstream_repo"], self_ck["license"], self_ck["upstream_stars"], self_ck["tier"]), ("littlebordercollie/self-checkin-skill", "MIT", 0, "optional"))
        newapi = by_id["newapi-checkin"]
        self.assertEqual((newapi["upstream_repo"], newapi["license"], newapi["tier"]), ("dnlcao/newapi-checkin-skill", "MIT", "optional"))
        hoyo = by_id["hoyolab-auto-checkin"]
        self.assertEqual((hoyo["upstream_repo"], hoyo["license"], hoyo["upstream_stars"], hoyo["tier"]), ("Qudrattk2/hoyolab-auto-checkin", "MIT", 165, "experimental"))
        douyin = by_id["douyin-streak-checkin"]
        self.assertEqual((douyin["upstream_repo"], douyin["license"], douyin["upstream_stars"], douyin["tier"]), ("wangshuo159/muse-douyin-streak-checkin", "MIT", 6, "experimental"))
        self.assertIn("私信", douyin["risk_notes"])
        bili = by_id["bilibili-checkin"]
        self.assertEqual((bili["upstream_repo"], bili["license"], bili["tier"], bili["adapter_mode"]), ("XiaoYiWeio/bili-checkin", "unknown", "experimental", "agent-skill"))
        self.assertIn("不复制", bili["reuse_note"])
        self.assertIn("Sitoi/dailycheckin", {x["repo"] for x in bili["alternatives"]})
        self.assertIn("不默认启用", bili["risk_notes"])

    def test_catalog_excludes_high_risk_upstreams_and_platforms(self):
        adapters = CATALOG["adapters"]
        all_repos = {a["upstream_repo"] for a in adapters}
        alt_repos = {x["repo"] for a in adapters for x in a.get("alternatives", [])}
        # 不进可执行目录：AGPL、考勤代签、航班、习惯、形式化、UI、无许可归档 linuxdo、Cloudflare bypass
        for forbidden in (
            "qixing-jk/all-api-hub", "aceHubert/newapi-ai-check-in", "cxOrz/chaoxing-signin", "CncCbz/xybSign",
            "doveppp/linuxdo-checkin", "weideng095-creator/feishu-checkin-skill", "Han-maker-wp/xuexitong-cli-skill",
            "bee-san/airplane-checkin-skill", "JskifterJ/checkin-pilot", "adamdaw/checkin", "iizcm/habit-tracker-skill",
            "roquess/model-checking-skills", "gdut4140/summer-checkin-ui-skill", "Litre-WU/SignIn-Skill",
            "dreamsoldierwang-spec/doubao-daily-checkin", "LiuKay/workbuddy-checkin",
        ):
            self.assertNotIn(forbidden, all_repos, forbidden)
        # 所有主选许可：除 bilibili 的 unknown 参考外均为 MIT；不允许 AGPL/未知混入主选路由
        for a in adapters:
            if a["id"] == "bilibili-checkin":
                continue
            self.assertEqual(a["license"], "MIT", a["id"])
        # 平台域不得混入考勤/航班/习惯/UI
        for a in adapters:
            blob = (a["platform"] + " " + a["display_name"]).casefold()
            for bad in ("考勤", "attendance", "值机", "flight", "航班", "habit", "burnout", "model-check", "ui-kit"):
                self.assertNotIn(bad, blob, (a["id"], bad))
        # 文档中说明排除项
        self.assertIn("aceHubert/newapi-ai-check-in", alt_repos)
        self.assertIn("qixing-jk/all-api-hub", alt_repos)
        self.assertIn("Sitoi/dailycheckin", alt_repos)

    def test_catalog_fields_nonempty_and_alternatives_sane(self):
        for a in CATALOG["adapters"]:
            for key in ("auth", "mechanism", "verification", "risk_notes", "reuse_note"):
                self.assertGreaterEqual(len(a[key]), 15, (a["id"], key))
            self.assertIn("MIT", a["reuse_note"] + a["risk_notes"] + ("无许可" if a["id"] == "bilibili-checkin" else "MIT"), a["id"])
            for idx, alt in enumerate(a.get("alternatives", [])):
                for k in ("repo", "url", "license", "note"):
                    self.assertTrue(str(alt.get(k, "")).strip(), (a["id"], idx, k))
                self.assertEqual(alt["url"], "https://github.com/" + alt["repo"], (a["id"], alt["repo"]))
                self.assertIsInstance(alt.get("stars"), int)
                self.assertRegex(alt.get("pushed_at", ""), r"^\d{4}-\d{2}-\d{2}T")
                self.assertIsInstance(alt.get("pushed_at"), str)
        ids = [a["id"] for a in CATALOG["adapters"]]
        self.assertEqual(ids[:4], ["jd-qiandao", "workbuddy-checkin", "trae-daily-checkin", "dsh-checkin-all"])


class DocsAndRepoContractTests(unittest.TestCase):
    def test_readme_has_install_badge_quickstart_boundaries_tests_license(self):
        text = read(README_PATH)
        for needle in (
            "npx skills add uppercrusteve/checkin-hub-skill",
            "actions/workflows/ci.yml/badge.svg",
            "做什么",
            "不做什么",
            "快速开始",
            "adapters/catalog.json",
            "config.json",
            "report --strict",
            "python -m unittest discover -s tests -t .",
            "未验证",
            "MIT",
            "不打包",
            "不代登录",
            "不绕过验证码",
            "TL;DR",
            "checkin_hub.py run",
            "checkin_hub.py discover",
        ):
            self.assertIn(needle, text, needle)
        self.assertNotIn("__TEST_COUNT__", text)

    def test_license_is_mit_for_original_work(self):
        text = read(REPO_ROOT / "LICENSE")
        self.assertTrue(text.startswith("MIT License"))
        self.assertIn("Copyright (c) 2026 uppercrusteve", text)
        self.assertIn("Permission is hereby granted, free of charge", text)
        self.assertIn("THE SOFTWARE IS PROVIDED \"AS IS\"", text)

    def test_notice_upstream_and_changelog(self):
        notice = read(REPO_ROOT / "NOTICE.md")
        for phrase in ("不包含", "不重分发", "不打包", "MIT", "AGPL-3.0", "XiaoYiWeio/bili-checkin"):
            self.assertIn(phrase, notice, phrase)
        upstream = read(REPO_ROOT / "upstream.md")
        for phrase in ("不复制", "MIT", "unknown", "AGPL-3.0", "BSD-2-Clause", "考勤"):
            self.assertIn(phrase, upstream, phrase)
        for a in CATALOG["adapters"]:
            self.assertIn(a["upstream_repo"], upstream, a["upstream_repo"])
        changelog = read(REPO_ROOT / "CHANGELOG.md")
        for phrase in ("0.1.0", "2026-12-26", "discover", "report", "MIT"):
            self.assertIn(phrase, changelog, phrase)

    def test_references_catalogue_and_protocol(self):
        cat_md = read(REPO_ROOT / "references" / "catalogue.md")
        for needle in (
            "2026-12-26", "24", "418", "49", "34", "15", "attendance_fraud", "flight_airline", "habit_wellness",
            "model-checking-skills", "gdut4140/summer-checkin-ui-skill", "AGPL-3.0", "XiaoYiWeio/bili-checkin",
            "Sitoi/dailycheckin", "uppercrusteve/jd-qiandao-skill", "Coco-katarina/workbuddy-checkin",
            "bluechonk/trae-daily-checkin", "AIcivilization/dsh-checkin-all", "Qudrattk2/hoyolab-auto-checkin",
            "wangshuo159/muse-douyin-streak-checkin", "dnlcao/newapi-checkin-skill", "littlebordercollie/self-checkin-skill",
            "doveppp/linuxdo-checkin", "仅参考", "未运行任何第三方脚本",
        ):
            self.assertIn(needle, cat_md, needle)
        self.assertIn("2/2", cat_md)
        self.assertIn("60/8", cat_md)
        self.assertIn("8785/1349", cat_md)
        proto = read(REPO_ROOT / "references" / "adapter-protocol.md")
        for needle in ("checkin-hub.config/v1", "checkin-hub.ledger/v1", "checkin-hub.report/v1", "shell=False", "env_allow", "timeout_seconds", "120", "reward_amount", "reward_unit", "evidence", "claimed_unverified", "ledger/<YYYY-MM-DD>.json", "os.replace"):
            self.assertIn(needle, proto, needle)
        for status in STATUSES:
            self.assertIn(status, proto, status)

    def test_ci_workflow_least_privilege_and_matrix(self):
        ci = read(REPO_ROOT / ".github" / "workflows" / "ci.yml")
        for needle in ("3.10", "3.12", "3.13", "contents: read", "timeout-minutes", "concurrency", "cancel-in-progress", "python -m unittest discover -s tests -t .", "actions/checkout@v4", "actions/setup-python@v5", "persist-credentials: false"):
            self.assertIn(needle, ci, needle)
        self.assertNotIn("contents: write", ci)
        self.assertNotIn("pull_request_target", ci)
        self.assertNotIn("secrets.", ci)
        self.assertNotIn("${{ secrets", ci)

    def test_zero_third_party_runtime_imports(self):
        allowed = {
            "__future__", "argparse", "os", "sys", "json", "math", "re", "tempfile", "datetime", "decimal", "pathlib",
            "typing", "dataclasses", "unicodedata", "stat", "signal", "subprocess", "time", "urllib", "checkin_hub_lib",
        }
        files = [REPO_ROOT / "scripts" / "checkin_hub.py", REPO_ROOT / "scripts" / "crawl_github.py"] + sorted((REPO_ROOT / "scripts" / "checkin_hub_lib").glob("*.py"))
        self.assertGreaterEqual(len(files), 8)
        for path in files:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(top, allowed, "%s imports %s" % (path.name, top))
                elif isinstance(node, ast.ImportFrom):
                    if node.level and node.level > 0:
                        continue
                    top = (node.module or "").split(".")[0]
                    self.assertIn(top, allowed, "%s imports %s" % (path.name, top))
        # 不提交字节码缓存/运行产物（.gitignore 忽略 __pycache__；此处只确认被忽略规则覆盖）
        self.assertIn("__pycache__/", read(REPO_ROOT / ".gitignore"))

    def test_repository_contains_only_original_files(self):
        top_names = {p.name for p in REPO_ROOT.iterdir() if p.name not in (".git",)}
        expected_top = {"SKILL.md", "README.md", "LICENSE", "NOTICE.md", "upstream.md", "CHANGELOG.md", ".gitignore", ".github", "adapters", "references", "scripts", "tests"}
        self.assertTrue(top_names.issubset(expected_top), top_names - expected_top)
        self.assertTrue(expected_top.issubset(top_names), expected_top - top_names)
        scripts = sorted(p.name for p in (REPO_ROOT / "scripts").iterdir() if p.is_file())
        self.assertEqual(scripts, ["checkin_hub.py", "crawl_github.py"])
        adapter_files = sorted(p.name for p in (REPO_ROOT / "adapters").iterdir())
        self.assertEqual(adapter_files, ["catalog.json", "search_queries.json"])
        # 不得出现上游源码/提示词的拷贝目录或常见上游文件名
        for forbidden in ("jd-qiandao-skill", "workbuddy-checkin", "node_modules", "vendor", "third_party"):
            self.assertFalse((REPO_ROOT / forbidden).exists(), forbidden)
        text = "\n".join(read(p) for p in [SKILL_PATH, README_PATH] + [REPO_ROOT / "scripts" / "checkin_hub.py"])
        self.assertNotIn("sign.mjs", text)
        self.assertNotIn("checkin.ps1", text)

    def test_offline_test_suite_size_at_least_30(self):
        count = 0
        for path in sorted((REPO_ROOT / "tests").glob("test_*.py")):
            count += len(re.findall(r"^\s+def test_", read(path), flags=re.M))
        self.assertGreaterEqual(count, 30)
        self.assertTrue((REPO_ROOT / "tests" / "__init__.py").is_file())
        for name in ("test_hub.py", "test_cli.py", "test_crawl.py", "test_skill_contract.py"):
            self.assertTrue((REPO_ROOT / "tests" / name).is_file(), name)
        readme = read(README_PATH)
        m = re.search(r"当前共 \*\*(\d+) 项离线测试\*\*", readme)
        self.assertIsNotNone(m, "README 应写明离线测试数")
        self.assertEqual(int(m.group(1)), count, "README 测试数与实际 def test_ 数不一致")


if __name__ == "__main__":
    unittest.main()
