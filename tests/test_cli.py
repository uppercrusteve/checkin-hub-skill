# -*- coding: utf-8 -*-
"""真实子进程 CLI 端到端测试（临时 home / 临时 skills 根 / 合成数据；不联网、不触碰真实账号）。"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from tests.helpers import command_adapter, make_skill, read_json, run_hub, write_config, write_json
except ImportError:  # pragma: no cover
    from helpers import command_adapter, make_skill, read_json, run_hub, write_config, write_json  # type: ignore

from checkin_hub_lib import __version__
from checkin_hub_lib.catalog import load_catalog

PY = sys.executable
CATALOG = load_catalog()
JD = next(a for a in CATALOG["adapters"] if a["upstream_repo"] == "uppercrusteve/jd-qiandao-skill")
WB = next(a for a in CATALOG["adapters"] if a["upstream_repo"] == "Coco-katarina/workbuddy-checkin")
NEWAPI = next(a for a in CATALOG["adapters"] if a["upstream_repo"] == "dnlcao/newapi-checkin-skill")
TRAE = next(a for a in CATALOG["adapters"] if a["upstream_repo"] == "bluechonk/trae-daily-checkin")
DATE = "2026-12-26"


class CliTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.td = Path(self._td.name)
        self.home = self.td / "home"

    def tearDown(self):
        self._td.cleanup()

    def test_help_version_and_adapters(self):
        proc = run_hub(["--help"], home=self.home)
        self.assertEqual(proc.returncode, 0)
        for word in ("daily-checkin-hub", "adapters", "discover", "plan", "run", "record", "report", "退出码"):
            self.assertIn(word, proc.stdout)
        proc_v = run_hub(["--version"], home=self.home)
        self.assertEqual(proc_v.returncode, 0)
        self.assertIn(__version__, proc_v.stdout)
        proc_a = run_hub(["adapters"], home=self.home)
        self.assertEqual(proc_a.returncode, 0, proc_a.stderr)
        self.assertNotIn("\ufffd", proc_a.stdout)
        for a in CATALOG["adapters"]:
            self.assertIn(a["id"], proc_a.stdout)
        self.assertIn("UUID" if False else "MIT", proc_a.stdout)
        self.assertIn("不打包", proc_a.stdout)
        proc_json = run_hub(["adapters", "--json"], home=self.home)
        self.assertEqual(proc_json.returncode, 0)
        data = json.loads(proc_json.stdout)
        self.assertEqual(data["schema"], "checkin-hub.catalog/v1")
        self.assertEqual(len(data["adapters"]), len(CATALOG["adapters"]))
        self.assertFalse(self.home.exists())

    def test_discover_root_enable_plan_disable_flow(self):
        root = self.td / "skills"
        make_skill(root, JD["skill_names"][0], "---\nname: %s\ndescription: 京东测试安装\n---\n" % JD["skill_names"][0])
        make_skill(root, "my-wb-dir", "---\nname: %s\ndescription: WorkBuddy 测试安装\n---\n" % WB["skill_names"][0])
        make_skill(root, "unrelated-dir", "---\nname: unrelated\ndescription: not in catalog\n---\n")
        # 通过 env CHECKIN_HUB_SKILL_ROOTS 扫描
        proc = run_hub(["discover", "--json"], home=self.home, roots=[root])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        disc = json.loads(proc.stdout)
        self.assertEqual({d["id"] for d in disc["detected"]}, {JD["id"], WB["id"]})
        self.assertTrue(all(not d["enabled"] for d in disc["detected"]))
        self.assertEqual(disc["unmatched_count"], 1)
        self.assertFalse((self.home / "config.json").exists())
        # --root 覆盖 env
        empty = self.td / "empty-root"
        empty.mkdir()
        proc_r = run_hub(["discover", "--root", str(root), "--json"], home=self.home, roots=[empty])
        self.assertEqual(len(json.loads(proc_r.stdout)["detected"]), 2)
        # 文本输出含中文与提示
        proc_md = run_hub(["discover"], home=self.home, roots=[root])
        self.assertIn("不会自动启用", proc_md.stdout)
        # 用户确认后 enable
        proc_e = run_hub(["enable", JD["id"]], home=self.home)
        self.assertEqual(proc_e.returncode, 0, proc_e.stderr)
        self.assertEqual(read_json(self.home / "config.json")["enabled"], [JD["id"]])
        proc_e2 = run_hub(["enable", JD["id"]], home=self.home)
        self.assertEqual(proc_e2.returncode, 0)
        self.assertIn("已经启用", proc_e2.stdout)
        # discover 现在显示已启用
        disc2 = json.loads(run_hub(["discover", "--json"], home=self.home, roots=[root]).stdout)
        self.assertTrue(any(d["id"] == JD["id"] and d["enabled"] for d in disc2["detected"]))
        # 启用未安装的 newapi → plan 显示 missing
        self.assertEqual(run_hub(["enable", NEWAPI["id"]], home=self.home).returncode, 0)
        plan = json.loads(run_hub(["plan", "--json"], home=self.home, roots=[root]).stdout)
        by_id = {i["id"]: i for i in plan["items"]}
        self.assertEqual(by_id[JD["id"]]["ready_label"], "agent-skill ready")
        self.assertEqual(by_id[JD["id"]]["state"], "agent_skill_ready")
        self.assertTrue(by_id[JD["id"]]["skill_path"].endswith("SKILL.md"))
        self.assertEqual(by_id[NEWAPI["id"]]["ready_label"], "missing")
        self.assertFalse(by_id[WB["id"]]["enabled"])
        self.assertEqual(by_id[WB["id"]]["ready_label"], "disabled")
        plan_md = run_hub(["plan"], home=self.home, roots=[root]).stdout
        self.assertIn("agent-skill ready", plan_md)
        self.assertIn("missing", plan_md)
        # disable
        proc_d = run_hub(["disable", JD["id"]], home=self.home)
        self.assertEqual(proc_d.returncode, 0)
        self.assertEqual(read_json(self.home / "config.json")["enabled"], [NEWAPI["id"]])
        self.assertEqual(run_hub(["disable", JD["id"]], home=self.home).returncode, 0)
        # 未知 id / 非法命令
        for args in (["enable", "no-such-id"], ["disable", "no-such-id"], ["plan", "--bogus"], ["no-such-command"]):
            proc_bad = run_hub(args, home=self.home)
            self.assertEqual(proc_bad.returncode, 2, args)
            self.assertTrue(proc_bad.stderr.strip(), args)

    def test_plan_command_states_catalog_command_and_custom(self):
        trae_spec = command_adapter([PY, "-c", "print('{}')"], timeout_seconds=5)
        write_config(self.home, enabled=["my-cmd", TRAE["id"]], adapters={"my-cmd": command_adapter([PY, "-c", "print(1)"], timeout_seconds=9)})
        plan = json.loads(run_hub(["plan", "--json"], home=self.home).stdout)
        by_id = {i["id"]: i for i in plan["items"]}
        self.assertEqual(by_id["my-cmd"]["ready_label"], "command ready")
        self.assertTrue(by_id["my-cmd"]["ready"])
        self.assertEqual(by_id["my-cmd"]["timeout_seconds"], 9)
        # 内置 command 适配器已启用但未配置命令 → missing
        self.assertEqual(by_id[TRAE["id"]]["ready_label"], "missing")
        self.assertFalse(by_id[TRAE["id"]]["ready"])
        self.assertIn("未在 config.adapters", by_id[TRAE["id"]]["reason"])
        # 用同一 id 配置命令后 → command ready
        write_config(
            self.home,
            enabled=["my-cmd", TRAE["id"]],
            adapters={"my-cmd": command_adapter([PY, "-c", "print(1)"], timeout_seconds=9), TRAE["id"]: trae_spec},
        )
        plan2 = json.loads(run_hub(["plan", "--json"], home=self.home).stdout)
        by_id2 = {i["id"]: i for i in plan2["items"]}
        self.assertEqual(by_id2[TRAE["id"]]["ready_label"], "command ready")
        self.assertEqual(plan2["summary"]["command_ready"], 2)
        md = run_hub(["plan"], home=self.home).stdout
        self.assertIn("command ready", md)
        self.assertIn("未启用 · disabled", md)

    def test_full_command_record_report_workflow(self):
        work = self.home / "work"
        work.mkdir(parents=True)
        script = work / "ok.py"
        script.write_text(
            "import json, sys\n"
            "payload = {'status': 'verified', 'message': '命令签到成功', 'reward_amount': 5, 'reward_unit': '积分', 'evidence': '命令回读：+5 积分'}\n"
            "sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode('utf-8'))\n",
            encoding="utf-8",
        )
        write_config(
            self.home,
            enabled=["my-cmd"],
            adapters={"my-cmd": command_adapter([PY, "ok.py"], cwd="work")},
        )
        proc_run = run_hub(["run", "--date", DATE, "--json"], home=self.home)
        self.assertEqual(proc_run.returncode, 0, proc_run.stderr)
        run_summary = json.loads(proc_run.stdout)
        ex = run_summary["executed"][0]
        self.assertEqual((ex["id"], ex["status"], ex["reward_amount"], ex["reward_unit"], ex["exit_code"]), ("my-cmd", "verified", 5, "积分", 0))
        self.assertTrue((self.home / "ledger" / (DATE + ".json")).is_file())
        # report --json：verified 5 积分
        rep = json.loads(run_hub(["report", "--date", DATE, "--json"], home=self.home).stdout)
        self.assertEqual(rep["verified_rewards"], [{"unit": "积分", "amount": 5, "platforms": ["my-cmd"]}])
        self.assertFalse(rep["summary"]["strict_failed"])
        self.assertEqual(rep["summary"]["known"], len(CATALOG["adapters"]) + 1)
        self.assertEqual(rep["summary"]["recorded"], 1)
        self.assertEqual(run_hub(["report", "--date", DATE, "--strict"], home=self.home).returncode, 0)
        # record claimed_unverified：单列、不计入已确认、strict -> 1
        proc_rec = run_hub(
            ["record", "--platform", JD["id"], "--status", "claimed_unverified", "--reward-amount", "20", "--reward-unit", "积分",
             "--message", "页面提示已领取，明细未更新", "--evidence", "截图摘要", "--date", DATE],
            home=self.home,
        )
        self.assertEqual(proc_rec.returncode, 0, proc_rec.stderr)
        self.assertIn("不计入已确认", proc_rec.stdout)
        self.assertNotIn("\ufffd", proc_rec.stdout)
        rep2 = json.loads(run_hub(["report", "--date", DATE, "--json"], home=self.home).stdout)
        self.assertEqual(rep2["verified_rewards"], [{"unit": "积分", "amount": 5, "platforms": ["my-cmd"]}])
        self.assertEqual(rep2["claimed_rewards"], [{"unit": "积分", "amount": 20, "platforms": [JD["id"]]}])
        self.assertEqual(rep2["needs_attention"]["claimed_unverified"], [JD["id"]])
        self.assertTrue(rep2["summary"]["strict_failed"])
        strict = run_hub(["report", "--date", DATE, "--strict"], home=self.home)
        self.assertEqual(strict.returncode, 1)
        self.assertIn("待核实奖励", strict.stdout)
        self.assertIn("全部平台", strict.stdout)
        self.assertIn("不计入已确认", strict.stdout)
        # 核实后 → strict 0，确认奖励 = 25 积分
        proc_rec2 = run_hub(
            ["record", "--platform", JD["id"], "--status", "verified", "--reward-amount", "20", "--reward-unit", "积分",
             "--message", "到账明细已核对", "--evidence", "京豆/积分明细显示 +20", "--date", DATE, "--json"],
            home=self.home,
        )
        self.assertEqual(proc_rec2.returncode, 0, proc_rec2.stderr)
        rec_json = json.loads(proc_rec2.stdout)
        self.assertTrue(rec_json["changed"])
        rep3 = json.loads(run_hub(["report", "--date", DATE, "--json"], home=self.home).stdout)
        self.assertEqual(rep3["verified_rewards"], [{"unit": "积分", "amount": 25, "platforms": sorted([JD["id"], "my-cmd"])}])
        self.assertEqual(rep3["claimed_rewards"], [])
        self.assertFalse(rep3["summary"]["strict_failed"])
        self.assertEqual(run_hub(["report", "--date", DATE, "--strict"], home=self.home).returncode, 0)
        # risk_control → strict 1 且提示立即停止
        proc_risk = run_hub(["record", "--platform", WB["id"], "--status", "risk_control", "--message", "出现风控提示", "--date", DATE], home=self.home)
        self.assertEqual(proc_risk.returncode, 0)
        self.assertIn("立即停止", proc_risk.stdout)
        self.assertEqual(run_hub(["report", "--date", DATE, "--strict"], home=self.home).returncode, 1)
        md = run_hub(["report", "--date", DATE], home=self.home).stdout
        self.assertIn("触发风控", md)
        self.assertIn("立即停止", md)
        # 幂等：重复同一 record，不重复写入
        proc_same = run_hub(
            ["record", "--platform", JD["id"], "--status", "verified", "--reward-amount", "20", "--reward-unit", "积分",
             "--message", "到账明细已核对", "--evidence", "京豆/积分明细显示 +20", "--date", DATE, "--json"],
            home=self.home,
        )
        self.assertFalse(json.loads(proc_same.stdout)["changed"])

    def test_record_validation_errors_exit2_and_no_ledger(self):
        base = ["record", "--platform", JD["id"], "--date", DATE]
        cases = [
            ["--platform", "not-a-real-id", "--status", "verified", "--date", DATE],
            ["--status", "done"],
            ["--status", "verified", "--reward-amount", "-1", "--reward-unit", "积分"],
            ["--status", "verified", "--reward-amount", "abc", "--reward-unit", "积分"],
            ["--status", "verified", "--reward-amount", "5"],
            ["--status", "verified", "--reward-unit", "积分"],
            ["--status", "verified", "--reward-unit", ""],
            ["--status", "verified", "--evidence", "e" * 1001],
            ["--status", "verified", "--message", "m" * 501],
            ["--status", "verified", "--reward-unit", "x" * 33, "--reward-amount", "1"],
            ["--status", "verified", "--date", "2026-02-30"],
            ["--status", "verified", "--date", "../escape"],
            ["--status", "verified", "--evidence", "Cookie: SESSION=abc123"],
            ["--status", "verified", "--message", "password=hunter2"],
            ["--status", "verified", "--evidence", "验证码：123456"],
        ]
        for extra in cases:
            with self.subTest(extra=extra):
                args = list(base)
                # 覆盖 cases 中自带的 --platform / --date
                i = 0
                while i < len(extra):
                    token = extra[i]
                    if token in ("--platform", "--date") and token in args:
                        pos = args.index(token)
                        args[pos + 1] = extra[i + 1]
                        i += 2
                        continue
                    args.append(token)
                    i += 1
                proc = run_hub(args, home=self.home)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertTrue(proc.stderr.strip())
                for secret in ("abc123", "hunter2", "123456"):
                    self.assertNotIn(secret, proc.stderr)
        self.assertFalse((self.home / "ledger").exists())

    def test_run_only_date_errors_and_agent_pending(self):
        write_config(self.home, enabled=["my-cmd", JD["id"]], adapters={"my-cmd": command_adapter([PY, "-c", "print('{}')"])})
        self.assertEqual(run_hub(["run", "--date", DATE, "--only", "no-such-id"], home=self.home).returncode, 2)
        self.assertEqual(run_hub(["run", "--date", "2026-13-01"], home=self.home).returncode, 2)
        self.assertEqual(run_hub(["run", "--date", DATE, "--only", ""], home=self.home).returncode, 2)
        proc = run_hub(["run", "--date", DATE, "--json"], home=self.home)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertEqual([e["id"] for e in summary["executed"]], ["my-cmd"])
        self.assertEqual(summary["executed"][0]["status"], "error")  # print('{}') 不是合法协议
        self.assertEqual([a["id"] for a in summary["agent_pending"]], [JD["id"]])
        led = read_json(self.home / "ledger" / (DATE + ".json"))
        self.assertNotIn(JD["id"], led["records"])
        # 只启用 agent-skill 时 run 正常退出并提示待 Agent 执行
        home2 = self.td / "home2"
        write_config(home2, enabled=[JD["id"]])
        proc2 = run_hub(["run", "--date", DATE], home=home2)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertIn("待 Agent 执行", proc2.stdout)
        self.assertIn(JD["id"], proc2.stdout)
        self.assertFalse((home2 / "ledger" / (DATE + ".json")).exists())

    def test_home_resolution_env_and_cli_flag(self):
        home_a, home_b = self.td / "homeA", self.td / "homeB"
        proc = run_hub(["record", "--platform", JD["id"], "--status", "verified", "--reward-amount", "1", "--reward-unit", "京豆", "--date", DATE], home=home_a)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((home_a / "ledger" / (DATE + ".json")).is_file())
        # 子命令后的 --home 覆盖 env
        proc_b = run_hub(["record", "--platform", JD["id"], "--status", "unavailable", "--message", "B home", "--home", str(home_b), "--date", DATE], home=home_a)
        self.assertEqual(proc_b.returncode, 0, proc_b.stderr)
        self.assertTrue((home_b / "ledger" / (DATE + ".json")).is_file())
        self.assertEqual(read_json(home_a / "ledger" / (DATE + ".json"))["records"][JD["id"]]["status"], "verified")
        # 子命令前的 --home 也生效
        rep = json.loads(run_hub(["--home", str(home_b), "report", "--date", DATE, "--json"], home=home_a).stdout)
        self.assertEqual(rep["platforms"][0]["status"], "unavailable")
        rep2 = json.loads(run_hub(["report", "--home", str(home_b), "--date", DATE, "--json"], home=home_a).stdout)
        self.assertEqual(rep2["platforms"][0]["status"], "unavailable")
        # 不传 --home 时用 env CHECKIN_HUB_HOME
        rep_a = json.loads(run_hub(["report", "--date", DATE, "--json"], home=home_a).stdout)
        self.assertEqual(rep_a["platforms"][0]["status"], "verified")

    def test_corrupt_config_and_bad_invocations_exit2(self):
        self.home.mkdir(parents=True)
        (self.home / "config.json").write_text("{broken json", encoding="utf-8")
        for args in (["plan"], ["report", "--date", DATE, "--json"], ["discover"]):
            proc = run_hub(args, home=self.home)
            self.assertEqual(proc.returncode, 2, args)
            self.assertIn("错误", proc.stderr)
            self.assertNotIn("{broken", proc.stderr)
        write_config(self.home, enabled=["unknown-id"])
        proc2 = run_hub(["plan"], home=self.home)
        self.assertEqual(proc2.returncode, 2)
        self.assertIn("未知适配器", proc2.stderr)
        # 损坏的账本 → report 退出码 2
        write_config(self.home, enabled=[])
        bad_ledger = self.home / "ledger" / (DATE + ".json")
        bad_ledger.parent.mkdir(parents=True, exist_ok=True)
        bad_ledger.write_text("{not json", encoding="utf-8")
        proc3 = run_hub(["report", "--date", DATE], home=self.home)
        self.assertEqual(proc3.returncode, 2)
        self.assertIn("错误", proc3.stderr)
        # 不存在的日期账本 → 空报告 rc0
        proc4 = run_hub(["report", "--date", "2026-12-25", "--json"], home=self.home)
        self.assertEqual(proc4.returncode, 0)
        self.assertEqual(json.loads(proc4.stdout)["summary"]["recorded"], 0)

    def test_helper_scripts_import_without_network(self):
        # 确认测试环境只依赖标准库与本地包
        proc = run_hub(["adapters", "--json"], home=self.home, env_extra={"http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"})
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
