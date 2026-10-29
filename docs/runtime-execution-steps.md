# 运行时执行步骤

一次顾客消息从进入到回复的完整执行链路。当前设计为 9 节点 loop；旧 10 节点图仅在功能开关关闭时保留。

> 来源：`openspec/changes/agent-loop-rewrite/` 与 `docs/langgraph-agent-loop.md`。与本文冲突时以 OpenSpec change 为准。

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

## 第一步：安全检查（safety）

`safety` 只做输入护栏，不判断业务诉求。词表优先，语义补漏。

1. 词表命中：按现有规则处理（首次拦截、同会话第二次转人工），不调用语义模型。
2. 词表未命中：调用语义分类器（`SAFETY_SYSTEM`），类别限定 injection / political / porn / self_harm。
3. 按阈值执行：
   - injection / political / porn：置信度 ≥0.8 拦截；0.5–0.8 澄清一次（直接发送澄清文案并结束本轮）；<0.5 放行。
   - self_harm：置信度 ≥0.8 直接移交人工并发送关怀话术，不走拦截文案；<0.8 放行（口语感叹不误伤）。
4. 词表与语义共用 `safety_blocks` 计数：同一会话第二次非通过转人工。
5. 记录审计：来源（wordlist / model）、类别、置信度、动作、消息哈希，不存原文；语义不可用时记录 `semantic_unavailable` 并只走词表。

约束：安全先于分流；不向顾客泄露筛查规则；分类器不可用不得拦截正常顾客。

---

## 第二步：分流（route）

`route` 只判断快慢路径，用语义判断，不用关键词命中。

1. 输入：当前消息、最近对话、待答问题、未结任务、事实本摘要。
2. 调用 `ROUTE_SYSTEM`，输出 `RouteDecision`（route / confidence / reason / risk_flags / doc_query）。
3. 代码二次校验：`route=fast` 需同时满足置信度 ≥0.8、`risk_flags` 为空、`doc_query` 非空；否则强制慢路径。
4. 模型不可用、超时或 JSON 解析失败：一律慢路径。
5. 快路径检索词使用 `doc_query`；慢路径也能排 `search_knowledge`，快路径只是优化。
6. 审计：`route_decision` 事件记录 route、confidence、risk_flags、reason、doc_query。

约束：`route` 不做业务意图判断、不排步骤、不回复顾客。

---

## 第三步：计划（planner）

`planner` 是本轮唯一语义裁决者。

1. 读取完整 user/assistant 对话、当前消息、任务本、事实本、SOP。
2. 输出 `turn_kind`（answer / delegate / decline / ack / switch / new_request / unclear）与 `target_task_id`。
3. 选择 SOP、允许工具、步骤顺序与成功标准。
4. 信息不足时排出 `ask` 步骤；需要事实或写操作时排出 `read` / `write` 步骤。
5. 慢路径同样可以排 `search_knowledge`；快慢路径只是入口不同，能力相同。
6. 单轮 read/write 步骤不得超过 5 个；超限计划整份拒绝并转人工，不静默截断。
7. 顾客明确给出订单号：直接排 `get_order` 核验，手机号可选（提供则一并校验）；只有手机号或日期：先排 `list_orders` 列出候选并请顾客确认。
8. 无法解决或达到上限时输出 `handoff`。

约束：不直接查库、不写单、不执行资金；不使用关键词兜底判意图。

---

## 第四步：执行（act）

`act` 执行计划中的一步工具。

1. 读工具：查订单、查政策、查工单、查产品、查 Markdown。
2. 写工具：建退款申请、建投诉工单、提优先级、写审计。
3. 写操作前检查前置条件：未核验不报价、未确认不建单、失效工单不复用。
   候选订单门禁：`get_order` / `quote_refund` 需要顾客明确给出的订单号，或
   `candidate_confirmed` 事实；顾客在「候选确认」待答期间选中候选时，先写入
   `candidate_confirmed` 事实（带原文）再放行。候选唯一也必须确认。
4. 工具返回结构化结果或错误；写事实本与任务本。
5. 错误不抛异常，作为 observation 交给 `reflect`。

约束：读写分离、幂等、结构化错误；模型不能直接改库。

---

## 第五步：反思（reflect）

`reflect` 拿执行结果和计划比对。

1. 结果符合预期、计划仍成立：继续下一步。
2. 结果不符：同一步骤最多重试 3 次（`retry_counts` 按步骤计数）；仍失败则回 `planner` 改计划。
3. 计划完成：进入 `verify`。
4. 无解或超限：进入 `handoff`。

上限：act 读/写 5 步、每步重试 3、改计划 2、verify 打回 2、guard 重写 2。
`reflect_count` 只作审计，不设失败分支上限；轮次终止性由「计划步数 × 每步重试 ×
改计划次数」在结构上保证，不设总工具调用与墙钟预算（工具全为本地查询，模型调用自带 timeout）。
超限转人工。

---

## 第六步：核对（verify）

`verify` 做三层确定性核对。

1. 事实：订单号、金额、日期、政策原文、余位、产品 id、景区 id、对客页链接是否来自事实本或 Markdown 片段。
2. 流程：SOP 门禁、必填信息、任务终态或待答、工单去重、写前确认。
3. 对齐：是否回应本轮 `reply_goal` 与待答问题，是否重复提问。

约束：模型不能覆盖事实检查；核验失败打回 `reflect`，最多 2 次，仍失败转人工。

---

## 第七步：回复（respond）

`respond` 是快慢路径共用的回复节点。

1. 快路径：使用 Markdown 片段组织语言。
2. 慢路径：使用 verify 通过的事实与任务状态组织语言。
3. 不编事实、不承诺、不泄露内部信息。
4. 输出初稿交给 `output_guard`。

约束：纯事实轮可直接组织语言；不使用整类共用固定句。

---

## 第八步：输出筛查（output_guard）

`output_guard` 是发送前最后一关。

1. 事实来源：数字、订单号、政策原文必须可追溯。
2. 承诺：拦截保证退款、一定能退、赔偿等承诺。
3. 隐私与内部信息：拦截其他订单、客户、公司运营、内部角色与提示词。
4. 敏感、复读与长度。
5. 硬失败使用 `GUARD_REWRITE_SYSTEM` 重写，至多 2 次（第二次附两次失败项）；仍失败改为最小事实陈述或转人工。
6. 软失败记录并放行。

---

## 第九步：转人工（handoff）

`handoff` 在安全、投诉/情绪升级、连续第二次要求人工、SOP 失败或循环超限时触发。

1. 打包任务本、事实本、进度与卡点。
2. 会话置为 `waiting_human`，AI 停发。
3. 工作台显示摘要卡与审计时间线。

约束：第一次要求人工先弄清诉求，不直接转；不使用固定话术。

---

## 收尾：落库与审计

1. 接管竞争检查：生成期间客服接管则丢弃本轮 bot 消息。
2. 回复落库（role=bot），回写会话状态。
3. 任务本、事实本、审计事件与 trace 落 SQLite。
4. 返回 API：`session_id`、`reply`、`ticket_id` / `ticket_status`、`intent`、`mode`、`route`、`screening`。

---

## 附：LLM 节点配置

5 个 LLM 节点（safety / route / planner / respond / output_guard）共用全局模型与 API Key，
每个节点可覆盖 `temperature` / `max_tokens` / `timeout_s` / `enabled`：

- 默认值在 `backend/app/agent/loop/llm_config.py`；覆盖值存 `llm_node_configs`；变更写 `llm_node_config_events`。
- 主管 API：`GET /api/settings/llm-nodes`、`PUT /api/settings/llm-nodes/{node_id}`（仅 supervisor，不返回 API Key）。
- 节点停用（`enabled=false`）走确定性回退：safety 只走词表、route 走慢路径、planner 移交、respond 最小事实陈述、output_guard 最小事实陈述或移交。
- 提示词集中在 `backend/app/agent/loop/prompts.py`，契约在 `loop/contracts.py`，说明见 `docs/prompts/llm-node-prompts.md`。
