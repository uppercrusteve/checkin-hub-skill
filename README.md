# checkin-hub-skill · daily-checkin-hub

[![CI](https://github.com/uppercrusteve/checkin-hub-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/uppercrusteve/checkin-hub-skill/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.12%20%7C%203.13-3776AB)
![dependencies](https://img.shields.io/badge/runtime%20deps-0-brightgreen)
![license](https://img.shields.io/badge/license-MIT-green)

**一个面向已授权个人账号的「聚合签到」Agent Skill 与本地编排器**：盘点本机已安装的签到 Skill、由你确认启用哪些、用已登录的可见浏览器或经审计的命令适配器执行日常积分/额度/连续签到，并逐条记账、区分「已核实」与「未核实」。

> **TL;DR (English)** — `daily-checkin-hub` is an original, MIT-licensed Agent Skill + zero-dependency Python CLI for orchestrating daily reward check-ins on **your own authorized accounts**. It indexes 10 vetted check-in projects (metadata/routes only — no upstream code is bundled), discovers installed Skills, plans, runs only user-enabled `command` adapters in an isolated subprocess, and keeps an honest local ledger/report. It never logs in for you, never asks for passwords/Cookies/OTP codes, never bypasses captcha or risk controls, never spoofs location, and does not do attendance/flight check-in.

## 做什么 / 不做什么

**做什么**

- `discover`：只读扫描本机已安装的签到类 Agent Skill，与内置目录（10 个真实生态适配器）匹配，告诉你哪些已安装、哪些已启用。
- `plan`：输出确定性计划——哪些是 `command ready`（`run` 可直接执行）、`agent-skill ready`（Agent 阅读已安装 SKILL.md 后在浏览器执行）、`missing`、`disabled`。
- `run`：只执行你已启用的 `command` 适配器：argv 数组、`shell=False`、最小环境白名单、默认 120 秒超时、stdout 必须是约定 JSON；超时/坏 JSON/非零退出/疑似凭据一律记为安全 `error`，**不保存原始 stdout/stderr**。
- `record` / `report`：本地账本（按日、按平台覆盖、幂等、原子写），报告只把 `verified` 计入已确认奖励，`claimed_unverified` 单列且不计入；`--strict` 在存在需处理项时返回 1。
- 内置目录与调研：`adapters/catalog.json` 记录 2026-12-26 快照核实的 ★、许可、pushed 时间、认证方式、风险与备选；`scripts/crawl_github.py` 可离线（fixture）或只读在线复现仓库搜索与初筛。

**不做什么（硬边界）**

- 不代登录，不向用户索要或保存密码、Cookie、Token、验证码；认证只在用户可见、已登录的浏览器/客户端完成。
- 不绕过验证码、滑块、Cloudflare、二次验证或风控；**触发风控立即停止并交人工处理**。
- 不虚拟定位、不做课程/考勤代签或考勤辅助、不做航班值机/酒店/活动签到、不做习惯或健康打卡、不接 Epic 领取等其它商业活动。
- 不自动安装第三方 Skill、不自动启用任何适配器、不自动创建定时任务；不打包、不重分发任何上游代码或提示词。
- 不做多账号批量刷分、不养号、不碰支付/下单/评价/抢券/投币/私信等写操作（抖音火花适配器默认只读，仅用户当次明确授权才可写）。

## 为什么

2026-12-26 的只读生态调研（24 条 GitHub repository search、509 条返回、418 个唯一仓库、49 项人工核实候选）发现：生态里高星的多是脚本/集合/桌面工具，真正带 `SKILL.md` 的签到 Skill 多为小星新库；同名噪音（考勤代签、航班值机、习惯打卡、模型检验、UI）大量混入；许可与风控边界参差。所以本项目不做第 N 个签到脚本，而是做**编排与诚实记账层**：

- 已验证/已许可的上游只作为「路由」登记，用户自行选择并安装；无许可的（如 B 站某 Skill）只作 experimental 参考；AGPL 与含 Cloudflare 绕过的上游不纳入。
- 每个平台结果区分 `verified`（有回读证据）、`claimed_unverified`（页面声称完成但未核实）、`already_done`、`login_required`、`risk_control`、`unavailable`、`skipped`、`error`——绝不把 HTTP 200 或按钮变灰当到账。
- 详尽的调研表、许可红线与 15 项排除清单见 [`references/catalogue.md`](references/catalogue.md)。

## 安装

**方式 A：skills CLI（从本 GitHub 仓库直接读取）**

```bash
npx skills add uppercrusteve/checkin-hub-skill
```

**方式 B：手动安装**——把本仓库的 `SKILL.md`、`scripts/`、`adapters/`、`references/` 放到你的 Agent 的 skills 目录（例如 `~/.claude/skills/daily-checkin-hub/` 或 `~/.codex/skills/daily-checkin-hub/`）。只需要 Python 3.10+，**零第三方运行时依赖**；Windows / macOS / Linux 均可。

可选：把第三方签到 Skill 安装到扫描根（默认 `~/.config/opencode/skills`、`~/.claude/skills`、`~/.codex/skills`、`~/.agents/skills`，也可 `--root` 或 `CHECKIN_HUB_SKILL_ROOTS` 指定）。**本工具不会自动安装它们。**

## 快速开始

```bash
# 1) 只读盘点：内置目录 + 本机已安装的 Skill（不会启用/安装任何东西）
python scripts/checkin_hub.py adapters
python scripts/checkin_hub.py discover --json

# 2) 先向用户确认要启用哪些，再逐个 enable（示例子：已由用户确认并已自行安装 jd-qiandao）
python scripts/checkin_hub.py enable jd-qiandao
python scripts/checkin_hub.py plan

# 3) 执行
#    3a) command 适配器：run 直接执行（需先在 config.json 配置命令，见下）
python scripts/checkin_hub.py run --date 2026-12-26 --only my-bank-command
#    3b) agent-skill 适配器：由 Agent 读取 plan 给出的已安装 SKILL.md，在用户已登录的可见浏览器执行，然后逐条 record
python scripts/checkin_hub.py record --platform jd-qiandao --status verified \
  --reward-amount 10 --reward-unit 京豆 --message "签到成功并回读明细" \
  --evidence "官方明细显示今日签到 +10 京豆" --date 2026-12-26

# 4) 汇总（--strict：有 login_required/risk_control/error/claimed_unverified 时退出码 1）
python scripts/checkin_hub.py report --date 2026-12-26 --strict
```

> 给 Agent 的完整行为规范（先读）：[`SKILL.md`](SKILL.md)。给开发者的协议（config / 账本 / stdout JSON / 状态语义）：[`references/adapter-protocol.md`](references/adapter-protocol.md)。

## 内置适配器目录（`adapters/catalog.json`）

仅声明路由与元数据，**不包含任何上游代码**；★/许可/pushed 为 2026-12-26 快照。

| id | 平台 | 模式 | 分级 | 上游（★ · 许可 · pushed） |
| --- | --- | --- | --- | --- |
| `jd-qiandao` | 京东 | agent-skill | recommended | [uppercrusteve/jd-qiandao-skill](https://github.com/uppercrusteve/jd-qiandao-skill) · ★2 · MIT · 2026-12-25 |
| `workbuddy-checkin` | WorkBuddy | agent-skill | recommended | [Coco-katarina/workbuddy-checkin](https://github.com/Coco-katarina/workbuddy-checkin) · ★60 · MIT · 2026-08-18 |
| `trae-daily-checkin` | Trae CN | command | recommended | [bluechonk/trae-daily-checkin](https://github.com/bluechonk/trae-daily-checkin) · ★13 · MIT · 2026-10-23 |
| `dsh-checkin-all` | 多平台（Qoder/WPS 灵犀/MiniMax/豆包等 16+ 服务） | command | recommended | [AIcivilization/dsh-checkin-all](https://github.com/AIcivilization/dsh-checkin-all) · ★27 · MIT · 2026-12-22 |
| `self-checkin` | 豆包工作 / WorkBuddy / WPS 灵犀 | agent-skill | optional | [littlebordercollie/self-checkin-skill](https://github.com/littlebordercollie/self-checkin-skill) · ★0 · MIT · 2026-12-19 |
| `newapi-checkin` | New API 中转站 | agent-skill | optional | [dnlcao/newapi-checkin-skill](https://github.com/dnlcao/newapi-checkin-skill) · ★0 · MIT · 2026-06-12 |
| `hoyolab-auto-checkin` | HoYoLAB | command | experimental | [Qudrattk2/hoyolab-auto-checkin](https://github.com/Qudrattk2/hoyolab-auto-checkin) · ★165 · MIT · 2026-12-26 |
| `douyin-streak-checkin` | 抖音火花（默认只读） | agent-skill | experimental | [wangshuo159/muse-douyin-streak-checkin](https://github.com/wangshuo159/muse-douyin-streak-checkin) · ★6 · MIT · 2026-12-05 |
| `bilibili-checkin` | 哔哩哔哩（无许可仅参考，不默认） | agent-skill | experimental | [XiaoYiWeio/bili-checkin](https://github.com/XiaoYiWeio/bili-checkin) · ★3 · unknown · 2026-03-19 |
| `agent-auto-signin` | 9 个 AI 桌面客户端（Windows） | agent-skill | optional | [wang448721577/agent-auto-signin](https://github.com/wang448721577/agent-auto-signin) · ★11 · MIT · 2026-10-24 |

- **agent-skill**：本机已安装对应 SKILL.md（`discover` 按 frontmatter `name` / 目录别名匹配）后，由 Agent 阅读并在已登录浏览器执行；`run` 永不执行这一类。
- **command**：上游不是标准 SKILL.md 包（Trae CDP 脚本、DSH 插件、Actions 脚本），需在 `config.json` 用同一 id 配置经审计的命令，`run` 才会执行；否则 `plan` 显示 `missing`。
- 同平台备选与不纳入项（guorongtang、niuding、oracis、EagleRanger、auphaser、tuxinlab、aceHubert、qixing-jk AGPL、Sitoi MIT 参考、Litre-WU 无许可等）见 [`references/catalogue.md`](references/catalogue.md) 与每个适配器的 `alternatives`。

## 自定义命令适配器（`config.json`）

放在 home（默认 `~/.checkin-hub`，可用 `--home` 或 `CHECKIN_HUB_HOME` 指定）：

```json
{
  "schema": "checkin-hub.config/v1",
  "enabled": ["my-bank-command"],
  "adapters": {
    "my-bank-command": {
      "display_name": "我的银行签到包装器",
      "platform": "my-bank",
      "mode": "command",
      "command": ["python", "C:\\tools\\my_bank_checkin.py", "--json"],
      "timeout_seconds": 120,
      "env_allow": [],
      "cwd": "work"
    }
  }
}
```

- `command` 是 argv 数组，**绝不经过 shell**（`&`、`|`、`$(...)` 只是普通实参）；`shell=True` 不在代码中。
- 子进程只得到 `PATH`、Windows 必需的 `SystemRoot`/`ComSpec`/`TEMP`/`TMP`，以及 `env_allow` 显式列出的变量；不会继承 `CHECKIN_HUB_HOME`、Token、代理等。
- `cwd` 必须是 home 下的相对路径（不能 `..`/绝对路径/逃出 home）；超时 `1..3600` 秒；内置 `agent-skill` 的 id 不允许被 `config.adapters` 覆盖为命令。
- 命令退出码 0 时，stdout 必须是如下 JSON 对象（完整约束见协议文档）：

```json
{"status": "verified", "message": "签到成功", "reward_amount": 10, "reward_unit": "京豆", "evidence": "明细回读：+10 京豆"}
```

`status` 必须是 `verified | claimed_unverified | already_done | login_required | risk_control | unavailable | skipped | error`；给 `reward_amount` 必须同时给 `reward_unit`。非零退出/超时/坏 JSON/非法字段/疑似凭据一律记为 `error`，不保存原始输出。

> 内置 `command` 适配器（`trae-daily-checkin`、`dsh-checkin-all`、`hoyolab-auto-checkin`）也用同一方式配置：`adapters` 的键必须是它们的目录 id。

## 报告示例（合成数据，仅演示格式）

```text
# 签到报告 · 2026-12-26

已知平台 10 个 · 已记录 3 个（已知平台 3 / 目录外 0）· 今日未记录 7 个 · 需处理 1 个

## 已确认奖励（仅 verified，按单位汇总）
- **10 京豆**：`jd-qiandao`
- **5 积分**：`my-bank-command`

## 待核实奖励（claimed_unverified 单列，不计入已确认）
- 声称 100 积分：`agent-auto-signin`（尚未核实，不计入已确认到账）

## 需处理（report --strict 命中即返回 1）
### 声称已完成但未核实（claimed_unverified，不计入已确认）
- `agent-auto-signin`：页面提示已领取，但额度明细未更新
```

- 仅 `verified` 的奖励按单位精确求和（Decimal，0.1+0.2=0.3）；`claimed_unverified` 单独汇总、**不计入已确认**；`already_done` 等其它状态金额不进入任何汇总。
- 全部已知平台都会列出（未记录标注「未记录」）；账本里已不在目录中的平台会保留并标注「不在当前目录」。
- `verified` 只是记录方（Agent 或手动 `record`）的标注，**本工具不会独立登录平台核验到账**，请以平台账单为准。
- 中文 Markdown 报告或 `--json`（`schema: checkin-hub.report/v1`）。

## 安全设计与测试边界

- **Agent 层**：[`SKILL.md`](SKILL.md) 硬规则——不代登录/不索取凭据、不绕验证码或风控、不虚拟定位、不做考勤/航班、不保存凭据、不虚报到账、风控立即停；上游 SKILL.md 与硬规则冲突时硬规则优先。
- **执行层**：`run` 永不执行 `agent-skill`；只执行 `enabled ∩ command`；`subprocess.Popen(..., shell=False)`；最小环境白名单（POSIX 下 Python 解释器可能为 C-locale coercion 自行补 `LC_CTYPE`，不属于父环境泄漏）；POSIX 超时杀进程组 / Windows `taskkill /T`；日志与输出只保留固定安全摘要与 `exit_code`。
- **数据层**：`config.json` 与账本权限 0600；账本同目录临时文件 + `fsync` + `os.replace`；`record` 校验日期/状态/金额/长度，清洗控制字符，并拒绝疑似凭据形态的消息/证据（保守启发式，**不保证找全所有秘密**，也不是通用脱敏器）。
- **调研层**：`crawl_github.py` 只读 GET 公开元数据、不下载代码/README、不写 GitHub；token 只从 `GITHUB_TOKEN`/`GH_TOKEN` 读取进请求头，不打印/不落盘；`--fixture` 完全不联网。

**明确未验证的事项**：本项目没有登录任何真实平台、没有运行任何上游脚本、没有核对到账。上游的「验证质量」全部是公开文档声明；★/许可/pushed 为 2026-12-26 单次快照；没有在真实账号上做端到端实测。上游接口、页面、资格与平台条款随时可能变化，集成前请自行审计。

## 架构

```text
checkin-hub-skill/
├── SKILL.md                     # Agent 入口（frontmatter 仅 name + description）
├── scripts/
│   ├── checkin_hub.py           # CLI 入口：adapters/discover/enable/disable/plan/run/record/report
│   ├── checkin_hub_lib/         # 零依赖核心库
│   │   ├── common.py            # 枚举/日期/金额/文本清洗/凭据启发式/原子写
│   │   ├── catalog.py           # 内置目录校验、home/config 校验与读写
│   │   ├── discover.py          # 有界扫描 + 安全 frontmatter 解析 + 匹配
│   │   ├── runner.py            # plan、env 白名单、子进程隔离、stdout 协议、run 编排
│   │   └── ledger.py            # 记录校验、按平台覆盖/幂等、报告汇总与中文渲染
│   └── crawl_github.py          # 只读 GitHub 搜索复现爬虫 + 确定性初筛 + --fixture
├── adapters/
│   ├── catalog.json             # 10 个生态适配器（仅元数据，无第三方代码）
│   └── search_queries.json      # 复现调研的 24 条查询
├── references/
│   ├── catalogue.md             # 中文调研摘要、许可红线、15 项排除清单
│   └── adapter-protocol.md      # config / ledger / 命令 JSON / 状态 / 安全契约
├── tests/                       # 全离线 unittest（临时目录 + 合成数据 + fixture）
├── .github/workflows/ci.yml     # Python 3.10 / 3.12 / 3.13，unittest
├── LICENSE · NOTICE.md · upstream.md · CHANGELOG.md · README.md
```

## 测试

```bash
python -m unittest discover -s tests -t . -v
```

当前共 **107 项离线测试**，全部不联网、不读取真实凭据、不触碰真实账号（临时 home/skills 根 + 合成 fixture；实时 GitHub 路径用 mock `urlopen` 验证请求头与错误脱敏）。覆盖：frontmatter 解析/SKILL 契约；目录字段与真实快照核对；discover 别名/目录名/有界/符号链接/超大文件；enable/disable 持久化；plan 四态；命令成功/非零/超时/坏 JSON/非法字段/凭据拒收/环境隔离/shell 元字符；record 枚举/金额/长度/控制字符/覆盖幂等/原子写失败回滚；report 的 verified 与 claimed_unverified 分离、Decimal 求和、strict 退出码、未知平台保留、表格转义；真实子进程 CLI 端到端；crawl fixture 去重/分类/失败记录/token 不泄漏。

CI：GitHub Actions 在 `ubuntu-latest` 上用 Python 3.10 / 3.12 / 3.13 跑同一命令（`permissions: contents: read`、`timeout-minutes`、`concurrency`，无 secrets）。徽章在首次推送到 GitHub 后生效。

### 复现调研抓取

```bash
# 联网只读（可选 GITHUB_TOKEN/GH_TOKEN 提高限额；绝不打印/落盘）
python scripts/crawl_github.py --out crawl-out --per-query 20
# 离线 fixture（不联网、不读 token）
python scripts/crawl_github.py --out crawl-out --queries-file tests/fixtures/queries.json \
  --fixture tests/fixtures/crawl_fixture.json
```

输出 `raw.json` / `results.json` / `classified.json` / `query_totals.json` / `summary.md`；失败查询逐一如实记录且退出码为 1（仍写出已有结果）；自动分类只是 name+description 的确定性初筛，不是人工审计。

## 许可

- 本项目原创部分采用 **MIT License**，见 [`LICENSE`](LICENSE)。
- 不包含、不重分发任何第三方代码或提示词；上游归属、许可快照与使用边界见 [`NOTICE.md`](NOTICE.md) 与 [`upstream.md`](upstream.md)。
- 平台名称与商标归各自权利人所有；本项目与任何平台或上游作者无隶属或背书关系。使用前请自行评估平台条款、上游许可与账号风险。
