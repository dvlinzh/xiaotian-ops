# Proposal

## Why

上一版计划是静态 HTML 原型，用户明确否定了这个方向：要一个真的能用、技术栈真实的演示产品，不是花架子。现有设计文档、工单 schema、评测设计与 OpenSpec 需求仍然有效，但实现层需要换成真实的前后端、数据库、Agent 编排与权限。

## What Changes

- 用真实全栈应用替代静态原型：React + Vite + TypeScript 前端，FastAPI + SQLAlchemy + SQLite 后端。
- 用 LangGraph 编排退款对话：意图识别、信息收集、查订单、查产品退款规则、三项核验、生成工单、例外材料、转人工。模型默认 DeepSeek（OpenAI 兼容，可配置）；v1 使用六节点图。
- 政策原文来自 `refund_rules` 表并随工单快照保存；v1 不接 ChromaDB / RAG。
- 工单持久化到 SQLite；工单状态机、审计事件、角色权限都落库；同一订单未结工单去重，追加信息作为独立补充。
- 前端分三个界面：顾客侧纯语言聊天（支持文字与证明材料图片）、客服工作台（队列、工单详情、证据绑定、手动退款、审计、主管处理 escalated 工单）、独立评测页面（用例管理、badcase 导入、运行与结果）。
- 模型设置：工作台提供设置页，使用者可配置模型提供方、Base URL、模型名、API Key，并支持「测试连接」；API Key 加密存储、接口脱敏返回。
- 角色：顾客（模拟企微用户）、客服、主管；客服/主管用 JWT 登录，主管负责 escalated 工单、评测与模型设置。
- 不做：真实企微接入、真实支付/退款执行、生产级部署、四眼原则、信任期自动抽样、SLA 提醒与自动改派、线上 Jev 判断模型、对话历史鉴权、ChromaDB/RAG。
- 验收：后端 + 前端能跑起来；顾客走完三条分支；工单落库；客服工作台能看到并核对；手动退款与审计闭环；主管能处理 escalated 工单；评测页面能添加用例并跑一次评测；不碰真实资金。

## Capabilities

### New Capabilities

- `refund-intake`: 服务端 Agent 驱动的顾客退款对话与工单创建，包括意图识别、信息收集、后台查询、三项核验、例外材料、转人工。
- `refund-ticket`: 持久化退款工单的字段、状态机、角色权限、审计、去重与补充条目。
- `refund-workbench`: 客服工作台的队列、工单详情、证据绑定门禁、手动退款与主管处理 escalated 工单。
- `agent-settings`: 模型设置与连接测试，支持提供方、Base URL、模型名、API Key 的配置与脱敏存储。
- `refund-eval`: 独立评测页面的用例管理、badcase 导入、运行与结果查看，以及分层指标门禁。

### Modified Capabilities

- 无。当前没有既有 OpenSpec 能力被修改。

## Impact

- 新增 `backend/`：FastAPI 应用、SQLAlchemy 模型、LangGraph Agent、模型设置、评测接口、pytest。
- 新增 `frontend/`：React + Vite + TypeScript 应用，含顾客聊天、客服工作台、登录与模型设置页。
- 更新 `requirements.txt` 与前端 `package.json`；SQLite 数据库文件与 `.env` 不提交。
- 更新 `docs/refund-chain-design.md`、`CLAUDE.md`、`README.md`、`design.md`、`context.md` 与 OpenSpec 任务。
- 保留 `prototype/` 下的流程图、三屏草图与工作台草图作为设计参考。
- 真实 API + 数据库；不再使用 localStorage 作为工单存储。
