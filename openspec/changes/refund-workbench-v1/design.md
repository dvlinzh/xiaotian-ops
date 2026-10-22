# Design

## Context

上一版是静态 HTML 原型，用户明确要求换成真的能用、技术栈真实的演示产品。已有需求、工单 schema、评测设计和行为规格继续有效；本设计覆盖真实全栈实现：React + Vite + TypeScript 前端，FastAPI + SQLAlchemy + SQLite 后端，LangGraph + DeepSeek Agent，JWT 角色、模型设置与独立评测页面。政策文本来自 `refund_rules` 表，v1 不接向量检索。

## Goals / Non-Goals

**Goals:**

- 顾客侧真实对话：文本消息进出，Agent 识别意图、收集手机号+订单号、查订单与产品规则、三项核验、生成工单或转人工；证明材料图片可上传落盘。
- 客服工作台：登录、队列、工单详情、摘要证据绑定、规则核对、双检门禁、手动退款、关闭原因、审计时间线、主管处理 escalated 工单。
- 工单持久化到 SQLite；刷新、重启、换浏览器都不丢；同一订单未结工单去重，追加信息作为独立补充。
- 模型设置页：使用者可配置 provider、Base URL、模型名、API Key，并测试连接。
- 独立评测页面：主管添加/导入 badcase、运行评测、查看结果。
- 顾客侧纯语言，无按钮/卡片/弹层；工作台可用 UI 控件。
- 后端 pytest 覆盖规则引擎、状态机、API 与 Agent 工具；前端通过 TypeScript 构建；评测分层为程序断言与 Jev judge。

**Non-Goals:**

- 不接真实企业微信、支付或退款接口；退款执行是模拟动作并记录审计。
- 不做生产级部署、SSO、审计防篡改。
- 不做多租户、多城市、移动端原生 App。
- 不使用真实客户数据；所有订单、客户、工单均为示例数据。
- 不做四眼原则、信任期自动抽样、SLA 提醒与自动改派、线上 Jev 判断模型、对话历史鉴权、ChromaDB/RAG。

## Decisions

### 1. 前后端分离

- `frontend/`：React + Vite + TypeScript，开发端口 5173，通过 `/api` 代理到后端。
- `backend/`：FastAPI + uvicorn，端口 8000，提供 JSON API 与 OpenAPI 文档。
- 选择理由：前后端分离最接近真实产品，React 适合工作台的复杂状态；备选是服务端渲染，启动简单但复杂交互难写。

### 2. SQLite + SQLAlchemy

- 数据库文件 `backend/data/app.db`，不提交；启动时 `create_all`，`seed.py` 写入示例产品、订单、退款规则、用户与工单。
- 选择理由：SQLite 是真实数据库，零运维，适合 demo；SQLAlchemy 让后续换 Postgres 只改连接串。v1 不引入 Alembic，表结构变更用重建或简单迁移脚本。

### 3. LangGraph Agent（六节点）

- 图节点：`screen`（输入筛查）→ `understand`（意图/槽位）→ `lookup`（订单/规则工具）→ `verify`（三项核验 + 证据绑定）→ `resolve`（工单/转人工）→ `respond`（回复）。
- 新增 `agent/state.py`，在节点之间传订单、规则、报价与决定。
- 每轮顾客消息跑一遍图；会话状态保存当前模式（收集、待确认、待材料）。
- LLM 负责语言理解与开放表达的措辞；金额、可退性、政策版本由确定性工具与数据库决定，LLM 不计算、不承诺；确定性路径使用固定话术。
- 选择理由：LangGraph 让流程可观测、可测试；备选是单次 prompt + function calling，难控制分支与兜底。

### 4. DeepSeek 默认，模型可配置

- 默认 OpenAI 兼容的 DeepSeek：`base_url=https://api.deepseek.com`，`model=deepseek-chat`；环境变量 `LLM_PROVIDER`、`LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 提供默认值。
- 设置页写入数据库后优先于环境变量；每次对话读取当前配置。
- 选择理由：`DEEPSEEK_API_KEY` 已在环境里，接入成本最低；OpenAI 兼容协议让 Kimi/OpenRouter/其他端点可直接替换。

### 5. 政策文本来自 refund_rules

- 每个产品在 `refund_rules` 表里保存政策原文、版本、退款窗口、费率与材料要求。
- 报价时把政策原文与版本随工单快照保存，客服核对的就是当时的条款。
- v1 不接 ChromaDB / RAG；升级触发：单个产品的政策文档多到一条结构化规则装不下，或需要跨产品条款问答时再评估。

### 6. 角色与会话

- 角色：`customer`（模拟企微用户）、`agent`、`supervisor`。
- 顾客聊天不需要登录，使用一次性 `session_id`；客服/主管用 JWT 登录（种子账号）。
- 主管负责处理 escalated 工单、评测与模型设置；客服负责核对与手动退款。
- 选择理由：真实产品需要角色边界；demo 不接企微 OAuth，顾客侧用模拟会话。

### 7. 模型设置与密钥

- `app_settings` 表保存 provider、base_url、model、temperature、加密后的 API Key、更新人与时间。
- API Key 用 Fernet 加密，密钥来自 `APP_SECRET_KEY`；若未设置，启动时生成本地 `backend/data/.secret_key`（0600，gitignore）。
- `GET /api/settings/model` 只返回 `api_key_set` 与末四位；`PUT` 仅主管可写；`POST /api/settings/model/test` 发一条最小请求验证连接。
- 前端设置页：provider 下拉、Base URL、模型名、API Key（密码框）、测试连接、保存；首次无配置时提示。
- 选择理由：使用者要自己配模型；密钥不能明文返回或写日志。备选是只读环境变量，无法在 demo 里切换模型。

### 8. 工单持久化与状态机

数据库表：`users`、`products`、`orders`、`refund_rules`、`tickets`、`ticket_events`、`app_settings`。

状态机：

```
new -> in_review -> evidence_needed -> in_review
                 -> escalated -> refund_pending -> refunded
                 -> refund_pending -> refunded
                 -> rejected
any -> closed
```

- 状态转换在 service 层校验；每次转换写 `ticket_events`（actor、action、before、after、timestamp）。
- 审批与执行分离：`in_review -> refund_pending` 是批准，`refund_pending -> refunded` 是模拟执行。
- 例外、争议、材料存疑的工单进入 `escalated`，由主管处理；v1 不做四眼原则、信任期抽样与强制第二人签核。
- 同一 `order_id` 已有未结工单时不新建，追加信息作为独立补充条目写入原工单。

### 9. 前端结构

```
frontend/src/
  main.tsx
  App.tsx
  api.ts
  types.ts
  pages/
    CustomerChat.tsx
    Login.tsx
    Workbench.tsx
    Settings.tsx
    Eval.tsx
  components/
    ChatMessage.tsx
    ChatInput.tsx
    TicketDetail.tsx
    EvidenceBindingPanel.tsx
    AuditTimeline.tsx
    EvalRunResults.tsx
```

- 顾客聊天：纯文本消息流，输入框 + 发送 + 图片选择；不渲染按钮、卡片、弹层。
- 工作台：左队列、右详情；证据绑定面板挡住批准按钮；退款/拒绝/转主管/关闭；审计时间线。
- 设置页：模型配置与测试连接，仅主管可见。
- 评测页：独立路由 `/eval`，仅主管可见；用例列表、用例表单、从工单导入 badcase、运行与结果。
- 工单刷新：前端每 3 秒轮询 `/api/tickets`；v1 不引入 WebSocket/SSE。
- 选择理由：轮询简单可靠；React 组件化便于拆分工作台与评测页。

### 10. 测试

- 后端 pytest：规则引擎金额计算、状态机合法/非法转换、API 权限、Agent 工具（mock LLM）、证据绑定校验、工单去重与补充。
- 评测页面：用例 CRUD、从工单导入、运行与结果查询的 API 测试。
- 前端：`npm run build` 与 `tsc --noEmit`；关键交互用手动验收清单。
- 选择理由：demo 需要可重复验证；全量 E2E 超出 v1。

### 11. 证据绑定与判断模型

- 摘要的每条关键事实带 `source_type / source_ref / quote`；`verify` 节点用程序校验来源存在、quote 是原话子串、金额与订单号一致。
- 任一失败，工单 `blocked`，服务端拒绝批准；前端禁用按钮只是提示。
- Jev 判断模型只留接口与配置开关，默认关闭；启用时不覆盖程序校验，超时或不可用标 `judge_unavailable` 交人工。Jev 是 TypeSafe 的结构化判断模型（SystemOne，noul / score / choice），不是 OpenAI 兼容聊天接口。

### 12. 独立评测页面

- 独立路由 `/eval`，与工作台分开，仅主管可访问。
- 用例、运行与结果存 SQLite；支持手动新增、从工单导入 badcase、YAML/JSON 导入导出。
- 指标分层：确定性断言优先，Jev judge 只判摘要忠实度与对话自然度；judge 先人工校准到一致率 ≥90%。

### 13. 安全与隐私

- 示例数据全部标注「示例数据 · 记忆重建」；不接真实订单/客户。
- Pydantic 校验输入；React 默认转义文本；后端不拼接 SQL。
- CORS 仅允许本地前端；JWT 有过期时间；API Key 加密、脱敏、不写日志。
- 材料文件存本地 `backend/data/evidence/`，下载需客服或主管登录，不做公开静态目录；EXIF 剥离、病毒扫描与保留期 v2。
- 对话历史接口 v1 不加凭证，仅本地演示；列入已知风险，后续加 session token。
- 退款是模拟动作，不调用真实支付/退款接口。

## Architecture

```
[React + Vite :5173]
        │  /api (proxy)
        ▼
[FastAPI :8000]
   ├── /api/auth           JWT 登录
   ├── /api/chat           LangGraph Agent
   ├── /api/tickets        队列 / 详情 / 状态动作
   ├── /api/tickets/{id}/evidence 材料下载
   ├── /api/eval           评测用例 / 运行 / 结果
   ├── /api/settings/model 模型配置 / 测试连接
   ├── SQLAlchemy ──> SQLite backend/data/app.db
   ├── backend/data/evidence ──> 材料源文件
   └── OpenAI-compatible ──> DeepSeek / 可配置模型
```

## Data Flow

```
顾客消息 -> /api/chat -> screen -> understand -> lookup(订单/规则)
        -> verify(三项核验 + 证据绑定) -> resolve(工单/转人工) -> respond
工作台轮询 /api/tickets -> 详情 -> 证据绑定/规则核对 -> 批准/拒绝/转主管 -> ticket_events
主管设置 -> /api/settings/model -> 加密存储 -> 下次 Agent 调用生效
主管评测 -> /api/eval -> 用例 / 运行 / 结果 -> 门禁
```

## State Machine

```
new
 └─> in_review
      ├─> evidence_needed ─> in_review
      ├─> escalated ─> refund_pending ─> refunded
      ├─> refund_pending ─> refunded
      └─> rejected
any ─> closed
```

## Risks / Trade-offs

- **LLM 不稳定 / 工具调用错误** → 金额与规则由确定性工具返回；工具异常时转人工并写审计，不让模型编答案。
- **模型不可用或 Key 未配置** → 设置页提示；后端返回明确错误；不静默降级为假回复。
- **证据绑定误判** → quote 与来源校验用确定性规则；误判时 blocked 交人工，不放行。
- **判断模型不可用** → 只留接口，默认关闭；启用时不可用标 `judge_unavailable` 交人工，不自动放行。
- **材料文件泄露** → 本地目录、登录下载、不做公开静态；EXIF 剥离与保留期 v2。
- **前后端两套启动** → README 提供一键命令与两个终端说明；必要时加 `make dev` 或脚本。
- **SQLite 并发** → demo 单用户场景足够；写操作使用事务，避免长事务。
- **API Key 泄露** → 加密存储、脱敏返回、不写日志；设置页仅主管可见。
- **范围膨胀** → 先做垂直切片：模型设置 + 顾客一条规则明确分支 + 工单落库 + 工作台证据绑定/退款/审计 + 评测页面；其余分支与 SLA 随后。

## Migration Plan

- 保留 `prototype/` 草图作为设计参考；新增 `backend/` 与 `frontend/`。
- 根 `requirements.txt` 保留脚本依赖；新增 `backend/requirements.txt` 与 `frontend/package.json`。
- 更新 `CLAUDE.md`、`README.md`、`design.md`、`context.md` 与 `docs/refund-chain-design.md`。
- 数据库文件、`.env`、`.secret_key` 不提交；提供 `seed.py` 重建示例数据。
- 回滚：删除 `backend/` 与 `frontend/`，恢复到静态草图即可。

## Open Questions

- 模型设置是否需要支持多套配置切换（如 DeepSeek/Kimi 各存一套）。
- Jev 判断模型的默认提供方与版本（v1 只留接口，默认关闭）。
- 工作台轮询 3 秒是否足够，后续是否改 SSE。
- 评测运行是否需要异步队列与进度推送。
- 是否需要 Alembic；v1 先用 `create_all`。
