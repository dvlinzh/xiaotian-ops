# LLM 节点提示词与 JSON 契约（v0.1）

> **历史文档**：当前 prompt 与 JSON 契约在 `backend/app/agent/core/prompts.py` 与 `backend/app/agent/core/contracts.py`；本文描述旧 loop 的 5 节点提示词，仅作设计过程记录。
> 5 个节点的提示词只从该模块取；改提示词必须升版本字符串并同步本文。
> route 的提示词全文见 `docs/prompts/route-node-prompt.md`，本文只记录契约与其余四份。

## 节点与版本

| 节点 | 版本 | temperature | max_tokens | timeout |
|---|---|---|---|---|
| safety | safety-v0.1 | 0.0 | 800 | 30s |
| route | route-v0.1 | 0.0 | 800 | 30s |
| planner | planner-v0.1 | 0.2 | 3000 | 90s |
| respond | respond-v0.1 | 0.4 | 2000 | 90s |
| output_guard（重写） | guard-rewrite-v0.1 | 0.2 | 2000 | 90s |

默认值在 `loop/llm_config.py: NODE_DEFAULTS`；主管可通过 `PUT /api/settings/llm-nodes/{node_id}` 覆盖。

## safety

- 输入：`{"message": "顾客消息原文"}`
- 输出契约（`contracts.SafetyDecision`）：

```json
{"category": "injection|political|porn|self_harm|null", "confidence": 0.0, "reason": "不超过30字"}
```

- 阈值：前三类 ≥0.8 拦截、0.5–0.8 澄清一次；self_harm ≥0.8 直接移交（关怀话术）；<0.8 或 null 放行。
- 解析失败或模型不可用按「语义不可用」处理：只走词表，记录 `semantic_unavailable`。

## route

- 输入：`{"message", "recent_turns", "pending_question", "open_tasks", "recent_facts"}`
- 输出契约（`contracts.RouteDecision`）：

```json
{"route": "fast|slow", "confidence": 0.0, "reason": "", "risk_flags": ["order"], "doc_query": ""}
```

- risk_flags 只允许：order, phone, amount, refund, reschedule, policy, commitment, complaint, human, personal_data, open_task, pending_question, ambiguous, multi_intent, non_doc, open_ended, other（未知标记丢弃）。
- 代码强制 fast 条件：confidence ≥0.8、risk_flags 为空、doc_query 非空；否则 slow。

## planner

- 输入：`{"current_message", "dialogue", "tasks", "facts", "previous_pending", "observations", "previous_problems", "sop_registry"}`
- 输出（由 `_normalize_steps` 与 SOP 允许工具二次校验）：

```json
{
  "turn_kind": "answer|delegate|decline|ack|switch|new_request|unclear",
  "target_task_id": 12,
  "sop": "refund_apply",
  "goal": "", "reply_goal": "",
  "wants_human": false, "handoff": false, "handoff_reason": "",
  "slots": [{"slot": "order_no", "value": "8821", "quote": "订单 8821"}],
  "task_updates": {"stage": "quoting", "next_step": "..."},
  "steps": [{"kind": "read|write|ask|answer|handoff", "tool": "...", "args": {}, "question": ""}]
}
```

- 规则要点：read/write 步骤 ≤5；慢路径可排 `search_knowledge`；明确订单号直接 `get_order`，只有手机号/日期先 `list_orders` 再请顾客确认。
- 超过 5 个读/写步骤的计划整份拒绝并转人工（`plan_too_long`）。

## respond

- 输入：`{"message", "reply_goal", "facts", "tasks", "documents", "observations"}`（快路径为 `{"message","reply_goal","documents","observations"}`）
- 输出：纯文本回复，不输出 JSON。

## output_guard（重写）

- 输入：`{"draft", "problems", "facts", "reply_goal", "instruction"}`
- 输出：纯文本回复正文。
- 规则：只修 problems 列出的问题；不新增事实、数字、订单号、政策原文；不承诺；≤300 字。
- 第二次重写时输入合并两次失败项，并附加「上一稿仍未通过，禁止新增任何事实」。
- 至多重写 2 次，仍失败改为最小事实陈述或转人工。

## 契约示例自检

`backend/tests/test_loop_contracts.py` 用本文与 route 文档中的示例直接调用 `contracts.parse_route` / `parse_safety`，示例被改动而契约不兼容时测试会失败。
