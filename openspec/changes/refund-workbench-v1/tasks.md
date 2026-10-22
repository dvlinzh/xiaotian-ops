# Tasks

> 状态：2026-10-22 实现完成并通过验收。`[x]` 表示代码与测试已具备；验收记录见 `docs/prototype-acceptance.md`。

## 1. Backend Foundation

- [x] 1.1 创建 `backend/` 结构、`backend/requirements.txt`、`config.py`；在 `.venv` 安装依赖。**缺 `backend/.env.example`**。
- [x] 1.2 定义 SQLAlchemy 模型：users、products、orders、refund_rules、tickets、ticket_events、app_settings、conversation_messages、chat_sessions。
- [x] 1.3 编写 `seed.py`：示例产品、订单、退款规则、客服/主管账号、样例工单；重复运行不产生重复数据。
- [x] 1.4 实现 JWT 登录、当前用户、角色守卫（customer/agent/supervisor）。
- [x] 1.5 实现模型设置存储：Fernet 加密 API Key、GET 脱敏、PUT 仅主管、更新人与时间。
- [x] 1.6 实现模型连接测试 `POST /api/settings/model/test`。

## 2. Domain Logic

- [x] 2.1 实现退款规则引擎：按产品规则计算可退性与金额，返回规则 ID/版本/条款。
- [x] 2.2 实现工单状态机服务：合法/非法转换校验。
- [x] 2.3 实现工单服务：创建、自动分配（在线客服未结最少 + 轮转）、队列排序、关闭原因。
- [x] 2.3a 修正自动分配：分配只设置 assignee，不改变状态；工单保持 `new`，客服打开后进入 `in_review`。
- [x] 2.3b 同一 `order_id` 未结工单去重；追加信息写入独立补充条目（带日期时间与来源）。
- [x] 2.4 每次状态转换写 `ticket_events`（actor、action、before、after、timestamp）。
- [x] 2.5 证据绑定校验：关键事实必须有 `source_type / source_ref / quote`，程序校验来源、quote 子串、金额与订单号；失败写 `blocked` 与 `blocked_reasons`。
- [x] 2.6 批准门禁：`approve` 在服务端要求 `blocked = false`；`judge_unavailable` 不阻止但必须可见。
- [x] 2.7 工单编号改为基于自增 id 生成，移除 `count(*)` 方案与重复实现。
- [x] 2.8 枚举对齐：`evidence_status` 统一为 none / requested / provided / asked_once_not_provided / suspected_fabrication；`close_reason` 统一为 refunded / rejected / customer_withdrew / duplicate / unreachable / other。

## 3. Agent

- [x] 3.1 恢复六节点 LangGraph：`screen → understand → lookup → verify → resolve → respond`；新增 `agent/state.py`；每轮消息跑图，会话状态保存模式。
- [x] 3.2 实现工具：`get_order`、`get_refund_rule`、`verify_snapshot`、`create_ticket`、`handoff`、`judge_summary`（接口预留）；验证 pytest。
- [x] 3.3 接入 OpenAI 兼容模型：从设置/环境读 provider、base_url、model、api_key。
- [x] 3.4 实现对话原则：不承诺、先查后台、缺信息补问、不会找订单给引导、例外收材料、疑似编造停止追问。
- [x] 3.4a 实现混合路由：退款/规则解释/金额说明走固定话术；闲聊、购买建议、模糊表达交给 LLM；模型失败回落模板。
- [x] 3.5 政策文本来自 `refund_rules`，随工单快照保存；v1 不接 ChromaDB / RAG。
- [x] 3.6 实现偏离剧本处理：意图不明、多意图、跑题、改口、情绪升级、明确要人。
- [x] 3.7 实现 DEV 判断模型接口与配置开关（默认关闭）；不覆盖程序校验，不可用标 `judge_unavailable`。

## 4. API

- [x] 4.1 `POST /api/auth/login` 与 `GET /api/auth/me`。
- [x] 4.2 `POST /api/chat`：接收 session_id + message，调用 Agent，持久化会话消息与工单。
- [x] 4.3 `GET /api/chat/{session_id}`：返回对话历史（v1 不加凭证，仅本地演示）。
- [x] 4.4 `GET /api/tickets`：队列、状态筛选、按时间排序。
- [x] 4.5 `GET /api/tickets/{id}`：完整详情、摘要关键事实、审计事件。
- [x] 4.6 `POST /api/tickets/{id}/actions`：approve、reject、escalate、refund、close；角色与状态守卫。
- [x] 4.7 `GET/PUT /api/settings/model` 与 `POST /api/settings/model/test`；真实 DeepSeek 连接需在验收时确认。
- [x] 4.8 配置 CORS、OpenAPI、统一错误响应。
- [x] 4.9 材料上传与下载接口：`POST /api/chat/{session_id}/evidence`、`GET /api/tickets/{id}/evidence/{file_id}`；登录下载、本地落盘。
- [x] 4.10 评测接口：用例 CRUD、从工单导入 badcase、运行评测、查询结果；仅主管。

## 5. Frontend Foundation

- [x] 5.1 创建 `frontend/`：Vite + React + TypeScript、api client、类型定义；验证 `npm run build`。
- [x] 5.2 登录页：账号密码、JWT 保存、按角色跳转。
- [x] 5.3 顾客聊天页：纯文字消息流、输入框、发送、会话 ID、图片选择；不出现按钮/卡片/弹层。
- [x] 5.4 顾客聊天图片上传：选择图片、上传、显示缩略图，失败有明确提示。

## 6. Workbench

- [x] 6.1 工单队列：轮询 `/api/tickets`、状态筛选、时间排序、等待时长。
- [x] 6.2 工单详情：客户/订单、规则与版本、三项核验、材料、AI 摘要与来源、补充条目、完整对话。
- [x] 6.3 证据绑定面板：逐条事实的来源、quote 校验、blocked 原因；未通过时批准按钮不可用。
- [x] 6.4 操作流：批准 → refund_pending → 模拟退款 → refunded；拒绝、转主管、关闭原因；审计时间线。
- [x] 6.5 主管视角：escalated 工单、评测入口、设置入口。
- [x] 6.6 工单补充展示：按时间顺序显示顾客追加信息。

## 7. Settings

- [x] 7.1 设置页：provider、Base URL、模型名、API Key、测试连接、保存。
- [x] 7.2 首次无配置提示；Key 只显示末四位。
- [x] 7.3 设置页仅主管可见。

## 8. Evaluation Page

- [x] 8.1 独立路由 `/eval`，仅主管可见；与工作台分开布局。
- [x] 8.2 用例列表：按标准集/对抗集/边界集筛选，显示启用状态与最近结果。
- [x] 8.3 用例表单：多轮输入、期望意图/槽位/规则结果/工单字段/转人工/通过条件/严重级别。
- [x] 8.4 从工单导入 badcase：脱敏后生成用例。
- [x] 8.5 运行评测：选择模型配置与是否启用 judge，异步执行并显示进度。
- [x] 8.6 结果页：通过率、失败用例、实际输出与期望差异、judge 评分。
- [x] 8.7 导入/导出 YAML/JSON；用例、运行、结果持久化到 SQLite。
- [x] 8.8 门禁脚本：发版前运行，critical 失败阻止上线。

## 9. Integration & Acceptance

- [x] 9.1 端到端：顾客聊天 → 工单落库 → 工作台出现 → 证据绑定 → 手动退款 → 审计；记录 `docs/prototype-acceptance.md`。
- [x] 9.2 运行全量 pytest 与 `npm run build`/`tsc --noEmit`，验证通过。
- [x] 9.3 更新 `README.md`、`CLAUDE.md`、`docs/refund-chain-design.md`、`design.md`、`context.md`、`docs/adr/`，验证启动命令与目录说明一致。
- [x] 9.4 隐私与安全检查：无真实 PII、API Key 脱敏、JWT 过期、CORS 仅本地；验证清单。
- [x] 9.5 移除 ChromaDB 依赖与代码后，确认启动、测试与文档一致。
- [x] 9.6 20 个示例产品与订单进 seed，评测页面可直接使用。

## Workflow follow-up

- 运行 `openspec validate refund-workbench-v1 --strict`，修复后再归档。
- 验收通过后归档 change。
