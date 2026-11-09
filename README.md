# 本地宝客服 Chatbot · 多场景客服 Agent

目标：像正常客服一样接住场景库里的售前、售后与通用服务诉求——能查的查、能问的问、能办的办，办不了的把情况整理清楚交给人工。当前实现是覆盖售前推荐、查单、改期引导、退款申请与投诉转人工的全栈 demo；退款是其中链路最完整的一条，但不是全部。产品目标与完整的 P/A/G 目标能力矩阵见 `docs/design-intent.md`。

评测机独立为兄弟仓库 `../ttzmchatbot-eval`（ADR-009）。

## 能力矩阵

以下为当前阶段已实现或已定义的能力摘要，不是产品目标；阶段范围不改变 `docs/design-intent.md` 中的目标。

| 场景       | 顾客诉求        | bot 做什么                               | 何时转人工           |
| -------- | ----------- | ------------------------------------- | --------------- |
| 售前 P2    | 哪里好玩、有什么推荐  | 确认城市、人数、日期、时长、预算、偏好；给 2–3 个候选、理由与产品链接 | 团队定制、明确要人       |
| 行程 P3    | 周末怎么安排、路线规划 | 确认六项需求（另含天气/室内外）；给候选、一天时间轴、预算档与链接     | 团队定制、包车包场、供应商资源 |
| 查单 A1/A2 | 订单状态、退款进度   | 核对订单与状态，说明下一步                         | 信息不一致、查不到       |
| 改期 A5    | 改到另一天       | 查退款规则与新票余位，按「退旧买新」给入口                 | 要代办、差价、转让、规则外  |
| 退款 A4    | 去不了、想退票     | 查订单与规则，报价、确认、生成退款申请、收材料               | 规则外、材料异常、争议     |
| 投诉 A7    | 投诉、要求人工     | 共情、整理上下文、生成交接摘要                       | 全部转人工           |

退款不执行资金操作：bot 只生成申请工单，客服在工作台逐张确认后手动退款。

## 快速启动

### 后端

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

首次启动会自动建 SQLite 数据库并写入示例数据。重建示例数据（会清空现有数据）：

```bash
cd backend
python -m app.seed --force
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

打开 `http://localhost:5173`。前端开发端口通过 Vite 代理把 `/api` 转发到后端 `8000`。

- 顾客聊天：无需登录，直接进入；右上角「演示」在会话页左侧弹出「订单查询全流程」「退款办理流程」「换票引导（退旧买新）」「售前推荐（深圳/广州）」四个多轮场景，台词按真实顾客口吻写，逐句发送。订单查询覆盖查单、退款金额与到账、改期、入园、退款进度；退款办理覆盖报价、确认、建单、查进度与撤回；换票引导覆盖「先买新再退旧」与风险说明；售前推荐覆盖缺城市只问一个、候选对比、预算、换城市、不代订与团队转人工。
- 客服工作台：`http://localhost:5173/login`（登录后进入 `/workbench`）。
- 管理后台（不登录）：`http://localhost:5173/admin`，默认落在总览；顶栏分五组「总览 / 客服作业 / 评测体系 / 配置 / 系统」，右侧显示当前操作人。后台首次打开会用演示主管账号（`supervisor@demo.local`）静默换取会话，取不到时顶部显示错误条与重试。
  - 客服作业：顾客端、工作台、工单管理、会话管理、订单、权限。评测体系：评测集（Dataset）、评测中心（Experiment）、评分项（Evaluator）、Observe。配置：LLM 节点、资源与工具。系统：操作审计、版本与发布。配置、评测与发布这几页顶部还有一层页内子导航（LLM 节点 / 资源与工具 / 评测中心 / 评测集 / 版本与发布）。
  - 接真实后端：顾客端预览、会话管理、工单管理、Observe、评测集（跑批会真跑一遍 agent，再由裁判模型按用例期望判分；没配模型就返回 503，不伪造分数）。用演示数据：总览、订单、权限、操作审计、评测中心、评分项、LLM 节点、资源与工具、版本与发布——订单与权限标「示例数据」，评测中心与评分项标「示例数据 · 非实测」，口径见 `docs/后台原型/演示数据口径.md`。
- 客服账号：`agent@demo.local` / `demo1234`（第二客服 `agent2@demo.local`）
- 主管：`supervisor@demo.local` / `demo1234`
- 模型设置：主管登录后在「设置」页配置 provider、Base URL、模型名与 API Key，可点「测试连接」。

也可以一条命令起产品前后端：

```bash
python scripts/dev_product.py
```

### 评测机（独立仓库）

```bash
cd ../ttzmchatbot-eval
python scripts/dev_eval.py
```

评测机后端 `http://127.0.0.1:8010`，前端 `http://localhost:5175`；产品代码路径由 `PRODUCT_ROOT` 指定，默认指向本仓库 `backend/`。

默认模型是 DeepSeek（读取 `DEEPSEEK_API_KEY` 或 `LLM_API_KEY`，也可在设置页覆盖）。未配置 Key 时，确定性流程仍可运行，正常回复回落到带事实的最小句。

### Jev 判断模型（可选，默认关闭）

摘要复核使用 Jev（TypeSafe SystemOne）的结构化判断模型，不是 OpenAI 兼容聊天接口。默认 `JUDGE_ENABLED=0`，不产生调用；启用时设置：

```
JUDGE_ENABLED=1
JEV_API_KEY=<typesafe-key>
JEV_BASE_URL=https://api.typesafe.ai
JEV_PATH=/v1/systemone
JEV_MODEL=jev-latest
```

也可走 OpenRouter：`JEV_BASE_URL=https://openrouter.ai`、`JEV_PATH=/api/alpha/decisions`、`JEV_MODEL=typesafe/jev-1.13`。Jev 只写 `judge_status`，不覆盖程序校验、不阻止人工批准；不可用时标 `judge_unavailable`。

### 对话过程面板（常驻）

顾客对话页固定两栏：左边聊天、右边过程展示，不依赖演示模式：

- **常驻显示**：普通对话和演示都显示；桌面默认展开（420px，独立滚动），窄屏变抽屉，可手动收起为「过程」浮标，不影响输入区。
- **面板内容**：节点时间线与耗时；`think` 决策、`plan`、`ask_intent`、`reply_intent`；工具调用与结果；`verify` 通过/打回；任务本、事实本、审计事件；模型输入/原始输出（折叠）。
- **演示额外项**：只有演示模式才显示脚本每步断言 expected/actual，普通对话只看过程。
- **复制/下载**：面板右上可复制或下载当前轮轨迹 JSON。
- 轨迹只保留最近 10 轮，手机号打码、密钥字段抹除；需要关闭采集时后端用 `DEBUG_CONSOLE=0` 启动。

## 架构

- **单一主链**：`safety → route → think ⇄ act → verify → respond`，另有追问与 `handoff` 出口。`think + act` 组成 ReAct 循环：think 每步先理解顾客意图、维护本轮计划与观察，再决定调一个工具/追问/回复/转人工；act 只执行一步并写事实；观察回传后 think 判断完成度，够了才进 verify。本阶段实现三个 SOP：「订单查询」「退款办理」与「售前推荐」：询问类只读回答（退款/改期规则、金额、到账、使用信息、退款进度），退款办理与撤回走 `refund_apply`，售前按城市/预算/人群从产品库推荐候选（只读、不代订）；改期按「退旧买新」引导，开票、联系人变更与投诉仍转人工。
- **本轮运行状态**：`understanding`、`plan`、`observations`、`ready_to_reply` 随图 state 走，只用于本轮推理与调试轨迹，不写任务本；任务本记录 SOP/阶段/槽位与 `pending_question`；事实跨任务复用，任务结束后保留。
- **模型优先、事实固定**：订单号、状态、出行时间、金额与产品信息逐字来自工具与事实本；模型只组织措辞，不编造事实、不做承诺；模型失败回落最小事实句。
- **展示白名单**：分基础（订单号、状态、下单/出行时间、产品名、实付金额、数量、姓名）、使用（产品类型、说明、票面价、链接、入园方式、预约要求）、政策（退款/改期规则原文、金额、到账/退回方式）、进度（退款状态、更新时间；申请编号内部，不展示）与文档五组；手机号、证件号、申请编号、产品/规则内部 id 一律不展示。
- **文本检查待补**：`output_guard` 暂未接入，`verify` 只核事实层；文本层（泄露、报价、承诺）检查留待后续变更。
- **会话生命周期**：`ai / waiting_human / human / silent / closed`。最后外发后 30 分钟无回复进入静默；顾客回流先回 AI 并接着上次进度；待接管与认领超时、交还承诺、关闭结论都有审计。
- **人工边界**：bot 不执行资金动作；工单由客服确认后手动退款；投诉与团队定制直接整理上下文交人工。

## 验证

```bash
# 后端测试
cd backend
pytest

# 前端类型检查与构建
cd frontend
npm run build

# 发版前评测门禁（在评测机仓库内运行；未校准 judge 默认阻断）
cd ../ttzmchatbot-eval/backend
python scripts/eval_gate.py
```

评测机每次运行使用独立的内存数据库与干净示例数据；评测数据存放在评测机自己的 SQLite，不写产品库。门禁阈值是目标值，未经真实数据校准，文档中已注明。

## 目录

- `backend/`：FastAPI、SQLAlchemy/SQLite、LangGraph Agent（单一新主链，当前支持订单查询、退款办理与售前推荐）、模型设置、pytest
- `frontend/`：React + Vite + TypeScript（顾客聊天、工作台、设置、产品页）
- `../ttzmchatbot-eval/`：评测机（独立仓库：YAML 测试集、白盒跑批、规则 + Jev + 人工评审、校准、CLI 门禁）
- `docs/runtime-execution-steps.md`：新主链运行时步骤
- `docs/ticket-schema.md`：工单字段与状态机
- `docs/eval-refund.md`：自动评测设计
- `docs/prototype-acceptance.md`：v1 验收记录
- `docs/evidence/`：脱敏真实素材，不提交、不发布
- 设计文档、ADR、OpenSpec 与视觉稿保留在本地，不随仓库发布。
- `scripts/`：启动脚本与场景 xlsx 构建脚本

## 数据与安全

- 所有订单、客户、工单均为示例数据，标注「示例数据 · 记忆重建」；不接真实企业微信、支付或退款接口。
- 退款是模拟执行：工单记录 `SIM-*` 执行引用与审计事件，资金操作由客服手动确认。
- 材料文件落盘到 `backend/data/evidence/`，下载需要客服或主管登录；该目录与数据库不提交。
- API Key 用 Fernet 加密存储，接口只返回末四位，不写日志。
- 对话历史接口在 v1 不加凭证，仅用于本地演示，已列入已知风险。

## 状态

v1 退款链路已实现并验收（见 `docs/prototype-acceptance.md`）；v1.1 完成评测机独立、节点扩展与规格缺口修复。主链已按归档变更 `openspec/changes/archive/2026-10-31-agent-rebuild-order-query/` 重写，此后依次落地订单查询、退款办理、换票引导（退旧买新）与售前推荐；行程、开票、联系人变更与投诉等其余场景仍转人工。当前阶段范围不代表产品目标，目标见 `docs/design-intent.md`。数据库、材料目录、`.env` 不提交；交付物按 OpenSpec change 勾选。
