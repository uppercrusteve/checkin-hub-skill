# -*- coding: utf-8 -*-
"""内置目录、home 解析、config.json 校验与读写。"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import (
    CatalogError,
    ConfigError,
    DEFAULT_TIMEOUT_SECONDS,
    ENV_NAME_RE,
    ID_RE,
    InputError,
    MAX_TIMEOUT_SECONDS,
    SCHEMA_CONFIG,
    HubError,
    atomic_write_text,
    clean_text,
    dumps_json,
    read_json_file,
    utc_now,
    validate_date,
)

#: 仓库根目录（scripts/checkin_hub_lib/catalog.py → 上两级）
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CATALOG_PATH = REPO_ROOT / "adapters" / "catalog.json"

CATALOG_SCHEMA = "checkin-hub.catalog/v1"
ADAPTER_MODES = ("agent-skill", "command")
TIERS = ("recommended", "optional", "experimental")

REQUIRED_ADAPTER_FIELDS = (
    "id",
    "platform",
    "display_name",
    "adapter_mode",
    "skill_names",
    "aliases",
    "upstream_repo",
    "upstream_url",
    "license",
    "tier",
    "auth",
    "mechanism",
    "verification",
    "risk_notes",
    "reuse_note",
    "last_reviewed",
)

CONFIG_TOP_KEYS = {"schema", "enabled", "adapters"}
CONFIG_ADAPTER_KEYS = {
    "display_name",
    "platform",
    "description",
    "mode",
    "command",
    "timeout_seconds",
    "env_allow",
    "cwd",
}


# ---------------------------------------------------------------------------
# home 与目录
# ---------------------------------------------------------------------------
def resolve_home(cli_home: Optional[str] = None, environ: Optional[Dict[str, str]] = None) -> Path:
    """home 优先级：--home > env CHECKIN_HUB_HOME > ~/.checkin-hub。"""
    env = os.environ if environ is None else environ
    if cli_home is not None and str(cli_home).strip() != "":
        raw = str(cli_home).strip()
    elif env.get("CHECKIN_HUB_HOME", "").strip():
        raw = env["CHECKIN_HUB_HOME"].strip()
    else:
        raw = "~/.checkin-hub"
    home = Path(raw).expanduser()
    # 只做词法解析，不在读命令时创建目录
    return home


def ensure_home_dir(home: Path) -> Path:
    """确保 home 是目录（写入前调用）；若已存在但不是目录则报错。"""
    home = Path(home)
    if home.exists() and not home.is_dir():
        raise ConfigError("CHECKIN_HUB_HOME 指向的路径不是目录：%s" % home)
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError("无法创建 home 目录（%s）：%s" % (home, exc.strerror or type(exc).__name__)) from None
    return home


# ---------------------------------------------------------------------------
# 内置目录
# ---------------------------------------------------------------------------
def _require_str(obj: Dict[str, Any], key: str, where: str) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CatalogError("%s 字段 %s 必须是非空字符串" % (where, key))
    return value.strip()


def _require_str_list(obj: Dict[str, Any], key: str, where: str, allow_empty: bool = False) -> List[str]:
    value = obj.get(key)
    if not isinstance(value, list):
        raise CatalogError("%s 字段 %s 必须是字符串数组" % (where, key))
    if not allow_empty and not value:
        raise CatalogError("%s 字段 %s 不能为空数组" % (where, key))
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise CatalogError("%s 字段 %s 的每一项都必须是非空字符串" % (where, key))
        out.append(item.strip())
    return out


def validate_catalog(data: Any) -> Dict[str, Any]:
    """校验内置目录结构；任何字段缺失/类型错误都抛出 CatalogError。"""
    if not isinstance(data, dict):
        raise CatalogError("adapters/catalog.json 顶层必须是 JSON 对象")
    if data.get("schema") != CATALOG_SCHEMA:
        raise CatalogError("adapters/catalog.json 的 schema 必须是 %s" % CATALOG_SCHEMA)
    validate_date(data.get("snapshot_date"), field="catalog.snapshot_date")
    adapters = data.get("adapters")
    if not isinstance(adapters, list) or not adapters:
        raise CatalogError("adapters/catalog.json 的 adapters 必须是非空数组")
    seen = set()
    for idx, adapter in enumerate(adapters):
        where = "adapters[%d]" % idx
        if not isinstance(adapter, dict):
            raise CatalogError("%s 必须是对象" % where)
        for key in REQUIRED_ADAPTER_FIELDS:
            if key not in adapter:
                raise CatalogError("%s 缺少必需字段 %s" % (where, key))
        aid = _require_str(adapter, "id", where)
        if not ID_RE.match(aid):
            raise CatalogError("%s 的 id 非法（只允许小写字母、数字、-、_）：%r" % (where, aid))
        if aid in seen:
            raise CatalogError("adapters/catalog.json 中 id 重复：%s" % aid)
        seen.add(aid)
        where = "适配器 %s" % aid
        for key in (
            "platform",
            "display_name",
            "adapter_mode",
            "upstream_repo",
            "upstream_url",
            "license",
            "tier",
            "auth",
            "mechanism",
            "verification",
            "risk_notes",
            "reuse_note",
        ):
            _require_str(adapter, key, where)
        if adapter["adapter_mode"] not in ADAPTER_MODES:
            raise CatalogError("%s 的 adapter_mode 必须是 %s 之一" % (where, "/".join(ADAPTER_MODES)))
        # command 适配器（上游不是标准 SKILL.md 包）可以为空 skill_names；agent-skill 必须有可匹配的名字
        _require_str_list(adapter, "skill_names", where, allow_empty=(adapter["adapter_mode"] == "command"))
        _require_str_list(adapter, "aliases", where, allow_empty=True)
        if adapter["tier"] not in TIERS:
            raise CatalogError("%s 的 tier 必须是 %s 之一" % (where, "/".join(TIERS)))
        if not str(adapter["upstream_url"]).startswith("https://github.com/"):
            raise CatalogError("%s 的 upstream_url 必须是 https://github.com/ 链接" % where)
        validate_date(adapter["last_reviewed"], field="%s.last_reviewed" % where)
        if "upstream_stars" in adapter:
            stars = adapter["upstream_stars"]
            if isinstance(stars, bool) or not isinstance(stars, int) or stars < 0:
                raise CatalogError("%s 的 upstream_stars 必须是非负整数" % where)
        if "upstream_pushed_at" in adapter:
            pushed = adapter["upstream_pushed_at"]
            if not isinstance(pushed, str) or not pushed.strip():
                raise CatalogError("%s 的 upstream_pushed_at 必须是非空字符串（ISO 时间）" % where)
        if "platforms" in adapter:
            _require_str_list(adapter, "platforms", where)
        if "alternatives" in adapter:
            alts = adapter["alternatives"]
            if not isinstance(alts, list):
                raise CatalogError("%s 的 alternatives 必须是数组" % where)
            for alt in alts:
                if not isinstance(alt, dict):
                    raise CatalogError("%s 的 alternatives 每项必须是对象" % where)
                for k in ("repo", "url", "license", "note"):
                    if not isinstance(alt.get(k), str) or not alt[k].strip():
                        raise CatalogError("%s 的 alternatives 项缺少非空字符串字段 %s" % (where, k))
                if not str(alt["url"]).startswith("https://github.com/"):
                    raise CatalogError("%s 的 alternatives.url 必须是 https://github.com/ 链接" % where)
                if "stars" in alt and (isinstance(alt["stars"], bool) or not isinstance(alt["stars"], int) or alt["stars"] < 0):
                    raise CatalogError("%s 的 alternatives.stars 必须是非负整数" % where)
    return data


def load_catalog(path: Optional[Path] = None) -> Dict[str, Any]:
    """加载并校验内置目录。文件缺失/非法 → CatalogError（退出码 2）。"""
    catalog_path = Path(path) if path is not None else DEFAULT_CATALOG_PATH
    try:
        data = read_json_file(catalog_path, what="内置目录 catalog.json")
    except HubError as exc:
        raise CatalogError(str(exc)) from None
    return validate_catalog(data)


# ---------------------------------------------------------------------------
# config.json
# ---------------------------------------------------------------------------
def empty_config() -> Dict[str, Any]:
    return {"schema": SCHEMA_CONFIG, "enabled": [], "adapters": {}}


def _normalize_cwd(home: Path, cwd_value: Any) -> str:
    if not isinstance(cwd_value, str) or not cwd_value.strip():
        raise ConfigError("adapters.*.cwd 必须是非空字符串（home 下的相对路径）")
    raw = cwd_value.strip()
    p = Path(raw)
    if p.is_absolute() or p.anchor or p.drive:
        raise ConfigError("adapters.*.cwd 必须是 home 下的相对路径，不能是绝对路径或带盘符：%r" % raw)
    if any(part == ".." for part in p.parts):
        raise ConfigError("adapters.*.cwd 不能包含上级目录（..）：%r" % raw)
    home_res = Path(home).resolve()
    target = (home_res / p).resolve()
    if target != home_res and home_res not in target.parents:
        raise ConfigError("adapters.*.cwd 解析后指向 home 之外：%r" % raw)
    return raw


def _validate_command_spec(aid: str, raw: Any, home: Path) -> Dict[str, Any]:
    where = "自定义命令适配器 %s" % aid
    if not isinstance(raw, dict):
        raise ConfigError("%s 的配置必须是 JSON 对象" % where)
    unknown = sorted(set(raw.keys()) - CONFIG_ADAPTER_KEYS)
    if unknown:
        raise ConfigError("%s 含未知字段：%s（允许：%s）" % (where, ", ".join(unknown), ", ".join(sorted(CONFIG_ADAPTER_KEYS))))

    mode = raw.get("mode")
    if mode != "command":
        raise ConfigError("%s 的 mode 必须是 \"command\"（agent-skill 由内置目录声明，不需要也不允许在 config.adapters 中定义）" % where)

    command = raw.get("command")
    if not isinstance(command, list) or not command:
        raise ConfigError("%s 的 command 必须是非空字符串数组（argv 数组，绝不经过 shell）" % where)
    argv: List[str] = []
    for idx, token in enumerate(command):
        if not isinstance(token, str) or token == "":
            raise ConfigError("%s 的 command[%d] 必须是非空字符串" % (where, idx))
        if "\x00" in token:
            raise ConfigError("%s 的 command[%d] 不能包含 NUL 字符" % (where, idx))
        try:
            token.encode("utf-8")
        except UnicodeEncodeError:
            raise ConfigError("%s 的 command[%d] 包含无法编码为 UTF-8 的字符" % (where, idx)) from None
        argv.append(token)

    timeout = raw.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1 or timeout > MAX_TIMEOUT_SECONDS:
        raise ConfigError("%s 的 timeout_seconds 必须是 1–%d 的整数" % (where, MAX_TIMEOUT_SECONDS))

    env_allow = raw.get("env_allow", [])
    if env_allow is None:
        env_allow = []
    if not isinstance(env_allow, list):
        raise ConfigError("%s 的 env_allow 必须是环境变量名字符串数组" % where)
    allowed: List[str] = []
    for name in env_allow:
        if not isinstance(name, str) or not ENV_NAME_RE.match(name):
            raise ConfigError("%s 的 env_allow 含非法环境变量名：%r" % (where, name))
        if name not in allowed:
            allowed.append(name)
    if len(allowed) > 64:
        raise ConfigError("%s 的 env_allow 过多（最多 64 个）" % where)

    display_name = raw.get("display_name", aid)
    if not isinstance(display_name, str) or not display_name.strip():
        raise ConfigError("%s 的 display_name 必须是非空字符串" % where)
    display_name = clean_text(display_name, field="display_name", max_len=80, allow_newlines=False)

    platform = raw.get("platform", aid)
    if not isinstance(platform, str) or not platform.strip():
        raise ConfigError("%s 的 platform 必须是非空字符串" % where)
    platform = clean_text(platform, field="platform", max_len=40, allow_newlines=False)

    description = raw.get("description", "")
    if not isinstance(description, str):
        raise ConfigError("%s 的 description 必须是字符串" % where)
    description = clean_text(description, field="description", max_len=200, allow_newlines=False)

    cwd: Optional[str] = None
    if "cwd" in raw and raw["cwd"] is not None:
        cwd = _normalize_cwd(home, raw["cwd"])

    spec: Dict[str, Any] = {
        "display_name": display_name,
        "platform": platform,
        "mode": "command",
        "command": argv,
        "timeout_seconds": timeout,
        "env_allow": allowed,
        "cwd": cwd,
    }
    if description:
        spec["description"] = description
    return spec


def validate_config(raw: Any, home: Path) -> Dict[str, Any]:
    """校验并规范化 config.json。任何非法结构 → ConfigError。"""
    if raw is None:
        return empty_config()
    if not isinstance(raw, dict):
        raise ConfigError("config.json 顶层必须是 JSON 对象")
    unknown = sorted(set(raw.keys()) - CONFIG_TOP_KEYS)
    if unknown:
        raise ConfigError("config.json 含未知字段：%s（允许：%s）" % (", ".join(unknown), ", ".join(sorted(CONFIG_TOP_KEYS))))
    if "schema" in raw and raw["schema"] != SCHEMA_CONFIG:
        raise ConfigError("config.json 的 schema 必须是 %s" % SCHEMA_CONFIG)

    enabled_raw = raw.get("enabled", [])
    if not isinstance(enabled_raw, list):
        raise ConfigError("config.json 的 enabled 必须是适配器 id 数组")
    enabled: List[str] = []
    for item in enabled_raw:
        if not isinstance(item, str) or not ID_RE.match(item):
            raise ConfigError("config.json 的 enabled 含非法适配器 id：%r" % (item,))
        if item not in enabled:
            enabled.append(item)

    adapters_raw = raw.get("adapters", {})
    if adapters_raw is None:
        adapters_raw = {}
    if not isinstance(adapters_raw, dict):
        raise ConfigError("config.json 的 adapters 必须是对象（id → 命令适配器配置）")
    adapters: Dict[str, Any] = {}
    for aid in sorted(adapters_raw.keys()):
        if not isinstance(aid, str) or not ID_RE.match(aid):
            raise ConfigError("config.json 的 adapters 含非法适配器 id：%r（只允许小写字母、数字、-、_，长度 2–%d）" % (aid, 48))
        adapters[aid] = _validate_command_spec(aid, adapters_raw[aid], home)

    return {"schema": SCHEMA_CONFIG, "enabled": sorted(enabled), "adapters": adapters}


def load_config(home: Path) -> Dict[str, Any]:
    """读取 home/config.json；文件不存在视为空配置（全部未启用）。"""
    path = Path(home) / "config.json"
    try:
        raw = read_json_file(path, what="配置文件 config.json", missing_ok=True)
    except HubError as exc:
        raise ConfigError(str(exc)) from None
    return validate_config(raw, home)


def save_config(home: Path, config: Dict[str, Any]) -> None:
    """原子写入规范化后的 config.json（权限 0600）。"""
    ensure_home_dir(home)
    ordered_adapters: Dict[str, Any] = {}
    for aid in sorted(config["adapters"].keys()):
        spec = config["adapters"][aid]
        ordered = {
            "display_name": spec["display_name"],
            "platform": spec["platform"],
            "mode": "command",
            "command": list(spec["command"]),
            "timeout_seconds": spec["timeout_seconds"],
            "env_allow": list(spec["env_allow"]),
        }
        if spec.get("cwd") is not None:
            ordered["cwd"] = spec["cwd"]
        if spec.get("description"):
            ordered["description"] = spec["description"]
        ordered_adapters[aid] = ordered
    payload = {
        "schema": SCHEMA_CONFIG,
        "enabled": sorted(config["enabled"]),
        "adapters": ordered_adapters,
    }
    try:
        atomic_write_text(Path(home) / "config.json", dumps_json(payload), mode=0o600)
    except OSError as exc:
        raise HubError("写入 config.json 失败：%s" % (exc.strerror or type(exc).__name__)) from None


# ---------------------------------------------------------------------------
# 目录 + 配置合并视图
# ---------------------------------------------------------------------------
def catalog_ids(catalog: Dict[str, Any]) -> List[str]:
    return [a["id"] for a in catalog["adapters"]]


def validate_cross_refs(catalog: Dict[str, Any], config: Dict[str, Any]) -> None:
    """检查配置中的 id 冲突与 enabled 是否都指向已知适配器。

    - 内置目录中 adapter_mode=command 的适配器（上游不是标准 SKILL.md 包）需要在
      config.adapters 里用同一 id 配置 argv 命令；这是唯一允许与内置目录同名的情形。
    - adapter_mode=agent-skill 的内置 id 不允许被 config.adapters 覆盖为命令，
      避免把可执行命令挂到 Agent Skill 路由名下造成混淆。
    """
    cat_modes = {a["id"]: a["adapter_mode"] for a in catalog["adapters"]}
    for aid in config["adapters"].keys():
        if aid in cat_modes and cat_modes[aid] != "command":
            raise ConfigError(
                "config.adapters 中的 id %r 与内置 agent-skill 适配器冲突；自定义命令适配器请使用独立 id（例如 my-%s-command），"
                "不要把命令挂到内置 agent-skill 适配器名下" % (aid, aid)
            )
    known = set(cat_modes.keys()) | set(config["adapters"].keys())
    for aid in config["enabled"]:
        if aid not in known:
            raise ConfigError("config.enabled 引用了未知适配器 id：%s（请运行 adapters / discover 查看可用 id，或从 enabled 中移除）" % aid)


def known_adapters(catalog: Dict[str, Any], config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """合并视图：内置目录在前（目录顺序），自定义命令适配器按 id 排序在后。

    内置 command 适配器的命令来自 config.adapters[同 id]（未配置则为 None，plan 显示 missing）。
    """
    out: List[Dict[str, Any]] = []
    for adapter in catalog["adapters"]:
        entry = {
            "id": adapter["id"],
            "platform": adapter["platform"],
            "display_name": adapter["display_name"],
            "mode": adapter["adapter_mode"],
            "source": "catalog",
            "tier": adapter["tier"],
            "catalog": adapter,
        }
        if adapter["adapter_mode"] == "command":
            entry["spec"] = config["adapters"].get(adapter["id"])
        out.append(entry)
    catalog_id_set = {a["id"] for a in catalog["adapters"]}
    for aid in sorted(config["adapters"].keys()):
        if aid in catalog_id_set:
            # 内置 command 适配器的命令已在上面合并为 spec，不再作为自定义适配器重复追加
            continue
        spec = config["adapters"][aid]
        out.append(
            {
                "id": aid,
                "platform": spec["platform"],
                "display_name": spec["display_name"],
                "mode": "command",
                "source": "config",
                "tier": "custom",
                "spec": spec,
            }
        )
    return out


def known_ids(catalog: Dict[str, Any], config: Dict[str, Any]) -> List[str]:
    return [item["id"] for item in known_adapters(catalog, config)]


def set_enabled(
    catalog: Dict[str, Any],
    config: Dict[str, Any],
    home: Path,
    adapter_id: str,
    enabled: bool,
) -> bool:
    """启用/停用一个已知适配器并写 config.json；返回是否有变化。

    不会自动调用本函数来启用任何东西：只有用户显式执行 enable 才写入。
    """
    validate_cross_refs(catalog, config)
    if adapter_id not in set(known_ids(catalog, config)):
        raise InputError("未知适配器 id：%s（请运行 `discover` 查看已检测到/可用的 id；内置目录见 `adapters`）" % adapter_id)
    current = set(config["enabled"])
    changed = False
    if enabled and adapter_id not in current:
        current.add(adapter_id)
        changed = True
    if not enabled and adapter_id in current:
        current.remove(adapter_id)
        changed = True
    config["enabled"] = sorted(current)
    if changed:
        save_config(home, config)
    return changed


def resolve_cwd(home: Path, cwd_value: Optional[str]) -> Optional[Path]:
    """把已通过词法校验的 adapter.cwd 解析为 home 下的绝对目录（未检查存在性）。"""
    if cwd_value is None:
        return None
    home_res = Path(home).resolve()
    target = (home_res / Path(cwd_value)).resolve()
    if target != home_res and home_res not in target.parents:
        raise ConfigError("adapter.cwd 解析后指向 home 之外：%r" % cwd_value)
    return target
