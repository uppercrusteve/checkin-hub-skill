#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""daily-checkin-hub：聚合签到编排器 CLI（零第三方依赖，Python 3.10+）。

只做日常积分/额度/连续签到的编排、记录与报告；不代登录、不绕验证码或风控、
不虚拟定位、不做考勤代签或航班值机、不打包第三方签到代码、不保存凭据。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from checkin_hub_lib import __version__  # noqa: E402
from checkin_hub_lib.catalog import (  # noqa: E402
    ensure_home_dir,
    known_ids,
    load_catalog,
    load_config,
    resolve_home,
    set_enabled,
    validate_cross_refs,
)
from checkin_hub_lib.common import (  # noqa: E402
    HubError,
    InputError,
    STATUSES,
    STATUS_LABELS,
    display_text,
    dumps_json,
    md_cell,
    md_code,
    parse_amount,
    today_local,
    validate_date,
    validate_reward_pair,
)
from checkin_hub_lib.discover import (  # noqa: E402
    discover,
    render_discover_markdown,
    resolve_skill_roots,
)
from checkin_hub_lib.ledger import (  # noqa: E402
    build_report,
    render_report_markdown,
    write_record,
)
from checkin_hub_lib.runner import (  # noqa: E402
    build_plan,
    render_plan_markdown,
    render_run_markdown,
    run_commands,
)

EPILOG = """\
典型流程（启用任何适配器前必须先征得用户确认）：
  python scripts/checkin_hub.py discover
  python scripts/checkin_hub.py enable jd-qiandao
  python scripts/checkin_hub.py plan
  python scripts/checkin_hub.py run --date 2026-12-26
  python scripts/checkin_hub.py record --platform jd-qiandao --status verified --reward-amount 10 --reward-unit 京豆 --evidence "签到日历显示今日已签"
  python scripts/checkin_hub.py report --date 2026-12-26 --strict

退出码：0 正常；1 仅 report --strict 存在需处理项（login_required/risk_control/error/claimed_unverified）；2 输入/配置/数据错误。
home 优先级：--home > 环境变量 CHECKIN_HUB_HOME > ~/.checkin-hub
"""


class HubArgumentParser(argparse.ArgumentParser):
    """参数错误统一中文前缀并返回退出码 2。"""

    def error(self, message: str) -> None:  # type: ignore[override]
        self.print_usage(sys.stderr)
        self.exit(2, "参数错误：%s\n请使用 --help 查看中文帮助。\n" % message)


def _add_home_option(parser: argparse.ArgumentParser, *, is_sub: bool) -> None:
    if is_sub:
        parser.add_argument(
            "--home",
            metavar="DIR",
            default=argparse.SUPPRESS,
            help="本地 home 目录（覆盖 CHECKIN_HUB_HOME 与 ~/.checkin-hub；也可写在子命令之前）",
        )
    else:
        parser.add_argument(
            "--home",
            metavar="DIR",
            default=None,
            help="本地 home 目录（默认 env CHECKIN_HUB_HOME 或 ~/.checkin-hub）",
        )


def _resolve_date(raw: str | None) -> str:
    if raw is None:
        return today_local()
    return validate_date(raw)


def _load_context(args: argparse.Namespace):
    home = resolve_home(getattr(args, "home", None))
    catalog = load_catalog()
    config = load_config(home)
    validate_cross_refs(catalog, config)
    return home, catalog, config


def _parse_only(values):
    if values is None:
        return None
    out = []
    for raw in values:
        for part in str(raw).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    if not out:
        raise InputError("--only 不能为空；请传入一个或多个适配器 id（逗号分隔）")
    return out


# ---------------------------------------------------------------------------
# adapters
# ---------------------------------------------------------------------------
def cmd_adapters(args: argparse.Namespace) -> int:
    catalog = load_catalog()
    if args.json:
        sys.stdout.write(dumps_json(catalog))
        return 0
    lines = []
    lines.append("# 内置签到适配器目录（仅元数据路由，不包含第三方代码）")
    lines.append("")
    lines.append("快照日期：%s · 共 %d 个适配器" % (catalog.get("snapshot_date", "?"), len(catalog["adapters"])))
    if catalog.get("source_note"):
        lines.append("说明：%s" % display_text(catalog["source_note"], 240))
    lines.append("")
    lines.append("| id | 平台 | 名称 | 模式 | 许可 | ★ | 分级 | 上游仓库 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for a in catalog["adapters"]:
        stars = a.get("upstream_stars")
        lines.append(
            "| %s | %s | %s | %s | %s | %s | %s | %s |"
            % (
                md_cell(a["id"], 40),
                md_cell(a["platform"], 24),
                md_cell(a["display_name"], 48),
                md_cell(a["adapter_mode"], 16),
                md_cell(a["license"], 24),
                "—" if stars is None else stars,
                md_cell(a["tier"], 16),
                md_code(a["upstream_repo"]),
            )
        )
    lines.append("")
    lines.append("分级：recommended = 优先推荐；optional = 可选；experimental = 实验/仅参考，不默认启用。")
    lines.append("模式：agent-skill = 由 Agent 阅读已安装 SKILL.md 后在已登录浏览器执行（discover 可匹配）；command = 上游不是标准 SKILL.md 包，需在 config.adapters 用同一 id 配置经审计的命令，run 才会执行。")
    lines.append("许可与核验信息只是 2026-12-26 调研快照，不构成对上游当前状态或安全性的担保；许可/取舍依据见 references/catalogue.md。")
    lines.append("本目录只声明路由：不打包、不重分发任何上游代码；未安装的 Skill 不会被自动安装，未启用（enable）的适配器不会被执行。")
    lines.append("提示：使用 `discover` 查看本机已安装的 Skill；自定义/内置 command 适配器的命令写在 home 的 config.json 中（见 references/adapter-protocol.md）。")
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


# ---------------------------------------------------------------------------
# discover
# ---------------------------------------------------------------------------
def cmd_discover(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    roots = resolve_skill_roots(args.root)
    result = discover(catalog, config, roots)
    result["home"] = str(home)
    if args.json:
        sys.stdout.write(dumps_json(result))
        return 0
    sys.stdout.write(render_discover_markdown(result))
    return 0


# ---------------------------------------------------------------------------
# enable / disable
# ---------------------------------------------------------------------------
def cmd_enable(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    changed = set_enabled(catalog, config, home, args.id, True)
    if changed:
        print("已启用 %s。" % md_code(args.id))
        cat_by_id = {a["id"]: a for a in catalog["adapters"]}
        if args.id in cat_by_id and cat_by_id[args.id]["adapter_mode"] == "agent-skill":
            print("提示：运行 `plan` 查看本机是否已检测到对应 Skill；本工具不会自动安装第三方 Skill。")
        else:
            print("提示：命令适配器由 `run` 以 argv 数组直接执行；若尚未在 config.adapters 配置同 id 的 command，plan 会显示 missing。请确认 command 是你审计并信任的。")
    else:
        print("%s 已经启用，无需更改。" % md_code(args.id))
    return 0


def cmd_disable(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    changed = set_enabled(catalog, config, home, args.id, False)
    if changed:
        print("已停用 %s；之后的 `run` 与 `plan` 不会再把它当作已启用。" % md_code(args.id))
    else:
        print("%s 本就未启用，无需更改。" % md_code(args.id))
    return 0


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------
def cmd_plan(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    roots = resolve_skill_roots(args.root)
    disc = discover(catalog, config, roots)
    plan = build_plan(catalog, config, disc, home)
    if args.json:
        sys.stdout.write(dumps_json(plan))
        return 0
    sys.stdout.write(render_plan_markdown(plan))
    return 0


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------
def cmd_run(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    date = _resolve_date(args.date)
    only = _parse_only(args.only)
    ensure_home_dir(home)
    summary = run_commands(catalog, config, home, date, only=only)
    if args.json:
        sys.stdout.write(dumps_json(summary))
        return 0
    sys.stdout.write(render_run_markdown(summary))
    return 0


# ---------------------------------------------------------------------------
# record
# ---------------------------------------------------------------------------
def cmd_record(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    date = _resolve_date(args.date)
    if args.platform not in set(known_ids(catalog, config)):
        raise InputError(
            "未知平台/适配器 id：%s（必须是内置目录或 config.adapters 中的已知 id；可用 `adapters`、`discover`、`plan` 查看）"
            % args.platform
        )
    amount = None
    if args.reward_amount is not None:
        amount = parse_amount(args.reward_amount, allow_string=True)
    amount, unit = validate_reward_pair(amount, args.reward_unit)
    ensure_home_dir(home)
    record, changed = write_record(
        home,
        date,
        platform=args.platform,
        status=args.status,
        message=args.message,
        reward_amount=amount,
        reward_unit=unit,
        evidence=args.evidence,
        source="manual",
    )
    if args.json:
        sys.stdout.write(dumps_json({"schema": "checkin-hub.record/v1", "date": date, "changed": changed, "record": record}))
        return 0
    label = STATUS_LABELS.get(record["status"], record["status"])
    print("已记录：%s → %s（%s）· 日期 %s%s" % (md_code(record["platform"]), record["status"], label, date, "（覆盖该平台此前记录）" if changed else "（与现有记录一致，未重复写入）"))
    if record.get("reward_amount") is not None:
        print("奖励：%s %s" % (display_text(record["reward_amount"], 30), display_text(record["reward_unit"], 30)))
    if record["status"] == "risk_control":
        print("注意：已记录 risk_control —— 请立即停止该平台的自动操作，改为人工处理；不要尝试绕过风控或验证码。")
    elif record["status"] == "claimed_unverified":
        print("注意：claimed_unverified 只单列展示，不计入已确认奖励；请核实到账后再记录为 verified。")
    elif record["status"] == "verified":
        print("提示：verified 仅代表你标注为已核实，本工具不会独立登录平台核验到账。")
    return 0


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def cmd_report(args: argparse.Namespace) -> int:
    home, catalog, config = _load_context(args)
    date = _resolve_date(args.date)
    report = build_report(catalog, config, home, date)
    if args.json:
        sys.stdout.write(dumps_json(report))
    else:
        sys.stdout.write(render_report_markdown(report))
    if args.strict and report["summary"]["needs_attention_count"] > 0:
        return 1
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------
def build_parser() -> HubArgumentParser:
    parser = HubArgumentParser(
        prog="checkin_hub.py",
        description="daily-checkin-hub：已授权个人账号的每日积分/额度签到编排器（零第三方依赖）。",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_home_option(parser, is_sub=False)
    parser.add_argument("--version", action="version", version="daily-checkin-hub %s" % __version__)
    sub = parser.add_subparsers(dest="command", metavar="<子命令>", required=True)

    p = sub.add_parser("adapters", help="列出内置适配器目录（元数据）", description="列出内置适配器目录（仅元数据；不包含第三方代码）。")
    _add_home_option(p, is_sub=True)
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_adapters)

    p = sub.add_parser("discover", help="有界扫描本机已安装的 Skill 并匹配内置适配器", description="只读扫描 skills 根目录（每个根只看一层子目录里的 SKILL.md），匹配内置目录并显示启用状态；不会自动启用或安装。")
    _add_home_option(p, is_sub=True)
    p.add_argument("--root", action="append", default=None, metavar="DIR", help="扫描根目录（可重复；指定后覆盖环境变量与默认根）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("enable", help="启用一个适配器（需先得到用户确认）", description="把适配器 id 写入 home/config.json 的 enabled。只应在用户确认后执行。")
    _add_home_option(p, is_sub=True)
    p.add_argument("id", help="适配器 id（内置目录 id，或 config.adapters 中的自定义命令适配器 id）")
    p.set_defaults(func=cmd_enable)

    p = sub.add_parser("disable", help="停用一个适配器", description="从 home/config.json 的 enabled 中移除适配器 id。")
    _add_home_option(p, is_sub=True)
    p.add_argument("id", help="适配器 id")
    p.set_defaults(func=cmd_disable)

    p = sub.add_parser("plan", help="生成确定性执行计划（command ready / agent-skill ready / missing / disabled）", description="结合内置目录、已安装 Skill 发现结果与 config，输出确定性计划；不执行、不写入 enabled。")
    _add_home_option(p, is_sub=True)
    p.add_argument("--root", action="append", default=None, metavar="DIR", help="扫描根目录（可重复；指定后覆盖环境变量与默认根）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("run", help="只执行已启用的 command 适配器（agent-skill 绝不执行）", description="只执行 config.enabled 中 mode=command 的适配器：argv 数组直接执行（shell=False）、最小环境白名单、默认超时 120 秒、stdout 必须为合法 JSON；所有结果（含 error）写入当日账本，原始 stdout/stderr 不落盘。")
    _add_home_option(p, is_sub=True)
    p.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="账本日期（默认本地今天）")
    p.add_argument("--only", action="append", default=None, metavar="IDS", help="只运行这些已启用的命令适配器（逗号分隔，可重复）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("record", help="记录一个平台今日的签到结果", description="记录/覆盖某日某平台的一条签到结果（幂等，不追加）。金额必须非负且与单位同时提供；消息与证据有长度上限并拒绝疑似凭据。")
    _add_home_option(p, is_sub=True)
    p.add_argument("--platform", required=True, metavar="ID", help="平台/适配器 id（必须是内置目录或 config.adapters 中的已知 id）")
    p.add_argument("--status", required=True, choices=STATUSES, metavar="STATUS", help="状态：" + " | ".join(STATUSES))
    p.add_argument("--message", default="", help="简短说明（≤500 字符）")
    p.add_argument("--reward-amount", default=None, metavar="NUM", help="奖励数量（非负数值；必须与 --reward-unit 同时提供）")
    p.add_argument("--reward-unit", default=None, metavar="UNIT", help="奖励单位，例如 京豆、积分、额度（≤32 字符）")
    p.add_argument("--evidence", default="", help="核验证据摘要（≤1000 字符；不要写入 Cookie、密码、令牌、验证码）")
    p.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="账本日期（默认本地今天）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("report", help="按日汇总状态与奖励（verified 与 claimed_unverified 分开）", description="按日汇总账本：仅 verified 奖励按单位计入已确认；claimed_unverified 单列不计入；列出 login_required / risk_control / error / claimed_unverified 需处理项与全部平台。")
    _add_home_option(p, is_sub=True)
    p.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="账本日期（默认本地今天）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.add_argument("--strict", action="store_true", help="存在需处理项（login_required/risk_control/error/claimed_unverified）时退出码为 1")
    p.set_defaults(func=cmd_report)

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
    if not hasattr(args, "func"):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except HubError as exc:
        print("错误：%s" % exc, file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        print("已中断。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
