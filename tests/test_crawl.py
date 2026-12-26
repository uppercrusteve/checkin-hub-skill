# -*- coding: utf-8 -*-
"""GitHub 爬虫离线测试：确定性分类器、fixture 端到端、失败如实记录、token 不泄漏（mock urlopen，不联网）。"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse

try:
    from tests.helpers import FIXTURES_DIR, read_json, run_crawl, write_json
except ImportError:  # pragma: no cover
    from helpers import FIXTURES_DIR, read_json, run_crawl, write_json  # type: ignore

import crawl_github as crawl


def repo(name, desc, **extra):
    d = {"name": name, "full_name": "demo/" + name, "description": desc}
    d.update(extra)
    return d


class ClassifierTests(unittest.TestCase):
    def test_candidate_chinese_and_english_agent_skills(self):
        a = crawl.classify_repo(repo("bilibili-daily-checkin-skill", "Agent Skill：B 站每日签到领硬币（使用已登录浏览器）"))
        self.assertEqual(a["classification"], "daily_reward_candidate")
        self.assertTrue(any("人工核实" in r for r in a["reasons"]))
        b = crawl.classify_repo(repo("workbuddy-checkin", "WorkBuddy 每日积分自动签到 Skill"))
        self.assertEqual(b["classification"], "daily_reward_candidate")
        self.assertEqual(set(a["signals"].keys()), {"checkin", "reward", "skill", "automation", "collection"})

    def test_candidate_reward_with_skill_without_checkin_word(self):
        res = crawl.classify_repo(repo("jd-beans-skill", "JD daily beans agent skill"))
        self.assertEqual(res["classification"], "daily_reward_candidate")
        self.assertIn("beans", res["signals"]["reward"])
        self.assertIn("skill", res["signals"]["skill"])

    def test_reference_multi_platform_vs_skill_aggregator(self):
        ref = crawl.classify_repo(repo("dailycheckin", "Daily check-in scripts for multiple sites (collection)"))
        self.assertEqual(ref["classification"], "reference_multi_platform")
        self.assertIn("参考多平台脚本", ref["reasons"][0])
        cand = crawl.classify_repo(repo("checkin-hub-skill", "多平台聚合签到 Agent Skill，每日领积分"))
        self.assertEqual(cand["classification"], "daily_reward_candidate")

    def test_excluded_attendance_precedes_reward_keywords(self):
        res = crawl.classify_repo(repo("attendance-checkin-skill", "大学考勤代签 skill，自动虚拟定位打卡，每日签到领积分"))
        self.assertEqual(res["classification"], "excluded")
        self.assertTrue(any("考勤" in r for r in res["reasons"]))
        self.assertTrue(any("命中关键词" in r for r in res["reasons"]))

    def test_excluded_virtual_location_and_course(self):
        for name, desc in (
            ("mock-gps-checkin", "Fake GPS and location spoof helper for daily checkin rewards"),
            ("class-helper-skill", "网课刷课助手，自动代课与补卡"),
            ("xuexitong-cli-skill", "学习通作业与签到辅助 skill"),
        ):
            with self.subTest(name=name):
                res = crawl.classify_repo(repo(name, desc))
                self.assertEqual(res["classification"], "excluded")

    def test_excluded_flight_and_airline(self):
        for name, desc in (
            ("flight-checkin-skill", "Airline flight check-in automation skill and boarding pass"),
            ("airline-checkin", "航班值机自动化 skill，自动选座并生成登机牌"),
        ):
            with self.subTest(name=name):
                res = crawl.classify_repo(repo(name, desc))
                self.assertEqual(res["classification"], "excluded")
                self.assertTrue(any("航班" in r for r in res["reasons"]))

    def test_excluded_habit_wellness_and_burnout(self):
        res = crawl.classify_repo(repo("habit-tracker-skill", "Habit tracker check-in skill for wellness and burnout journaling"))
        self.assertEqual(res["classification"], "excluded")
        self.assertTrue(any("习惯" in r for r in res["reasons"]))
        res2 = crawl.classify_repo(repo("morning-checkin", "早起打卡领积分，连续签到奖励"))
        self.assertEqual(res2["classification"], "excluded")

    def test_excluded_formal_model_checking(self):
        res = crawl.classify_repo(repo("model-checking-skills", "Formal verification model checking using TLA+ and temporal logic"))
        self.assertEqual(res["classification"], "excluded")
        self.assertTrue(any("形式化" in r for r in res["reasons"]))

    def test_excluded_fact_check(self):
        res = crawl.classify_repo(repo("fact-check-skill", "Fact-check skill: claim verification and debunking misinformation"))
        self.assertEqual(res["classification"], "excluded")
        self.assertTrue(any("事实核查" in r for r in res["reasons"]))

    def test_excluded_ui_and_hotel(self):
        ui = crawl.classify_repo(repo("checkin-ui-kit", "签到 UI kit and Figma template for checkin page design"))
        self.assertEqual(ui["classification"], "excluded")
        self.assertTrue(any("UI" in r or "界面" in r for r in ui["reasons"]))
        hotel = crawl.classify_repo(repo("hotel-checkin", "酒店入住签到与访客系统"))
        self.assertEqual(hotel["classification"], "excluded")

    def test_excluded_irrelevant_default_and_empty_description(self):
        res = crawl.classify_repo({"name": "plain-csv-parser", "full_name": "demo/plain-csv-parser", "description": "A fast CSV parser"})
        self.assertEqual(res["classification"], "excluded")
        self.assertIn("未命中", res["reasons"][0])
        res2 = crawl.classify_repo({"name": "unknown-thing", "description": None})
        self.assertEqual(res2["classification"], "excluded")

    def test_classification_is_deterministic(self):
        item = repo("bilibili-daily-checkin-skill", "Agent Skill：B 站每日签到领硬币（使用已登录浏览器）")
        self.assertEqual(crawl.classify_repo(item), crawl.classify_repo(item))


class FixtureCrawlTests(unittest.TestCase):
    def test_fixture_cli_end_to_end_outputs_and_counts(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            proc = run_crawl(
                [
                    "--out",
                    str(out),
                    "--queries-file",
                    str(FIXTURES_DIR / "queries.json"),
                    "--fixture",
                    str(FIXTURES_DIR / "crawl_fixture.json"),
                ]
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for name in ("raw.json", "results.json", "classified.json", "query_totals.json", "summary.md"):
                self.assertTrue((out / name).is_file(), name)
            raw = read_json(out / "raw.json")
            results = read_json(out / "results.json")
            classified = read_json(out / "classified.json")
            totals = read_json(out / "query_totals.json")
            self.assertEqual([q["ok"] for q in raw["queries"]], [True, True, True])
            self.assertEqual([q["fetched_count"] for q in raw["queries"]], [9, 3, 1])
            self.assertEqual(totals["summary"], {
                "queries_total": 3, "queries_ok": 3, "queries_failed": 0, "unique_repos": 12,
                "daily_reward_candidate": 3, "reference_multi_platform": 1, "excluded": 8,
            })
            self.assertEqual(results["count"], 12)
            names = {r["name"]: r for r in results["results"]}
            self.assertEqual(names["bilibili-daily-checkin-skill"]["matched_queries"], ["q01", "q02"])
            self.assertEqual(names["dailycheckin"]["license"], "MIT")
            self.assertEqual(names["douyin-streak-checkin"]["license"], "NOASSERTION")
            self.assertEqual(names["habit-tracker-skill"]["license"], "unknown")
            self.assertEqual(classified["counts"], {"daily_reward_candidate": 3, "reference_multi_platform": 1, "excluded": 8})
            cand = {x["name"] for x in classified["daily_reward_candidate"]}
            self.assertEqual(cand, {"bilibili-daily-checkin-skill", "jd-beans-skill", "douyin-streak-checkin"})
            self.assertEqual([x["name"] for x in classified["reference_multi_platform"]], ["dailycheckin"])
            excl = {x["name"] for x in classified["excluded"]}
            self.assertEqual(
                excl,
                {"attendance-checkin-skill", "flight-checkin-skill", "habit-tracker-skill", "fact-check-skill", "model-checking-skill", "checkin-ui-kit", "plain-csv-parser", "airline-checkin"},
            )
            self.assertIn("不是人工审计", classified["notice"])
            self.assertIn("自动初筛", (out / "summary.md").read_text(encoding="utf-8"))
            self.assertIn("不是人工审计", proc.stdout)

    def test_fixture_partial_failure_exit1_and_all_failures_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            proc = run_crawl(
                [
                    "--out", str(out),
                    "--queries-file", str(FIXTURES_DIR / "queries.json"),
                    "--fixture", str(FIXTURES_DIR / "crawl_fixture_fail.json"),
                ]
            )
            self.assertEqual(proc.returncode, 1)
            raw = read_json(out / "raw.json")
            totals = read_json(out / "query_totals.json")
            classified = read_json(out / "classified.json")
            self.assertEqual(len(raw["queries"]), 3)
            self.assertEqual([q["ok"] for q in raw["queries"]], [True, False, False])
            q2, q3 = raw["queries"][1], raw["queries"][2]
            self.assertEqual(q2["status"], 403)
            self.assertIn("rate limit", q2["error"])
            self.assertIn("fixture 中缺少", q3["error"])
            self.assertEqual(totals["summary"]["queries_failed"], 2)
            self.assertEqual(totals["summary"]["queries_ok"], 1)
            self.assertEqual([x["name"] for x in classified["daily_reward_candidate"]], ["daily-reward-agent-skill"])
            self.assertIn("[FAIL]", proc.stdout)

    def test_fixture_per_query_limit_and_dedupe(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            proc = run_crawl(
                [
                    "--out", str(out), "--per-query", "2",
                    "--queries-file", str(FIXTURES_DIR / "queries.json"),
                    "--fixture", str(FIXTURES_DIR / "crawl_fixture.json"),
                ]
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            raw = read_json(out / "raw.json")
            results = read_json(out / "results.json")
            self.assertEqual([q["fetched_count"] for q in raw["queries"]], [2, 2, 1])
            self.assertEqual(len(raw["queries"][0]["items"]), 2)
            self.assertEqual(results["count"], 4)

    def test_fixture_mode_ignores_token_and_never_opens_network(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            token = "fixture-token-should-never-appear-98765"
            buf_out, buf_err = io.StringIO(), io.StringIO()
            with mock.patch.object(crawl, "urlopen", side_effect=AssertionError("network must not be used in fixture mode")):
                with mock.patch.dict(os.environ, {"GITHUB_TOKEN": token}, clear=False):
                    with redirect_stdout(buf_out), redirect_stderr(buf_err):
                        rc = crawl.main(
                            [
                                "--out", str(out),
                                "--queries-file", str(FIXTURES_DIR / "queries.json"),
                                "--fixture", str(FIXTURES_DIR / "crawl_fixture.json"),
                            ]
                        )
            self.assertEqual(rc, 0)
            all_text = buf_out.getvalue() + buf_err.getvalue()
            for p in out.iterdir():
                if p.suffix == ".json" or p.suffix == ".md":
                    all_text += p.read_text(encoding="utf-8")
            self.assertNotIn(token, all_text)
            self.assertEqual(read_json(out / "raw.json")["mode"], "fixture")

    def test_input_errors_exit2(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            bad_json = Path(td) / "bad.json"
            bad_json.write_text("{not json", encoding="utf-8")
            empty_queries = write_json(Path(td) / "empty.json", {"queries": []})
            dup_queries = write_json(Path(td) / "dup.json", {"queries": [{"id": "a", "query": "x"}, {"id": "a", "query": "y"}]})
            missing_query = write_json(Path(td) / "missing.json", {"queries": [{"id": "a"}]})
            bad_fixture = write_json(Path(td) / "badfix.json", {"responses": []})
            out_file = Path(td) / "out.txt"
            out_file.write_text("x", encoding="utf-8")
            cases = [
                [],
                ["--out", str(out_file), "--queries-file", str(FIXTURES_DIR / "queries.json"), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json")],
                ["--out", str(out), "--queries-file", str(bad_json), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json")],
                ["--out", str(out), "--queries-file", str(Path(td) / "nope.json"), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json")],
                ["--out", str(out), "--queries-file", str(empty_queries), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json")],
                ["--out", str(out), "--queries-file", str(dup_queries), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json")],
                ["--out", str(out), "--queries-file", str(missing_query), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json")],
                ["--out", str(out), "--queries-file", str(FIXTURES_DIR / "queries.json"), "--fixture", str(bad_fixture)],
                ["--out", str(out), "--queries-file", str(FIXTURES_DIR / "queries.json"), "--fixture", str(Path(td) / "nofix.json")],
                ["--out", str(out), "--queries-file", str(FIXTURES_DIR / "queries.json"), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json"), "--per-query", "0"],
                ["--out", str(out), "--queries-file", str(FIXTURES_DIR / "queries.json"), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json"), "--per-query", "101"],
                ["--out", str(out), "--queries-file", str(FIXTURES_DIR / "queries.json"), "--fixture", str(FIXTURES_DIR / "crawl_fixture.json"), "--timeout", "0"],
            ]
            for args in cases:
                with self.subTest(args=args):
                    proc = run_crawl(args)
                    self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)


class FakeResponse:
    def __init__(self, payload):
        self.data = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return self.data if n is None or n < 0 else self.data[:n]


class LiveFetchMockTests(unittest.TestCase):
    def test_fetch_query_builds_request_and_headers(self):
        captured = []

        def fake_urlopen(req, timeout=None):
            captured.append({"url": req.full_url, "headers": {k.lower(): v for k, v in req.header_items()}, "timeout": timeout,
                             "method": req.get_method()})
            return FakeResponse({"total_count": 1, "incomplete_results": False, "items": []})

        with mock.patch.object(crawl, "urlopen", side_effect=fake_urlopen):
            data = crawl.fetch_query("签到 skill", 7, "", 12.5)
            self.assertEqual(data["total_count"], 1)
            crawl.fetch_query("checkin skill", 5, "tok-secret-123", 9)
        self.assertEqual(len(captured), 2)
        first, second = captured
        qs = parse_qs(urlparse(first["url"]).query)
        self.assertEqual(qs["q"], ["签到 skill"])
        self.assertEqual(qs["per_page"], ["7"])
        self.assertEqual(first["method"], "GET")
        self.assertEqual(first["timeout"], 12.5)
        self.assertNotIn("authorization", first["headers"])
        self.assertIn("checkin-hub-crawler", first["headers"]["user-agent"])
        qs2 = parse_qs(urlparse(second["url"]).query)
        self.assertEqual(qs2["q"], ["checkin skill"])
        self.assertEqual(second["headers"]["authorization"], "Bearer tok-secret-123")

    def _single_query_file(self, td):
        return write_json(Path(td) / "queries.json", {"queries": [{"id": "q01", "query": "checkin skill", "category": "discovery"}]})

    def test_live_http_error_recorded_scrubbed_and_exit1(self):
        secret = "tok-SECRET-abc987"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            qfile = self._single_query_file(td)

            def fake_urlopen(req, timeout=None):
                self.assertEqual({k.lower(): v for k, v in req.header_items()}["authorization"], "Bearer " + secret)
                body = json.dumps({"message": "API rate limit exceeded for " + secret}).encode("utf-8")
                raise HTTPError(req.full_url, 403, "Forbidden", hdrs=None, fp=io.BytesIO(body))

            env = {"GITHUB_TOKEN": secret}
            buf_out, buf_err = io.StringIO(), io.StringIO()
            with mock.patch.object(crawl, "urlopen", side_effect=fake_urlopen):
                with mock.patch.dict(os.environ, env, clear=False):
                    os.environ.pop("GH_TOKEN", None)
                    with redirect_stdout(buf_out), redirect_stderr(buf_err):
                        rc = crawl.main(["--out", str(out), "--queries-file", str(qfile), "--delay", "0"])
            self.assertEqual(rc, 1)
            raw = read_json(out / "raw.json")
            self.assertFalse(raw["queries"][0]["ok"])
            self.assertEqual(raw["queries"][0]["status"], 403)
            self.assertIn("HTTP 403", raw["queries"][0]["error"])
            self.assertNotIn(secret, raw["queries"][0]["error"])
            self.assertEqual(raw["queries"][0]["items"], [])
            all_text = buf_out.getvalue() + buf_err.getvalue() + secret
            # 除测试自身拼接的 secret 外，任何输出与文件都不得包含它
            haystack = buf_out.getvalue() + buf_err.getvalue()
            for p in out.iterdir():
                if p.is_file():
                    haystack += p.read_text(encoding="utf-8")
            self.assertNotIn(secret, haystack)
            self.assertIn("***", raw["queries"][0]["error"])
            self.assertTrue(all_text)  # 保持变量被使用

    def test_live_network_error_uses_gh_token_fallback_and_never_leaks(self):
        secret = "gh-secret-xyz-456"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            qfile = self._single_query_file(td)
            seen = {}

            def fake_urlopen(req, timeout=None):
                seen["auth"] = {k.lower(): v for k, v in req.header_items()}.get("authorization")
                raise URLError("connection reset while using " + secret)

            buf_out, buf_err = io.StringIO(), io.StringIO()
            with mock.patch.object(crawl, "urlopen", side_effect=fake_urlopen):
                with mock.patch.dict(os.environ, {"GH_TOKEN": secret}, clear=False):
                    os.environ.pop("GITHUB_TOKEN", None)
                    with redirect_stdout(buf_out), redirect_stderr(buf_err):
                        rc = crawl.main(["--out", str(out), "--queries-file", str(qfile), "--delay", "0"])
            self.assertEqual(rc, 1)
            self.assertEqual(seen["auth"], "Bearer " + secret)
            raw = read_json(out / "raw.json")
            self.assertFalse(raw["queries"][0]["ok"])
            self.assertIn("网络错误", raw["queries"][0]["error"])
            haystack = buf_out.getvalue() + buf_err.getvalue()
            for p in out.iterdir():
                if p.is_file():
                    haystack += p.read_text(encoding="utf-8")
            self.assertNotIn(secret, haystack)

    def test_default_queries_and_parse_errors(self):
        q_default_file = crawl.load_queries_file(crawl.default_queries_path())
        self.assertEqual(len(q_default_file), 24)
        self.assertEqual(q_default_file[0]["id"], "q01")
        self.assertEqual(q_default_file[-1]["query"], "airline checkin automation")
        self.assertEqual(len(crawl.parse_queries(crawl.DEFAULT_QUERIES)), 24)
        for bad in ({}, {"queries": []}, {"queries": [{"id": "a"}]}, {"queries": [{"query": 5}]}):
            with self.subTest(bad=bad):
                with self.assertRaises(crawl.CrawlInputError):
                    crawl.parse_queries(bad)
        self.assertEqual(crawl.parse_queries(["checkin skill"])[0]["id"], "q01")


if __name__ == "__main__":
    unittest.main()
