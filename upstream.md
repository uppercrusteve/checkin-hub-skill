# 上游归属与使用边界（upstream）

本仓库是**原创的聚合编排器**：我们只写目录、发现、计划、隔离执行、账本与报告，**不复制、不转售、不重分发任何上游的代码、提示词、脚本、文档或资源**。下表列出被索引/参考的上游及其在 2026-12-26 快照中的许可与角色；事实元数据来自公开 GitHub API 与公开 README/SKILL.md 核读，所有权利归原作者。

## 1. 内置目录中作为主选路由的上游（仅路由，不打包）

| 适配器 id | 上游 | 快照许可 | 角色 | 许可义务/备注 |
| --- | --- | --- | --- | --- |
| `jd-qiandao` | [uppercrusteve/jd-qiandao-skill](https://github.com/uppercrusteve/jd-qiandao-skill) | MIT | agent-skill 主选 | 未复制其代码/提示词；如未来复用须保留其版权与 MIT 声明 |
| `workbuddy-checkin` | [Coco-katarina/workbuddy-checkin](https://github.com/Coco-katarina/workbuddy-checkin) | MIT | agent-skill 主选 | 同上；仅目录引用仓库名与摘要 |
| `trae-daily-checkin` | [bluechonk/trae-daily-checkin](https://github.com/bluechonk/trae-daily-checkin) | MIT | command 主选（需用户自配命令） | 无 SKILL.md；未复制其 CDP 代码 |
| `dsh-checkin-all` | [AIcivilization/dsh-checkin-all](https://github.com/AIcivilization/dsh-checkin-all) | MIT | command 主选（DSH 插件，需用户自配命令） | 未复制其 provider/插件代码 |
| `self-checkin` | [littlebordercollie/self-checkin-skill](https://github.com/littlebordercollie/self-checkin-skill) | MIT | agent-skill 可选 | 未复制其脚本/提示词 |
| `newapi-checkin` | [dnlcao/newapi-checkin-skill](https://github.com/dnlcao/newapi-checkin-skill) | MIT | agent-skill 可选 | 未复制其脚本/文档；注意其上游会把 Cookie 部署到 VPS |
| `hoyolab-auto-checkin` | [Qudrattk2/hoyolab-auto-checkin](https://github.com/Qudrattk2/hoyolab-auto-checkin) | MIT | command experimental（仅索引） | 未复制混淆工作流/脚本 |
| `douyin-streak-checkin` | [wangshuo159/muse-douyin-streak-checkin](https://github.com/wangshuo159/muse-douyin-streak-checkin) | MIT | agent-skill experimental（默认只读） | 未复制其提示词/evals；会真实发私信 |
| `bilibili-checkin` | [XiaoYiWeio/bili-checkin](https://github.com/XiaoYiWeio/bili-checkin) | **unknown（无许可证）** | agent-skill experimental 仅参考 | **不复制任何代码/文案/脚本**；不默认启用 |
| `agent-auto-signin` | [wang448721577/agent-auto-signin](https://github.com/wang448721577/agent-auto-signin) | MIT | agent-skill 可选 | 未复制其脚本 |

## 2. 目录 `alternatives`/文档中引用的备选与参考（仅索引）

| 上游 | 快照许可 | 角色 |
| --- | --- | --- |
| [guorongtang/jd-bean-claim](https://github.com/guorongtang/jd-bean-claim) | MIT | JD 备选 |
| [niuding/jd-daily-beans-skill](https://github.com/niuding/jd-daily-beans-skill) | MIT | JD 备选（需外部 agent-browser-cli） |
| [oracis/workbuddy-checkin](https://github.com/oracis/workbuddy-checkin) | MIT | WorkBuddy 备选（仅主包路线参考；bridge 不采用） |
| [EagleRanger/wb-daily-checkin](https://github.com/EagleRanger/wb-daily-checkin) | MIT | WorkBuddy UI 兜底参考 |
| [L0NE-6/WorkBuddy-Daily](https://github.com/L0NE-6/WorkBuddy-Daily) | MIT | WorkBuddy 脚本参考（不整包纳入） |
| [88lin/workbuddy-auto-signin](https://github.com/88lin/workbuddy-auto-signin) | MIT | WorkBuddy 引擎蓝本参考（非 Skill） |
| [auphaser/trae-work-checkin-plus](https://github.com/auphaser/trae-work-checkin-plus) | MIT | Trae Agent Skill 备选（高风险灰区，不默认） |
| [tuxinlab/credit-checkin](https://github.com/tuxinlab/credit-checkin) | MIT | 适配器架构参考（非 Skill） |
| [huututu939/heybox-checkin](https://github.com/huututu939/heybox-checkin) | MIT | 仅架构/对账参考（不在目录） |
| [Sitoi/dailycheckin](https://github.com/Sitoi/dailycheckin) | MIT | B 站等站点的许可代码来源参考（集合脚本，非 Agent Skill，不整体嵌入；如复用须逐模块审计并保留声明） |
| [XiaoYiWeio/openclaw-skill-bilibili-live-checkin](https://github.com/XiaoYiWeio/openclaw-skill-bilibili-live-checkin) | unknown（无许可证） | 仅索引，不复制 |
| [aceHubert/newapi-ai-check-in](https://github.com/aceHubert/newapi-ai-check-in) | BSD-2-Clause | 仅分层设计参考；**含 Cloudflare bypass/OTP，绕过能力不可复用、不纳入** |
| [qixing-jk/all-api-hub](https://github.com/qixing-jk/all-api-hub) | AGPL-3.0 | 仅参考站点清单/余额语义；**强著佐权，禁止拷贝进 MIT 项目** |
| [wangshuo159/muse-douyin-streak-checkin](https://github.com/wangshuo159/muse-douyin-streak-checkin) | MIT | 见主表（实验，默认只读） |

## 3. 明确排除、不进入目录

考勤代签/考勤辅助（cxOrz/chaoxing-signin、CncCbz/xybSign、dqldql/fuck_moguding、zimo0o0omiz/auto-sign、Han-maker-wp/xuexitong-cli-skill、yuhang1995/checkin-mate-feishu、weideng095-creator/feishu-checkin-skill）、航班值机（bee-san/airplane-checkin-skill、JustinTSmith/airline-checkin-skill、JskifterJ/checkin-pilot）、习惯/健康（adamdaw/checkin、iizcm/habit-tracker-skill、dontttbefly-sketch/kongbei-checkin）、形式化模型检验（roquess/model-checking-skills）、UI 设计（gdut4140/summer-checkin-ui-skill），以及无许可+已归档+密码/Cookie 登录的 linux.do 方案（doveppp/linuxdo-checkin）。完整理由与快照数字见 `references/catalogue.md`。

> 上述列表仅用于归属说明与事实索引，不表示原作者对本项目的认可或合作。若你是上游作者并希望更正索引信息，请通过仓库 issue 联系。
