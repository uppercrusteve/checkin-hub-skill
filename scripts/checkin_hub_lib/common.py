# -*- coding: utf-8 -*-
"""公共常量、错误类型、日期/金额/文本校验与原子写工具。"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from datetime import date as _date
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Optional

# ---------------------------------------------------------------------------
# Schema 标识与枚举
# ---------------------------------------------------------------------------
SCHEMA_CONFIG = "checkin-hub.config/v1"
SCHEMA_LEDGER = "checkin-hub.ledger/v1"
SCHEMA_REPORT = "checkin-hub.report/v1"
SCHEMA_PLAN = "checkin-hub.plan/v1"
SCHEMA_RUN = "checkin-hub.run/v1"
SCHEMA_DISCOVER = "checkin-hub.discover/v1"

#: 账本允许的全部状态（同时也是命令适配器 stdout JSON 的 status 枚举）
STATUSES = (
    "verified",
    "claimed_unverified",
    "already_done",
    "login_required",
    "risk_control",
    "unavailable",
    "skipped",
    "error",
)

STATUS_LABELS = {
    "verified": "已核实",
    "claimed_unverified": "声称已完成（未核实）",
    "already_done": "今日此前已完成",
    "login_required": "需要登录",
    "risk_control": "触发风控",
    "unavailable": "暂不可用",
    "skipped": "已跳过",
    "error": "出错",
}

#: report --strict 视为「需处理」的状态：登录、风控、出错、声称完成但未核实
NEEDS_ATTENTION = ("login_required", "risk_control", "error", "claimed_unverified")

# 长度上限（字符数）
MAX_MESSAGE_LEN = 500
MAX_EVIDENCE_LEN = 1000
MAX_UNIT_LEN = 32
MAX_ID_LEN = 48

# 命令适配器默认/最大超时（秒）
DEFAULT_TIMEOUT_SECONDS = 120
MAX_TIMEOUT_SECONDS = 3600

# discover 边界
MAX_SCAN_ENTRIES = 500
MAX_SKILL_DIRS = 200
MAX_SKILL_FILE_BYTES = 64 * 1024
MAX_DESCRIPTION_LEN = 300

#: 默认扫描根目录（相对用户 home；也支持 env CHECKIN_HUB_SKILL_ROOTS 与 --root）
DEFAULT_SKILL_ROOTS = (
    "~/.config/opencode/skills",
    "~/.claude/skills",
    "~/.codex/skills",
    "~/.agents/skills",
)

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,%d}$" % (MAX_ID_LEN - 1))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_AMOUNT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")


# ---------------------------------------------------------------------------
# 错误类型：全部视为输入/配置/数据错误（CLI 退出码 2）
# ---------------------------------------------------------------------------
class HubError(Exception):
    """可预期的用户/配置/数据错误；CLI 以退出码 2 结束。"""


class ConfigError(HubError):
    """config.json 或自定义适配器配置非法。"""


class InputError(HubError):
    """命令行参数、日期、金额、记录字段等输入非法。"""


class CatalogError(HubError):
    """内置目录文件缺失或损坏。"""


# ---------------------------------------------------------------------------
# 时间
# ---------------------------------------------------------------------------
def utc_now() -> str:
    """UTC 时间戳（秒精度，Z 结尾）。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_local() -> str:
    """本地时区的今天（YYYY-MM-DD）。"""
    return datetime.now().astimezone().date().isoformat()


def validate_date(value: Any, *, field: str = "日期") -> str:
    """严格校验 YYYY-MM-DD 且为真实存在的日历日期，返回规范化字符串。"""
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise InputError("%s格式非法：%r（应为 YYYY-MM-DD，例如 2026-12-26）" % (field, value))
    try:
        _date.fromisoformat(value)
    except ValueError:
        raise InputError("%s不是真实存在的日期：%s" % (field, value)) from None
    return value


# ---------------------------------------------------------------------------
# JSON 与原子写
# ---------------------------------------------------------------------------
def dumps_json(data: Any, *, pretty: bool = True) -> str:
    """把数据序列化为 UTF-8 文本 JSON；禁止 NaN/Infinity，中文不转义。"""
    if pretty:
        return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def atomic_write_text(path: Path, text: str, mode: int = 0o600) -> None:
    """原子写入文本文件：同目录临时文件 → fsync → os.replace；失败清理临时文件。"""
    path = Path(path)
    if not isinstance(text, str):
        raise TypeError("text must be str")
    # 先确认能以 UTF-8 编码（避免写入一半才失败）
    payload = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _reject_constant(value: str) -> Any:
    raise ValueError("JSON 中不允许常量 %s" % value)


def parse_json_strict(text: str) -> Any:
    """解析 JSON，并拒绝 NaN/Infinity 等非标准常量。"""
    return json.loads(text, parse_constant=_reject_constant)


def read_json_file(path: Path, *, what: str, missing_ok: bool = False) -> Any:
    """读取 UTF-8(可带 BOM) JSON 文件；错误信息不包含文件内容。"""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if missing_ok:
            return None
        raise HubError("%s不存在：%s" % (what, path)) from None
    except OSError as exc:
        raise HubError("无法读取%s（%s）：%s" % (what, path, exc.strerror or type(exc).__name__)) from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HubError("%s不是有效的 UTF-8 文本：%s" % (what, path)) from None
    try:
        return parse_json_strict(text)
    except ValueError as exc:
        raise HubError("%s不是有效的 JSON：%s（%s）" % (what, path, exc)) from None


# ---------------------------------------------------------------------------
# 文本清洗与显示安全
# ---------------------------------------------------------------------------
def _has_lone_surrogate(value: str) -> bool:
    try:
        value.encode("utf-8")
        return False
    except UnicodeEncodeError:
        return True


def clean_text(
    value: Any,
    *,
    field: str,
    max_len: int,
    truncate: bool = False,
    allow_newlines: bool = True,
    strip: bool = True,
) -> str:
    """校验/清洗一条用户或命令提供的文本。

    - 必须是 str；不得含孤立代理项（无法编码为 UTF-8）；
    - 控制字符（保留 \\n、\\t，若 allow_newlines=False 则仅保留可打印字符）替换为空格；
    - 超长时：truncate=True 截断并追加省略号，否则抛出 InputError。
    """
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InputError("%s必须是字符串" % field)
    if _has_lone_surrogate(value):
        raise InputError("%s包含无法编码为 UTF-8 的字符" % field)
    out = []
    for ch in value:
        code = ord(ch)
        if ch in ("\n", "\t") and allow_newlines:
            out.append(ch)
        elif code < 32 or code == 127 or 0x80 <= code <= 0x9F:
            out.append(" ")
        else:
            out.append(ch)
    text = "".join(out)
    if strip:
        text = text.strip()
    if len(text) > max_len:
        if not truncate:
            raise InputError("%s过长（%d 字符，最多 %d 字符）" % (field, len(text), max_len))
        text = text[: max_len - 1] + "…"
    return text


def display_text(value: Any, limit: Optional[int] = None) -> str:
    """把任意值压成单行安全文本，用于终端/Markdown 输出（去除控制字符与换行）。"""
    text = "" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = "".join(ch if (ord(ch) >= 32 and ord(ch) != 127 and not (0x80 <= ord(ch) <= 0x9F)) else " " for ch in text)
    text = re.sub(r" {2,}", " ", text).strip()
    if limit is not None and len(text) > limit:
        text = text[: max(0, limit - 1)] + "…"
    return text


def md_cell(value: Any, limit: int = 80) -> str:
    """Markdown 表格单元格：压成单行并转义竖线。"""
    return display_text(value, limit).replace("\\", "\\\\").replace("|", "\\|")


def md_code(value: Any) -> str:
    """把值包成 Markdown 行内代码，安全处理反引号与换行。"""
    text = display_text(value)
    return "`" + text.replace("`", "'") + "`"


# ---------------------------------------------------------------------------
# 金额与奖励单位
# ---------------------------------------------------------------------------
def _decimal_to_number(dec: Decimal) -> Any:
    """把非负有限 Decimal 转为 int（整数值）或 float，保证 JSON 可序列化。"""
    if dec == dec.to_integral_value():
        try:
            return int(dec)
        except (OverflowError, ValueError):
            raise InputError("奖励金额过大，无法记录") from None
    f = float(dec)
    if not math.isfinite(f):
        raise InputError("奖励金额过大，无法记录")
    return f


def parse_amount(value: Any, *, allow_string: bool = False) -> Any:
    """校验奖励金额：非负、有限数值；拒绝 bool/NaN/Infinity/负值/非数值字符串。"""
    if isinstance(value, bool) or value is None:
        raise InputError("奖励金额必须是非负数值")
    if isinstance(value, int):
        if value < 0:
            raise InputError("奖励金额不能为负数")
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InputError("奖励金额必须是有限数值")
        if value < 0:
            raise InputError("奖励金额不能为负数")
        dec = Decimal(str(value))
    elif isinstance(value, str) and allow_string:
        raw = value.strip()
        if not raw or not _AMOUNT_RE.match(raw):
            raise InputError("奖励金额不是有效数值：%r" % (value,))
        try:
            dec = Decimal(raw)
        except InvalidOperation:
            raise InputError("奖励金额不是有效数值：%r" % (value,)) from None
    else:
        raise InputError("奖励金额必须是数值（不能是布尔值、字符串或对象）")
    if not dec.is_finite():
        raise InputError("奖励金额必须是有限数值")
    if dec < 0:
        raise InputError("奖励金额不能为负数")
    return _decimal_to_number(dec)


def format_amount(value: Any) -> str:
    """把账本中的金额格式化为不带科学计数法的十进制字符串。"""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return "0"
    try:
        dec = Decimal(str(value)).normalize()
    except (InvalidOperation, ValueError):
        return "0"
    if dec == 0:
        return "0"
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def sum_amounts(values: Iterable[Any]) -> Any:
    """用 Decimal 精确求和，返回 JSON 友好的 int/float。"""
    total = Decimal("0")
    for v in values:
        total += Decimal(str(v))
    return _decimal_to_number(total)


def validate_reward_pair(amount: Any, unit: Any) -> tuple:
    """校验 (reward_amount, reward_unit) 组合并返回规范化结果。

    - 两者都不给 → (None, None)
    - 给金额 → 必须同时给非空单位（≤ MAX_UNIT_LEN，单行）
    - 只给单位不给金额 → 错误
    """
    if amount is None:
        if unit is not None:
            raise InputError("提供了 reward_unit 但缺少 reward_amount")
        return None, None
    normalized_amount = parse_amount(amount)
    if not isinstance(unit, str) or not unit.strip():
        raise InputError("提供奖励金额时必须同时提供非空 reward_unit（例如：京豆、积分、额度）")
    normalized_unit = clean_text(unit, field="reward_unit", max_len=MAX_UNIT_LEN, allow_newlines=False)
    if not normalized_unit:
        raise InputError("reward_unit 不能为空")
    return normalized_amount, normalized_unit


# ---------------------------------------------------------------------------
# 凭据形态的最小防线（保守启发式；文档明确不是完备的秘密扫描器）
# ---------------------------------------------------------------------------
_SECRET_PATTERNS = (
    ("Cookie 头", re.compile(r"(?i)\b(?:set-)?cookie\s*[:=]\s*\S")),
    ("Authorization 头", re.compile(r"(?i)\bauthorization\s*[:=]\s*(?:bearer|basic|token|\S{8,})")),
    ("Bearer 令牌", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    ("私钥块", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("GitHub 令牌", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("JWT 令牌", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b")),
    (
        "令牌/口令/会话字段",
        re.compile(
            r"(?i)(?:^|[^a-z0-9])(?:password|passwd|pwd|passcode|passphrase|secret|api[_-]?key|access[_-]?token|"
            r"refresh[_-]?token|session[_-]?id|sessionid|csrf[_-]?token|xsrf[_-]?token|auth[_-]?token|token)"
            r"\s*[:=：]\s*[^\s，。;；]{2,}"
        ),
    ),
    ("中文口令/令牌/验证码", re.compile(r"(?:密码|口令|令牌|验证码|校验码|密钥)\s*[:=：是为]\s*[^\s，。;；]{2,}")),
)


def detect_secret_kind(text: Any) -> Optional[str]:
    """若文本疑似包含凭据/验证码，返回类别名称；否则 None。

    这是保守的启发式拦截，只用于避免把明显凭据写进本地账本，不保证找全所有秘密。
    """
    if not isinstance(text, str) or not text:
        return None
    for kind, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return kind
    return None
