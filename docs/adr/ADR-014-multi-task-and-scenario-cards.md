# ADR-014: 多任务同轮处理与场景任务卡

- 状态：已接受
- 日期：2026-10-25
- 相关：`docs/designs/agent-architecture-v6.png`；`openspec/changes/conversation-reply-policy/`（`task-groups`、`pending-question` 规格与 design D2/D3/D5）；ADR-012（任务账本）

## 背景

任务账本已经能记录一个会话的多行任务，但节点仍按「本轮一个场景」工作，且 `lookup` 在 `intent != refund` 时提前返回；售前 P2 只是 `resolve/open.py` 的关键词分支，没有产品查询与槽位记忆；行程 P3 与售前混在一起。顾客一轮说两件事时只能答一件，售前容易被退款拖死；售前答过的城市和人数下一轮取不到，出现重复追问。

## 决策

1. 新增 `backend/app/agent/scenarios/` 场景卡注册表。每张卡声明触发条件、必填/可选槽位、lookup/verify/resolve 三个适配器、转人工条件与实现状态；新增任务组只加卡与适配器，不改共用节点。
2. 首期卡片：A4 退款（包装现有订单/规则查询与三项核验，行为逐字不变）、A1/A2 查单、A5 改期、P2-lite 售前、P3 行程占位、A7 投诉。P3 标记 `placeholder`，不与 P2 合并；P2-full、P3 实现另开 change。
3. `lookup`、`verify`、`resolve` 按 `task.scenario` 取卡分派；非退款场景不再因 `intent != refund` 提前返回。
4. 任务级 `pending_question`：`conversation_tasks` 增加 JSON 列，记录场景、正在等的槽位、缺失列表、问题文本、提问时间与 `ask_count`；同一槽位最多问两次；任务完成、关闭或转人工时清空，仅排队保留。`session.state` 只缓存当前任务那一份。
5. 多任务同轮：`plan` 选择 1–N 个任务（默认 2，后台可配 1–3），输出 `primary_task_id` 与 `priority_hint`；选择顺序为先顾客第一件实质诉求，再按投诉/退款/改期/查询/售前与创建顺序；超过上限排队，后续轮次恢复。
6. 新增确定性 `coverage` 节点：回复合成前核对本轮编排任务是否都有处置结果；缺失先回任务循环补一次，仍无法补齐则转人工或安全说明，不静默丢弃。
7. 单任务保真：`task_contexts` 长度为 1 时走同一条代码路径，不写特殊分支；现有退款测试不改断言全过，订单号、金额、规则版本与确认选项逐字一致。

## 备选方案

- **在各节点写 `if scenario == ...`**：少一层抽象，但每新增一个场景要改多个节点，容易漏分支，也无法统一声明槽位与转人工条件。
- **每个场景一张独立图**：隔离最彻底，但共用节点、上下文包与审计会重复，单任务保真更难保证。
- **只保留一个 active task、不做同轮多任务**：实现最简单，但顾客一轮问两件事时只能答一件，售前会被退款拖死。
- **把 `pending_question` 只放 `session.state`**：少一列，但换任务会互相覆盖，售前与退款互相丢问题。
- **从最后一条 bot 消息反推待答问题**：不落库，但模型不可用时抽不出槽位，测试也更脆。

## 后果

- SQLite 旧库由 `ensure_schema()` 补 `conversation_tasks.pending_question` 列；不重建库。
- A4 先包装现有逻辑，避免一次性重写退款链路；resolve 仍走现有 handler，等 Phase 1 绿后再评估是否收进卡。
- Phase 1 先落问题契约、注册表、A4 包装、P2-lite 与覆盖核对，不依赖模型；完整 `task_contexts` 与多任务同轮合成在 Phase 2 随上下文包一起落地。
- P2-lite 只用现有 `Product.name/category/description` 做检索，不新增标签表，不编造本地景点、价格、评分或余位。
- 新增多任务、问题契约、P2、P3 与覆盖核对测试；现有后端测试与退款评测是回归门槛。
