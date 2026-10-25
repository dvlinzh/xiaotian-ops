# Proposal

## Why

评测机 `QA-20261025` 的 23 条评审意见里，有 11 条集中在同一件事：顾客侧回复太生硬、像人机、动不动把退款挂在嘴上。现有实现里，招呼语和系统提示词都直接自称「天天周末的客服助手」，既和 `docs/refund-chain-design.md` 已经写下的「像真人说话、不用系统口吻」「对顾客不说『客服』等内部称呼」不一致，也和用户本轮的决定相反。

用户已经明确：顾客侧不主动挑明身份，按真人客服的口吻接待；顾客直接问「你是真人吗」时如实回答。评审意见是准绳，旧评测期望只是临时占位。这次只收口「人设与对客话术」，不把查订单、改期受理、售前推荐、多订单合并混进来；这些分别属于后续 change。

## What Changes

- 新增对客身份规则：用天天周末客服的口吻说话，不主动自称 chatbot、AI、助手、机器人或「客服助手」；顾客直接问「你是真人吗」时如实说明自己不是真人，并继续处理诉求，不编造姓名/工号。
- 招呼与澄清改成先应声、再问诉求；不主动提退款、订单号或转接。
- 顾客说「转人工」时，对客继续按真人接待，不宣布「帮您转接/转给领导」；内部仍标记待人工并保留审计。
- 非关键轮次按顾客原话灵活措辞，整类问题不再共用一条固定句；订单号、金额、规则、确认选项等关键事实仍走确定性文案。
- 退款材料说明改为供应商口径，如「这个产品供应商那边需要有证明才能退」。
- 更新 `prompts.py` 的身份设定与对客模板，调整 `resolve/open.py`、`handoff.py`、`evidence.py`、`quote.py` 的顾客侧文案。
- 更新 pytest 与评测期望：以 `QA-20261025` 的评审意见为准；旧的 greeting / 转人工 / 材料期望视为临时占位。
- 同步 `docs/refund-chain-design.md` 的对话原则与 ADR-011。

不在本 change：查订单、改期受理、售前推荐、多订单合并、任务账本、trace、摘要。多订单/账本已在 `agent-task-memory` 落地；查单、改期、售前按用户决定暂时不做，保留为后续场景扩张。

## Capabilities

### New Capabilities

- `customer-persona`：对客身份、招呼与澄清、灵活措辞、要人接待、退款材料口径。

### Modified Capabilities

- 无。对客转人工话术与 `workbench-ai-copilot` 的「AI 转人工」存在语义冲突；本 change 只改顾客侧措辞，内部 `waiting_human` 与审计不变，冲突在 `design.md` 的「与现有 change 的关系」里说明。

## Impact

- 代码：`backend/app/agent/prompts.py`；`backend/app/agent/nodes/resolve/open.py`、`handoff.py`、`evidence.py`、`quote.py`；新增 `backend/app/agent/persona.py`。
- 测试：新增人设、事实保持、要人话术测试；更新断言旧文案的 pytest。
- 评测：`QA-20261025` 相关用例的 `expected` 改为评审意见口径；保留原有意见与任务，不用 `import_qa_matrix.py --replace`。
- 文档：`docs/adr/ADR-011-customer-facing-human-persona.md`、`docs/refund-chain-design.md`、`context.md`。
- 数据与 API：无 schema、接口、权限、工单状态机变化。
- 风险：真人化措辞可能带来事实漂移，用确定性事实层与断言兜底；不主动披露仍有信任与合规风险，按 ADR-011 记录。
