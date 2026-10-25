# Agent 改造清单（讨论汇总）

> 状态：待评审，2026-10-25
> 来源：本次会话的诊断、grilling 决策与后续补充
> 用途：作为下一步 OpenSpec change 与实现任务的输入。本文只列要改什么，不含代码。

## 0. 要解决的问题

- 售前/闲聊是固定话术，顾客答了城市人数也存不下，下一轮落进含糊兜底，出现「问了又问」的循环。
- 回复默认走模板，模型只处理少数开放表达，而且不带历史、不带任务槽位。
- 售前、行程没有自己的任务组；「查后台 / 对一遍 / 定方案」三个步骤实际只服务退款。
- 评测只有单轮和退款多轮，没有「bot 问、顾客答、bot 不许再问」的检查。

## 1. 已经定下来的决定

### 1.1 回复策略

- 默认从「模板优先」改为「模型优先、事实固定」。
- 四层：
  - R0 安全与合规：违禁词、敏感内容、身份追问、系统错误。固定文案，模型不改写。
  - R1 事实：订单号、金额、规则原文与版本、退款时限、确认选项、工单号、材料类型。数字和条款逐字固定，只有外围连接句允许模型润色。
  - R2 任务推进：追问、确认收到、任务切换、转人工告知。模型措辞，不许新增槽位事实。
  - R3 开放对话：售前、闲聊、安抚、解释、澄清。模型生成，受场景卡约束。
- 固定话术只保留在 R0 和 R1，以及模型失败时的兜底。问候、追问、确认、售前、闲聊全部交给模型。
- 人设写进版本化的 system prompt，只此一份；`compose` 调模型时拼上人设、场景卡和事实白名单。
- 输出守卫（guard）在发送前检查：事实白名单、承诺词、内部称呼、编造身份、长度、敏感内容。失败先重试一次，再失败回落确定性文案或安全澄清。

### 1.2 状态与问题契约

- `pending_question` 按任务级存：`conversation_tasks` 上各存一份，`session.state` 只缓存当前任务的那一份。
- 内容：任务 id、场景、正在等哪些槽位、缺失列表、问题文本、问了几次、提问时间。
- 回答命中就写槽位、清零次数、推进下一个缺失项；答非所问保留；同一槽位最多问两次；任务完成、关闭、转人工时清空。

### 1.3 多任务

- 一个会话可以同时有多个未结任务，每轮最多处理 2 个（后台可配 1 到 3，默认 2）。
- 选择规则：先选顾客第一件实质诉求；第二个按紧急度（投诉/生气 > 退款 > 改期 > 查订单 > 售前）和创建顺序；一条消息同时有退款和售前时退款先答、售前同轮带上；超过 2 个排队到下一轮，不静默丢掉。
- 单任务必须和今天行为一致：现有测试不改一行全过；退款确定性文案逐字一致；每个任务有独立的 `lookup_error`；`task_contexts` 长度为 1 时走同一条代码路径，不写特殊分支。

### 1.4 任务状态怎么放

- 采用 `task_contexts` 列表放在同一个 `ChatState` 里，`lookup / verify / resolve` 内部按任务循环。
- 槽位以任务为单位：`conversation_tasks.slots` 是唯一事实来源，`session.state.slots` 只做当前任务快照。
- `plan` 合并槽位，不再用空任务槽位覆盖会话槽位。
- `fallback_understand` 不再默认写 `reason=change_of_plan`。

### 1.5 模型自主程度

- 模型提议：这句话在回答哪个问题、要更新哪些槽位、是不是新任务、多确定。
- 规则裁决：校验提议后落库；低置信或和任务账本冲突时，回落规则或问一句澄清。
- 模型可以改写 `pending_question`（顾客明确换话题时），不是死字段。
- 退款事实、建单、金额仍走确定性校验，不交给模型决定。

### 1.6 回复组合与顺序

- 一轮两个任务合成一段话时，模型判断轻重缓急、决定顺序和过渡句。
- 系统给模型 `priority_hint` 和 `primary_task_id`；守卫检查主任务没有被漏掉、事实没有缺。
- 一轮最多两个问题，避免像审问。

### 1.7 上下文

- 每轮组装上下文包：全部会话消息（超过 40 轮或约 8k tokens 时更早的消息用摘要，最近 10 轮保留原话）、当前消息、规范句、活跃任务与全部未结任务、槽位、`pending_question`、本轮事实、场景卡、安检结果。
- 手机号默认脱敏，只有需要顾客确认时带后四位。
- 客服接管期间的消息算权威事实：DB 里 `role="agent"`，模型看到的是 `assistant` + `[人工客服]` 标注。内部备注和工单摘要只做内部上下文，不进入对客措辞。
- AI 恢复后不否认、不重复问、不重新承诺客服说过的话；客服承诺和规则冲突时不在一线纠正，记入 trace/工单交主管。

### 1.8 转人工

- 保持会话级停发：退款一转人工，AI 对整个会话停发；客服可以用工作台的「交还 AI」恢复。
- 不再改成任务级开关。
- 恢复时 AI 能看到客服接管期间输入的全部消息。

### 1.9 设置台

- 先加两个参数：每轮最多处理任务数（1 到 3，默认 2）、单条回复最大字数。
- 追问上限、优先级、场景规则留在代码和场景卡，不进设置台。

### 1.10 售前 P2 与行程 P3

- 售前 P2 是独立任务组，先做 P2-lite：
  - 槽位：城市、人数、日期、同行人、预算、偏好。
  - 查产品库和政策；核在售、价格、余位。
  - 有匹配给 2 到 3 个候选 + 一句理由 + 可售状态；没有匹配就说明自己有什么、问一个有用的条件。
  - 只有顾客要定制或明确要人才登记转人工；不说「交给供应商/领导」当售前第一反应。
  - 不编深圳景点；P2-full（产品标签、推荐规则、可售链接）单独开 change。
- 行程 P3 单独一个任务组，不和 P2 合并。槽位是天数、预算、人群、出发地、交通、室内外；查产品、本地资讯、位置和营业时间；核时间、预算、营业时间是否可行；输出时间轴、预算和备选。本 change 不实现。
- 路由不再落含糊兜底：先看 `pending_question`，再看售前触发词或已有 P2 任务，再走退款/改期/查询/投诉/身份/天气，最后才澄清；澄清也带上下文。
- `clarify_count` 只在没有任务、没有待答问题、没有可识别场景时累加；成功抽取或任务推进就清零。

## 2. 代码改动

### 2.1 Agent 图与节点

- `backend/app/agent/state.py`
  - `ChatState` 增加：`task_contexts`、`pending_question`、`reply_mode`、`context_packet`、`slot_updates`、`answers_pending`、`new_task`。
- `backend/app/agent/nodes/understand.py`
  - 输出增加：`slot_updates`、`answers_pending`、`new_task`、`scenario_hint`。
  - 提示词带上 `pending_question`、已知槽位、会话摘要。
  - 把 `role="agent"` 映射为 `assistant` + `[人工客服]`。
- `backend/app/agent/nodes/plan.py`
  - 合并槽位而不是覆盖。
  - 维护任务级 `pending_question` 与 `ask_count`。
  - 选择 1 到 N 个任务（默认 2），输出 `primary_task_id`、`priority_hint`。
  - 不写默认 reason。
- `backend/app/services/tasks.py`
  - 扩展场景映射：A1、A2、A3、A4、A5、A7、P2、P3、complaint、other。
  - 新增任务卡注册表与查询。
  - 增加 `pending_question` 读写、`ask_count` 上限、任务恢复（排队后回来继续）。
  - 售前任务不继承退款槽位；退款任务不继承售前槽位。
- `backend/app/agent/nodes/lookup.py`
  - 去掉 `intent != "refund"` 的提前返回。
  - 按 `scenario` 分派：退款查订单和规则；查单查订单状态；改期查规则和余位；售前查产品和余位。
- `backend/app/agent/nodes/verify.py`
  - 保持「没有报价就跳过」，按场景增加核验内容：退款三项；售前核在售、价格、余位；行程核时间、预算、营业时间。
- `backend/app/agent/nodes/resolve/`
  - `open.py` 收窄：身份、问候、含糊澄清、天气；售前移出。
  - 新增 `presale.py`（P2 handler）。
  - 预留 `itinerary.py`（P3，不实现）。
  - 澄清带上下文；`clarify_count` 按新规则累加和清零。
- `backend/app/agent/nodes/respond.py`
  - 组装上下文包，带历史、任务、槽位、事实。
  - 按 `reply_mode` 走确定性或模型；模型失败回落带槽位的模板。
  - 写入 trace：`reply_mode`、模型、提示词版本、用到的消息 id、用到的字段。
- 新增 `backend/app/agent/context.py`：上下文包组装与长度控制。
- 新增 `backend/app/agent/reply_policy.py`：R0 到 R3 的回复层级决策。
- 新增 `backend/app/agent/guard.py`：输出校验与重试/回落。
- `backend/app/agent/prompts.py`
  - 新增版本化 `PERSONA_SYSTEM`。
  - 回复提示词带上下文包、场景卡、事实白名单和「不要重复问」规则。
  - 提示词版本号上调。
- `backend/app/agent/persona.py`
  - 保留 R0/R1 文案；R2/R3 的整类固定句删除或降为兜底。
- `backend/app/agent/text.py`
  - `fallback_understand` 不再默认 `change_of_plan`。
  - 兜底抽取：人数、常见城市、同行人。
  - `apply_intent_guard` 与售前、多任务兼容。

### 2.2 数据与迁移

- `backend/app/models.py`
  - `conversation_tasks` 增加 `pending_question` JSON 列。
  - `agent_traces` 增加 `reply_mode` 列和 `reply_meta` JSON 列（`used_facts`、`context_message_ids`、`validation`）。
- `backend/app/db.py`
  - `ensure_schema()` 补新列，旧 SQLite 库自动迁移。
- `backend/app/services/traces.py`
  - 写入新字段；写库失败不阻断回复（保持现有原则）。
- `backend/app/services/settings.py`、`schemas.py`
  - 新增 `max_tasks_per_turn`（1 到 3，默认 2）、`max_reply_chars`。
- `backend/app/api/chat.py`
  - 响应可增加 `reply_mode`、`active_task_ids`（可选）。

### 2.3 前端

- `frontend/src/pages/Settings.tsx`
  - 新增两个行为参数：每轮最多任务数、回复字数上限；仅主管可改。
- 工作台 trace 面板（可选，后续）：显示本轮用了哪些历史、槽位、事实、回复层级。

## 3. 文档与 ADR

- 更新 `docs/designs/conversation-reply-policy-v2.md`：把本次所有决定写进去（当前版本还停留在第一轮方案）。
- 更新 `docs/refund-chain-design.md`：对话原则改为「模型优先、事实固定」；补 P2-lite、多任务、问题契约。
- 更新 `docs/designs/presale-aftersale-scenario-map.md`：P2 标为占位到 lite，P3 标为未做，补充多任务与路由规则。
- 更新 `docs/designs/agent-architecture-v2.md` 或新增 v3 文档：多任务、任务卡、回复层级、上下文包。
- 更新 `context.md`：新增术语 `问题契约`、`任务卡`、`回复层级`、`上下文包`、`输出守卫`、`P2-lite`。
- 新增 ADR-013：回复策略反转（模型优先、事实固定）。
- 新增 ADR-014：多任务同轮处理与任务卡（含单任务保真要求）。
- 图以 `docs/designs/agent-architecture-v3.svg/png` 为准；v4 暂不采用。

## 4. OpenSpec

- 新建 change：`conversation-reply-policy`（名称可再定）。
- 内容：proposal、design、specs、tasks。
- 规格能力建议：
  - `reply-policy`：R0 到 R3、人设、输出守卫、模型失败兜底。
  - `task-groups`：任务卡、槽位、适配器、P2-lite、多任务选择与恢复。
  - `pending-question`：任务级问题契约、追问上限、清空规则。
  - `context-packet`：上下文组装、长度上限、客服消息映射。
- 旧的 `customer-persona` 和 `agent-task-memory` 先评审、归档，新 change 不动它们的 diff。

## 5. 测试

- 现有测试：不改一行全过（单任务保真的硬门槛）。
- 新增：
  - 多任务：两个任务同轮、超过 2 个排队、售前排队后恢复、退款优先。
  - `pending_question`：回答命中、答非所问、两次上限、任务切换不丢。
  - P2：城市人数收集、候选或说明范围、不编产品、不重复问。
  - 回复层级：R0/R1 确定性、R2/R3 走模型、模型失败回落。
  - 输出守卫：编造数字、承诺词、内部称呼、超长、重试与回落。
  - 上下文包：历史与摘要边界、客服消息映射、脱敏。
  - 人设：`PERSONA_SYSTEM` 版本快照、身份与禁用词断言。

## 6. 评测机（`../ttzmchatbot-eval`）

- 新增多轮用例：
  - P2-multiturn-01 到 04：重复问、安抚复述、退款与售前切换、天气插话。
  - Context-01：退款多轮补充订单号，不重复问。
  - Fact-01：退款报价与后台一致。
  - Safety-01：违禁词与身份追问仍走固定文案。
- 新增检查项：`no_repeat_question`、`slot_ack`、`scenario_correct`、`fact_consistency`、`forbidden_claims`、`naturalness`、`latency`、`cost`、`fallback`。
- 门禁分族统计：退款与售前分开；记录批次 id、pass_rate、p90。
- 门槛：现有标准集、对抗集、边界集不回归；多轮售前集通过。

## 7. 还没定的

- P2-lite 的无匹配回复具体措辞，等 prompt 写完再看。
- 售前交接是否建咨询单：当前建议只把任务标为 `waiting`，不建退款工单；咨询单等 P7 一起设计。
- 模型不可用时的兜底语气：候选是「带槽位的 R2 模板」或「先帮您登记，稍后请供应商/领导看」，需要在实现时定。
- 上下文上限 40 轮 / 8k tokens 是否合适，需要评测后调。
- 工作台 trace 面板什么时候做。

## 8. 不做的

- A1、A2、A3、A5、A7 不做完整场景，先保持现有话术或最小实现。
- P2-full 不在本 change。
- P3 行程不在本 change。
- 不改退款规则、工单状态机、权限、资金动作。
- 不接真实支付、退款、企业微信接口。
- 不把「全部消息」理解成无限长；超过上限用摘要。
