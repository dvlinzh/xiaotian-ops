# CLAUDE.md

## 项目是什么

本地宝「天天周末」客服 chatbot 的项目仓库。项目本身就是作品，不另做作品集目录。当前聚焦一条退款链路：bot 核验订单、金额与政策版本，生成退款申请工单，客服在工作台逐个确认后手动退款。

## 当前阶段

设计阶段（DRAFT）。需求说明、场景清单、退款链路设计、流程图、三屏草图已完成；可点击样机尚未实现。

## 目录

- `README.md`：项目入口与阅读顺序
- `context.md`：核心术语表（中文 / English / 一句话定义）
- `design.md`：前端设计指导（待补）
- `docs/refund-chain-design.md`：退款链路的完整设计文档
- `docs/requirements.md`：需求说明
- `docs/scenarios-v0.md`、`docs/scenarios-v0.xlsx`、`docs/scenarios-v1.xlsx`：场景×诉求×权限清单
- `docs/evidence/`：脱敏真实素材，不提交、不发布
- `docs/archive/`：旧 PRD 与旧稿
- `prototype/`：流程图、三屏草图与后续可点击样机
- `scripts/`：生成场景 xlsx 的脚本

## 技术栈（当前）

- 静态 HTML + CSS + 原生 JavaScript；无框架、无构建、无后端。
- 样机单文件可双击打开；本地预览用 `python -m http.server 8000`。
- 若后续引入框架、构建工具或后端，先更新本节再写代码。

## 常用命令

- 看流程图：双击 `prototype/refund-flow.html`
- 看三屏草图：双击 `prototype/refund-sketch.html`
- 本地预览：`python -m http.server 8000`，访问 `http://localhost:8000/prototype/`
- 重新生成场景 xlsx：`python scripts/build_scenario_xlsx_rebuild.py`（需要 openpyxl）

## 项目约定

- 面向用户的文档用中文；文件名用英文小写与连字符。
- 所有示例对话、数字、工单必须标注来源：`示例对话 · 记忆重建`、`示例数字 · 非实测`、`示例工单 · 记忆重建`。不得伪装成真实数据。
- 真实客服对话先取得同意并脱敏（手机号、订单号、姓名、病情）；原始素材只放 `docs/evidence/`，该目录不提交、不发布。
- bot 不执行资金操作；所有退款由客服在工作台退款模块逐个确认后手动执行。
- 对话像真人，不给承诺（不说「可以的」）；任何情况先查后台；每个产品的退款规则不同，必须查系统；信息不全补问；不会找订单给语言引导。
- 材料先由 bot 收集；提供不了追问一次；识别到编造或搪塞就停止追问，整理情况交人工。
- 对顾客说「交给供应商/领导」，不说内部称呼「客服」。
- 改设计先改 `docs/refund-chain-design.md`，再同步 `prototype/` 与 `context.md`。

## 非目标

- 不在第一版做真后端、真实支付/退款接口、prompt 调优。
- 不把未脱敏的客服对话放进仓库或发布路径。
- 不把内部评审记录当成对外文案。

## Skill routing

When the user's request matches an available skill, invoke it via the Skill tool. Route only to skills in the session's available-skills list; answer directly for quick questions or small scoped edits.

Key routing rules:
- Product ideas/brainstorming → invoke /office-hours
- Strategy/scope → invoke /plan-ceo-review
- Architecture → invoke /plan-eng-review
- Design system/plan review → invoke /design-consultation or /plan-design-review
- Full review pipeline → invoke /autoplan
- Bugs/errors → invoke /investigate
- QA/testing site behavior → invoke /qa or /qa-only
- Code review/diff check → invoke /review
- Visual polish → invoke /design-review
- Ship/deploy/PR → invoke /ship or /land-and-deploy
- Save progress → invoke /context-save
- Resume context → invoke /context-restore
- Author a backlog-ready spec/issue → invoke /spec
