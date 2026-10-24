# Design

## Context

- 当前 `backend/app/agent/graph.py` 1076 行；`resolve` 从 439 行到约 900 行，约 460 行，包含确认、材料、投诉、澄清、建单、转人工等全部分支。
- 图是七节点线性图：`screen → rewrite → understand → lookup → verify → resolve → respond`；`build_graph(db)` 每轮消息重新编译。
- 模型调用点只有 `rewrite`、`understand`、`respond`（开放表达）；`lookup`、`verify`、`resolve` 都是确定性代码。
- 相关模块：`agent/screening.py`、`agent/rewrite.py`、`agent/tools.py`、`services/rules.py`、`services/tickets.py`。
- 测试：`backend/tests/` 约 117 个；评测机在 `../ttzmchatbot-eval`，当前缺少改造前基线（OpenSpec 8.3 / 9.3）。
- 约束：本 change 行为不变；不改 API、数据库 schema、节点顺序、话术、状态机、权限与评测用例。
- 注意：`openspec/config.yaml` 的 `context` 仍写着“原型、无构建、无后端”，与当前真实的 FastAPI + React 仓库不符。本设计以当前代码为准；config 的清理另开任务，不混进这次重构。
- 动机见 `proposal.md` 的 Why。

## Goals / Non-Goals

**Goals:**

- `graph.py` 只负责接线与 `run_chat` 入口，目标 150 行以内。
- `resolve` 拆成约 30 行的调度器 + 6 个处理器，单个处理器目标 80 行以内。
- prompt 集中到 `agent/prompts.py`。
- 公共辅助函数集中到 `agent/text.py`。
- 改造前跑评测基线，改造后跑同一套用例，证明通过率不下降。

**Non-Goals:**

- 不新增 `plan` 节点、任务账本、`agent_traces`、摘要、A4 多订单、模型调用合并；这些属于下一 change `agent-task-memory`。
- 不修改 prompt 文案、路由语义、工单状态机、权限规则或话术。
- 不重构 `screening.py` / `rewrite.py` 的内部算法。

## Decisions

### D1 节点拆到 `agent/nodes/`

`screen`、`rewrite`、`understand`、`lookup`、`verify`、`respond` 各自一个文件：

```text
backend/app/agent/nodes/
  __init__.py
  screen.py
  rewrite.py
  understand.py
  lookup.py
  verify.py
  respond.py
  resolve/
    __init__.py      # 调度器
    collect.py
    confirm.py
    evidence.py
    handoff.py
    quote.py
    open.py
```

每个节点暴露 `def xxx_node(state: ChatState, db: Session) -> ChatState`；需要调模型的节点额外接受可选 `complete` 参数，默认 `chat_completion`，由 `graph.py` 在构建图时注入。`graph.py` 用 `functools.partial` 绑定 `db`（和 `complete`），再 `add_node`。这样节点可以直接单测，不需要构造整张图，也保留测试对 `graph.chat_completion` 的 monkeypatch 点。

替代方案：节点类 + 上下文对象。否决原因：多一层封装，当前没有共享生命周期需要管理。

### D2 `resolve` 用调度器 + 处理器

`agent/resolve/__init__.py` 只做路由，顺序必须与当前 `resolve_node` 完全一致：

| 顺序 | 条件 | 处理器 |
|---|---|---|
| 1 | `screening_handoff` | `handoff` |
| 2 | `pending_screening_handoff` | `handoff` |
| 3 | `screening_stop` | `open` |
| 4 | `blocked`（三项核验不一致） | `handoff` |
| 5 | `mode == awaiting_confirmation` | `confirm` |
| 6 | `mode == awaiting_evidence` | `evidence` |
| 7 | `wants_human` / `intent == complaint` / `emotion == angry` | `handoff` |
| 8 | `intent != refund` | `open` |
| 9 | `missing`（手机号/订单号不全） | `collect` |
| 10 | `lookup_error == not_found` | `collect` |
| 11 | `lookup_error == no_rule` | `handoff` |
| 12 | 其余退款主流程 | `quote` |

处理器职责：

- 处理器共享一个 `ResolveContext(db, state, session_state, slots, message)` 小数据类；处理器只返回 `state`，或返回 `None` 表示继续后续分支。
- `collect.py`：缺槽位、查不到订单，追问或请顾客核对。
- `confirm.py`：等待确认；确认建单、取消、改槽位后重查。
- `evidence.py`：等待材料；已发、拒绝、疑似编造、再问一次。
- `handoff.py`：筛查二次命中、核验失败、投诉/要人/情绪升级、无规则、连续澄清失败，统一建转人工工单。
- `quote.py`：规则可退、不可退、需要材料、准备 `pending` 报价。
- `open.py`：低置信澄清轮、改期/查询固定话术、开放表达路由、连续澄清计数。

共享动作从闭包移到 `agent/actions.py`：`create_handoff_ticket`、`create_refund_ticket`、`get_supervisor`、`maybe_judge`，都显式接收 `db`。处理器只返回 `state`，不新增提交或事务。

替代方案：每个处理器变成 LangGraph 节点。否决原因：会从 8 个节点膨胀到 15 个，条件边也会重复调度器已经做的事；当前用处理器 + trace 名字已经够细。

### D3 prompt 集中到 `agent/prompts.py`

- 移入 `L1_SYSTEM`、`L1B_SYSTEM`（来自 `rewrite.py`）、`UNDERSTAND_SYSTEM`、`RESPOND_SYSTEM_PREFIX` 与 `RESPOND_FACT_LINES`（来自 `graph.py`）；`respond_system()` 负责拼接，保持原字符串逐字一致。
- 本 change 只搬家，不改一个字；后续 `agent-task-memory` 再改 prompt 并升版本。

### D4 公共辅助集中到 `agent/text.py`

移入 `parse_json`、`fallback_understand`、`is_open_ended`、`merge_slots`。保留原行为与名称（去掉下划线前缀）；测试从 `agent.text` / `agent.prompts` 导入，`graph.py` 不再做兼容转发。`graph.py` 只保留 `chat_completion` 导入，作为既有测试 monkeypatch 点。

### D5 基线与验证

- 改造前：在 `../ttzmchatbot-eval/backend` 跑一次全量评测门禁，保存批次 id、通过率、失败用例与报告。
- 改造后：`pytest`、前端 `npm run build`、同一套评测门禁再跑一次；通过率不得低于基线。
- 任何一个用例从通过变失败，先修复再继续，不进入下一 change。

### D6 文件大小目标

- `graph.py` < 200 行（实际 166，已从 1076 行降下来）。
- `resolve/__init__.py` < 80 行（实际 70）。
- 单个处理器函数 < 80 行（实际最大 60）。
- 目标靠 review 检查，不引入 lint 规则。

## Risks / Trade-offs

- **机械拆分引入行为差异** → 现有 117 个测试 + 评测基线 + 每个处理器直接单测；先搬代码，不改逻辑。
- **调度顺序错位** → 上表就是顺序契约；为 12 个分支各写一条路由测试。
- **处理器边界过细** → 只拆 6 个，不按每个 if 分支拆；哪个处理器以后变大再提升成节点。
- **测试导入路径变动** → 公共函数保留同名导出，测试只改 import，不改断言。
- **基线跑得晚** → 先跑基线再动代码；批次 id 写进本 change 的执行记录。
- **config 上下文过期** → 本 change 不动 config；在任务里记一条后续清理，避免误导下一次 propose。
- **不需要数据库迁移** → 回滚策略就是 revert 本次提交；没有数据变更。

## Migration Plan

1. 跑改造前评测基线，记录批次 id。
2. 先抽 `text.py` 与 `prompts.py`，跑测试（应全过）。
3. 抽 `nodes/` 六个节点，跑测试。
4. 抽 `resolve/` 调度器与处理器，跑测试。
5. 跑前端 build 与评测门禁，和基线对比。
6. 提交；无部署、无数据库迁移。回滚 = revert 提交。

## Open Questions

- 无。prompt 版本号命名、handler 文件命名等细节不影响范围，按本设计执行即可。
