# Changelog

本项目遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 风格与语义化版本。

## [0.1.0] - 2026-12-26

### Added

- 首个公开版本：面向用户已授权个人账号的每日积分/额度/签到聚合编排器 `daily-checkin-hub`。
- `SKILL.md`：严格两字段 frontmatter（`name`、`description`）+ 面向 Agent 的可操作工作流与硬规则（不代登录、不绕验证码/风控、不虚拟定位、不做考勤/航班、不保存凭据、不虚报到账、风控立即停）。
- 零第三方依赖 CLI `scripts/checkin_hub.py`（Python 3.10+）：
  - `adapters`：列出内置目录（含快照许可/★/分级/上游）；
  - `discover`：有界只读扫描本机已安装 Skill 的 `SKILL.md` frontmatter 并匹配目录（别名/目录名/大小写不敏感，不跟随符号链接）；
  - `enable` / `disable`：仅在用户确认后写 `config.json`；
  - `plan`：输出 `command ready` / `agent-skill ready` / `missing` / `disabled` 的确定性计划（中文/Markdown 或 `--json`）；
  - `run`：只执行已启用的 `command` 适配器（argv 数组、`shell=False`、最小环境白名单、超时默认 120s、stdout JSON 协议校验；超时/坏 JSON/非零退出/疑似凭据只记安全 `error`，不落原始输出；绝不执行 `agent-skill`）；
  - `record`：校验状态/金额/单位/长度/日期/凭据形态，按 `平台+日期` 覆盖最新记录并幂等，原子写账本；
  - `report`：按状态汇总，仅 `verified` 奖励按单位精确求和，`claimed_unverified` 单列不计入；列出需处理项与全部平台；`--strict` 在需处理时返回 1。
- 内置目录 `adapters/catalog.json`：基于 2026-12-26 调研快照核实的 10 个签到生态适配器（7 个 `agent-skill` + 3 个 `command`），记录真实 ★/许可/pushed 时间、取舍备选与风险；不打包任何第三方代码。
- `scripts/crawl_github.py`：只读 GitHub repository search 复现爬虫（`urllib`，token 仅从 `GITHUB_TOKEN`/`GH_TOKEN` 读取且不打印/不落盘），输出 raw/results/classified/query_totals/summary；基于 name+description 的确定性初筛（排除考勤/虚拟定位/航班/习惯/形式化检验/事实核查/UI 等）；支持 `--fixture` 离线回放。
- 文档：`README.md`、`references/catalogue.md`（中文调研摘要与排除清单）、`references/adapter-protocol.md`（config/ledger/命令 JSON/安全契约）、`NOTICE.md`、`upstream.md`。
- 离线测试（`unittest`，107 项，全部不联网、不触碰真实账号）+ GitHub Actions CI（Python 3.10/3.12/3.13，`contents: read`、`timeout-minutes`、`concurrency`）。
- 许可：本项目原创部分采用 MIT License（Copyright (c) 2026 uppercrusteve）；不包含、不重分发任何第三方代码或提示词。

### Security

- 不索取/不保存密码、Cookie、Token、验证码；消息与证据在写入账本前进行保守的凭据形态拦截（启发式，不保证完备）。
- 命令适配器环境隔离：子进程只得到 `PATH`、Windows 必需的 `SystemRoot`/`ComSpec`/`TEMP`/`TMP` 以及适配器显式 `env_allow` 的变量。
- 账本/配置文件权限 0600、同目录临时文件 + `fsync` + `os.replace` 原子写；账本损坏或配置非法时以退出码 2 停止而非猜测继续。
