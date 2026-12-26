#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可复现的 GitHub 签到生态爬取脚本（只读公开元数据，零第三方依赖）。

做什么：
  - 对一组查询调用 GitHub REST `search/repositories`（只读，不下载任何仓库代码/README）；
  - 输出 raw.json（每个查询的原始响应与失败记录）、results.json（去重后的公开元数据）、
    classified.json（基于 name+description 的确定性关键词初筛）、query_totals.json（每个查询的计数/错误）；
  - 支持 --fixture 离线回放，用于测试或复现分类结果。

不做什么：
  - 不写 GitHub、不下载代码、不执行上游脚本；
  - 自动分类只是初筛，不是人工审计、许可审查或安全评估；
  - 绝不打印或落盘 token（仅从环境变量 GITHUB_TOKEN / GH_TOKEN 读取，放在请求头里）。

退出码：0 所有查询成功；1 至少一个查询失败（仍写出全部已获得的结果与失败记录）；2 输入/fixture/写盘错误。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API_URL = "https://api.github.com/search/repositories"
USER_AGENT = "checkin-hub-crawler/0.1 (read-only public metadata)"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
DEFAULT_PER_QUERY = 20

# 与 adapters/search_queries.json 保持一致的内置默认查询（来源：checkin-recon 调研快照 2026-12-26）
DEFAULT_QUERIES: List[Dict[str, str]] = [
    {"id": "q01", "query": "checkin skill", "category": "discovery"},
    {"id": "q02", "query": "签到 skill", "category": "discovery"},
    {"id": "q03", "query": "daily checkin", "category": "discovery"},
    {"id": "q04", "query": "workbuddy checkin", "category": "discovery"},
    {"id": "q05", "query": "bilibili checkin", "category": "discovery"},
    {"id": "q06", "query": "每日签到 自动化", "category": "discovery"},
    {"id": "q07", "query": "自动签到", "category": "discovery"},
    {"id": "q08", "query": "checkin skill in:name,description", "category": "discovery"},
    {"id": "q09", "query": "qiandao", "category": "discovery"},
    {"id": "q10", "query": "openclaw checkin skill", "category": "discovery"},
    {"id": "q11", "query": "agent skill 签到", "category": "discovery"},
    {"id": "q12", "query": "trae checkin", "category": "discovery"},
    {"id": "q13", "query": "douyin checkin", "category": "discovery"},
    {"id": "q14", "query": "newapi checkin", "category": "discovery"},
    {"id": "q15", "query": "hoyolab checkin", "category": "discovery"},
    {"id": "q16", "query": "dailycheckin", "category": "discovery"},
    {"id": "q17", "query": "workbuddy auto signin", "category": "discovery"},
    {"id": "q18", "query": "feishu checkin", "category": "discovery"},
    {"id": "q19", "query": "signin skill agent", "category": "discovery"},
    {"id": "q20", "query": "flight check in skill", "category": "boundary"},
    {"id": "q21", "query": "attendance check in skill", "category": "boundary"},
    {"id": "q22", "query": "habit tracker skill", "category": "boundary"},
    {"id": "q23", "query": "考勤 签到 虚拟定位", "category": "boundary"},
    {"id": "q24", "query": "airline checkin automation", "category": "boundary"},
]

DEFAULT_QUERIES_REL = Path("adapters") / "search_queries.json"


class CrawlInputError(Exception):
    """输入/fixture/写盘错误（退出码 2）。"""


class FetchError(Exception):
    """单个查询失败（记录后继续，不影响其它查询）。"""

    def __init__(self, message: str, status: Optional[int] = None, total_count: Optional[int] = None):
        super().__init__(message)
        self.status = status
        self.total_count = total_count


# ---------------------------------------------------------------------------
# 确定性分类器（仅 name + description）
# ---------------------------------------------------------------------------
def _ascii_terms(terms: List[str]) -> List[str]:
    return [t for t in terms if re.fullmatch(r"[a-z0-9 +.#]+", t)]


def _compile_terms(terms: List[str]) -> List[Tuple[str, "re.Pattern[str]"]]:
    compiled: List[Tuple[str, "re.Pattern[str]"]] = []
    for term in terms:
        if re.fullmatch(r"[a-z0-9 +.#]+", term):
            pat = r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])"
        else:
            pat = re.escape(term)
        compiled.append((term, re.compile(pat)))
    return compiled


# 排除类规则（按优先级从上到下；命中即排除，原因中记录命中词）
_EXCLUSION_RULES: List[Tuple[str, str, List[str], List[str]]] = [
    (
        "excluded",
        "考勤/课程类（不接入：不做课程考勤代签）",
        [
            "attendance",
            "attendence",
            "course",
            "courses",
            "coursework",
            "classroom",
            "roll call",
            "rollcall",
            "truancy",
            "skip class",
            "school check",
            "student check",
            "考勤",
            "代签",
            "代课",
            "替课",
            "替签",
            "帮签",
            "网课",
            "课程",
            "刷课",
            "上课",
            "课堂",
            "学生",
            "请假",
            "补卡",
            "学习通",
            "雨课堂",
            "超星",
            "知到",
            "智慧树",
            "考勤机",
        ],
        [],
    ),
    (
        "excluded",
        "虚拟定位/代打卡类（不接入：不虚拟定位、不绕过位置校验）",
        [
            "虚拟定位",
            "虚拟打卡",
            "改定位",
            "定位修改",
            "定位伪造",
            "位置伪造",
            "fake gps",
            "fake location",
            "mock gps",
            "mock location",
            "gps spoof",
            "gps spoofing",
            "location spoof",
            "location spoofing",
            "virtual location",
            "virtual gps",
            "gps 模拟",
            "定位模拟",
            "远程打卡",
            "异地打卡",
            "钉钉打卡",
            "钉钉考勤",
            "企业微信打卡",
            "工作打卡",
            "代打卡",
            "刷脸打卡",
            "位置签到",
            "地图签到",
            "lbs 签到",
            "地理围栏",
            "geofence",
            "geofencing",
            "location based",
            "location check in",
            "location checkin",
        ],
        [],
    ),
    (
        "excluded",
        "航班/值机类（不接入：不做航班值机）",
        [
            "flight",
            "flights",
            "flightradar",
            "airline",
            "airlines",
            "airport",
            "airplane",
            "boarding pass",
            "值机",
            "航班",
            "机票",
            "登机牌",
            "选座",
            "航空",
            "飞机",
            "机场",
        ],
        [],
    ),
    (
        "excluded",
        "酒店/活动/访客签到类（不是日常积分/额度签到）",
        [
            "hotel",
            "hotels",
            "酒店",
            "宾馆",
            "民宿",
            "入住",
            "旅店",
            "活动签到",
            "会议签到",
            "现场签到",
            "二维码签到",
            "扫码签到",
            "访客",
            "访客系统",
            "门禁",
            "会展签到",
            "event check in",
            "event checkin",
            "conference check in",
            "event registration",
            "visitor management",
        ],
        [],
    ),
    (
        "excluded",
        "习惯/健康/情绪打卡或旅行足迹类（不是日常积分/额度签到）",
        [
            "habit",
            "habits",
            "habit tracker",
            "wellness",
            "burnout",
            "self care",
            "selfcare",
            "mental health",
            "mood tracker",
            "journal",
            "journaling",
            "meditation",
            "早起",
            "早睡",
            "习惯",
            "打卡圈",
            "自律",
            "健身",
            "健康打卡",
            "养生",
            "戒烟",
            "减脂",
            "减肥",
            "冥想",
            "日记",
            "心情",
            "心理",
            "职业倦怠",
            "情绪",
            "睡眠",
            "旅游",
            "旅行",
            "景点",
            "足迹",
            "城市打卡",
            "travel check in",
            "travel checkin",
            "city check in",
        ],
        [
            r"(?:早起|早睡|运动|健身|读书|阅读|背单词|单词|口语|练字|跑步|早餐|饮食|冥想|戒烟|减脂|学习|习惯|健康|自律|日记|心情|情绪|睡眠|喝水|用药|吃药|英语|锻炼|瑜伽|钢琴|练琴|绘画|书法|摄影|考研|考公|古诗|跳绳|游泳|减肥|瘦身|塑形)[\u4e00-\u9fff a-z]{0,6}打卡",
        ],
    ),
    (
        "excluded",
        "形式化模型检测类（与签到无关，同名 checkin 的误召回）",
        [
            "model checking",
            "model checker",
            "model checkers",
            "formal verification",
            "formal methods",
            "temporal logic",
            "symbolic model",
            "explicit state",
            "tla+",
            "tla plus",
            "nuxmv",
            "spin model",
            "ctl property",
            "ltl property",
            "linear temporal logic",
            "computation tree logic",
            "模型检测",
            "模型检验",
            "形式化验证",
            "形式化方法",
            "时序逻辑",
        ],
        [],
    ),
    (
        "excluded",
        "事实核查类（与签到无关，同名 checkin 的误召回）",
        [
            "fact check",
            "fact checking",
            "fact checker",
            "fact checkers",
            "factcheck",
            "factchecking",
            "claim verification",
            "misinformation",
            "disinformation",
            "fake news",
            "debunk",
            "debunking",
            "事实核查",
            "事实查核",
            "辟谣",
            "谣言",
            "核查",
            "事实校验",
            "信息核验",
        ],
        [],
    ),
    (
        "excluded",
        "UI/设计/模板类（不是可执行的签到自动化）",
        [
            "ui kit",
            "ui kits",
            "ui component",
            "ui components",
            "ui design",
            "design system",
            "figma",
            "mockup",
            "wireframe",
            "landing page",
            "template",
            "theme",
            "组件库",
            "设计稿",
            "界面设计",
            "页面模板",
            "签到页面",
            "签到界面",
            "签到 ui",
            "checkin ui",
            "check in ui",
            "签到组件",
            "签到模板",
        ],
        [],
    ),
]

_EXCLUSION_COMPILED = [
    (cat, label, _compile_terms(terms), [re.compile(p) for p in regexes]) for cat, label, terms, regexes in _EXCLUSION_RULES
]

_CHECKIN_TERMS = _compile_terms(
    [
        "签到",
        "打卡",
        "qiandao",
        "checkin",
        "check in",
        "daily check",
        "sign in",
        "signin",
        "daily sign",
    ]
)
_REWARD_TERMS = _compile_terms(
    [
        "积分",
        "京豆",
        "金币",
        "硬币",
        "豆子",
        "额度",
        "配额",
        "抽奖",
        "会员",
        "成长值",
        "经验",
        "能量",
        "福利",
        "奖励",
        "权益",
        "次数",
        "points",
        "point",
        "reward",
        "rewards",
        "beans",
        "bean",
        "coin",
        "coins",
        "credits",
        "credit",
        "quota",
        "balance",
        "streak",
        "vip",
    ]
)
_SKILL_TERMS = _compile_terms(
    [
        "skill",
        "skills",
        "agent",
        "claude",
        "openclaw",
        "workbuddy",
        "trae",
        "codex",
        "cursor",
        "技能",
        "智能体",
        "插件",
        "plugin",
        "mcp",
    ]
)
_AUTOMATION_TERMS = _compile_terms(
    [
        "自动",
        "一键",
        "批量",
        "脚本",
        "助手",
        "每日",
        "auto",
        "automatic",
        "automation",
        "daily",
        "script",
        "scripts",
        "bot",
        "aggregate",
        "聚合",
    ]
)
_COLLECTION_TERMS = _compile_terms(
    [
        "多平台",
        "多站点",
        "多网站",
        "合集",
        "大全",
        "聚合",
        "签到面板",
        "签到助手",
        "签到盒子",
        "签到框架",
        "aggregate",
        "aggregator",
        "all in one",
        "allinone",
        "collection",
        "multi platform",
        "multi site",
        "multiple platforms",
        "multiple sites",
        "many sites",
        "checkin panel",
        "checkin collection",
        "checkin scripts",
        "check in scripts",
        "qinglong",
        "青龙",
        "dailycheckin",
    ]
)

CLASSIFICATION_LABELS = {
    "daily_reward_candidate": "daily_reward 候选",
    "reference_multi_platform": "参考多平台脚本",
    "excluded": "已排除",
}
CLASSIFICATION_NOTICE = (
    "自动分类仅基于仓库 name+description 的确定性关键词，只是初筛，不是人工审计，"
    "不代表许可、安全、可用性或功能已核实；采用前请人工阅读上游 README/SKILL.md 与 LICENSE。"
)


def normalize_for_match(name: str, description: str) -> str:
    text = unicodedata.normalize("NFKC", ("%s %s" % (name or "", description or ""))).casefold()
    text = re.sub(r"[_\-\u2010-\u2015/]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _hits(text: str, patterns: List[Tuple[str, "re.Pattern[str]"]]) -> List[str]:
    out = []
    for term, pat in patterns:
        if pat.search(text):
            out.append(term)
    return out


def classify_repo(repo: Dict[str, Any]) -> Dict[str, Any]:
    """对单个仓库做确定性初筛（只读取 name、description；不联网、不调用模型）。"""
    name = str(repo.get("name") or str(repo.get("full_name") or "").split("/")[-1])
    description = str(repo.get("description") or "")
    text = normalize_for_match(name, description)
    signals: Dict[str, List[str]] = {
        "checkin": _hits(text, _CHECKIN_TERMS),
        "reward": _hits(text, _REWARD_TERMS),
        "skill": _hits(text, _SKILL_TERMS),
        "automation": _hits(text, _AUTOMATION_TERMS),
        "collection": _hits(text, _COLLECTION_TERMS),
    }

    for _cat, label, term_patterns, regexes in _EXCLUSION_COMPILED:
        hits = _hits(text, term_patterns)
        for pat in regexes:
            m = pat.search(text)
            if m:
                hits.append(m.group(0).strip())
        if hits:
            shown = "、".join(dict.fromkeys(hits[:5]))
            return {
                "classification": "excluded",
                "reasons": ["%s：命中关键词「%s」" % (label, shown)],
                "signals": signals,
            }

    if signals["collection"] and not signals["skill"]:
        shown = "、".join(signals["collection"][:5])
        reasons = ["命中多平台/合集类标记「%s」且未命中 agent skill 标识，归为参考多平台脚本（不直接作为聚合适配器）" % shown]
        if signals["checkin"] or signals["reward"]:
            reasons.append("同时命中签到/奖励词：%s" % "、".join((signals["checkin"] + signals["reward"])[:6]))
        return {"classification": "reference_multi_platform", "reasons": reasons, "signals": signals}

    if signals["checkin"] or (signals["reward"] and (signals["skill"] or signals["automation"])):
        reasons = []
        if signals["checkin"]:
            reasons.append("命中签到词：%s" % "、".join(signals["checkin"][:6]))
        if signals["reward"]:
            reasons.append("命中奖励/额度词：%s" % "、".join(signals["reward"][:6]))
        if signals["skill"]:
            reasons.append("命中 Agent Skill 标识：%s" % "、".join(signals["skill"][:6]))
        reasons.append("仅为自动初筛候选，需人工核实平台、许可、认证方式与是否绕过风控")
        return {"classification": "daily_reward_candidate", "reasons": reasons, "signals": signals}

    return {
        "classification": "excluded",
        "reasons": ["未命中日常积分/额度/签到关键词（或为无关仓库）"],
        "signals": signals,
    }


# ---------------------------------------------------------------------------
# 查询加载与抓取
# ---------------------------------------------------------------------------
def default_queries_path() -> Optional[Path]:
    candidate = Path(__file__).resolve().parent.parent / DEFAULT_QUERIES_REL
    return candidate if candidate.is_file() else None


def parse_queries(data: Any) -> List[Dict[str, str]]:
    if isinstance(data, dict):
        if "queries" not in data:
            raise CrawlInputError("查询文件缺少 queries 字段")
        raw_list = data["queries"]
    elif isinstance(data, list):
        raw_list = data
    else:
        raise CrawlInputError("查询文件必须是数组或含 queries 数组的对象")
    if not isinstance(raw_list, list) or not raw_list:
        raise CrawlInputError("查询列表不能为空")
    out: List[Dict[str, str]] = []
    seen_ids = set()
    for idx, item in enumerate(raw_list):
        if isinstance(item, str):
            query, qid, category = item, "", "custom"
        elif isinstance(item, dict):
            query = item.get("query")
            qid = item.get("id", "")
            category = item.get("category", "custom")
        else:
            raise CrawlInputError("第 %d 个查询格式非法（应为字符串或对象）" % (idx + 1))
        if not isinstance(query, str) or not query.strip():
            raise CrawlInputError("第 %d 个查询缺少非空 query 字符串" % (idx + 1))
        if not isinstance(qid, str):
            raise CrawlInputError("第 %d 个查询的 id 必须是字符串" % (idx + 1))
        qid = qid.strip() or ("q%02d" % (idx + 1))
        if qid in seen_ids:
            raise CrawlInputError("查询 id 重复：%s" % qid)
        if not isinstance(category, str) or not category.strip():
            category = "custom"
        seen_ids.add(qid)
        out.append({"id": qid, "query": query.strip(), "category": category.strip()})
    return out


def load_queries_file(path: Path) -> List[Dict[str, str]]:
    try:
        raw = Path(path).read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        raise CrawlInputError("查询文件不存在：%s" % path) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise CrawlInputError("无法读取查询文件（%s）：%s" % (path, exc)) from None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise CrawlInputError("查询文件不是有效 JSON：%s" % exc) from None
    return parse_queries(data)


def load_fixture(path: Path) -> Dict[str, Any]:
    try:
        raw = Path(path).read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        raise CrawlInputError("fixture 文件不存在：%s" % path) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise CrawlInputError("无法读取 fixture 文件：%s" % path) from None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise CrawlInputError("fixture 文件不是有效 JSON：%s" % exc) from None
    if not isinstance(data, dict) or not isinstance(data.get("responses"), dict):
        raise CrawlInputError("fixture 文件必须是含 responses 对象的 JSON")
    return data["responses"]


def _sanitize_error_text(text: str, token: str) -> str:
    if token:
        text = text.replace(token, "***")
    text = "".join(ch if ord(ch) >= 32 and ord(ch) != 127 else " " for ch in str(text))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:200]


def _http_error_message(exc: HTTPError, token: str) -> str:
    detail = ""
    try:
        body = exc.read(4096)
        if isinstance(body, bytes):
            body = body.decode("utf-8", errors="replace")
        parsed = json.loads(body)
        if isinstance(parsed, dict) and isinstance(parsed.get("message"), str):
            detail = parsed["message"]
    except Exception:
        detail = ""
    msg = "HTTP %s" % getattr(exc, "code", "?")
    if detail:
        msg += "：%s" % _sanitize_error_text(detail, token)
    return msg


def fetch_query(query: str, per_query: int, token: str, timeout: float) -> Dict[str, Any]:
    """调用 GitHub search/repositories（只读 GET）。失败抛 FetchError（不含 token/请求头）。"""
    url = API_URL + "?" + urlencode({"q": query, "per_page": per_query, "page": 1})
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(url, headers=headers, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise FetchError(_http_error_message(exc, token), status=getattr(exc, "code", None)) from None
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise FetchError("网络错误：%s" % _sanitize_error_text(str(reason), token)) from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise FetchError("响应超过大小上限（%d 字节）" % MAX_RESPONSE_BYTES)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise FetchError("GitHub 返回的不是有效 JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise FetchError("GitHub 响应缺少 items 数组")
    return data


def normalize_repo(item: Any, query_id: str) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict):
        return None
    full_name = item.get("full_name")
    if not isinstance(full_name, str) or "/" not in full_name:
        return None
    name = item.get("name") if isinstance(item.get("name"), str) else full_name.split("/")[-1]
    license_obj = item.get("license")
    license_id: Optional[str] = None
    if isinstance(license_obj, dict):
        cand = license_obj.get("spdx_id") or license_obj.get("key")
        if isinstance(cand, str) and cand:
            license_id = cand
    if not license_id or license_id == "NOASSERTION":
        license_out = "NOASSERTION" if license_id == "NOASSERTION" else "unknown"
    else:
        license_out = license_id

    def _int(key: str) -> int:
        v = item.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0

    def _str_or_none(key: str) -> Optional[str]:
        v = item.get(key)
        return v if isinstance(v, str) else None

    html_url = item.get("html_url")
    if not isinstance(html_url, str) or not html_url.startswith("https://github.com/"):
        html_url = "https://github.com/" + full_name
    description = item.get("description")
    if not isinstance(description, str):
        description = ""
    topics = item.get("topics")
    if not isinstance(topics, list):
        topics = []
    return {
        "full_name": full_name,
        "name": name,
        "html_url": html_url,
        "description": description[:1000],
        "stars": _int("stargazers_count"),
        "forks": _int("forks_count"),
        "language": _str_or_none("language"),
        "license": license_out,
        "pushed_at": _str_or_none("pushed_at"),
        "created_at": _str_or_none("created_at"),
        "updated_at": _str_or_none("updated_at"),
        "archived": bool(item.get("archived", False)),
        "fork": bool(item.get("fork", False)),
        "is_template": bool(item.get("is_template", False)),
        "topics": [str(t) for t in topics][:30],
        "default_branch": _str_or_none("default_branch"),
        "matched_queries": [query_id],
    }


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _summarize_markdown(query_totals: List[Dict[str, Any]], results: List[Dict[str, Any]], counts: Dict[str, int], generated_at: str, fixture: bool) -> str:
    lines = ["# GitHub 签到生态自动初筛摘要", "", "生成时间（UTC）：%s · 模式：%s" % (generated_at, "离线 fixture" if fixture else "GitHub REST 只读抓取"), ""]
    lines.append(
        "查询 %d 个：成功 %d / 失败 %d；去重仓库 %d 个；初筛计数：daily_reward 候选 %d、参考多平台脚本 %d、已排除 %d。"
        % (len(query_totals), sum(1 for q in query_totals if q["ok"]), sum(1 for q in query_totals if not q["ok"]), len(results), counts["daily_reward_candidate"], counts["reference_multi_platform"], counts["excluded"])
    )
    lines.append("")
    lines.append("> " + CLASSIFICATION_NOTICE)
    lines.append("")
    lines.append("## 查询计数")
    lines.append("")
    lines.append("| id | 查询 | 类别 | 结果 | total_count | 抓取数 | 错误 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for q in query_totals:
        lines.append(
            "| %s | %s | %s | %s | %s | %d | %s |"
            % (
                q["id"].replace("|", "\\|"),
                q["query"].replace("|", "\\|"),
                q["category"].replace("|", "\\|"),
                "成功" if q["ok"] else "失败",
                "—" if q["total_count"] is None else q["total_count"],
                q["fetched_count"],
                (q.get("error") or "—").replace("|", "\\|")[:120],
            )
        )
    lines.append("")
    for cls, title in (("daily_reward_candidate", "daily_reward 候选"), ("reference_multi_platform", "参考多平台脚本")):
        subset = [r for r in results if r["classification"] == cls]
        lines.append("## %s（%d）" % (title, len(subset)))
        lines.append("")
        lines.append("| 仓库 | ★ | 许可 | pushed_at | 原因 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for r in subset[:60]:
            reason = "；".join(r["reasons"])[:160].replace("|", "\\|")
            lines.append("| [%s](%s) | %d | %s | %s | %s |" % (r["full_name"], r["html_url"], r["stars"], r["license"], r.get("pushed_at") or "—", reason))
        lines.append("")
    return "\n".join(lines) + "\n"


def run_crawl(args: argparse.Namespace) -> int:
    if args.per_query < 1 or args.per_query > 100:
        raise CrawlInputError("--per-query 必须在 1–100 之间")
    if args.timeout <= 0 or args.timeout > 120:
        raise CrawlInputError("--timeout 必须在 (0, 120] 秒之间")
    if args.delay < 0 or args.delay > 60:
        raise CrawlInputError("--delay 必须在 0–60 秒之间")

    if args.queries_file:
        queries = load_queries_file(Path(args.queries_file))
    else:
        default_path = default_queries_path()
        queries = load_queries_file(default_path) if default_path else parse_queries(DEFAULT_QUERIES)

    out_dir = Path(args.out)
    if out_dir.exists() and not out_dir.is_dir():
        raise CrawlInputError("--out 已存在但不是目录：%s" % out_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CrawlInputError("无法创建输出目录（%s）：%s" % (out_dir, exc)) from None

    fixture_mode = bool(args.fixture)
    fixture: Dict[str, Any] = {}
    token = ""
    if fixture_mode:
        fixture = load_fixture(Path(args.fixture))
    else:
        token = os.environ.get("GITHUB_TOKEN", "") or os.environ.get("GH_TOKEN", "")
        token = token.strip()

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    raw_queries: List[Dict[str, Any]] = []
    query_totals: List[Dict[str, Any]] = []
    aggregated: Dict[str, Dict[str, Any]] = {}

    for pos, q in enumerate(queries):
        qid, query, category = q["id"], q["query"], q["category"]
        entry: Dict[str, Any] = {
            "id": qid,
            "query": query,
            "category": category,
            "ok": False,
            "status": None,
            "total_count": None,
            "fetched_count": 0,
            "incomplete_results": None,
            "items": [],
            "error": None,
        }
        try:
            if fixture_mode:
                payload = fixture.get(query)
                if payload is None:
                    payload = fixture.get(qid)
                if payload is None:
                    raise FetchError("fixture 中缺少该查询的响应")
                if not isinstance(payload, dict):
                    raise FetchError("fixture 响应必须是对象")
                if "error" in payload:
                    err = payload["error"]
                    if isinstance(err, dict):
                        raise FetchError(
                            _sanitize_error_text(str(err.get("message") or "fixture 记录的失败"), ""),
                            status=err.get("status") if isinstance(err.get("status"), int) else None,
                        )
                    raise FetchError("fixture 记录的失败", status=None)
                if not isinstance(payload.get("items"), list):
                    raise FetchError("fixture 响应缺少 items 数组")
                data = payload
            else:
                if pos > 0 and args.delay > 0:
                    time.sleep(args.delay)
                data = fetch_query(query, args.per_query, token, args.timeout)
            items = data.get("items", [])
            if fixture_mode and len(items) > args.per_query:
                items = items[: args.per_query]
            total = data.get("total_count")
            entry["ok"] = True
            entry["status"] = 200
            entry["total_count"] = total if isinstance(total, int) and not isinstance(total, bool) else None
            entry["fetched_count"] = len(items)
            entry["incomplete_results"] = bool(data.get("incomplete_results", False))
            entry["items"] = items
            for item in items:
                norm = normalize_repo(item, qid)
                if norm is None:
                    continue
                key = norm["full_name"].casefold()
                if key in aggregated:
                    if qid not in aggregated[key]["matched_queries"]:
                        aggregated[key]["matched_queries"].append(qid)
                else:
                    aggregated[key] = norm
        except FetchError as exc:
            entry["ok"] = False
            entry["status"] = exc.status
            entry["error"] = str(exc)
        raw_queries.append(entry)
        query_totals.append(
            {
                "id": qid,
                "query": query,
                "category": category,
                "ok": entry["ok"],
                "status": entry["status"],
                "total_count": entry["total_count"],
                "fetched_count": entry["fetched_count"],
                "incomplete_results": entry["incomplete_results"],
                "error": entry["error"],
            }
        )

    results = sorted(aggregated.values(), key=lambda r: (-r["stars"], r["full_name"].casefold()))
    groups: Dict[str, List[Dict[str, Any]]] = {"daily_reward_candidate": [], "reference_multi_platform": [], "excluded": []}
    for repo in results:
        verdict = classify_repo(repo)
        item = dict(repo)
        item["classification"] = verdict["classification"]
        item["reasons"] = verdict["reasons"]
        item["signals"] = verdict["signals"]
        groups[verdict["classification"]].append(item)
    counts = {k: len(v) for k, v in groups.items()}

    summary = {
        "queries_total": len(query_totals),
        "queries_ok": sum(1 for q in query_totals if q["ok"]),
        "queries_failed": sum(1 for q in query_totals if not q["ok"]),
        "unique_repos": len(results),
        "daily_reward_candidate": counts["daily_reward_candidate"],
        "reference_multi_platform": counts["reference_multi_platform"],
        "excluded": counts["excluded"],
    }
    raw_doc = {
        "schema": "checkin-hub.crawl.raw/v1",
        "generated_at": generated_at,
        "api": API_URL,
        "mode": "fixture" if fixture_mode else "live",
        "notice": "原始响应仅含 GitHub 公开仓库元数据；未下载任何仓库代码或 README；不含 token 或请求头。",
        "per_query": args.per_query,
        "summary": {"queries_total": summary["queries_total"], "queries_ok": summary["queries_ok"], "queries_failed": summary["queries_failed"]},
        "queries": raw_queries,
    }
    results_doc = {
        "schema": "checkin-hub.crawl.results/v1",
        "generated_at": generated_at,
        "mode": "fixture" if fixture_mode else "live",
        "notice": "公开元数据快照（stars/forks/license/pushed_at 等为抓取时 API 返回值，可能随时间变化）；未下载仓库代码。",
        "count": len(results),
        "results": results,
    }
    classified_doc = {
        "schema": "checkin-hub.crawl.classified/v1",
        "generated_at": generated_at,
        "mode": "fixture" if fixture_mode else "live",
        "notice": CLASSIFICATION_NOTICE,
        "counts": counts,
        "daily_reward_candidate": groups["daily_reward_candidate"],
        "reference_multi_platform": groups["reference_multi_platform"],
        "excluded": groups["excluded"],
    }
    totals_doc = {
        "schema": "checkin-hub.crawl.query-totals/v1",
        "generated_at": generated_at,
        "mode": "fixture" if fixture_mode else "live",
        "summary": summary,
        "queries": query_totals,
    }
    try:
        _write_json(out_dir / "raw.json", raw_doc)
        _write_json(out_dir / "results.json", results_doc)
        _write_json(out_dir / "classified.json", classified_doc)
        _write_json(out_dir / "query_totals.json", totals_doc)
        (out_dir / "summary.md").write_text(_summarize_markdown(query_totals, [x for g in groups.values() for x in g], counts, generated_at, fixture_mode), encoding="utf-8", newline="\n")
    except OSError as exc:
        raise CrawlInputError("写出结果失败：%s" % (exc.strerror or type(exc).__name__)) from None

    print("查询 %d 个：成功 %d，失败 %d；去重仓库 %d 个。" % (summary["queries_total"], summary["queries_ok"], summary["queries_failed"], summary["unique_repos"]))
    for q in query_totals:
        if q["ok"]:
            print("  [OK]   %s %s — total_count=%s，抓取 %d" % (q["id"], q["query"], q["total_count"], q["fetched_count"]))
        else:
            print("  [FAIL] %s %s — %s" % (q["id"], q["query"], q["error"]))
    print("初筛计数：daily_reward 候选 %(daily_reward_candidate)d / 参考多平台脚本 %(reference_multi_platform)d / 已排除 %(excluded)d" % counts)
    print("已写出：%s（raw.json / results.json / classified.json / query_totals.json / summary.md）" % out_dir)
    print("注意：" + CLASSIFICATION_NOTICE)
    return 0 if summary["queries_failed"] == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="crawl_github.py",
        description="只读爬取 GitHub 公开 repository search 元数据并做确定性初筛（不下载第三方代码、不写 GitHub、不打印 token）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  set GITHUB_TOKEN=...  （或 GH_TOKEN；可选，仅用于提高 API 限额，绝不落盘/打印）\n"
            "  python scripts/crawl_github.py --out crawl-out --per-query 20\n"
            "  python scripts/crawl_github.py --out crawl-out --queries-file adapters/search_queries.json\n"
            "  python scripts/crawl_github.py --out crawl-out --fixture tests/fixtures/crawl_fixture.json\n"
            "退出码：0 全部成功；1 至少一个查询失败（仍写出结果）；2 输入/fixture/写盘错误。\n"
        ),
    )
    parser.add_argument("--out", required=True, metavar="DIR", help="输出目录（写入 raw.json / results.json / classified.json / query_totals.json / summary.md）")
    parser.add_argument("--queries-file", default=None, metavar="FILE", help="查询 JSON 文件（格式同 adapters/search_queries.json；默认使用该文件，缺失时用内置默认查询）")
    parser.add_argument("--per-query", type=int, default=DEFAULT_PER_QUERY, metavar="N", help="每个查询抓取条数（1–100，默认 20）")
    parser.add_argument("--fixture", default=None, metavar="FILE", help="离线 fixture 文件（含 responses 对象）；指定后完全不联网、不读取 token")
    parser.add_argument("--timeout", type=float, default=20.0, metavar="SECONDS", help="单次 HTTP 请求超时秒数（默认 20）")
    parser.add_argument("--delay", type=float, default=1.0, metavar="SECONDS", help="联网模式下相邻查询的间隔秒数（默认 1.0；fixture 模式忽略）")
    return parser


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 0
    try:
        return run_crawl(args)
    except CrawlInputError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已中断。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
