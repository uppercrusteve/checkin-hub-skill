# -*- coding: utf-8 -*-
"""测试辅助：全部离线、临时目录隔离，不读取真实凭据、不访问网络、不触碰真实账号。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
HUB_SCRIPT = SCRIPTS_DIR / "checkin_hub.py"
CRAWL_SCRIPT = SCRIPTS_DIR / "crawl_github.py"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def clean_env(extra=None):
    env = os.environ.copy()
    for key in ("CHECKIN_HUB_HOME", "CHECKIN_HUB_SKILL_ROOTS", "GITHUB_TOKEN", "GH_TOKEN"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if extra:
        env.update({k: str(v) for k, v in extra.items()})
    return env


def run_hub(args, *, home, roots=None, env_extra=None, cwd=None, timeout=60):
    """以子进程运行真实 CLI。默认把 CHECKIN_HUB_HOME 指向临时 home、扫描根指向临时空目录。"""
    home = Path(home)
    env_map = {}
    if roots is None:
        empty = home.parent / "_empty_skill_root"
        empty.mkdir(parents=True, exist_ok=True)
        roots = [empty]
    env_map["CHECKIN_HUB_HOME"] = str(home)
    env_map["CHECKIN_HUB_SKILL_ROOTS"] = os.pathsep.join(str(r) for r in roots)
    if env_extra:
        env_map.update(env_extra)
    return subprocess.run(
        [sys.executable, str(HUB_SCRIPT), *[str(a) for a in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=clean_env(env_map),
        cwd=str(cwd or REPO_ROOT),
        timeout=timeout,
    )


def run_crawl(args, *, env_extra=None, cwd=None, timeout=60):
    return subprocess.run(
        [sys.executable, str(CRAWL_SCRIPT), *[str(a) for a in args]],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=clean_env(env_extra),
        cwd=str(cwd or REPO_ROOT),
        timeout=timeout,
    )


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return path


def make_skill(root, dirname, frontmatter_text):
    """在 root/<dirname>/SKILL.md 写入原始文本（含 frontmatter），返回路径。"""
    d = Path(root) / dirname
    d.mkdir(parents=True, exist_ok=True)
    p = d / "SKILL.md"
    p.write_text(frontmatter_text, encoding="utf-8", newline="\n")
    return p


def command_adapter(command, **overrides):
    spec = {
        "display_name": "测试命令适配器",
        "mode": "command",
        "command": command,
        "timeout_seconds": 20,
        "env_allow": [],
    }
    spec.update(overrides)
    return spec


def write_config(home, enabled=None, adapters=None):
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "checkin-hub.config/v1",
        "enabled": list(enabled or []),
        "adapters": dict(adapters or {}),
    }
    (home / "config.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return payload
