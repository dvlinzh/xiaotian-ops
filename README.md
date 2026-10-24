# 本地宝客服 Chatbot · 退款链路

真实全栈 demo：顾客用文字聊天，Agent 核验订单、金额与政策版本，生成退款工单；客服在工作台逐张核对、手动退款、留审计；主管处理 escalated 工单，并可在设置页配置模型。评测机独立为兄弟仓库 `../ttzmchatbot-eval`（ADR-009）。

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

- 顾客聊天：无需登录，直接进入；右上角「演示」按钮会自动播放一段能生成工单的退款对话。
- 客服工作台：访问 `http://localhost:5173/login`（登录后进入 `/workbench`）；顾客页不提供后台入口。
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

脚本会自动选择解释器（优先评测机 `.venv`，其次产品 `.venv`），直接用系统 `python` 启动也不会缺依赖。评测机后端 `http://127.0.0.1:8010`，前端 `http://localhost:5175`；产品代码路径由 `PRODUCT_ROOT` 指定，默认指向本仓库 `backend/`。

默认模型是 DeepSeek（读取 `DEEPSEEK_API_KEY` 或 `LLM_API_KEY`，也可在设置页覆盖）。未配置 Key 时，确定性退款流程仍可运行，开放对话回落到固定话术。

### Jev 判断模型（可选，默认关闭）

摘要复核使用 Jev（TypeSafe SystemOne）的结构化判断模型，不是 OpenAI 兼容聊天接口。默认 `JUDGE_ENABLED=0`，不产生调用；启用时设置：

```
JUDGE_ENABLED=1
JEV_API_KEY=<typesafe-key>
JEV_BASE_URL=https://api.typesafe.ai
JEV_PATH=/v1/systemone
JEV_MODEL=jev-latest
```

也可走 OpenRouter：`JEV_BASE_URL=https://openrouter.ai`、`JEV_PATH=/api/alpha/decisions`、`JEV_MODEL=typesafe/jev-1.13`。Jev 只写 `judge_status`，不覆盖程序校验、不阻止人工批准；不可用时标 `judge_unavailable`。Playground 每天有 6 次免费试用；API 输入按量计费（$0.042/百万 token，输出免费），请按需开启。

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

- `backend/`：FastAPI、SQLAlchemy/SQLite、LangGraph Agent（七节点）、模型设置、pytest
- `frontend/`：React + Vite + TypeScript（顾客聊天、工作台、设置）
- `../ttzmchatbot-eval/`：评测机（独立仓库：YAML 测试集、白盒跑批、规则 + Jev + 人工评审、校准、CLI 门禁）
- `docs/refund-chain-design.md`：退款链路设计文档
- `docs/ticket-schema.md`：工单字段与状态机
- `docs/eval-refund.md`：自动评测设计
- `docs/designs/eval-separation-and-agent-capability-gaps.md`：v1.1 评测机独立与能力补齐设计
- `docs/prototype-acceptance.md`：v1 验收记录
- `docs/adr/`：架构决策记录
- `docs/evidence/`：脱敏真实素材，不提交、不发布
- `docs/designs/`：设计说明与最终视觉稿（`workbench-mockups/r-*.html`）
- `openspec/`：OpenSpec change 与规格
- `scripts/`：启动脚本与场景 xlsx 构建脚本

## 数据与安全

- 所有订单、客户、工单均为示例数据，标注「示例数据 · 记忆重建」；不接真实企业微信、支付或退款接口。
- 退款是模拟执行：工单记录 `SIM-*` 执行引用与审计事件，资金操作由客服手动确认。
- 材料文件落盘到 `backend/data/evidence/`，下载需要客服或主管登录；该目录与数据库不提交。
- API Key 用 Fernet 加密存储，接口只返回末四位，不写日志。
- 对话历史接口在 v1 不加凭证，仅用于本地演示，已列入已知风险。

## 状态

v1 全栈 demo 已实现并通过验收（见 `docs/prototype-acceptance.md`）；v1.1 完成评测机独立、七节点改写、敏感筛查与 17 条规格缺口修复。数据库、材料目录、`.env` 不提交；交付物按 OpenSpec change 勾选。
