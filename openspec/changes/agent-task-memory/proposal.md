# Proposal

## Why

当前会话只有一组 `flow / slots / mode / pending`，换话题会覆盖上一件事；同一订单的补充与多订单没有位置；每轮改写、理解、查询、核验、回复没有落表，客服和主管看不到 bot 为什么这样回；模型只看最近 10 条消息，长对话会丢前文。

QA 审阅里 B13（多订单同手机号）、B16（重复确认）、B17（确认后反悔）和 flow-multi_order 都指向同一层缺口：会话需要任务账本、排事节点、审计 trace、摘要与多订单。用户已同意把 `agent-task-memory` 作为下一刀，并要求先跑基线再改行为。

改造前基线：批次 `B-20261025-080502-6ba235`，17/17，pass_rate 1.0，p90 1867ms。

## What Changes

- 新增 `plan` 节点：`screen → rewrite → understand → plan → lookup → verify → resolve → respond`。plan 规则排事，读任务账本，决定继续/切换/排队/关闭，按优先级选本轮任务，不调模型。
- 新增 `conversation_tasks` 表：一行一个任务，含 `session_id`、`scenario`、`status`、`priority`、`slots`、`stage`、`created_at/updated_at`；工单通过 `ticket.task_id` 挂到任务。
- 新增 `agent_traces` 表：每轮 AI 回复一行，含 `message_id`、`normalized_query`、`rewrite_level`、`scenario`、`confidence`、`lookup_result`、`verify_result`、`reply`、`model`、`prompt_version`。
- 新增 `conversation_summaries` 表：超过 10 条消息才写，之后每 5 条更新；任务一份 + 会话一份；带 `message_id_start/end`，可回查；摘要注入理解提示词。
- A4 多订单：一个订单号一张工单，多张工单挂同一个任务；先收手机号 + 第一个订单号，问一次「还有其他订单要一起退吗」，逐个查询/报价/核验，顾客确认一次覆盖这一批，bot 回复每单的工单号，客服一张一张审批。
- 订单号单独定位：给订单号即可查准确订单并报价，手机号可后补；同一订单重复确认只应声，顾客撤回未开工单时关闭并审计。
- 新增任务账本、trace、摘要的服务与测试；补 trace 查询 API。
- 评测：同一套 `standard,adversarial,boundary` 用例改造前后对比；改造前基线已记录。

不在本 change：改写与理解合并成一次模型调用、工作台 trace 面板/筛选 UI。按用户决定，场景扩张暂时不做，A1/A2/A3/A5/P2/P3 保留为后续可选项；改写+理解合并与 trace UI 仍可另行评估。

## Capabilities

### New Capabilities

- `conversation-task-memory`：任务账本、排事节点、审计 trace、摘要、A4 多订单。

### Modified Capabilities

- 无。现有 `refund-intake` 的单订单行为保持不变；多订单是新增能力，不替换单订单契约。

## Impact

- 数据：新增 `conversation_tasks`、`agent_traces`、`conversation_summaries` 三张表；`tickets` 增加 `task_id` 列，现有 SQLite 库用启动时轻量迁移补齐。
- 图：七节点变八节点，`plan` 插在 `understand` 与 `lookup` 之间；`ChatState` 增加 `scenario`、`active_task_id`、`task_id`、`ordered_tasks`、`confidence`、`ticket_ids`。
- 服务：新增 `services/tasks.py`、`services/traces.py`、`services/summaries.py`；工单创建带 `task_id`。
- API：chat 响应增加可选 `task_id`、`scenario`、`ticket_ids`；新增 `GET /api/conversations/{session_id}/traces`。
- 测试：新增任务账本、plan 优先级、trace、摘要、多订单测试；现有 193 条后端测试不回归。
- 评测：改造后跑同一套 17 条门禁，记录批次 id 与前后对比；QA 矩阵的多订单边界用例单独复测。
- 风险：多订单会改确认与建单路径，先保证单订单不变，再用多订单测试与评测兜底。
