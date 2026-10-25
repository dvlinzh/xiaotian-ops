# Proposal

## Why

当前对话默认走固定话术，模型只处理少数开放表达，而且不带历史、不带任务槽位。售前与行程没有独立任务组，「查后台 / 对一遍 / 定方案」实际只服务退款；顾客回答城市、人数后信息存不下来，下一轮落入含糊兜底，出现「问了又问」的循环。评测只有单轮和退款多轮，覆盖不到这类问题。

本轮已经完成架构讨论并产出 `docs/designs/agent-architecture-v6.png` 与交互草图：大节点带子节点，黄色任务处理区包含六个场景任务组和三组适配器。现在需要把讨论固化成 OpenSpec 规格与实现任务。

## What Changes

- **回复策略反转**：默认从「模板优先」改为「模型优先、事实固定」。R0 安全与合规、R1 事实用确定性文案；R2 任务推进、R3 开放对话默认交给模型。固定话术只保留在 R0、R1 和模型失败兜底。
- **人设与输出守卫**：新增版本化 `PERSONA_SYSTEM`，`compose` 调用时拼上人设、场景卡和事实白名单；发送前由 guard 检查事实白名单、承诺词、内部称呼、编造身份、长度和敏感内容，失败先重试一次再回落。
- **任务级问题契约**：新增 `pending_question`，按任务保存正在等哪些槽位、缺失列表、问题文本和追问次数；回答命中即写槽位并推进，同一槽位最多问两次，任务完成或转人工时清空。
- **场景任务组与适配器**：新增场景卡注册表与 lookup/verify/resolve 适配器。首期覆盖退款 A4、查单 A1/A2、改期 A5、售前 P2-lite、投诉 A7；行程 P3 登记为未实现，P2-full 另行提案。
- **任务覆盖核对**：在决策与处置之后、回复合成之前新增确定性核对节点，对照任务账本确认每个编排任务都有处置结果；缺失则回到任务循环补充，全部覆盖后才进入回复合成。
- **上下文包**：每轮组装会话摘要、最近消息、当前消息、规范句、活跃与未结任务、槽位、`pending_question`、本轮事实、场景卡和安检结果；长会话超过上限时用摘要替代更早消息。
- **人工接管上下文**：客服 `role="agent"` 消息映射为 `assistant` 并加 `[人工客服]` 标注，作为权威事实；AI 恢复后不否认、不重复问、不重新承诺客服说过的话。
- **多任务同轮**：一个会话可有多个未结任务，每轮最多处理 2 个（后台可配 1 到 3）；先第一件实质诉求，再按紧急度与创建顺序；超过上限排队，不静默丢弃。
- **设置台**：新增「每轮最多任务数」和「单条回复字数上限」两个主管可改参数。
- **文档、评测与图**：更新设计文档、ADR、术语表；新增多轮评测与 `no_repeat_question`、`slot_ack`、`fact_consistency` 等检查；以 v6 图为架构基准。
- **BREAKING**：回复默认路径、测试期望与评测基线会改变；现有退款确定性文案和单任务行为必须保持。

## Capabilities

### New Capabilities

- `reply-policy`：R0 到 R3 回复层级、人设 system prompt、模型失败兜底与输出守卫。
- `task-groups`：场景卡、任务组适配器、P2-lite、P3 占位、多任务选择与恢复、任务覆盖核对。
- `pending-question`：任务级问题契约、追问上限、清空与恢复规则。
- `context-packet`：上下文组装、长度控制、人工接管消息映射与脱敏。

### Modified Capabilities

- 无。当前 `openspec/specs/` 没有已归档主规格；本 change 与未归档的 `customer-persona`、`agent-task-memory` 协同，但不修改它们的 delta。

## Impact

- `backend/app/agent/`：`state.py`、`understand.py`、`plan.py`、`lookup.py`、`verify.py`、`respond.py`、`prompts.py`、`persona.py`、`text.py`；新增 `context.py`、`reply_policy.py`、`guard.py`、`scenarios/`。
- `backend/app/services/`：`tasks.py` 扩展场景卡与 `pending_question`；`traces.py`、`settings.py`、`summaries.py`。
- `backend/app/models.py`、`db.py`、`schemas.py`、`api/chat.py`：新增 JSON 列、响应字段与轻量迁移。
- `frontend/src/pages/Settings.tsx`：新增两个行为参数；工作台 trace 面板后续可选。
- 测试：现有后端测试不改断言全过；新增多任务、问题契约、P2、回复层级、守卫、上下文、人设测试。
- 评测机 `../ttzmchatbot-eval`：新增多轮售前/上下文/安全用例与检查项，退款与售前分族统计。
- 文档：`docs/refund-chain-design.md`、`docs/designs/conversation-reply-policy-v2.md`、`docs/designs/agent-architecture-v2.md`、`docs/designs/presale-aftersale-scenario-map.md`、`context.md`；新增 ADR-013、ADR-014。
- 不在本 change：P2-full（产品标签、推荐排序、可售链接）、P3 行程实现、任务级转人工开关、真实支付/退款接口、工作台 trace 面板。
