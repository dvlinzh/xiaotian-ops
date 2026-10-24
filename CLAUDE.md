# CLAUDE.md

## 项目是什么

本地宝「天天周末」客服 chatbot 的项目仓库。项目本身就是作品，不另做作品集目录。当前聚焦一条退款链路：bot 核验订单、金额与政策版本，生成退款申请工单，客服在工作台逐个确认后手动退款。

## 当前阶段

实现阶段（真实全栈 demo）。需求、场景清单、退款链路设计、工单 schema、评测设计已完成；React + FastAPI v1 已实现并通过验收，后续改动先同步设计文档与 OpenSpec。

## 目录

- `backend/`：FastAPI、SQLAlchemy/SQLite、LangGraph Agent、模型设置、pytest
- `frontend/`：React + Vite + TypeScript 应用（顾客聊天、工作台、设置）
- `../ttzmchatbot-eval/`：评测机独立仓库（YAML 测试集、白盒跑批、规则 + Jev + 人工评审、校准、CLI 门禁）
- `README.md`：项目入口与启动方式
- `context.md`：核心术语表（中文 / English / 一句话定义）
- `design.md`：前端设计指导
- `docs/refund-chain-design.md`：退款链路的完整设计文档
- `docs/requirements.md`：需求说明
- `docs/scenarios-v0.md`、`docs/scenarios-v0.xlsx`、`docs/scenarios-v1.xlsx`：场景×诉求×权限清单
- `docs/ticket-schema.md`、`docs/eval-refund.md`：工单字段与评测设计
- `docs/adr/`：架构决策记录（耐久决策，不记录日常小改动）
- `docs/evidence/`：脱敏真实素材，不提交、不发布
- `docs/archive/`：旧 PRD、旧稿与历史评审
- `docs/designs/`：设计说明与最终视觉稿（`workbench-mockups/r-*.html`）
- `openspec/`：OpenSpec change 与规格
- `scripts/`：生成场景 xlsx 的脚本

## 技术栈（当前）

- 前端：React + Vite + TypeScript。
- 后端：FastAPI + uvicorn + SQLAlchemy + SQLite。
- Agent：LangGraph + DeepSeek（OpenAI 兼容，模型可在设置页配置）；v1.1 使用七节点图（screen → rewrite → understand → lookup → verify → resolve → respond）。
- 政策文本：`refund_rules` 表，随工单快照保存；v1 不接向量检索。
- 评测：独立仓库 `../ttzmchatbot-eval`；YAML 测试集、白盒跑批、规则 + Jev 事实口径 + 人工评审与校准。
- 鉴权：JWT，角色 customer / agent / supervisor。
- 测试：pytest；前端 `npm run build` 与 TypeScript 检查。

## 常用命令

- 后端：`cd backend && uvicorn app.main:app --reload --port 8000`
- 前端：`cd frontend && npm install && npm run dev`
- 后端测试：`cd backend && pytest`
- 前端构建：`cd frontend && npm run build`
- 重建示例数据：`cd backend && python -m app.seed --force`
- 评测门禁：`cd ../ttzmchatbot-eval/backend && python scripts/eval_gate.py`
- 产品一键启动：`python scripts/dev_product.py`
- 评测机一键启动：`cd ../ttzmchatbot-eval && python scripts/dev_eval.py`
- OpenSpec 校验：`openspec validate refund-workbench-v1 --strict`
- 重新生成场景 xlsx：`python scripts/build_scenario_xlsx_rebuild.py`（需要 openpyxl）

## 项目约定

- 面向用户的文档用中文；文件名用英文小写与连字符。
- 所有示例对话、数字、工单必须标注来源：`示例对话 · 记忆重建`、`示例数字 · 非实测`、`示例工单 · 记忆重建`。不得伪装成真实数据。
- 真实客服对话先取得同意并脱敏（手机号、订单号、姓名、病情）；原始素材只放 `docs/evidence/`，该目录不提交、不发布。
- bot 不执行资金操作；退款是模拟执行并记录审计，所有退款由客服手动确认。
- 工单、会话、审计事件持久化到 SQLite；不使用 localStorage 作为业务存储。
- 对话像真人，不给承诺（不说「可以的」）；任何情况先查后台；每个产品的退款规则不同，必须查系统；信息不全补问；不会找订单给语言引导。
- 材料先由 bot 收集；提供不了追问一次；识别到编造或搪塞就停止追问，整理情况交人工。
- 对顾客说「交给供应商/领导」，不说内部称呼「客服」。
- 顾客侧纯语言；工作台内部可以使用按钮与卡片。
- 模型设置仅主管可改；API Key 加密存储、脱敏返回、不写日志。
- 改设计先改 `docs/refund-chain-design.md` 与 `openspec/changes/refund-workbench-v1/`，再同步 `backend/`、`frontend/` 与 `context.md`。
- 耐久架构决策写进 `docs/adr/`；日常小改动不写。

## 非目标

- 不接真实企业微信、真实支付/退款接口、生产级部署、全量自动评测。
- 不把未脱敏的客服对话或 API Key 放进仓库或发布路径。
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
