# -*- coding: utf-8 -*-
"""本地签到账本：记录校验、原子写入（按平台覆盖、幂等）、汇总报告。"""

from __future__ import annotations

import math
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .catalog import known_adapters
from .common import (
    HubError,
    ID_RE,
    InputError,
    MAX_EVIDENCE_LEN,
    MAX_MESSAGE_LEN,
    NEEDS_ATTENTION,
    SCHEMA_LEDGER,
    SCHEMA_REPORT,
    STATUSES,
    STATUS_LABELS,
    atomic_write_text,
    clean_text,
    detect_secret_kind,
    display_text,
    dumps_json,
    format_amount,
    md_cell,
    md_code,
    read_json_file,
    sum_amounts,
    utc_now,
    validate_date,
    validate_reward_pair,
)

SOURCE_LABELS = {"manual": "手动记录", "command": "命令适配器"}


# ---------------------------------------------------------------------------
# 账本读写
# ---------------------------------------------------------------------------
def ledger_dir(home: Path) -> Path:
    return Path(home) / "ledger"


def ledger_path(home: Path, date: str) -> Path:
    validate_date(date)
    return ledger_dir(home) / ("%s.json" % date)


def empty_ledger(date: str) -> Dict[str, Any]:
    return {"schema": SCHEMA_LEDGER, "date": date, "updated_at": None, "records": {}}


def _validate_ledger(data: Any, date: str, path: Path) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise HubError("账本文件损坏（顶层不是对象）：%s" % path)
    if data.get("schema") not in (None, SCHEMA_LEDGER):
        raise HubError("账本文件 schema 非法：%s" % path)
    if data.get("date") not in (None, date):
        raise HubError("账本文件内的日期与文件名不一致：%s" % path)
    records = data.get("records")
    if not isinstance(records, dict):
        raise HubError("账本文件损坏（records 不是对象）：%s" % path)
    for pid, rec in records.items():
        if not isinstance(pid, str) or not ID_RE.match(pid):
            raise HubError("账本文件含非法平台 id：%s" % path)
        if not isinstance(rec, dict):
            raise HubError("账本记录不是对象（平台 %s）：%s" % (pid, path))
        if rec.get("status") not in STATUSES:
            raise HubError("账本记录状态非法（平台 %s）：%s" % (pid, path))
        amt = rec.get("reward_amount")
        if amt is not None:
            if isinstance(amt, bool) or not isinstance(amt, (int, float)) or not math.isfinite(amt) or amt < 0:
                raise HubError("账本记录奖励金额非法（平台 %s）：%s" % (pid, path))
    return {
        "schema": SCHEMA_LEDGER,
        "date": date,
        "updated_at": data.get("updated_at"),
        "records": dict(records),
    }


def load_ledger(home: Path, date: str) -> Dict[str, Any]:
    """读取某日账本；不存在返回空账本，损坏则抛 HubError（退出码 2）。"""
    validate_date(date)
    path = ledger_path(home, date)
    try:
        raw = read_json_file(path, what="%s 的账本" % date, missing_ok=True)
    except HubError:
        raise
    if raw is None:
        return empty_ledger(date)
    return _validate_ledger(raw, date, path)


# ---------------------------------------------------------------------------
# 记录构造与写入
# ---------------------------------------------------------------------------
def make_record(
    platform: str,
    status: str,
    *,
    message: Any = "",
    reward_amount: Any = None,
    reward_unit: Any = None,
    evidence: Any = "",
    source: str = "manual",
    exit_code: Optional[int] = None,
    recorded_at: Optional[str] = None,
) -> Dict[str, Any]:
    """校验并构造一条账本记录（不写盘）。任何非法输入 → InputError。"""
    if not isinstance(platform, str) or not ID_RE.match(platform):
        raise InputError("平台 id 非法：%r" % (platform,))
    if status not in STATUSES:
        raise InputError("未知状态 %r；允许的状态：%s" % (status, ", ".join(STATUSES)))
    if source not in ("manual", "command"):
        raise InputError("记录的 source 只能是 manual 或 command")
    if exit_code is not None:
        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            raise InputError("exit_code 必须是整数或 null")

    msg = clean_text(message, field="消息", max_len=MAX_MESSAGE_LEN, allow_newlines=True)
    evi = clean_text(evidence, field="证据", max_len=MAX_EVIDENCE_LEN, allow_newlines=True)
    for field_name, text in (("消息", msg), ("证据", evi)):
        kind = detect_secret_kind(text)
        if kind:
            raise InputError(
                "%s疑似包含凭据（%s），拒绝写入账本；请移除 Cookie、密码、令牌、验证码等敏感内容后重试" % (field_name, kind)
            )
    amount, unit = validate_reward_pair(reward_amount, reward_unit)

    record: Dict[str, Any] = {
        "platform": platform,
        "status": status,
        "message": msg,
        "reward_amount": amount,
        "reward_unit": unit,
        "evidence": evi,
        "source": source,
    }
    if source == "command":
        record["exit_code"] = exit_code
    record["recorded_at"] = recorded_at or utc_now()
    return record


def _without_timestamp(record: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in record.items() if k != "recorded_at"}


def write_record(
    home: Path,
    date: str,
    *,
    platform: str,
    status: str,
    message: Any = "",
    reward_amount: Any = None,
    reward_unit: Any = None,
    evidence: Any = "",
    source: str = "manual",
    exit_code: Optional[int] = None,
) -> Tuple[Dict[str, Any], bool]:
    """写入/覆盖某日某平台的记录，返回 (记录, 是否有变化)。

    - 同一平台重复写入只保留最新一条（覆盖，不追加）；
    - 若除 recorded_at 外内容完全相同，视为幂等：不重写文件，保留原 recorded_at；
    - 原子写 ledger/<date>.json。
    """
    validate_date(date)
    home = Path(home)
    new_record = make_record(
        platform,
        status,
        message=message,
        reward_amount=reward_amount,
        reward_unit=reward_unit,
        evidence=evidence,
        source=source,
        exit_code=exit_code,
    )
    ledger = load_ledger(home, date)
    records: Dict[str, Any] = ledger["records"]
    old = records.get(platform)
    if isinstance(old, dict) and _without_timestamp(old) == _without_timestamp(new_record):
        return old, False
    records[platform] = new_record
    ledger["records"] = {pid: records[pid] for pid in sorted(records.keys())}
    ledger["updated_at"] = new_record["recorded_at"]
    path = ledger_path(home, date)
    try:
        atomic_write_text(path, dumps_json(ledger), mode=0o600)
    except OSError as exc:
        raise HubError("写入账本失败：%s" % (exc.strerror or type(exc).__name__)) from None
    return new_record, True


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
def _platform_entry(item: Dict[str, Any], rec: Optional[Dict[str, Any]], *, known: bool = True) -> Dict[str, Any]:
    if rec is None:
        return {
            "platform": item["id"],
            "display_name": item["display_name"],
            "known": known,
            "recorded": False,
            "status": None,
            "status_label": "未记录",
            "message": "",
            "reward_amount": None,
            "reward_unit": None,
            "evidence": "",
            "source": None,
            "recorded_at": None,
            "exit_code": None,
        }
    return {
        "platform": item["id"],
        "display_name": item["display_name"],
        "known": known,
        "recorded": True,
        "status": rec.get("status"),
        "status_label": STATUS_LABELS.get(rec.get("status"), str(rec.get("status"))),
        "message": rec.get("message", ""),
        "reward_amount": rec.get("reward_amount"),
        "reward_unit": rec.get("reward_unit"),
        "evidence": rec.get("evidence", ""),
        "source": rec.get("source", "manual"),
        "recorded_at": rec.get("recorded_at"),
        "exit_code": rec.get("exit_code"),
    }


def _unknown_entry(pid: str, rec: Dict[str, Any]) -> Dict[str, Any]:
    item = {
        "id": pid,
        "display_name": "%s（不在当前目录）" % pid,
        "known": False,
        "source": "ledger",
    }
    return _platform_entry(item, rec, known=False)


def build_report(catalog: Dict[str, Any], config: Dict[str, Any], home: Path, date: str) -> Dict[str, Any]:
    """汇总某日报告：仅 verified 的奖励计入已确认；claimed_unverified 单列。"""
    validate_date(date)
    ledger = load_ledger(home, date)
    records: Dict[str, Any] = ledger["records"]
    known = known_adapters(catalog, config)
    known_ids = [item["id"] for item in known]

    by_status: Dict[str, int] = {s: 0 for s in STATUSES}
    verified_groups: Dict[str, Dict[str, Any]] = {}
    claimed_groups: Dict[str, Dict[str, Any]] = {}
    for pid in sorted(records.keys()):
        rec = records[pid]
        status = rec["status"]
        by_status[status] += 1
        amount = rec.get("reward_amount")
        if amount is None:
            continue
        group = verified_groups if status == "verified" else (claimed_groups if status == "claimed_unverified" else None)
        if group is None:
            continue
        unit = rec.get("reward_unit") or "未标注"
        if unit not in group:
            group[unit] = {"total": Decimal("0"), "platforms": []}
        group[unit]["total"] += Decimal(str(amount))
        group[unit]["platforms"].append(pid)

    def _finalize_groups(groups: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
        out = []
        for unit in sorted(groups.keys(), key=lambda u: (str(u).casefold(), str(u))):
            entry = groups[unit]
            out.append(
                {
                    "unit": unit,
                    "amount": sum_amounts([entry["total"]]),
                    "platforms": sorted(entry["platforms"]),
                }
            )
        return out

    verified_rewards = _finalize_groups(verified_groups)
    claimed_rewards = _finalize_groups(claimed_groups)

    needs_attention: Dict[str, List[str]] = {
        s: sorted(pid for pid in records.keys() if records[pid]["status"] == s) for s in NEEDS_ATTENTION
    }
    needs_attention_count = sum(len(v) for v in needs_attention.values())

    platforms: List[Dict[str, Any]] = []
    seen = set()
    for item in known:
        rec = records.get(item["id"])
        platforms.append(_platform_entry(item, rec))
        seen.add(item["id"])
    unknown_ids = sorted(pid for pid in records.keys() if pid not in seen)
    for pid in unknown_ids:
        platforms.append(_unknown_entry(pid, records[pid]))

    unrecorded = [pid for pid in known_ids if pid not in records]
    known_recorded = sum(1 for pid in known_ids if pid in records)
    summary = {
        "known": len(known_ids),
        "recorded": len(records),
        "known_recorded": known_recorded,
        "unknown_recorded": len(unknown_ids),
        "unrecorded_known": len(unrecorded),
        "needs_attention_count": needs_attention_count,
        "strict_failed": needs_attention_count > 0,
        "by_status": by_status,
    }
    return {
        "schema": SCHEMA_REPORT,
        "date": date,
        "generated_at": utc_now(),
        "summary": summary,
        "verified_rewards": verified_rewards,
        "claimed_rewards": claimed_rewards,
        "needs_attention": needs_attention,
        "platforms": platforms,
        "unrecorded": unrecorded,
    }


def _reward_text(rec: Dict[str, Any]) -> str:
    amount = rec.get("reward_amount")
    if amount is None:
        return "—"
    unit = rec.get("reward_unit") or "未标注"
    return "%s %s" % (format_amount(amount), unit)


def _attention_title(status: str) -> str:
    return {
        "login_required": "需要登录（login_required）",
        "risk_control": "触发风控（risk_control）— 请立即停止自动操作，改为人工处理",
        "error": "出错（error）",
        "claimed_unverified": "声称已完成但未核实（claimed_unverified，不计入已确认）",
    }.get(status, status)


def render_report_markdown(report: Dict[str, Any]) -> str:
    """中文 Markdown 报告（终端展示用）。"""
    summary = report["summary"]
    lines: List[str] = []
    lines.append("# 签到报告 · %s" % report["date"])
    lines.append("")
    lines.append(
        "已知平台 %d 个 · 已记录 %d 个（已知平台 %d / 目录外 %d）· 今日未记录 %d 个 · 需处理 %d 个"
        % (
            summary["known"],
            summary["recorded"],
            summary["known_recorded"],
            summary["unknown_recorded"],
            summary["unrecorded_known"],
            summary["needs_attention_count"],
        )
    )
    lines.append("")

    lines.append("## 状态汇总")
    lines.append("")
    nonzero = [s for s in STATUSES if summary["by_status"].get(s, 0) > 0]
    if nonzero:
        lines.append("| 状态 | 含义 | 数量 |")
        lines.append("| --- | --- | --- |")
        for s in nonzero:
            lines.append("| %s | %s | %d |" % (s, STATUS_LABELS[s], summary["by_status"][s]))
    else:
        lines.append("今日暂无记录。")
    lines.append("")

    lines.append("## 已确认奖励（仅 verified，按单位汇总）")
    lines.append("")
    if report["verified_rewards"]:
        for g in report["verified_rewards"]:
            who = "、".join(md_code(p) for p in g["platforms"])
            lines.append("- **%s %s**：%s" % (format_amount(g["amount"]), display_text(g["unit"]), who))
    else:
        lines.append("暂无已核实的奖励。")
    lines.append("")

    lines.append("## 待核实奖励（claimed_unverified 单列，不计入已确认）")
    lines.append("")
    if report["claimed_rewards"]:
        for g in report["claimed_rewards"]:
            who = "、".join(md_code(p) for p in g["platforms"])
            lines.append("- 声称 %s %s：%s（尚未核实，不计入已确认到账）" % (format_amount(g["amount"]), display_text(g["unit"]), who))
    else:
        lines.append("无。")
    lines.append("")

    by_pid = {p["platform"]: p for p in report["platforms"]}
    lines.append("## 需处理（report --strict 命中即返回 1）")
    lines.append("")
    any_attention = False
    for s in NEEDS_ATTENTION:
        pids = report["needs_attention"].get(s, [])
        if not pids:
            continue
        any_attention = True
        lines.append("### %s" % _attention_title(s))
        for pid in pids:
            p = by_pid.get(pid, {})
            msg = md_cell(p.get("message", ""), 120) or "（无说明）"
            lines.append("- %s：%s" % (md_code(pid), msg))
        lines.append("")
    if not any_attention:
        lines.append("无。")
        lines.append("")

    lines.append("## 全部平台")
    lines.append("")
    lines.append("| 平台 | 名称 | 状态 | 奖励 | 说明 | 证据 | 来源 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for p in report["platforms"]:
        reward = _reward_text(p) if p["recorded"] else "—"
        if p["recorded"]:
            source = SOURCE_LABELS.get(p.get("source"), display_text(p.get("source") or "—", 20))
            status_label = "%s（%s）" % (p["status_label"], p["status"]) if p.get("status") else p["status_label"]
            msg = md_cell(p.get("message", ""), 60) or "—"
            evi = md_cell(p.get("evidence", ""), 50) or "—"
        else:
            source = "—"
            status_label = "未记录"
            msg = "—"
            evi = "—"
        name = md_cell(p.get("display_name", ""), 40)
        lines.append(
            "| %s | %s | %s | %s | %s | %s | %s |"
            % (md_cell(p["platform"], 40), name, md_cell(status_label, 48), md_cell(reward, 30), msg, evi, md_cell(source, 20))
        )
    lines.append("")
    if report["unrecorded"]:
        lines.append("未记录的平台：%s" % "、".join(md_code(p) for p in report["unrecorded"]))
        lines.append("")
    lines.append("> 说明：「verified / 已核实」仅表示记录方（Agent 或手动 record）标注为已核实，本工具不会登录平台独立核验到账，请以平台账单为准。")
    lines.append("> `claimed_unverified` 是声称完成但未核实，不计入已确认奖励；`login_required`、`risk_control`、`error`、`claimed_unverified` 会让 `report --strict` 返回 1。")
    lines.append("> 触发风控（risk_control）时请立即停止自动操作，改为人工处理；本工具不代登录、不绕过验证码或风控。")
    return "\n".join(lines) + "\n"
