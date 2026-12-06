# 运行时执行步骤

一次顾客消息从进入到回复的完整执行链路。当前为单一新主链（`safety → route → think ⇄ act → verify → respond`，另有追问与转人工出口）；旧 10 节点图与旧 9 节点 loop 已移除。本阶段实现「订单查询 + 只读售后问答」（退款规则/改期规则/使用信息/退款进度），办理类请求统一转人工。

> 来源：`openspec/changes/archive/2026-10-31-agent-rebuild-order-query/`（已归档）。与本文冲突时以归档的 change 为准。

---

## 准备：入口与会话（run_chat）

处理入口 `backend/app/agent/graph.py: run_chat`，由 `POST /api/chat` 调用。

1. 会话建立或重开：无 `ChatSession` 则创建；`closed` / `silent` 会话按规则重开。
2. 读取完整会话历史，包含顾客与 bot / 人工客服的 user/assistant 轮次。
3. 顾客消息落库，更新 `last_message_at` 与未读数。
4. 人工接管检查：`handling_mode` 为 `human` / `waiting_human` 时 AI 停发，只落库。
5. 提交消息后跑图；生成期间客服仍可接管，接管后本轮 bot 消息丢弃。
6. 收尾：回复落库、任务本同步、审计事件与 trace 写入 SQLite。

---

## 第一步：安全筛查（safety）

`safety` 只做输入护栏，不判断业务诉求、不生成业务回复、不转人工。

1. 词表匹配当前消息：命中任一 pattern 直接 `block`，不调用语义模型。
2. 词表未命中：调用语义分类器（`SAFETY_SYSTEM`），结合当前消息与最近 4 条对话（2 条顾客 + 2 条 bot）判断 `prohibited` / `pass`。
3. 阈值：`prohibited` 且置信度 ≥0.8 拦截；<0.8（或历史无关）放行。
4. 输出 `safety_action`：`pass` 进 `route`；`block` 进 `respond` 发固定拦截话术；`error` 进 `handoff`（`semantic_unavailable`）。
5. 语义调用超时、报错、非法 JSON 或越界：原样重试一次；仍失败按 `error` 转人工。主管停用语义模型不算失败：词表未命中时按 `pass`，审计记 `semantic_disabled`。
6. 审计写 `screening_events`（来源、类别、置信度、动作、消息哈希），不存原文。

约束：安全先于分流；不向顾客泄露筛查规则；分类器不可用不得拦截正常顾客。

---

## 第二步：分流（route）

`route` 只判断走快路径还是慢路径，按「解决这一轮需要哪些能力」判断，不选 SOP、不排步骤、不写回复。

1. 输入：当前消息、最近对话、`pending_question`、未结/已结束任务、`kb_topics`。
2. 能力只分五类：查文档、读后台、写后台、追问澄清、人工介入；只有「查文档」可以 fast，其余一律 slow，不确定时 slow。
3. 快路径已接线：开关开启、模型判 fast、confidence ≥ 0.8、risk_flags 为空、doc_query 非空、主题在低风险白名单（营业时间、发票、入园方式等）、且没有未结任务时走 fast；否则 slow。
4. fast 分支：`fast_retrieve` 检索 1–2 段并打包 `doc.answer`；`fast_guard` 只查相关性、版本、长度，任一不过回 slow；通过直接进 `respond`，不进 `think`/`verify`。
5. 模型不可用、超时或 JSON 解析失败：一律 slow。
6. 审计：`route_decision` 记录 route、confidence、reason、risk_flags、doc_query、enabled、topic_ok、open_tasks、forced_slow；`fast_retrieval`、`fast_guard` 另记事件。

约束：慢路径是安全默认；route 不做业务意图判断。

---

## 第三步：理解与决策（think）

`think` 是本轮唯一语义裁决者，合并了旧 `planner` 与 `reflect`。

1. 输入：完整 user/assistant 对话、当前消息、任务本、事实本、`pending_question`、SOP 注册表（本阶段只注册 `order_query`，含订单定位、产品信息、退款/改期规则、退款进度、知识库等只读工具）。
2. 判断消息归属：绑定待答问题、继续选中任务、切换或新建任务；只推进选中的任务。
3. 输出一个 JSON：`action`（`tool` / `ask` / `reply` / `handoff`）、`sop`、`slots`（带 quote）、`task_updates`、`plan`、`ask_intent`、`reply_intent`、`handoff_reason`。
4. 代码校验：`action` 必填且在枚举内；`sop` 必须在注册表且本阶段只能是 `order_query`；`plan.tool` 必须在 SOP 允许工具内；每个 slot 的 quote 必须出现在顾客原话/最近对话里，否则丢弃。
5. 写回任务本：`stage`、`slots`、`pending_question`（`type / slot / asked_count / cursor`）；追问发出前写，回答后清空。
6. 决策去向：`tool` 进 `act`；`ask` / `reply` / `handoff` 按图分流。

上限：一轮内 `act` 调工具 ≤5 次、`verify` 打回 ≤2 次；超限转人工。

---

## 第四步：执行（act）

`act` 执行 `plan` 中的一个工具，不判断语义、不写话术。

1. 工具：`get_order`（订单号）与 `list_orders`（手机号），只做读，属于本阶段唯一 SOP。
2. 工具返回 `tool_result`：事实与异常码；`act` 统一写事实本。
3. 事实本按 `key` 覆盖：同一 `(session_id, key)` 只保留一行，旧值、新值与来源写 `agent_events`（`fact_overwrite`）；不做 supersede 版本链。
4. 工具错误不抛异常，作为 `tool_result` 交回 `think` 决定重试、换标识或转人工。
5. 事实可带 `task_id` 或为空：为空的事实跨任务共享（如 `order_no`），任务结束后保留。

约束：读写分离；模型不能直接改库；写事实只发生在 `act`。

---

## 第五步：核对（verify）

`verify` 只在准备发最终回复时进入，做确定性事实核对，不调模型、不读对话。

1. 输入：`reply_intent`（引用哪些事实、哪些字段）、事实本、`slots`、`slot_evidence`、SOP 展示白名单。
2. 核对项：
   - 要回详情的订单号与 `slots.order_no`、事实本一致，且有顾客来源（顾客直接给出，或候选确认后写入 `slots.order_no`）；
   - 引用的状态、出行时间、金额在事实本有值；
   - 要展示的字段在 SOP 白名单内（允许完整订单号、金额；禁止手机号、证件号、内部 ID）。
3. 通过：组装 `material_pack`（事实快照 + `reply_intent` + 异常码 + 展示配置 + 任务上下文）交给 `respond`。
4. 不通过：产出 `problems`（打回原因）回 `think`；`think` 按原因重新决定：去追问、调工具补值、换字段。

约束：模型不能覆盖事实检查；文本层检查（泄露、报价、承诺）本阶段没有执行者，等 `output_guard` 接入补上。

---

## 第六步：回复（respond）

`respond` 只把已核事实组织成话，不读事实本、不核对事实、不编事实。

1. `reply` 路径：用 `material_pack` 与 `reply_intent` 调 `RESPOND_SYSTEM` + `PERSONA_SYSTEM` 生成回复。
2. `ask` 路径：用 `ask_intent`（问哪个槽位、已知什么）生成追问，不引用未核实事实。
3. 安全 `block`：使用固定拦截话术，不经模型生成。
4. 模型未配置、超时或输出非法：降级为最小事实句或固定追问，不发空文本、不重复上一问。

约束：不承诺、不泄露内部信息；对客回复不出现任务本/事实本等内部字段名。

---

## 第七步：转人工（handoff）

`handoff` 在 `think` 判为无法处理、未支持 SOP、循环超限或安全 `error` 时触发。

1. 打包任务本、事实本、进度与卡点（`handoff_packet`）。
2. 会话置为 `waiting_human`，AI 停发。
3. 写 `handoff` 审计事件，工作台显示摘要卡与审计时间线。
4. 对客使用固定话术，不说明内部角色。

约束：退款、改期、售前、投诉等 SOP 本阶段未注册，统一走 `handoff`，不得假装已办理。

---

## 收尾：落库与审计

1. 接管竞争检查：生成期间客服接管则丢弃本轮 bot 消息。
2. 回复落库（role=bot），回写会话状态。
3. 任务本、事实本、审计事件（`agent_events`、`screening_events`）与 trace 落 SQLite。
4. 返回 API：`session_id`、`reply`、`intent`、`mode`、`route`、`handoff`、`handling_mode`、`task_id` 等。

---

## 附：LLM 节点配置

4 个 LLM 节点（`safety` / `route` / `think` / `respond`）共用全局模型与 API Key，每个节点可覆盖 `temperature` / `max_tokens` / `timeout_s` / `enabled`：

- 默认值在 `backend/app/agent/core/llm_config.py`；覆盖值存 `llm_node_configs`；变更写 `llm_node_config_events`。
- 主管 API：`GET /api/settings/llm-nodes`、`PUT /api/settings/llm-nodes/{node_id}`（仅 supervisor，不返回 API Key）。
- 节点停用走确定性回退：`safety` 只走词表、`route` 走慢路径、`think` 移交、`respond` 最小事实陈述。
- 提示词集中在 `backend/app/agent/core/prompts.py`。
