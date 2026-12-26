# 适配器协议与本地数据格式（v1）

本文件是 `checkin_hub.py` 与自定义命令适配器、账本、报告之间的契约。所有 JSON 均为 UTF-8；本文只描述原创协议，不包含任何上游实现。

## 1. 目录与 home

| 路径 | 用途 |
| --- | --- |
| `adapters/catalog.json` | 内置生态目录（仅元数据路由，不含第三方代码） |
| `adapters/search_queries.json` | 复现爬取用的 24 条 GitHub 查询（来自调研快照） |
| `<home>/config.json` | 用户配置：`enabled` 列表与命令适配器定义（权限 0600） |
| `<home>/ledger/<YYYY-MM-DD>.json` | 某日账本：每个平台一条最新记录（原子写，权限 0600） |
| `--home` / `CHECKIN_HUB_HOME` / `~/.checkin-hub` | home 优先级：`--home` > 环境变量 > 默认目录 |

默认扫描根（`discover` / `plan`）：`~/.config/opencode/skills`、`~/.claude/skills`、`~/.codex/skills`、`~/.agents/skills`。`--root`（可重复）或 `CHECKIN_HUB_SKILL_ROOTS`（`os.pathsep` 分隔）会覆盖默认值。扫描有界：每个根只看一层子目录里的 `SKILL.md`，不跟随符号链接，单文件最多读取 64 KiB、每根最多 500 条目 / 200 个子目录，frontmatter 只按简单 YAML 子集解析（不执行标签/锚点）。

## 2. 内置目录 `catalog.json`

顶层：`schema`（`checkin-hub.catalog/v1`）、`snapshot_date`、`source_note`、`adapters`。

每个适配器字段：

| 字段 | 说明 |
| --- | --- |
| `id` | 稳定 slug（小写字母/数字/`-`/`_`，2–48 字符），用于 `enable` / `--only` / `--platform` |
| `platform` | 平台标识；多平台上游可另带 `platforms` 数组 |
| `display_name` | 中文显示名 |
| `adapter_mode` | `agent-skill`（有可安装的 SKILL.md，由 Agent 执行）或 `command`（上游不是标准 SKILL.md 包，需用户在 `config.adapters` 用同一 id 配置 argv，由 `run` 执行） |
| `skill_names` | frontmatter `name` 匹配列表（`command` 模式可为空） |
| `aliases` | 目录 basename / 其它别名匹配列表 |
| `upstream_repo` / `upstream_url` | 上游 GitHub 仓库与链接（只声明归属） |
| `license` | 调研快照中的许可标识（`MIT`、`AGPL-3.0`、`unknown` 等） |
| `tier` | `recommended` / `optional` / `experimental`（experimental 不默认启用，含仅参考项） |
| `upstream_stars` / `upstream_pushed_at` | 2026-12-26 快照中的 ★ 与最后 push 时间（会随时间变化） |
| `auth` | 上游认证/凭据模型（供用户评估，不是本工具的认证方式） |
| `mechanism` | 上游机制摘要与在本聚合器中的路由方式 |
| `verification` | 上游文档声明的核验质量（**未实跑**，不是本工具实测） |
| `risk_notes` | 风控、ToS、凭据、社交副作用等风险 |
| `reuse_note` | 许可取舍、备选上游与不纳入项 |
| `alternatives` | 可选数组：`{repo,url,license,stars,pushed_at,note}` |
| `last_reviewed` | `YYYY-MM-DD` |

说明：`upstream_stars` / `upstream_pushed_at` / `platforms` / `alternatives` 是快照附加字段；`validate_catalog` 会校验类型。

## 3. `config.json`

```json
{
  "schema": "checkin-hub.config/v1",
  "enabled": ["jd-qiandao", "my-bank-command"],
  "adapters": {
    "my-bank-command": {
      "display_name": "我的银行签到包装器",
      "platform": "my-bank",
      "mode": "command",
      "command": ["python", "C:\\tools\\my_bank_checkin.py", "--json"],
      "timeout_seconds": 120,
      "env_allow": ["MY_BANK_PROFILE"],
      "cwd": "work"
    }
  }
}
```

规则（`validate_config` 严格执行，非法即退出码 2）：

- 顶层只允许 `schema` / `enabled` / `adapters`；`enabled` 必须全为已知 id（内置目录或 `config.adapters`）。
- `adapters.<id>.mode` 必须是 `"command"`。**内置 `agent-skill` 的 id 不允许在 `config.adapters` 中出现**（不能把命令挂到 Agent Skill 路由下）；内置 `command` 适配器（`trae-daily-checkin`、`dsh-checkin-all`、`hoyolab-auto-checkin`）则**必须**用同一 id 在此配置命令，否则 `plan` 显示 `missing`。
- `command`：非空字符串数组（argv），逐项非空、不含 NUL、可编码 UTF-8。**永远以 `shell=False` 执行，绝不经过 shell**，因此不需要（也不应该）做 shell 转义；`&`、`|`、`$(...)` 等只是普通实参。
- `timeout_seconds`：整数 `1..3600`，默认 `120`。超时会终止子进程（POSIX 杀进程组；Windows 用 `taskkill /F /T` 后兜底 `kill`），并记录 `error`。
- `env_allow`：环境变量名数组（匹配 `[A-Za-z_][A-Za-z0-9_]*`，最多 64 个）。子进程**只**拿到：`PATH`；Windows 额外拿到父进程的 `SystemRoot`、`ComSpec`、`TEMP`、`TMP`；以及 `env_allow` 列出的、父进程实际存在的变量。`CHECKIN_HUB_HOME`、`GITHUB_TOKEN`、代理、云凭据等不会自动继承；**不要**把凭据变量加入 `env_allow`，优先让上游用本机已登录会话。
- `cwd`：可选，必须是 home 下的相对路径（不能绝对/带盘符/含 `..`，解析后不得逃出 home）；目录必须已存在，否则该适配器记为 `error`。
- `display_name`（默认 id，≤80）、`platform`（默认 id，≤40）、`description`（可选，≤200）仅用于展示。
- 可选字段之外的键会被拒绝（防止拼写错误）。`enable` / `disable` 只改 `enabled`；用户确认前不调用。

## 4. 命令适配器 stdout 协议

命令退出码必须为 0；stdout 必须是 UTF-8（可带 BOM；非法 UTF-8 时回退 GB18030）的**单个 JSON 对象**：

```json
{
  "status": "verified",
  "message": "签到成功，已回读明细",
  "reward_amount": 10,
  "reward_unit": "京豆",
  "evidence": "官方明细：今日签到 +10 京豆"
}
```

| 字段 | 必填 | 约束 |
| --- | --- | --- |
| `status` | 是 | 必须是 8 个枚举之一（见 §5） |
| `message` | 否 | 字符串；控制字符清洗；超 500 字符截断 |
| `reward_amount` | 否 | 数值（非 bool、非字符串、非 `NaN`/`Infinity`、非负、有限）；提供时必须同时提供非空 `reward_unit` |
| `reward_unit` | 否 | 非空字符串，≤32 字符；不能脱离 `reward_amount` 单独出现 |
| `evidence` | 否 | 字符串（不支持对象/数组）；超 1000 字符截断；不得含凭据 |

失败语义（全部自动记为 `error`，**原始 stdout/stderr 不落盘**，只保存固定安全摘要与 `exit_code`）：

- 无法启动（找不到可执行文件/无权限）：`exit_code=null`；
- 超时：`exit_code=null`，消息注明超时秒数；
- 非零退出：`exit_code=N`，即便 stdout 是合法成功 JSON 也记为 `error`（不采用其 reward）；
- 空输出/坏 JSON/顶层不是对象/缺合法 `status`/字段类型非法/`NaN`：`exit_code=0`，消息为对应安全摘要；
- `message` 或 `evidence` 命中疑似凭据形态（Cookie 头、`Authorization`、`Bearer`、`password=`/`token=` 等字段、中文密码/验证码、GitHub token、JWT、私钥块）：拒收为 `error`，不保存原值；
- 额外字段被忽略，不会写入账本。

`run` **不执行** `agent-skill` 适配器：它们只会被列在 `agent_pending`，由 Agent 阅读已安装 SKILL.md 后执行，再调用 `record`。`run` 的退出码：正常完成（即使部分适配器记录为 `error`）为 0；输入/配置/数据错误为 2。

## 5. 状态枚举与语义

| status | 中文 | 含义 | `report --strict` |
| --- | --- | --- | --- |
| `verified` | 已核实 | 记录方看到了可回读的到账/完成证据 | 不计入需处理；计入已确认奖励 |
| `claimed_unverified` | 声称已完成（未核实） | 页面/toast 等声称完成，但无可靠回读证据 | **命中**；奖励单列，不计入已确认 |
| `already_done` | 今日此前已完成 | 今日在本次执行前已完成 | 不命中；奖励不计入已确认 |
| `login_required` | 需要登录 | 登录态失效或未登录，需用户本人在可见浏览器完成 | **命中** |
| `risk_control` | 触发风控 | 风控/验证码升级/账号异常；**立即停止该平台自动操作** | **命中** |
| `unavailable` | 暂不可用 | 活动未开放、无资格、接口/客户端不可用等 | 不命中 |
| `skipped` | 已跳过 | 用户未授权该动作、只读盘点、未选中等 | 不命中 |
| `error` | 出错 | 命令失败、超时、协议不符、网络/内部错误 | **命中** |

`verified` 只是记录方的标注，本工具不会独立登录平台核验到账；账本与报告不应被当作平台账单。

## 6. 账本 `ledger/<YYYY-MM-DD>.json`

```json
{
  "schema": "checkin-hub.ledger/v1",
  "date": "2026-12-26",
  "updated_at": "2026-12-26T02:30:00Z",
  "records": {
    "jd-qiandao": {
      "platform": "jd-qiandao",
      "status": "verified",
      "message": "签到成功并已回读明细",
      "reward_amount": 10,
      "reward_unit": "京豆",
      "evidence": "官方明细显示今日签到 +10 京豆",
      "source": "manual",
      "recorded_at": "2026-12-26T02:30:00Z"
    }
  }
}
```

- 日期严格为 `YYYY-MM-DD` 且真实存在；账本按日期分文件，互不影响。
- **同一平台重复记录覆盖为最新一条**（不追加）；若除 `recorded_at` 外字段完全一致，视为幂等：不重写文件并保留原 `recorded_at`。
- `source`：`manual`（`record` 命令）或 `command`（`run` 写入）；`command` 记录额外带 `exit_code`（整数或 `null`）。
- 原子写：同目录临时文件 → `fsync` → `os.replace`，失败清理临时文件；权限 0600。
- 写入前校验：`platform` 必须是已知 id（内置目录或 `config.adapters`）；金额非负有限且与单位成对；`message` ≤500、`evidence` ≤1000、`reward_unit` ≤32 字符（手动 `record` 超长直接报错，命令输出超长截断）；控制字符清洗；孤立代理项拒绝；疑似凭据形态的消息/证据**拒绝写入**（错误信息不回显原值）。
- 凭据拦截是保守启发式（见 `common.detect_secret_kind`），**不保证找全所有秘密**，也不是通用脱敏器；根本规则是不要把凭据放进消息或证据。

## 7. 报告 `report [--date] [--json] [--strict]`

JSON 顶层：`schema`（`checkin-hub.report/v1`）、`date`、`generated_at`、`summary`、`verified_rewards`、`claimed_rewards`、`needs_attention`、`platforms`、`unrecorded`。

- `summary`：`known`、`recorded`、`known_recorded`、`unknown_recorded`、`unrecorded_known`、`needs_attention_count`、`strict_failed`、`by_status`（8 个状态全量计数）。
- `verified_rewards`：**仅 `verified`** 且带金额的记录按 `reward_unit` 汇总：`[{unit, amount, platforms}]`（Decimal 精确求和，0.1+0.2=0.3）。
- `claimed_rewards`：`claimed_unverified` 按单位单列，**不计入** `verified_rewards`；`already_done` 等其它状态的金额不进入任何汇总。
- `needs_attention`：`login_required` / `risk_control` / `error` / `claimed_unverified` → 平台 id 列表（空列表也保留键）。`strict_failed = needs_attention_count > 0`。
- `platforms`：当前已知平台（目录顺序：内置目录在前，自定义命令按 id 排序）全部列出，未记录的显示 `recorded=false, status=null, status_label="未记录"`；若账本含已不在目录中的平台，也会列出并标注「不在当前目录」（`known=false`）。
- `--strict`：`strict_failed` 为真时退出码 1，否则 0；与 `--json` 可同时使用。其他错误仍为 2。

## 8. `crawl_github.py` 输出（补充）

`raw.json`（每个查询的原始 items 与失败记录）、`results.json`（按 `full_name` 去重合并 `matched_queries`）、`classified.json`（`daily_reward_candidate` / `reference_multi_platform` / `excluded`，每项带 `reasons` 与 `signals`）、`query_totals.json`（每个查询的 `ok/total_count/fetched_count/error`）、`summary.md`。自动分类只是 name+description 的确定性关键词初筛，**不是人工审计**，也不代表许可或安全审查。token 只从 `GITHUB_TOKEN` / `GH_TOKEN` 读取并放入请求头，不写入输出或日志；`--fixture` 模式完全不联网、不读取 token。
