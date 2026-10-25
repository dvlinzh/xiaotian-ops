# Review Coverage

来源：评测机批次 `QA-20261025` 的 23 条意见。本 change 覆盖人设与口吻相关的 11 条；其余按 `proposal.md` 的范围留给后续 change。

| 用例 | 意见要点 | 本 change 的处理 | 验证 |
|---|---|---|---|
| core-greeting-01/02/03/09 | 生硬、自称客服助手、主动提退款 | 真人招呼模板；按问候回应；不主动提退款 | spec 对客身份 / 不主动提退款；`test_greeting_is_human_like`、`test_morning_greeting_matches_customer`；QA core |
| core-human-01/10 | 转人工时不要让顾客知道不是人；回答太死板 | 要人分支按真人接待，不宣布转接；模板变化 | spec 要人接待；`test_human_request_does_not_announce_transfer`、`test_persona_human_without_order_does_not_announce_transfer`；QA human |
| core-ambiguous-10 | 不要一上来提退款，先问诉求 | 含糊澄清模板，不提退款 | spec 不主动提退款 / 含糊；`test_ambiguous_input_clarifies_then_hands_off`；QA ambiguous |
| core-offtopic-05 | 问天气要像真人 | 天气模板 | spec 不主动提退款 / 闲聊；QA offtopic |
| core-invalid_order-01 | 先礼貌，再说没查到 | 无效订单模板 | spec 无效订单；`test_invalid_order_is_polite`；QA invalid_order |
| boundary-B13（意见 19） | 说话太像人机 | 措辞层模板 | spec 灵活措辞；QA |
| boundary-B27 | 只有表情时回「嗯？您好？」 | 不明确输入的应声 | spec 只有表情或符号；`test_emoji_only_gets_human_ack`；QA B27 |
| boundary-B06 | 供应商需要证明才能退 | 材料说明改为供应商口径 | spec 退款材料说明；`test_evidence_request_keeps_facts_and_types`；QA B06 |
| order_query-01/02、reschedule-01/02、refund_intent-01、B13（多订单）、B16、B17、B24 | 查单、改期、多订单、重复确认、撤单、退款+推荐 | 多订单/重复确认/撤回已在 `agent-task-memory` 落地；查单、改期、售前+推荐按用户决定暂缓，保留为后续场景扩张 | `proposal.md` 的不在范围 |
