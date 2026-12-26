# -*- coding: utf-8 -*-
"""有界扫描本机已安装的 Agent Skill，解析 SKILL.md frontmatter 并与内置目录匹配。

只读：不执行任何上游脚本、不安装任何东西、不修改扫描目录。
只读取各扫描根下一层子目录中的 SKILL.md（有数量/大小上限，不跟随符号链接）。
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .common import (
    DEFAULT_SKILL_ROOTS,
    MAX_DESCRIPTION_LEN,
    MAX_SCAN_ENTRIES,
    MAX_SKILL_DIRS,
    MAX_SKILL_FILE_BYTES,
    SCHEMA_DISCOVER,
    clean_text,
    display_text,
    md_cell,
    md_code,
)

_TOP_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$")
_BLOCK_STYLE_RE = re.compile(r"^[|>][+-]?\d?$")
MAX_UNMATCHED_LISTED = 100


# ---------------------------------------------------------------------------
# 简单、安全的 YAML frontmatter 子集解析（不使用 PyYAML，不执行任何标签）
# ---------------------------------------------------------------------------
def _parse_scalar(raw: str) -> str:
    raw = raw.strip()
    if not raw:
        return ""
    if raw[0] == '"':
        # 找未转义的结束双引号
        i = 1
        while i < len(raw):
            if raw[i] == "\\":
                i += 2
                continue
            if raw[i] == '"':
                token = raw[: i + 1]
                try:
                    import json as _json

                    value = _json.loads(token)
                    if isinstance(value, str):
                        return value
                except ValueError:
                    pass
                return raw[1:i]
            i += 1
        return raw[1:]
    if raw[0] == "'":
        i = 1
        out = []
        while i < len(raw):
            if raw[i] == "'":
                if i + 1 < len(raw) and raw[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out)
            out.append(raw[i])
            i += 1
        return "".join(out)
    # 普通标量：去掉行内注释（空白 + # 起）
    m = re.search(r"\s+#", raw)
    if m:
        raw = raw[: m.start()]
    return raw.strip()


def _parse_block(lines: List[str], start: int, style: str, closing_idx: int) -> Tuple[str, int]:
    collected: List[str] = []
    i = start
    block_indent: Optional[int] = None
    while i < closing_idx:
        line = lines[i]
        if line.strip() == "":
            collected.append("")
            i += 1
            continue
        indent = len(line) - len(line.lstrip(" \t"))
        if indent == 0:
            break
        if block_indent is None:
            block_indent = indent
        if indent >= block_indent:
            collected.append(line[block_indent:])
        else:
            collected.append(line.lstrip())
        i += 1
    while collected and collected[-1] == "":
        collected.pop()
    if style.startswith("|"):
        return "\n".join(collected), i
    # 折叠块 >：单个换行变空格，空行变段落换行
    out: List[str] = []
    for line in collected:
        if line == "":
            out.append("\n")
        else:
            if out and not out[-1].endswith("\n"):
                out.append(" ")
            out.append(line)
    return "".join(out), i


def parse_frontmatter(text: str) -> Optional[Dict[str, str]]:
    """解析 SKILL.md 开头的简单 YAML frontmatter，返回顶层标量字典。

    支持：plain / 单引号 / 双引号标量、`|` 与 `>` 块标量（含 - 选项）。
    不支持也不执行：锚点/别名/自定义标签/嵌套对象（嵌套内容被忽略）。
    没有合法 frontmatter（未以 --- 开头或没有结束分隔线）返回 None。
    """
    if not isinstance(text, str):
        return None
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        return None
    closing_idx: Optional[int] = None
    for i in range(1, len(lines)):
        stripped = lines[i].strip()
        if stripped in ("---", "...") and not lines[i][:1] in (" ", "\t"):
            closing_idx = i
            break
    if closing_idx is None:
        return None
    data: Dict[str, str] = {}
    i = 1
    while i < closing_idx:
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[:1] in (" ", "\t"):
            i += 1
            continue
        m = _TOP_KEY_RE.match(line)
        if not m:
            i += 1
            continue
        key, rest = m.group(1), m.group(2).strip()
        if _BLOCK_STYLE_RE.match(rest):
            value, i = _parse_block(lines, i + 1, rest, closing_idx)
            data[key] = value
            continue
        data[key] = _parse_scalar(rest)
        i += 1
    return data


def read_skill_metadata(skill_md: Path) -> Optional[Dict[str, str]]:
    """有界读取一个 SKILL.md 的 frontmatter；任何读取/解析失败返回 None。"""
    path = Path(skill_md)
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return None
        with open(path, "rb") as fh:
            raw = fh.read(MAX_SKILL_FILE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_SKILL_FILE_BYTES:
        raw = raw[:MAX_SKILL_FILE_BYTES]
    text = raw.decode("utf-8-sig", errors="replace")
    return parse_frontmatter(text)


# ---------------------------------------------------------------------------
# 扫描根目录解析
# ---------------------------------------------------------------------------
def default_skill_roots(environ: Optional[Dict[str, str]] = None) -> List[Path]:
    env = os.environ if environ is None else environ
    expanded = [os.path.expanduser(p) for p in DEFAULT_SKILL_ROOTS]
    return [Path(p) for p in expanded]


def resolve_skill_roots(
    cli_roots: Optional[Iterable[str]] = None,
    environ: Optional[Dict[str, str]] = None,
) -> List[Path]:
    """--root（可重复）优先；否则 env CHECKIN_HUB_SKILL_ROOTS（os.pathsep 分隔）；否则默认根。"""
    env = os.environ if environ is None else environ
    raw_list: List[str] = []
    if cli_roots:
        raw_list = [str(r) for r in cli_roots]
    elif str(env.get("CHECKIN_HUB_SKILL_ROOTS", "")).strip():
        raw_list = [part for part in str(env["CHECKIN_HUB_SKILL_ROOTS"]).split(os.pathsep) if part.strip()]
    else:
        raw_list = list(DEFAULT_SKILL_ROOTS)
    roots: List[Path] = []
    seen = set()
    for raw in raw_list:
        raw = raw.strip()
        if not raw:
            continue
        p = Path(raw).expanduser()
        key = str(p).casefold() if os.name == "nt" else str(p)
        if key in seen:
            continue
        seen.add(key)
        roots.append(p)
    return roots


# ---------------------------------------------------------------------------
# 有界扫描
# ---------------------------------------------------------------------------
def scan_roots(roots: Iterable[Path]) -> Dict[str, Any]:
    """扫描若干 skills 根目录（每个根只看一层子目录里的 SKILL.md）。"""
    skills: List[Dict[str, Any]] = []
    notes: List[str] = []
    root_stats: List[Dict[str, Any]] = []
    for root in roots:
        root = Path(root)
        stat_entry: Dict[str, Any] = {
            "path": str(root),
            "exists": False,
            "is_dir": False,
            "entries_seen": 0,
            "skill_dirs": 0,
            "skills_parsed": 0,
            "truncated": False,
        }
        root_stats.append(stat_entry)
        try:
            if not root.exists():
                continue
            stat_entry["exists"] = True
            if not root.is_dir():
                notes.append("扫描根不是目录，已跳过：%s" % display_text(root, 160))
                continue
            stat_entry["is_dir"] = True
            with os.scandir(root) as it:
                entries = []
                for idx, entry in enumerate(it):
                    if idx >= MAX_SCAN_ENTRIES:
                        stat_entry["truncated"] = True
                        notes.append("扫描根条目超过上限 %d，已截断：%s" % (MAX_SCAN_ENTRIES, display_text(root, 160)))
                        break
                    entries.append(entry)
        except OSError as exc:
            notes.append("无法扫描根目录（%s）：%s" % (exc.strerror or type(exc).__name__, display_text(root, 160)))
            continue
        entries.sort(key=lambda e: (e.name.casefold(), e.name))
        for entry in entries:
            stat_entry["entries_seen"] += 1
            try:
                if entry.is_symlink():
                    continue
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if stat_entry["skill_dirs"] >= MAX_SKILL_DIRS:
                stat_entry["truncated"] = True
                notes.append("扫描根的子目录超过上限 %d，已截断：%s" % (MAX_SKILL_DIRS, display_text(root, 160)))
                break
            stat_entry["skill_dirs"] += 1
            skill_md = Path(entry.path) / "SKILL.md"
            try:
                if skill_md.is_symlink():
                    continue
            except OSError:
                continue
            if not skill_md.is_file():
                continue
            fm = read_skill_metadata(skill_md)
            if fm is None:
                notes.append("跳过无法解析 frontmatter 的 SKILL.md：%s" % display_text(skill_md, 160))
                continue
            name = clean_text(fm.get("name", ""), field="name", max_len=120, truncate=True, allow_newlines=False)
            desc_raw = fm.get("description", "")
            desc = clean_text(desc_raw, field="description", max_len=MAX_DESCRIPTION_LEN, truncate=True, allow_newlines=True)
            skills.append(
                {
                    "name": name,
                    "description": desc,
                    "path": str(skill_md),
                    "directory_name": entry.name,
                    "root": str(root),
                }
            )
            stat_entry["skills_parsed"] += 1
    return {"skills": skills, "notes": notes, "root_stats": root_stats}


def match_adapter(skill: Dict[str, Any], adapter: Dict[str, Any]) -> Optional[str]:
    """把已解析的 skill 与目录适配器的 skill_names/aliases 匹配；返回匹配方式或 None。"""
    fm = str(skill.get("name", "")).strip().casefold()
    dn = str(skill.get("directory_name", "")).strip().casefold()
    skill_names = {str(s).strip().casefold() for s in adapter.get("skill_names", [])}
    aliases = {str(a).strip().casefold() for a in adapter.get("aliases", [])}
    if fm:
        if fm in skill_names:
            return "frontmatter.name"
        if fm in aliases:
            return "frontmatter.alias"
    if dn:
        if dn in skill_names:
            return "directory.name"
        if dn in aliases:
            return "directory.alias"
    return None


def discover(
    catalog: Dict[str, Any],
    config: Dict[str, Any],
    roots: Iterable[Path],
) -> Dict[str, Any]:
    """扫描 + 匹配，返回可 JSON 序列化的发现结果（含 enabled 状态，但不修改配置）。"""
    roots = list(roots)
    scan = scan_roots(roots)
    enabled = set(config.get("enabled", []))
    hits: Dict[str, Dict[str, Any]] = {}
    unmatched: List[Dict[str, Any]] = []
    for skill in scan["skills"]:
        matched = False
        for adapter in catalog["adapters"]:
            if adapter.get("adapter_mode") != "agent-skill":
                continue
            how = match_adapter(skill, adapter)
            if how is None:
                continue
            matched = True
            aid = adapter["id"]
            if aid not in hits:
                hits[aid] = {"skill": skill, "matched_by": how, "other_paths": []}
            else:
                other = skill["path"]
                if other != hits[aid]["skill"]["path"] and other not in hits[aid]["other_paths"]:
                    hits[aid]["other_paths"].append(other)
            break
        if not matched:
            unmatched.append(
                {
                    "name": skill["name"],
                    "directory_name": skill["directory_name"],
                    "path": skill["path"],
                    "root": skill["root"],
                }
            )
    unmatched.sort(key=lambda u: (u["directory_name"].casefold(), u["path"]))
    detected: List[Dict[str, Any]] = []
    for adapter in catalog["adapters"]:
        aid = adapter["id"]
        if aid not in hits:
            continue
        h = hits[aid]
        s = h["skill"]
        detected.append(
            {
                "id": aid,
                "display_name": adapter["display_name"],
                "platform": adapter["platform"],
                "skill_name": s["name"],
                "directory_name": s["directory_name"],
                "description": s["description"],
                "path": s["path"],
                "root": s["root"],
                "matched_by": h["matched_by"],
                "other_paths": h["other_paths"],
                "enabled": aid in enabled,
            }
        )
    return {
        "schema": SCHEMA_DISCOVER,
        "roots": scan["root_stats"],
        "detected": detected,
        "unmatched_count": len(unmatched),
        "unmatched": unmatched[:MAX_UNMATCHED_LISTED],
        "notes": scan["notes"],
        "summary": {
            "roots_scanned": len(roots),
            "skills_found": len(scan["skills"]),
            "detected_adapters": len(detected),
            "detected_enabled": sum(1 for d in detected if d["enabled"]),
            "unmatched_skills": len(unmatched),
        },
        "notice": "discover 只读扫描，不会自动启用或安装任何 Skill；启用前请先向用户确认。",
    }


def render_discover_markdown(result: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# 已安装 Skill 扫描结果")
    lines.append("")
    summary = result["summary"]
    lines.append(
        "扫描根 %d 个，解析 SKILL.md %d 个；匹配到内置目录适配器 %d 个（其中已启用 %d 个）；未匹配 %d 个。"
        % (
            summary["roots_scanned"],
            summary["skills_found"],
            summary["detected_adapters"],
            summary["detected_enabled"],
            summary["unmatched_skills"],
        )
    )
    lines.append("")
    lines.append("## 扫描根")
    for r in result["roots"]:
        state = "已解析" if r["skills_parsed"] else ("空/无 SKILL.md" if r["is_dir"] else ("不存在" if not r["exists"] else "非目录"))
        extra = "（已截断）" if r["truncated"] else ""
        lines.append("- %s — %s%s" % (md_code(r["path"]), state, extra))
    lines.append("")
    if result["detected"]:
        lines.append("## 检测到的内置目录适配器")
        lines.append("")
        lines.append("| id | 平台 | 已安装 Skill | 来源 | 匹配方式 | 已启用 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for d in result["detected"]:
            lines.append(
                "| %s | %s | %s | %s | %s | %s |"
                % (
                    md_cell(d["id"], 40),
                    md_cell(d["platform"], 20),
                    md_cell(d["skill_name"] or d["directory_name"], 40),
                    md_code(d["path"]),
                    md_cell(d["matched_by"], 24),
                    "是" if d["enabled"] else "否",
                )
            )
        lines.append("")
        lines.append("启用前请先向用户确认；本命令不会自动启用。确认后可运行：`enable <id>`。")
    else:
        lines.append("没有检测到与内置目录匹配的已安装 Skill。")
    if result["unmatched"]:
        lines.append("")
        lines.append("## 未匹配内置目录的 Skill（%d 个，最多列出 100 个）" % result["unmatched_count"])
        for u in result["unmatched"]:
            lines.append("- %s — %s" % (md_cell(u["name"] or u["directory_name"], 60), md_code(u["path"])))
    if result["notes"]:
        lines.append("")
        lines.append("## 扫描备注")
        for note in result["notes"][:30]:
            lines.append("- " + display_text(note, 200))
    lines.append("")
    lines.append("> " + result["notice"])
    return "\n".join(lines) + "\n"
