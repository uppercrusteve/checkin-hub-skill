# -*- coding: utf-8 -*-
"""确定性计划（plan）与命令适配器隔离执行（run）。

安全要点：
- run 只执行 config.enabled 中且 mode=command 的适配器；绝不执行 agent-skill 类型；
- command 必须是 argv 数组，subprocess 始终 shell=False，绝不拼接 shell 字符串；
- 子进程只拿到最小环境变量白名单（PATH + Windows 必需的 SystemRoot/ComSpec/TEMP/TMP + adapter.env_allow）；
- 子进程 stdout 必须是 JSON 对象且 status 合法；
- 非零退出/超时/坏 JSON/非法字段/疑似凭据 一律记为 error，绝不持久化原始 stdout/stderr。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from .catalog import known_adapters, resolve_cwd
from .common import (
    DEFAULT_TIMEOUT_SECONDS,
    InputError,
    SCHEMA_PLAN,
    SCHEMA_RUN,
    STATUSES,
    STATUS_LABELS,
    display_text,
    md_cell,
    md_code,
    validate_date,
    validate_reward_pair,
    clean_text,
    detect_secret_kind,
)
from .ledger import write_record

WINDOWS_ESSENTIAL_ENV = ("SystemRoot", "ComSpec", "TEMP", "TMP")


# ---------------------------------------------------------------------------
# 计划
# ---------------------------------------------------------------------------
def build_plan(
    catalog: Dict[str, Any],
    config: Dict[str, Any],
    discovery: Dict[str, Any],
    home: Path,
) -> Dict[str, Any]:
    enabled = set(config["enabled"])
    detected = {d["id"]: d for d in discovery.get("detected", [])}
    items: List[Dict[str, Any]] = []
    for item in known_adapters(catalog, config):
        aid = item["id"]
        is_enabled = aid in enabled
        entry: Dict[str, Any] = {
            "id": aid,
            "platform": item["platform"],
            "display_name": item["display_name"],
            "mode": item["mode"],
            "source": item["source"],
            "tier": item["tier"],
            "enabled": is_enabled,
            "ready": False,
            "ready_label": "disabled",
            "state": "disabled",
            "reason": "",
            "skill_path": None,
            "matched_by": None,
        }
        if item["mode"] == "agent-skill":
            det = detected.get(aid)
            if det:
                entry["skill_path"] = det["path"]
                entry["matched_by"] = det["matched_by"]
            if not is_enabled:
                entry["reason"] = (
                    "未启用（已检测到已安装 Skill；需用户确认后 enable）" if det else "未启用（未检测到已安装 Skill；需用户确认后 enable）"
                )
            elif det:
                entry["ready"] = True
                entry["ready_label"] = "agent-skill ready"
                entry["state"] = "agent_skill_ready"
                entry["reason"] = "已安装：由 Agent 阅读该 SKILL.md，并用现有已登录的可见浏览器会话执行（run 不执行此类型）"
            else:
                entry["ready_label"] = "missing"
                entry["state"] = "missing"
                entry["reason"] = "已启用但未发现已安装的 Skill；本工具不会自动安装第三方 Skill，请用户自行安装到扫描根或 disable"
        else:
            spec = item.get("spec")
            if not is_enabled:
                entry["reason"] = "未启用（自定义命令适配器；需用户确认后 enable 才会被 run 执行）"
                if spec is not None:
                    entry["command"] = list(spec["command"])
                    entry["timeout_seconds"] = spec["timeout_seconds"]
            elif spec is None:
                entry["ready_label"] = "missing"
                entry["state"] = "missing"
                entry["reason"] = "目录声明为 command，但未在 config.adapters 中配置命令（内置目录不随附可执行代码）"
            else:
                entry["ready"] = True
                entry["ready_label"] = "command ready"
                entry["state"] = "command_ready"
                entry["reason"] = "由 run 以 argv 数组直接执行（不经 shell；最小环境白名单）"
                entry["command"] = list(spec["command"])
                entry["timeout_seconds"] = spec["timeout_seconds"]
        items.append(entry)

    counts = {
        "total": len(items),
        "enabled": sum(1 for i in items if i["enabled"]),
        "disabled": sum(1 for i in items if not i["enabled"]),
        "ready": sum(1 for i in items if i["ready"]),
        "missing": sum(1 for i in items if i["ready_label"] == "missing"),
        "agent_skill_ready": sum(1 for i in items if i["ready_label"] == "agent-skill ready"),
        "command_ready": sum(1 for i in items if i["ready_label"] == "command ready"),
    }
    return {
        "schema": SCHEMA_PLAN,
        "home": str(home),
        "scan_roots": [r["path"] for r in discovery.get("roots", [])],
        "summary": counts,
        "items": items,
        "notice": "本工具不会自动安装或启用任何适配器。agent-skill ready 由 Agent 在用户可见的已登录浏览器中执行；run 只执行 command ready 的适配器。",
    }


def render_plan_markdown(plan: Dict[str, Any]) -> str:
    s = plan["summary"]
    lines: List[str] = []
    lines.append("# 签到计划")
    lines.append("")
    lines.append(
        "共 %d 个适配器：已启用 %d，就绪 %d（command ready %d / agent-skill ready %d），缺失 %d，未启用 %d。"
        % (s["total"], s["enabled"], s["ready"], s["command_ready"], s["agent_skill_ready"], s["missing"], s["disabled"])
    )
    lines.append("")
    lines.append("home：%s" % md_code(plan["home"]))
    lines.append("")

    def _render_group(label: str, title: str, note: str) -> None:
        group = [i for i in plan["items"] if i["ready_label"] == label]
        if not group:
            return
        lines.append("## %s（%d）" % (title, len(group)))
        if note:
            lines.append(note)
        for i in group:
            lines.append("- %s — %s（%s；%s）：%s" % (md_code(i["id"]), display_text(i["display_name"], 40), md_cell(i["mode"], 16), md_cell(i["tier"], 16), i["reason"]))
            if i.get("skill_path"):
                lines.append("  - 已安装 SKILL.md：%s（匹配方式：%s）" % (md_code(i["skill_path"]), md_cell(i["matched_by"], 24)))
            if i.get("command"):
                lines.append("  - argv：%s；超时 %ss" % (md_code(display_text(json.dumps(i["command"], ensure_ascii=False), 160)), i.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)))
        lines.append("")

    _render_group("command ready", "可直接执行 · command ready", "由 `run` 以 argv 数组直接执行（不经 shell）。")
    _render_group("agent-skill ready", "由 Agent 执行 · agent-skill ready", "`run` 不会执行这一类；Agent 必须阅读已安装的 SKILL.md，并在用户可见的已登录浏览器会话中按用户确认的范围执行。")
    _render_group("missing", "缺失 · missing", "已启用但当前不可执行。")
    _render_group("disabled", "未启用 · disabled", "未启用的适配器不会出现在 `run` 的选中集合中；启用前请先向用户确认。")
    lines.append("> " + plan["notice"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 子进程环境白名单
# ---------------------------------------------------------------------------
def build_child_env(
    env_allow: Iterable[str],
    parent: Optional[Dict[str, str]] = None,
    os_name: Optional[str] = None,
) -> Dict[str, str]:
    """构造最小子进程环境：只含 PATH（+ Windows 必需的 SystemRoot/ComSpec/TEMP/TMP）与 env_allow。

    绝不传入其余父进程环境变量（包括 CHECKIN_HUB_HOME、GitHub Token、代理、云凭据等），
    除非用户显式把变量名写进该适配器的 env_allow。
    """
    source = os.environ if parent is None else parent
    platform = os.name if os_name is None else os_name
    env: Dict[str, str] = {}
    if platform == "nt":
        upper = {str(k).upper(): v for k, v in source.items() if isinstance(v, str)}
        for key in ("PATH",) + WINDOWS_ESSENTIAL_ENV:
            if key.upper() in upper:
                env[key] = upper[key.upper()]
        seen = {k.upper() for k in env}
        for name in env_allow:
            if name.upper() in upper and name.upper() not in seen:
                env[name] = upper[name.upper()]
                seen.add(name.upper())
        return env
    if isinstance(source.get("PATH"), str):
        env["PATH"] = source["PATH"]
    for name in env_allow:
        if name not in env and name in source and isinstance(source[name], str):
            env[name] = source[name]
    return env


# ---------------------------------------------------------------------------
# 命令 stdout 解析
# ---------------------------------------------------------------------------
class ResultRejected(Exception):
    """命令 stdout 不符合协议；reason 为安全摘要（不含原始输出）。"""


def decode_output(raw: bytes) -> str:
    """解码子进程 stdout：优先 UTF-8(可带 BOM)，失败时尝试 GB18030，最后替换非法字节。"""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_command_stdout(raw: bytes) -> Dict[str, Any]:
    """校验命令 stdout JSON：{status, message?, reward_amount?, reward_unit?, evidence?}。

    任何不符合协议的输出抛 ResultRejected；绝不把原始文本放进异常消息。
    """
    text = decode_output(raw)
    if not text.strip():
        raise ResultRejected("命令 stdout 为空，期望 JSON 对象")
    try:
        data = json.loads(text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError("non-finite constant")))
    except ValueError:
        raise ResultRejected("命令 stdout 不是有效 JSON（未保存原文）") from None
    if not isinstance(data, dict):
        raise ResultRejected("命令 stdout 的 JSON 顶层必须是对象")
    status = data.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        raise ResultRejected("命令输出缺少合法 status（允许值：%s）" % ", ".join(STATUSES))

    message_raw = data.get("message", "")
    if message_raw is None:
        message_raw = ""
    if not isinstance(message_raw, str):
        raise ResultRejected("命令输出字段 message 必须是字符串")
    try:
        message = clean_text(message_raw, field="message", max_len=500, truncate=True, allow_newlines=True)
    except InputError:
        raise ResultRejected("命令输出字段 message 无法以 UTF-8 保存") from None

    evidence_raw = data.get("evidence", "")
    if evidence_raw is None:
        evidence_raw = ""
    if not isinstance(evidence_raw, str):
        raise ResultRejected("命令输出字段 evidence 必须是字符串（不支持对象或数组）")
    try:
        evidence = clean_text(evidence_raw, field="evidence", max_len=1000, truncate=True, allow_newlines=True)
    except InputError:
        raise ResultRejected("命令输出字段 evidence 无法以 UTF-8 保存") from None

    for field_name, value in (("message", message), ("evidence", evidence)):
        kind = detect_secret_kind(value)
        if kind:
            raise ResultRejected("命令输出 %s 疑似包含凭据（%s），已拒收（未保存原文）" % (field_name, kind))

    amount_raw = data.get("reward_amount")
    unit_raw = data.get("reward_unit")
    if amount_raw is not None and isinstance(amount_raw, str):
        raise ResultRejected("命令输出字段 reward_amount 必须是数值（不能是字符串）")
    try:
        amount, unit = validate_reward_pair(amount_raw, unit_raw)
    except InputError as exc:
        raise ResultRejected("命令输出奖励字段无效：%s" % exc) from None

    return {
        "status": status,
        "message": message,
        "reward_amount": amount,
        "reward_unit": unit,
        "evidence": evidence,
    }


# ---------------------------------------------------------------------------
# 执行单个命令适配器
# ---------------------------------------------------------------------------
def _error_result(message: str, exit_code: Optional[int]) -> Dict[str, Any]:
    return {
        "status": "error",
        "message": message,
        "reward_amount": None,
        "reward_unit": None,
        "evidence": "",
        "exit_code": exit_code,
    }


def _kill_process_tree(proc: "subprocess.Popen[bytes]") -> None:
    """尽力终止子进程（POSIX 杀进程组；Windows 用 taskkill /T 后 kill 兜底）。"""
    try:
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                proc.kill()
            except OSError:
                pass
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    proc.kill()
                except OSError:
                    pass
    except Exception:
        pass


def run_one_command(
    spec: Dict[str, Any],
    home: Path,
    *,
    parent_env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """执行一个已校验的 command 适配器，返回可直接写入账本的字段（永不抛出命令输出内容）。"""
    home = Path(home)
    cwd = resolve_cwd(home, spec.get("cwd"))
    if cwd is not None and not cwd.is_dir():
        return _error_result("工作目录不存在或不是目录（adapter.cwd 必须指向 home 下已存在的目录）", None)
    env = build_child_env(spec.get("env_allow", []), parent=parent_env)
    argv = list(spec["command"])
    timeout = int(spec.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    popen_kwargs: Dict[str, Any] = {
        "shell": False,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
        "cwd": str(cwd) if cwd is not None else None,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
    except FileNotFoundError:
        return _error_result("无法启动命令：找不到可执行文件（请检查 command[0] 是否为绝对路径或 PATH 中的程序）", None)
    except PermissionError:
        return _error_result("无法启动命令：没有执行权限", None)
    except OSError as exc:
        return _error_result("无法启动命令（%s）" % (exc.strerror or type(exc).__name__), None)

    try:
        stdout_bytes, _stderr_bytes = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        return _error_result("命令执行超时（%d 秒），已终止；原始输出未保存" % timeout, None)

    rc = proc.returncode
    if rc != 0:
        # 不保存、不返回 stdout/stderr 的任何内容
        return _error_result("命令以非零退出码 %s 结束；原始输出未保存" % rc, rc)
    try:
        parsed = parse_command_stdout(stdout_bytes)
    except ResultRejected as exc:
        return _error_result(str(exc), 0)
    except Exception as exc:  # 防御：任何意外都只记录类型
        return _error_result("解析命令输出时发生内部错误（%s）；原始输出未保存" % type(exc).__name__, 0)
    return {
        "status": parsed["status"],
        "message": parsed["message"],
        "reward_amount": parsed["reward_amount"],
        "reward_unit": parsed["reward_unit"],
        "evidence": parsed["evidence"],
        "exit_code": 0,
    }


# ---------------------------------------------------------------------------
# run 编排
# ---------------------------------------------------------------------------
def run_commands(
    catalog: Dict[str, Any],
    config: Dict[str, Any],
    home: Path,
    date: str,
    *,
    only: Optional[Iterable[str]] = None,
    parent_env: Optional[Dict[str, str]] = None,
    runner: Callable[..., Dict[str, Any]] = run_one_command,
) -> Dict[str, Any]:
    """只执行 enabled 且 mode=command 的适配器（可被 only 收窄），结果逐个写入账本。"""
    validate_date(date)
    home = Path(home)
    known = known_adapters(catalog, config)
    known_by_id = {item["id"]: item for item in known}
    only_set: Optional[set] = None
    if only is not None:
        only_list = list(only)
        if not only_list:
            raise InputError("--only 不能为空")
        for oid in only_list:
            if oid not in known_by_id:
                raise InputError("--only 引用了未知适配器 id：%s" % oid)
        only_set = set(only_list)

    enabled = set(config["enabled"])
    selected: List[Dict[str, Any]] = []
    not_enabled: List[str] = []
    excluded_by_only: List[str] = []
    for item in known:
        aid = item["id"]
        if aid not in enabled:
            not_enabled.append(aid)
            continue
        if only_set is not None and aid not in only_set:
            excluded_by_only.append(aid)
            continue
        selected.append(item)

    executed: List[Dict[str, Any]] = []
    agent_pending: List[Dict[str, Any]] = []
    for item in selected:
        aid = item["id"]
        if item["mode"] != "command":
            # agent-skill 永远不在这里执行；交给 Agent 阅读已安装 SKILL.md 后自行处理并 record
            agent_pending.append(
                {
                    "id": aid,
                    "display_name": item["display_name"],
                    "reason": "agent-skill 类型：run 不执行；由 Agent 阅读已安装 SKILL.md 并在已登录浏览器中执行后 record",
                }
            )
            continue
        spec = item.get("spec")
        if spec is None:
            result = _error_result("缺少命令配置（内置目录不随附可执行代码）", None)
        else:
            try:
                result = runner(spec, home, parent_env=parent_env)
            except Exception as exc:
                result = _error_result("执行适配器时发生内部错误（%s）" % type(exc).__name__, None)
        try:
            record, changed = write_record(
                home,
                date,
                platform=aid,
                status=result["status"],
                message=result.get("message", ""),
                reward_amount=result.get("reward_amount"),
                reward_unit=result.get("reward_unit"),
                evidence=result.get("evidence", ""),
                source="command",
                exit_code=result.get("exit_code"),
            )
        except InputError as exc:
            # 命令返回的字段在账本层被拒（例如疑似凭据）：记录为安全 error，不保存原值
            record, changed = write_record(
                home,
                date,
                platform=aid,
                status="error",
                message="命令输出被账本校验拒收：%s" % exc,
                evidence="",
                source="command",
                exit_code=result.get("exit_code"),
            )
        executed.append(
            {
                "id": aid,
                "platform": item["platform"],
                "display_name": item["display_name"],
                "status": record["status"],
                "status_label": STATUS_LABELS.get(record["status"], record["status"]),
                "message": record.get("message", ""),
                "reward_amount": record.get("reward_amount"),
                "reward_unit": record.get("reward_unit"),
                "evidence": record.get("evidence", ""),
                "exit_code": result.get("exit_code"),
                "changed": changed,
            }
        )

    counts = {
        "executed": len(executed),
        "error_like": sum(1 for e in executed if e["status"] in ("error", "risk_control", "login_required")),
        "agent_pending": len(agent_pending),
        "not_enabled": len(not_enabled),
        "excluded_by_only": len(excluded_by_only),
    }
    return {
        "schema": SCHEMA_RUN,
        "date": date,
        "home": str(home),
        "counts": counts,
        "executed": executed,
        "agent_pending": agent_pending,
        "not_enabled": not_enabled,
        "excluded_by_only": excluded_by_only,
        "notice": "run 只执行 enabled 且 mode=command 的适配器；agent-skill 类型需要 Agent 在用户可见的已登录浏览器中执行并逐条 record；原始 stdout/stderr 不落盘。",
    }


def render_run_markdown(summary: Dict[str, Any]) -> str:
    c = summary["counts"]
    lines: List[str] = []
    lines.append("# 命令适配器执行结果 · %s" % summary["date"])
    lines.append("")
    lines.append(
        "已执行 %d 个命令适配器（其中 error/login_required/risk_control 共 %d 个）；待 Agent 执行的 agent-skill %d 个；未启用 %d 个；被 --only 排除 %d 个。"
        % (c["executed"], c["error_like"], c["agent_pending"], c["not_enabled"], c["excluded_by_only"])
    )
    lines.append("")
    if summary["executed"]:
        lines.append("## 已执行并写入账本")
        for e in summary["executed"]:
            reward = "—"
            if e.get("reward_amount") is not None:
                reward = "%s %s" % (display_text(e["reward_amount"], 30), display_text(e.get("reward_unit") or "", 20))
            msg = display_text(e.get("message", ""), 160) or "—"
            lines.append(
                "- %s — %s（%s）· 奖励：%s · 退出码：%s · %s"
                % (
                    md_code(e["id"]),
                    md_cell(e["status_label"], 30),
                    md_cell(e["status"], 26),
                    md_cell(reward, 30),
                    "—" if e.get("exit_code") is None else e["exit_code"],
                    msg,
                )
            )
        lines.append("")
    else:
        lines.append("没有已启用且在本次选择范围内的 command 适配器可执行。")
        lines.append("")
    if summary["agent_pending"]:
        lines.append("## 待 Agent 执行（run 不会执行 agent-skill）")
        for a in summary["agent_pending"]:
            lines.append(
                "- %s — %s：%s。请先用 `discover` / `plan` 查看已安装路径，阅读其 SKILL.md 后在现有已登录的可见浏览器中执行，"
                "再对每个平台调用 `record --platform %s --status ...`。" % (md_code(a["id"]), display_text(a["display_name"], 40), a["reason"], a["id"])
            )
        lines.append("")
    if summary["not_enabled"]:
        lines.append("未启用（不会执行）：%s" % "、".join(md_code(p) for p in summary["not_enabled"]))
        lines.append("")
    if summary["excluded_by_only"]:
        lines.append("已启用但被 --only 排除：%s" % "、".join(md_code(p) for p in summary["excluded_by_only"]))
        lines.append("")
    lines.append("查看汇总：`report --date %s`（加 `--strict` 在存在 login_required / risk_control / error / claimed_unverified 时返回 1）。" % summary["date"])
    lines.append("")
    lines.append("> " + summary["notice"])
    return "\n".join(lines) + "\n"
