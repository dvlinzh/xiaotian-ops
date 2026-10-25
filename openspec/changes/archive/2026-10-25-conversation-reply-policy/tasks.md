# Tasks

## 1. 基线与设计收口

- [x] 1.1 重跑后端现有测试并记录基线；验证：`cd backend && ../.venv/Scripts/python.exe -m pytest -q` 的结果与 handoff 记录一致，差异写进 Results
- [x] 1.2 跑退款评测基线并记录批次 id、通过率与 p90；验证：`cd ../ttzmchatbot-eval/backend && ../.venv/Scripts/python.exe scripts/eval_gate.py --testsets standard,adversarial,boundary --allow-unverified-judge` 通过
- [x] 1.3 新增 `docs/adr/ADR-013-model-first-fact-fixed-replies.md` 与 `docs/adr/ADR-014-multi-task-and-scenario-cards.md`；验证：ADR 状态、日期与关联文档齐全
- [x] 1.4 更新 `docs/refund-chain-design.md`、`docs/designs/conversation-reply-policy-v2.md`、`docs/designs/presale-aftersale-scenario-map.md` 与 `context.md`；验证：术语与 v6 图一致，P2-lite/P3 状态写清
- [x] 1.5 把 v6 图作为架构基准写进设计文档；验证：文档引用 `docs/designs/agent-architecture-v6.png` 与交互草图

## 2. Phase 1：问题契约与任务卡

- [x] 2.1 给 `conversation_tasks` 增加 `pending_question` JSON 列并在 `db.ensure_schema()` 补迁移；验证：旧 SQLite 库重复启动不报错，新列存在
- [x] 2.2 在 `services/tasks.py` 增加 `pending_question` 读写、`ask_count` 上限、清空规则与任务恢复；验证：单测覆盖回答命中、两次上限、任务完成/关闭/转人工清空、仅排队保留
- [x] 2.3 扩展 `understand` 输出 `slot_updates`、`answers_pending`、`new_task`、`scenario_hint`，并加入无模型时的确定性抽取；验证：无模型时能抽人数、常见城市、同行人、日期、天数
- [x] 2.4 修改 `plan`：合并槽位而不是覆盖，维护任务级 `pending_question`，按上限选择 1–N 个任务，输出 `primary_task_id` 与 `priority_hint`；验证：单任务、两任务、超限排队、明确切换四类测试通过
- [x] 2.5 新增 `backend/app/agent/scenarios/` 的 `ScenarioCard`、注册表与 A4 包装适配器；验证：A4 现有单订单、多订单、确认、撤回测试不改断言全部通过
- [x] 2.6 修改 `lookup`、`verify`、`resolve` 按场景卡分派，移除 `intent != refund` 的提前返回；验证：非退款场景不再跳过查询，A4 行为不变
- [x] 2.7 实现 A1/A2 查单与 A5 改期适配器；验证：查单返回状态与下一步，改期查规则与余位，缺数据时转人工
- [x] 2.8 实现 P2-lite 售前适配器与产品检索服务；验证：信息齐全给 2–3 个候选，无匹配说明范围并追问一个条件，不编造本地景点
- [x] 2.9 登记 P3 行程占位卡并路由到独立任务；验证：「两天怎么安排」识别为 P3，回复明确未实现，不落 P2 或含糊兜底
- [x] 2.10 新增任务覆盖核对节点并接入图；验证：缺处置结果回任务循环，全部覆盖进入回复合成，无法补齐转人工或安全说明
- [x] 2.11 加单任务保真门槛；验证：现有后端测试不改断言全过，退款订单号/金额/规则版本/确认选项逐字一致
- [x] 2.12 为 Phase 1 新增测试覆盖问题契约、任务卡分派、P2-lite、P3 占位、覆盖核对；验证：新测试全过，退款回归无失败

## 3. Phase 2：回复策略与上下文

- [x] 3.1 新增 `backend/app/agent/context.py` 组装上下文包，包含摘要、最近消息、当前消息、任务、槽位、待答问题、事实、场景卡与安检结果；验证：单测覆盖退款、售前、多任务、长会话四类上下文
- [x] 3.2 在上下文包中映射客服 `role="agent"` 为 `assistant` + `[人工客服]`，并加入手机号脱敏与内部备注隔离；验证：AI 恢复后读取客服消息，不重复客服已答问题
- [x] 3.3 新增 `backend/app/agent/reply_policy.py` 实现 R0–R3 决策与 `ReplyPlan`；验证：R0/R1 确定性、R2/R3 模型、模型失败走 `template_fallback`
- [x] 3.4 在 `prompts.py` 增加版本化 `PERSONA_SYSTEM`，并让 `compose` 拼上人设、场景卡与事实白名单；验证：prompt 版本快照与身份/禁用词断言通过
- [x] 3.5 新增 `backend/app/agent/guard.py` 校验事实、承诺词、内部称谓、编造身份、长度与敏感内容；验证：编造金额、承诺、内部称谓、超长、敏感内容均被拦截
- [x] 3.6 修改 `respond` 使用上下文包与历史，按 `reply_mode` 走确定性或模型，模型失败回落带槽位模板；验证：模型未配置、超时、空返回三类降级不空回复、不重复追问
- [x] 3.7 给 `agent_traces` 增加 `reply_mode` 与 `reply_meta`（`used_facts`、`context_message_ids`、`validation`）并写入 trace；验证：每轮 trace 可回查回复层级、消息范围、使用事实与 guard 结果
- [x] 3.8 新增 `max_tasks_per_turn`（1–3，默认 2）与 `max_reply_chars` 设置，主管可改；验证：设置 API 校验、权限、前端 Settings 页保存与 `npm run build` 通过
- [x] 3.9 为 Phase 2 新增测试覆盖上下文包、人设、回复层级、guard、模型失败降级与设置；验证：新测试全过，现有退款测试无回归

## 4. Phase 3：评测、灰度与回滚

- [x] 4.1 在 `../ttzmchatbot-eval` 新增多轮用例：P2-multiturn-01 到 04、Context-01、Fact-01、Safety-01；验证：用例结构可被评测机读取
- [x] 4.2 新增检查项 `no_repeat_question`、`slot_ack`、`scenario_correct`、`fact_consistency`、`forbidden_claims`、`naturalness`、`latency`、`cost`、`fallback`；验证：规则检查单测通过
- [x] 4.3 增加 `reply_policy_v2` feature flag 与影子模式，记录模型回复和模板回复但不发送；验证：关闭 flag 回到确定性路径，影子模式不改变对客回复
- [x] 4.4 跑改造前后评测并对比批次 id、通过率与 p90，退款与售前分族统计；验证：退款不回归，售前多轮通过 `no_repeat_question` 与 `slot_ack`
- [x] 4.5 按评测结果调整上下文窗口参数（40 轮 / 8k tokens 为初始值）；验证：长会话不丢任务、槽位与待答问题
- [x] 4.6 更新最终设计文档与术语表，记录灰度结论、回滚开关与已知限制；验证：文档与评测结果一致

## 5. 集成检查

- [x] 5.1 跑后端全量测试；验证：`cd backend && ../.venv/Scripts/python.exe -m pytest -q` 全部通过，现有断言未修改
- [x] 5.2 跑前端构建与 TypeScript 检查；验证：`cd frontend && npm run build` 通过
- [x] 5.3 跑评测门禁；验证：标准集、对抗集、边界集通过，新多轮集通过，记录批次 id
- [x] 5.4 校验 OpenSpec；验证：`openspec validate conversation-reply-policy --strict` 通过

## Workflow follow-up

- 评审通过并完成实现后，按 `/opsx:archive` 归档；归档前确认 P3/P2-full 仍作为独立后续提案。
- P3 行程与 P2-full 不在本 change；需要时分别开新 change。

## Results

- 1.1 基线（改造前，2026-10-25）：`201 passed, 1 skipped`；新增 Phase 1 红测试 4 个失败，与 handoff 一致。
- Phase 1 实现后后端全量：`214 passed, 1 skipped`（基线 201 + Phase 1 红测试 4 个 + 新增场景卡测试 9 个）；`test_scenario_cards.py` 覆盖场景卡注册、问题契约、P2 追问上限、查单/改期适配器、排队保留与覆盖核对。
- 现有测试断言未修改；A4 退款链路仍走原 handler，订单号、金额、规则版本与确认选项文案未变。
- 1.2 / 5.3 评测门禁：批次 `B-20261025-122138-7a0bb0`，17 runs 全部通过，pass_rate 1.0，intent_accuracy 1.0，first_response_p90 1998ms；标准集、对抗集、边界集均通过。
- 5.2 前端构建 `npm run build` 通过（Phase 1 未改前端）。
- 5.4 `openspec validate conversation-reply-policy --strict` 通过。

- Phase 2 实现后后端全量：`231 passed, 1 skipped`（Phase 1 的 214 + Phase 2 新增 17）；`test_reply_policy_phase2.py` 覆盖上下文包（退款、售前、多任务、长会话）、客服 `agent` 消息映射为 `assistant` + `[人工客服]` 与手机号脱敏、回复层级、人设版本、guard 的事实/承诺/内部称谓/身份/长度/敏感内容拦截、模型未配置/空返回/守卫重试降级、trace 新字段与行为参数权限校验。
- Phase 2 评测门禁：批次 `B-20261025-123918-237879`，17/17 通过，pass_rate 1.0，intent_accuracy 1.0，first_response_p90 2143ms。
- 3.8 前端：`npm run build` 通过；Settings 页新增「对话行为」表单（每轮任务数、回复字数上限），仅主管可改。
- R2 模型改写由 `REPLY_POLICY_V2` 环境开关控制，默认关闭；开启后模型基于确定性草稿改写，guard 失败回落草稿。影子模式仍留待 4.3。

- Phase 3 产品侧：后端全量 `238 passed, 1 skipped`（Phase 2 的 231 + 影子模式/路由回归 6 个 + 上下文长度预算 1 个）；评测机单测 `20 passed`。
- Phase 3 多轮集：批次 `B-20261025-124930-c41b98`，7/7 通过，pass_rate 1.0，p90 2081ms；`presale` 4/4（p90 2200ms），`refund` 3/3（p90 1980ms）。
- Phase 3 全量：批次 `B-20261025-125017-eef259`，24/24 通过，pass_rate 1.0，p90 2243ms；`refund` 20/20（p90 2091ms），`presale` 4/4（p90 2498ms）；新增 `families` 分族指标。
- 多轮集首轮发现真实回归：有模型时售前槽位回答被模型判成 query，路由成 A1。已在 `scenario_for` 增加「售前待答/槽位更新优先于模型 query 标签，但明确查单/改期/退款等新任务不截走」的规则，并补 `test_presale_answer_wins_over_model_query_label`。
- 4.3 开关：`REPLY_POLICY_V2` 默认 0（确定性路径）、`REPLY_POLICY_SHADOW` 默认 0；影子模式把模型回复、模板回复、发送方与 guard 结果写入 `traces.reply_meta.shadow`，单测验证不改变对客回复。
- 4.5 上下文窗口：维持 40 轮 / 最近 20 条消息，新增约 8k tokens 的 16k 字符保守预算；超长消息从最早开始省略，任务/槽位/待答问题不截断。
- 4.6 文档：`docs/designs/conversation-reply-policy-v2.md` 附录 D 记录灰度结论、回滚开关与已知限制；`context.md` 增加「影子模式」；评测机 README 补充多轮集与检查项。

- 2.4 补齐：`plan` 现在识别一轮内的多个场景，按「第一件实质诉求 + 优先级」创建/复用最多 `max_tasks_per_turn`（默认 2）个任务，输出 `task_contexts`、`primary_task_id`、`priority_hint`；明确「先看/先处理」时切换主任务，其余任务保留排队。新增 `secondary` 节点对次任务独立 lookup/verify/resolve，主回复后追加「另外，…」；覆盖核对同时检查主次任务。测试覆盖单任务、两任务、超限排队、明确切换（`test_multi_task_plan.py`）。
- 2.7 补齐：新增 `reschedule_rules` 与 `product_availability` 两张表及示例数据（14 天余位），A1/A2 返回订单状态与下一步；A5 查改期规则与目标日期余位，缺规则/余位、超时限或余位为 0 时分别说明并转人工或换日期。新增 3 个改期测试，覆盖规则+余位成功、缺日期追问、缺余位转人工。
- 2.4/2.7 补齐后产品全量：`246 passed, 1 skipped`；评测机单测 `20 passed`。新增数据表由 `Base.metadata.create_all` 自动建表，旧库启动时补齐空表；演示数据可用 `python -m app.seed --force` 重建。
- 2.4/2.7 后全量评测：批次 `B-20261025-130709-2b83c8`，24/24 通过，pass_rate 1.0，p90 2008ms；`refund` 20/20（p90 2008ms），`presale` 4/4（p90 1873ms）。
- 归档前评审修复：同一订单重复转人工改为幂等（不再 409）；A1/A5 追问会写任务级 `pending_question`，顾客只回手机号/日期不再被判成退款；会话摘要与模型历史统一脱敏手机号；8k 字符预算在超过 40 轮时也生效；P2 候选带上类型、推荐理由与在售状态；P2 停止追问与 P3 占位实际置 `handoff`；评测 `fact_consistency` 无已知订单号时改为 fail-closed；guard 补「肯定可以」；「先看旅游」可切换到 P2。
- 评审仍列出的已知限制：R2 模型改写默认关闭（灰度取舍，已在设计文档写明）；A7 投诉卡仍走既有转人工链路、未做独立共情摘要适配器；排队任务不会在主任务完成后自动恢复，需下轮再提；多任务上下文只给模型场景名，未展开每任务槽位与处置；三处 `_overlay` 有重复，可后续抽公共工厂。
- 归档前评审后的最终验证：产品全量 `250 passed, 1 skipped`；多轮集批次 `B-20261025-132212-0f2768` 7/7（presale 4/4、refund 3/3）；全量批次 `B-20261025-132556-8fe2a1` 24/24，p90 2143ms（refund 20/20、presale 4/4）。

