# 签到生态调研摘要与目录取舍（快照 2026-12-26）

> 数据来源：`checkin-recon` 的公开只读调研快照（`landscape.json`，schema `checkin-recon.landscape/v1`，生成时间 2026-12-26T10:35:54+08:00；由本仓库 `scripts/crawl_github.py` + `adapters/search_queries.json` 可复现仓库搜索部分）。**未运行任何第三方脚本、未登录任何平台、未验证上游当前可用性或到账**。表中 ★/fork/许可/pushed 均为 2026-12-26 GitHub API 快照，会随时间变化；`skill_type` 与采用建议来自对公开 README/SKILL.md 的文档核读，不构成安全审计或背书。

## 1. 快照口径

| 指标 | 数值 |
| --- | --- |
| GitHub repository search 查询 | 24 条，全部成功（24/200，0 限流/失败） |
| 返回条目 / 去重仓库 | 509 条 / 418 个唯一仓库 |
| 星≥1 且（2026 年有推送或经典 ≥300★）的过滤池 | 176 个 |
| 人工核实候选（repo 元数据 + README 全部 200） | 49 项（抓取到 SKILL.md 的 30 项） |
| 日常奖励目标 / 明确排除 | 34 项 / 15 项 |
| 排除类别分布 | 考勤代签 4、考勤辅助 3、航班值机 3、习惯/健康 3、形式化模型检验 1、UI 设计 1 |
| 另列 exclude | `doveppp/linuxdo-checkin`（日常奖励域，但无许可+已归档+密码/Cookie 登录，不采纳） |

搜索噪音提醒：`checkin skill` / `daily checkin` 会大量命中「initial checkin」提交说明、UI 技能、习惯打卡、模型检验、航司值机；本目录以人工核实后的 kind 白名单收录，**不按关键词或星数自动收录**；`crawl_github.py` 的自动分类只是初筛（不是人工审计）。

## 2. 内置目录（`adapters/catalog.json`，共 10 个适配器）

`agent-skill` = Agent 读取本机已安装的 SKILL.md 后在已登录浏览器执行；`command` = 上游不是标准 SKILL.md 包，仅声明路由，由用户在 `config.adapters` 用同一 id 配置经审计的 argv 命令后 `run` 才执行。本仓库**不包含、不重分发任何上游代码或提示词**。

| id | 平台 | 模式 | 分级 | 主选上游（★/fork · 许可 · pushed） | 类型 | 取舍说明 |
| --- | --- | --- | --- | --- | --- | --- |
| `jd-qiandao` | 京东 | agent-skill | recommended | [uppercrusteve/jd-qiandao-skill](https://github.com/uppercrusteve/jd-qiandao-skill) · 2/2 · MIT · 2026-12-25 | agent_skill | 到账证据链/假阳性判据/风控边界最严谨，但年轻小星；需人工登录/过验证码，不碰购物/支付/评价 |
| `workbuddy-checkin` | WorkBuddy | agent-skill | recommended | [Coco-katarina/workbuddy-checkin](https://github.com/Coco-katarina/workbuddy-checkin) · 60/8 · MIT · 2026-08-18 | agent_skill | Skill 形态首选；读取本机登录态+私有接口，accessToken 等同账号密码，仅本人机器；不采用 bridge/调试端口 |
| `trae-daily-checkin` | Trae CN | command | recommended | [bluechonk/trae-daily-checkin](https://github.com/bluechonk/trae-daily-checkin) · 13/3 · MIT · 2026-10-23 | browser_automation | CDP+UI 回读，避免令牌解密/设备指纹；无 SKILL.md，需自配命令；`--force` 重启可能中断会话 |
| `dsh-checkin-all` | 多平台（Qoder/WPS 灵犀/MiniMax/豆包/文心搭子/CodeArts 等 16+ 服务） | command | recommended | [AIcivilization/dsh-checkin-all](https://github.com/AIcivilization/dsh-checkin-all) · 27/8 · MIT · 2026-12-22 | agent_skill（DSH 插件） | 与聚合形态最接近的蓝本；非标准 SKILL.md，需自配命令；读多 App 凭据、DIY HTTP 权限面大；Epic 领取不在本工具范围 |
| `self-checkin` | 豆包工作 / WorkBuddy / WPS 灵犀 | agent-skill | optional | [littlebordercollie/self-checkin-skill](https://github.com/littlebordercollie/self-checkin-skill) · 0/0 · MIT · 2026-12-19 | agent_skill | 唯一已核实的豆包 MIT Skill（三合一）；文档红线强但代码薄、★0，需自行审计；多平台蓝本仍是 dsh-checkin-all |
| `newapi-checkin` | New API 中转站 | agent-skill | optional | [dnlcao/newapi-checkin-skill](https://github.com/dnlcao/newapi-checkin-skill) · 0/0 · MIT · 2026-06-12 | agent_skill | 唯一匹配的 MIT Codex Skill；上游会抓 Cookie 并部署到 VPS cron，凭据离开本机、未见回读到账判据，★0，仅可选且不得把 Cookie 写入本工具 |
| `hoyolab-auto-checkin` | HoYoLAB | command | experimental | [Qudrattk2/hoyolab-auto-checkin](https://github.com/Qudrattk2/hoyolab-auto-checkin) · 165/0 · MIT · 2026-12-26 | API_cli | 高星活跃但为 Actions 脚本（工作流文件名混淆、ltoken_v2 存 Secrets、多账号）；游戏第三方自动化有封禁/ToS 风险；仅索引，不默认启用 |
| `douyin-streak-checkin` | 抖音火花 | agent-skill | experimental | [wangshuo159/muse-douyin-streak-checkin](https://github.com/wangshuo159/muse-douyin-streak-checkin) · 6/0 · MIT · 2026-12-05 | agent_skill | 唯一高质量抖音火花续签 Skill，但会**真实向联系人发私信**；默认只读盘点，仅用户当次明确授权才可写；非默认 |
| `bilibili-checkin` | 哔哩哔哩 | agent-skill | experimental | [XiaoYiWeio/bili-checkin](https://github.com/XiaoYiWeio/bili-checkin) · 3/0 · **unknown（无许可证）** · 2026-03-19 | agent_skill | 无 LICENSE，仅索引参考、不复制代码、不默认启用；上游要求 F12 提取并本地保存 Cookie（与本工具边界冲突），验证声明弱；许可替代参考见 Sitoi（MIT，集合脚本非 Skill） |
| `agent-auto-signin` | 9 个 AI 桌面客户端（WorkBuddy/Trae/MiniMax/豆包/扣子/智谱清言/AS Studio/ima/文心搭子） | agent-skill | optional | [wang448721577/agent-auto-signin](https://github.com/wang448721577/agent-auto-signin) · 11/0 · MIT · 2026-10-24 | agent_skill | 九端统一编排、API 类与 Windows UIA 解耦；Windows 专用、读本机登录态，Trae 自曝 2026-10-18 起 code 9004 策略变更；与 dsh-checkin-all/self-checkin 重叠，作 optional 备选 |

## 3. 平台覆盖与同平台取舍

| 平台 | 主选（目录 id） | 备选/参考（写于 `alternatives` 与本文） | 关键风险 |
| --- | --- | --- | --- |
| 京东 | `jd-qiandao`（uppercrusteve） | [guorongtang/jd-bean-claim](https://github.com/guorongtang/jd-bean-claim) · 0/5 · MIT · 2026-10-15（浏览器对账指令包，无需导出 Cookie，★0 且 10 月后未更新）；[niuding/jd-daily-beans-skill](https://github.com/niuding/jd-daily-beans-skill) · 3/1 · MIT · 2026-11-08（依赖外部 agent-browser-cli） | 人工登录/验证码；不碰购物/支付/评价 |
| WorkBuddy | `workbuddy-checkin`（Coco-katarina） | [oracis/workbuddy-checkin](https://github.com/oracis/workbuddy-checkin) · 4/1 · MIT · 2026-11-08（主包只收显式 token；bridge/legacy 不采用）；[EagleRanger/wb-daily-checkin](https://github.com/EagleRanger/wb-daily-checkin) · 2/0 · MIT · 2026-12-12（Windows 坐标点击兜底）；[L0NE-6/WorkBuddy-Daily](https://github.com/L0NE-6/WorkBuddy-Daily) · 913/366 · MIT · 2026-12-21（API_cli，45 项任务面过广）；[88lin/workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin) · 3359/283 · MIT · 2026-12-24（API_cli 引擎蓝本，非标准 Skill，仅参考） | 本机凭据读取、私有接口易失效、多账号/养号风险 |
| Trae | `trae-daily-checkin`（bluechonk，command） | [auphaser/trae-work-checkin-plus](https://github.com/auphaser/trae-work-checkin-plus) · 2/0 · MIT · 2026-09-19（Agent Skill，但令牌解密+设备指纹对齐，风险更高不默认）；[wang448721577/agent-auto-signin](https://github.com/wang448721577/agent-auto-signin) · 11/0 · MIT · 2026-10-24 | CDP 重启客户端；ui 选择器脆弱；接口路线有策略变更（code 9004） |
| Qoder / WPS 灵犀 / MiniMax / 豆包 / 文心搭子 / CodeArts 等 | `dsh-checkin-all`（AIcivilization，command） | 豆包/WPS 另见 `self-checkin`（littlebordercollie）；[tuxinlab/credit-checkin](https://github.com/tuxinlab/credit-checkin) · 5/1 · MIT · 2026-12-23（API_cli，契约驱动/按日幂等/漂移告警，仅架构参考）；[wang448721577/agent-auto-signin](https://github.com/wang448721577/agent-auto-signin) | 读多 App 凭据+多账号+自定义 HTTP；免费资格变化（Qoder 2026-11 起返回 no_eligible_activity）；MiniMax refresh token 一次性，多账号并发互踢 |
| 抖音 | `douyin-streak-checkin`（wangshuo159，experimental） | 仅此一项高质量 Skill；无备选 | **真实发私信**社交副作用；默认只读、本人当次授权 |
| New API | `newapi-checkin`（dnlcao） | [aceHubert/newapi-ai-check-in](https://github.com/aceHubert/newapi-ai-check-in) · 280/372 · BSD-2-Clause · 2026-12-17（含 Cloudflare bypass/OTP/密码登录，**绕过能力不可复用、不纳入**）；[qixing-jk/all-api-hub](https://github.com/qixing-jk/all-api-hub) · 5518/384 · **AGPL-3.0** · 2026-12-26（强著佐权，禁止拷贝，仅参考站点清单/余额语义） | Cookie 离机到 VPS；WAF；★0 需审计 |
| HoYoLAB | `hoyolab-auto-checkin`（Qudrattk2，experimental command） | [huututu939/heybox-checkin](https://github.com/huututu939/heybox-checkin) · 31/0 · MIT · 2026-12-24（Android/多站点，仅参考，不在目录） | 游戏第三方自动化封禁/限流；ltoken_v2 存 Secrets；工作流混淆 |
| 哔哩哔哩 | `bilibili-checkin`（XiaoYiWeio，experimental，**无许可仅参考**） | [Sitoi/dailycheckin](https://github.com/Sitoi/dailycheckin) · 8785/1349 · MIT · 2026-07-09（collection，多站点脚本含 bilibili 模块，**非 Agent Skill**，须逐站点审计后自研或保留 MIT 声明有限复用，不整体嵌入）；[XiaoYiWeio/openclaw-skill-bilibili-live-checkin](https://github.com/XiaoYiWeio/openclaw-skill-bilibili-live-checkin) · 1/0 · unknown · 2026-03-12（无许可，仅直播签到参考） | 无许可不可复制；Cookie 提取/本地保存；投币/弹幕写操作与风控；无到账回读 |

### 未纳入目录的平台

- **linux.do**：`doveppp/linuxdo-checkin`（★328，fork 490，license=null，archived=true，pushed 2026-03-09）无许可、已归档、依赖密码/Cookie 自动登录，recon 采用建议 `exclude`；不采纳。
- **飞书考勤**：命中项 `weideng095-creator/feishu-checkin-skill`（★1，MIT，2026-12-05）、`yuhang1995/checkin-mate-feishu`（★2，unknown，2024-03-08）、`Han-maker-wp/xuexitong-cli-skill`（★12，MIT，2026-12-19）均属考勤提醒/教育考勤域，即使合规（只提醒不代打、拒绝伪造）也不是日常积分奖励，**全部排除**。
- **酒店/活动/访客签到** 等不在 34 项目标内，不收录。

## 4. 明确排除的 15 项（不进入聚合适配器，即使许可宽松也不复用）

| 仓库 | ★ | 许可 | pushed | 类别 | 排除理由（公开文档观察） |
| --- | --- | --- | --- | --- | --- |
| [cxOrz/chaoxing-signin](https://github.com/cxOrz/chaoxing-signin) | 1844 | MIT | 2024-10-14 | attendance_fraud | 超星学习通自动监测+代签（普通/拍照/手势/位置/二维码），已归档 |
| [CncCbz/xybSign](https://github.com/CncCbz/xybSign) | 233 | Apache-2.0 | 2025-03-24 | attendance_fraud | 校友邦自动签到，README 宣称提供「异地打卡」 |
| [dqldql/fuck_moguding](https://github.com/dqldql/fuck_moguding) | 1 | WTFPL | 2021-04-02 | attendance_fraud | 蘑菇钉实习考勤代签，可配置伪造位置（明文账密） |
| [zimo0o0omiz/auto-sign](https://github.com/zimo0o0omiz/auto-sign) | 350 | unknown | 2021-06-02 | attendance_fraud | 今日校园自动签到，支持伪造图片/定位/额外字段，已归档 |
| [Han-maker-wp/xuexitong-cli-skill](https://github.com/Han-maker-wp/xuexitong-cli-skill) | 12 | MIT | 2026-12-19 | attendance_assist | 学习通作业/签到辅助；拒绝伪造证据，但属教育考勤域，不纳入 |
| [yuhang1995/checkin-mate-feishu](https://github.com/yuhang1995/checkin-mate-feishu) | 2 | unknown | 2024-03-08 | attendance_assist | 飞书缺卡提醒机器人（只读考勤+发消息），非签到自动化 |
| [weideng095-creator/feishu-checkin-skill](https://github.com/weideng095-creator/feishu-checkin-skill) | 1 | MIT | 2026-12-05 | attendance_assist | 飞书定位考勤：只提醒不代打、拒模拟位置；合规但不属积分奖励域 |
| [bee-san/airplane-checkin-skill](https://github.com/bee-san/airplane-checkin-skill) | 3 | MIT | 2026-11-04 | flight_airline | 多航司自助值机 Playwright 流程（需人工声明/隐私 PII） |
| [JustinTSmith/airline-checkin-skill](https://github.com/JustinTSmith/airline-checkin-skill) | 0 | unknown | 2026-07-27 | flight_airline | 航班提前 24h 自动值机+登机牌下载；无许可证 |
| [JskifterJ/checkin-pilot](https://github.com/JskifterJ/checkin-pilot) | 0 | MIT | 2026-12-22 | flight_airline | 航班值机+Apple Wallet 登机牌，本地 PII |
| [roquess/model-checking-skills](https://github.com/roquess/model-checking-skills) | 2 | MIT | 2026-06-17 | formal_model_checking | TLA+/SPIN/NuSMV 形式化模型检验，与签到无关 |
| [adamdaw/checkin](https://github.com/adamdaw/checkin) | 1 | MIT | 2026-08-26 | habit_wellness | 每小时习惯/自省打卡 + start/end-day skills |
| [iizcm/habit-tracker-skill](https://github.com/iizcm/habit-tracker-skill) | 0 | unknown | 2026-07-26 | habit_wellness | 习惯追踪占位 Skill（无许可证） |
| [dontttbefly-sketch/kongbei-checkin](https://github.com/dontttbefly-sketch/kongbei-checkin) | 0 | MIT | 2026-11-14 | habit_wellness | 运动/饮食/体重习惯打卡 PWA+飞书多维表 |
| [gdut4140/summer-checkin-ui-skill](https://github.com/gdut4140/summer-checkin-ui-skill) | 14 | MIT | 2026-09-03 | ui_design | 自习室配色衍生的 Web UI 质感优化 Skill，与签到无关 |

## 5. 许可与复用红线

- **MIT（快照 32/49）**：可复用但须保留版权与许可声明；MIT 只授予代码权利，不授予平台账号、积分或 API 使用权，也不代表平台条款允许自动化。**本仓库选择不直接复用任何上游代码**，只声明路由；如未来引入代码，须逐文件保留声明并重新审计。
- **Apache-2.0（1）**：`CncCbz/xybSign`（可复用但类别为考勤代签，整体排除）。**BSD-2-Clause（1）**：`aceHubert/newapi-ai-check-in`（含 Cloudflare bypass，绕过部分不得纳入）。**WTFPL（1）**：`dqldql/fuck_moguding`（类别排除）。
- **AGPL-3.0（1）**：`qixing-jk/all-api-hub` 强著佐权，不得拷贝进 MIT/闭源聚合器，仅参考。
- **无许可/未识别（快照 13 项）**：`license=null` 或 `NOASSERTION` 一律仅摘要参考，不复制代码、文案、脚本。目录中仅 `bilibili-checkin`（XiaoYiWeio，unknown）作为 **experimental 非默认参考**出现，并在 `risk_notes`/`reuse_note` 明确不可复制、不默认启用；其余无许可项（Litre-WU/SignIn-Skill ★14、dreamsoldierwang doubao-daily-checkin ★2、LiuKay ★5、doveppp、QGN6NSN、5canx、MUHUIX/AgentHub、XiaoYiWeio/openclaw live ★1 等）仅列于备选/参考说明。
- 排除类别即使 MIT/Apache 也不复用：考勤代签/考勤辅助、航班值机、习惯/健康、UI 设计、形式化检验均不进入聚合适配器。

## 6. 核实发现与诚实边界

1. **生态重心**：2026 新库大量围绕 AI 桌面客户端额度（WorkBuddy/Qoder/Trae/MiniMax/豆包/WPS 灵犀/CodeArts），形态是「读本机登录态→调私有接口」或「CDP/坐标/UIA 点 UI」；前者随版本易失效（EagleRanger v1 内部接口已失效、tswyg 记录 Qoder 2026-11-20 取消签到、88lin 记录 Qoder 免费版资格变化），后者免令牌解密但依赖窗口/分辨率/文案。
2. **高星与 Skill 形态错位**：高星多为脚本/集合/桌面工具（Sitoi ★8785、88lin ★3359、L0NE-6 ★913、Qudrattk2 ★165），带 SKILL.md 的多为 ★0–60 新库；选型采用「引擎看高星成熟库 + Skill 形态/验收看新库」，并要求集成前代码审计。
3. **验证质量全是文档声明**：文档最强的是 uppercrusteve（接口/余额/明细三证据、延迟≥2.5s 回读、3 轮判受限）、huututu939（奖励对账账本）、tuxinlab（契约漂移绝不误记成功）、littlebordercollie（禁假记账）、88lin、AIcivilization、L0NE-6、weideng095（只读回读）；**均未在本项目实跑**，不能当作已验证可用。
4. **本聚合器的状态机取舍**：账本使用 8 个状态（`verified` / `claimed_unverified` / `already_done` / `login_required` / `risk_control` / `unavailable` / `skipped` / `error`）；只把有回读证据的记为 `verified`，UI 声称完成记 `claimed_unverified` 且不计入已确认；不把 HTTP 200 或按钮变灰当成功；不自动安装、不自动启用、不执行 agent-skill、不保存凭据。
5. **局限**：快照为单次搜索（每查询前 30 条 best-match，不是全量普查）；部分大仓库未逐文件审计，仅依据 README/SKILL.md/顶层 tree；`crawl_github.py --fixture` 的离线测试与仓库搜索可复现抓取，但人工核实/许可判断依赖本快照；上游指标、许可、接口与平台条款随时变化，采用前请重跑爬虫并人工复核。
