# Design

## Context

当前实现是八节点图 `screen → rewrite → understand → plan → lookup → verify → resolve → respond`，会话状态存 `ChatSession.state` JSON，任务账本存 `conversation_tasks`。`lookup` 在 `intent != "refund"` 时提前返回，`verify` 只处理退款报价；售前 P2 是 `resolve/open.py` 里的关键词分支，没有产品查询与槽位记忆。`respond` 调模型时只带当前消息，不带历史、任务或槽位。

现有测试基线以 handoff 记录为准（后端 201 passed）；实现前需重跑并记录批次。架构图以 `docs/designs/agent-architecture-v6.png` 和 `docs/designs/agent-architecture-sketch.html` 为准。

约束：

- bot 不执行资金操作；退款金额、订单号、规则版本仍由确定性流程核验。
- 现有单任务、单订单、多订单退款行为不能回归。
- 不新增真实支付/退款接口；P2 不编造本地景点或可售数据。
- 所有规划与实现文档用中文，OpenSpec 结构标题与 SHALL/MUST 保留英文。

## Goals / Non-Goals

**Goals:**

- 把回复默认从模板优先改为模型优先、事实固定，并保持可审计、可回落。
- 用场景卡与三个适配器承载退款、查单、改期、售前、行程与投诉，共用同一条流水线。
- 用任务级 `pending_question` 解决「顾客答了还重复问」。
- 用上下文包把会话、任务、槽位、待答问题、事实和人工消息交给模型。
- 在多任务同轮时保持单任务行为完全不变。

**Non-Goals:**

- 不实现 P2-full 的产品标签、推荐排序、可售链接；不实现 P3 行程。
- 不改成任务级转人工开关；保留会话级停发 + 工作台交还 AI。
- 不做工作台 trace 面板 UI、改写与理解合并调用、真实退款执行。
- 不把模型用于金额、订单号、规则版本等事实计算。

## Decisions

### D1 回复策略：决策函数 + 人设 + 守卫

新增 `reply_policy.py`，在 `resolve` 后给出 `ReplyPlan`：

```text
ReplyPlan
  mode: deterministic_safety | deterministic_fact | llm_task | llm_open | template_fallback
  facts: dict
  template_key: str | None
  constraints: dict
```

- R0 安全、R1 事实：`mode` 为确定性，`respond` 直接用模板与事实插槽。
- R2 任务推进、R3 开放对话：`mode` 为模型；`respond` 组装上下文包并调用模型。
- `PERSONA_SYSTEM` 版本化放在 `prompts.py`；`compose` 的 system prompt = 人设 + 场景卡 + 事实白名单。
- `guard.py` 在发送前校验事实、承诺词、内部称谓、编造身份、长度与敏感内容；失败重试一次，再失败回落到该层级模板或安全澄清。
- 模型未配置/超时/解析失败统一走 `template_fallback`，模板必须带已知槽位，不能重复追问。

**替代方案**：保留模板优先，只扩大开放表达范围。被否原因：售前、追问、安抚仍会被整类固定句绑死，且模型看不到上下文。完全交给模型。被否原因：退款事实与建单无法审计，评测也无法断言状态。

### D2 场景卡与适配器

新增 `backend/app/agent/scenarios/`：

```text
ScenarioCard
  id, name, triggers
  required_slots, optional_slots
  lookup(turn) -> None
  verify(turn) -> None
  resolve(ctx) -> ChatState
  handoff_rules
  status: implemented | placeholder
```

首期卡片：

- A4 退款：包装现有 `lookup/verify/resolve` 与退款 handler，行为不变。
- A1/A2 查单、A5 改期：新增查询与回复适配器；A1/A2 仍可先返回部分实现。
- P2 售前：P2-lite，查询产品/政策/余位，给 2–3 个候选或说明范围。
- A7 投诉：查询订单与历史工单，跳过事实核验，共情 + 摘要 + 转人工。
- P3 行程：登记为 `placeholder`，明确未实现，不与 P2 合并。

`lookup`、`verify`、`resolve` 节点改为按 `task.scenario` 取卡并调用适配器。A4 适配器先包装现有逻辑，避免一次性重写退款链路。非退款场景不再因 `intent != refund` 提前返回。

**替代方案**：在每个节点写 `if scenario == ...`。被否原因：每新增一个场景要改多个节点，容易漏分支。每个场景一张独立图。被否原因：共用节点、上下文包和审计会重复，单任务保真也难保证。

### D3 任务级 `pending_question`

`conversation_tasks` 增加 `pending_question` JSON 列：

```json
{
  "task_id": 12,
  "scenario": "P2",
  "slots": ["city", "people"],
  "missing": ["city", "people", "date"],
  "question": "您在哪个城市，大概几个人？",
  "answer_type": "city_and_people",
  "asked_at": "2026-10-25T10:00:00Z",
  "ask_count": 1
}
```

- `understand` 输出 `slot_updates`、`answers_pending`、`new_task`、`scenario_hint`。
- `plan` 把槽位更新合并进对应任务，维护 `ask_count` 与清空规则。
- 同一槽位最多问两次；答对清零；任务完成/关闭/转人工清空；仅排队保留。
- 模型不可用时用确定性抽取人数、常见城市、同行人、日期和天数，抽不到保留原话。

**替代方案**：只放 `session.state`。被否原因：换任务会覆盖，售前与退款互相丢问题。每轮从最后一条 bot 消息推导。被否原因：模型不可用时抽不出，测试也更脆。

### D4 上下文包

新增 `context.py`，每轮组装：

```text
ContextPacket
  conversation: summary, recent_messages, current_message, normalized_query
  tasks: active_task, open_tasks, slots, pending_question
  facts: order, rule, quote, ticket
  policy: scenario_card, allowed_actions, forbidden_claims
  safety: screening, identity_question
  human: agent_messages
```

- 全部消息优先；超过 40 轮或约 8k tokens 用摘要替代更早消息，最近 10 轮保留原话。
- 任务、槽位、待答问题和本轮事实不截断。
- 客服 `role="agent"` 映射为 `assistant` + `[人工客服]`；客服消息为权威事实，AI 不否认、不重复问、不重新承诺；冲突记 trace/工单交主管。
- 手机号默认脱敏，只在需要确认时带后四位；不放 API Key、内部备注或其他会话。
- trace 记录 `reply_mode`、消息 id 范围、使用事实与 guard 结果。

**替代方案**：把整段历史原样发给模型。被否原因：长会话超窗口、成本不可控、隐私边界不清。只发最近 10 条。被否原因：任务、槽位和待答问题会丢，仍会出现重复问。

### D5 多任务与覆盖核对

- `ChatState` 增加 `task_contexts: list[TaskContext]`；每个 `TaskContext` 带 `task_id`、`scenario`、`slots`、`facts`、`draft`、`error`。
- `plan` 选择 1–N 个任务（默认 2），输出 `primary_task_id`、`priority_hint`；超过上限排队。
- `lookup/verify/resolve` 在节点内部按 `task_contexts` 循环，每个任务独立 `lookup_error`，一个失败不拖累另一个。
- 新增确定性 `coverage` 节点：对照任务账本确认选中任务都有 `TaskDraft`；缺失回任务循环补充；无法补齐则转人工或安全说明。
- `compose` 合并 1–2 条草稿，模型可决定顺序与过渡句，系统给 `priority_hint`，guard 检查主任务未漏。
- 单任务时 `task_contexts` 长度为 1，走同一条循环，不写特殊分支。

**替代方案**：只保留一个 active task。被否原因：顾客一轮问两件事时只能答一件，售前被退款拖死。编排层在 `run_chat` 外部循环。被否原因：控制流分散，trace 与单任务保真更难统一。

### D6 人工接管

保留会话级停发：`handling_mode` 为 `waiting_human/human` 时 AI 停发；工作台 `handback` 恢复 AI。不新增任务级开关。恢复时上下文包读取客服接管期间的全部消息，并按 D4 的权威事实规则处理。

### D7 数据与迁移

- `conversation_tasks.pending_question`：JSON 列，`db.ensure_schema()` 轻量迁移。
- `agent_traces.reply_mode`：字符串列；`agent_traces.reply_meta`：JSON 列（`used_facts`、`context_message_ids`、`validation`）。
- `app_settings` 新增 `max_tasks_per_turn`（1–3，默认 2）与 `max_reply_chars`；设置页仅主管可改。
- 不新增产品标签表；P2-lite 使用现有 `Product.name/category/description` 与诚实说明；P2-full 单独提案。
- 旧 SQLite 库由启动时 `ensure_schema()` 补列；写 trace/摘要失败不阻断回复。

### D8 分阶段与回滚

- Phase 1：任务级 `pending_question`、任务卡注册表、A4 包装、P2-lite、覆盖核对；不依赖模型，先消掉循环。
- Phase 2：上下文包、`reply_policy`、`PERSONA_SYSTEM`、guard；feature flag `reply_policy_v2` 控制，默认可回退。
- Phase 3：影子模式对比模型回复与模板回复；跑多轮评测；达标后默认切到 v2。
- Phase 4：P3、P2-full 各自单独 change。
- 回滚：关闭 `reply_policy_v2` 回到确定性路径；A4 适配器仍指向现有 handler；数据库新增列可保留。

## Risks / Trade-offs

- 模型编造金额或订单号 → R1 确定性文案、数字白名单、guard、评测门禁。
- 模型变慢或变贵 → 只对 R2/R3 调模型；上下文包控长；记录 p90 与 token；模板兜底。
- 单任务回归 → 现有测试不改断言全过；退款确定性文案逐字对比；`task_contexts` 长度 1 不写特殊分支。
- 多任务重构面大 → A4 先包装现有逻辑；feature flag；分阶段上线；每任务独立错误。
- P2 无产品数据 → P2-lite 只做诚实说明与登记；不编造；P2-full 单独补标签与链接。
- 人工消息角色不兼容 → `agent` 映射为 `assistant`；上线前用真实 provider 做一次回归。
- 评测主观 → 规则检查优先；LLM 评审 + 人工抽检；退款与售前分族统计。
- 隐私泄露 → 上下文包最小化、手机号脱敏、不传内部备注；trace 不写 API Key。

## Migration Plan

1. 评审本 change 与 v6 图；补 ADR-013（回复策略反转）、ADR-014（多任务与任务卡）。
2. Phase 1 落地任务级问题契约、任务卡注册表、A4 包装、P2-lite、覆盖核对；重跑现有测试与退款评测。
3. Phase 2 落地上下文包、回复层级、人设、guard；feature flag 默认关闭，影子模式对比。
4. Phase 3 跑多轮售前/上下文/安全评测；通过后默认开启 v2；保留一键回退。
5. Phase 4 另行提案 P3 与 P2-full；本 change 不实现。

## Open Questions

- 上下文窗口的 40 轮 / 8k tokens 是初始参数，评测后再调。
- `agent_traces` 新列是否随 Phase 1 一起迁移，还是 Phase 2 再加；实现前按工作量决定。
- 工作台 trace 面板不在本 change；后续单独设计。
