# NOTICE

## 原创部分

`checkin-hub-skill`（本仓库）中所有原创内容——包括 `SKILL.md`、CLI 与库源码（`scripts/checkin_hub.py`、`scripts/checkin_hub_lib/`、`scripts/crawl_github.py`）、`adapters/catalog.json` 的原创编排与编目、`references/` 文档、测试与 CI 配置——版权归 uppercrusteve 所有，按根目录 `LICENSE`（MIT License，Copyright (c) 2026 uppercrusteve）授权。

## 不包含、不重分发第三方代码

- 本仓库**不包含、不打包、不重分发任何第三方签到脚本、Skill、提示词、参考资料或资源文件**。
- 本仓库不安装、不自动启用任何第三方 Skill；用户需自行从上游仓库获取并安装。
- `adapters/catalog.json` 仅记录公开调研得到的事实元数据（仓库名、URL、许可标识、★、pushed 时间、机制/风险摘要与路由名），用于让用户识别和自行安装其选择的实现；所有上游仓库、代码、文档、名称与商标归各自作者/权利人所有，并受各自许可约束。
- `references/catalogue.md` 中的调研事实、数字与短引仅来自公开 GitHub API 与公开 README/SKILL.md 的核读，未复制上游代码或完整提示词。
- 上游许可快照（2026-12-26）：本目录主动作为路由的 MIT 上游保留其作者的全部权利；`XiaoYiWeio/bili-checkin`（无许可证）仅作为 experimental 参考索引，不复制任何内容；AGPL-3.0（`qixing-jk/all-api-hub`）、含 Cloudflare bypass/OTP 的 `aceHubert/newapi-ai-check-in`（BSD-2-Clause）等仅做说明性参考，不纳入可执行路由、不复制代码。
- 参考到的上游及其许可、角色见 `upstream.md`。

## 商标与平台

京东京豆、WorkBuddy、Qoder、Trae、WPS 灵犀、MiniMax、豆包、New API、HoYoLAB、抖音、哔哩哔哩等名称与商标归各自权利人所有。本仓库与上述平台及上游作者无隶属、合作或背书关系。

## 免责声明

本工具只编排用户本人已授权个人账号的日常积分/额度/连续签到，不代登录、不绕过验证码或风控、不虚拟定位、不做考勤代签或航班值机、不保存凭据。第三方平台的自动化规则与接口随时可能变化，使用前请自行评估平台条款并审计上游实现；因使用本工具或任何上游造成的账号、积分或数据损失由使用者自行承担。
