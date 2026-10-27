# 运行时执行步骤

一次顾客消息从进入到回复的完整执行链路。请严格按照以下步骤处理，不要跳步直接给最终回复。

> 来源：`backend/app/agent/graph.py` 十节点图与各节点实现（screen → rewrite → understand → plan → lookup → verify → resolve → secondary → coverage → respond）。设计背景见 `docs/refund-chain-design.md`；与本文冲突时以更新的设计文档为准。

---

## 准备：入口与会话（run_chat）

处理入口 `backend/app/agent/graph.py: run_chat`，由 `POST /api/chat` 调用。

请输出：

1. 会话建立或重开：无 `ChatSession` 则创建；`closed` 会话自动 reopen
2. 会话历史：按时间读取 `ConversationMessage`，供后续节点使用
3. 顾客消息落库：`ConversationMessage`（role=user），更新 `last_message_at`、未读数
4. 人工接管检查：`handling_mode` 为 `human` / `waiting_human` 时 AI 停发，消息只落库交客服，本轮结束
5. 提交消息后再跑图：模型生成期间允许客服接管，接管后本轮 bot 消息丢弃

---

## 第一步：敏感筛查（screen）

`backend/app/agent/screening.py`：词表第一层 + LLM 语义第二层（语义分由 rewrite 节点带回）。

请输出：

1. 筛查结论与动作：放行 / 直接拦截 / 澄清一次 / 转人工
2. 词表命中 → 直接拦截；语义分 ≥ 0.8 → 直接拦截；< 0.8 → 澄清一次，同会话第二次转人工
3. `screening_events` 审计事件（HMAC 哈希，不存原文）
4. 拦截与澄清话术：走 R0 确定性文案（persona 固定文案）

约束：识别到编造或搪塞即停止追问，整理情况交人工；不向顾客泄露筛查规则。

---

## 第二步：语言重写（rewrite）

`backend/app/agent/rewrite.py`：四级降级 L1 → L1b → L2 → L3。

请输出：

1. 规范句 `normalized_query`（供第三步意图识别使用）
2. 降级级别 `rewrite_level` 与原因 `rewrite_reason`（含 `skipped` / `human_mode`）
3. 语义筛查分（交回第一步的第二层判定）

约束：只为意图识别服务；不写工单字段、不向顾客复述；L2 词典只做替换与规范化，不新增数字、不改变否定；校验参照窗口 = 当前消息 + 历史 + 会话已有槽位。

---

## 第三步：意图理解（understand）

`backend/app/agent/nodes/understand.py`：LLM JSON 解析，失败回落关键词规则。

请输出：

1. 意图 `intent`：refund / 查单 / 改期 / 售前 / 行程 / 投诉 / 其他
2. 槽位更新 `slot_updates`：确定性抽取（`extract_travel_slots`）优先，模型字段只作补充
3. 订单号 `order_nos`、手机号（打码后入上下文）
4. 情绪 `emotion`、明确要人 `wants_human`、身份追问信号
5. 会话摘要落库（`summaries`，供后续轮次上下文）

约束：意图识别读改写后的规范句，原话作兜底与槽位来源（ADR-010）；模型未配置或调用失败回落关键词规则，不阻断确定性退款流程；待答问题 `pending_question` 注入为系统提示。

---

## 第四步：任务规划（plan）

`backend/app/agent/nodes/plan.py`：规则排事，读任务账本，不调模型。

请输出：

1. 本轮任务列表 `ordered_tasks` 与主任务 `active_task_id`
2. 任务级上下文 `task_contexts`：每任务的场景、槽位、`pending_question`、上一行程
3. 优先级提示 `priority_hint` 与排序依据

约束：任务账本（`ConversationTask`）持久化到 SQLite；同一槽位最多问两次（`pending_question`）；多任务并存时各自独立处置，互不吞并。

---

## 第五步：事实查询（lookup）

`backend/app/agent/nodes/lookup.py` + `backend/app/agent/tools.py`：任何情况先查后台。

请输出：

1. 订单事实 `get_order`：订单号、金额、状态、出行人、下单时间
2. 政策事实 `get_refund_rule` / `quote_refund`：规则原文、规则版本、退款时限、可退金额
3. 各任务的 `facts` 写入 `task_contexts`，同时记录槽位缺口 `missing` 与查询失败 `lookup_error`

约束：固定事实必须来自后台与政策库（`refund_rules`），不得由模型生成；政策文本随工单做版本快照；找不到订单时给语言引导，不报内部错误。

---

## 第六步：核验（verify）

`backend/app/agent/nodes/verify.py`：场景卡 verify handler。

请输出：

1. 槽位完整性核验：`required_slots` 是否齐全，缺什么
2. 资格与金额核验：是否在退款时限内、订单状态是否可退、金额是否对得上
3. 政策版本核验：引用的规则版本与将要写入工单的快照一致
4. 核验结论：可进入处置 / 需补问缺的槽位 / 不满足政策需解释

约束：信息不全补问；核验不过不出承诺；每个产品规则不同，按各自规则库判。

---

## 第七步：处置（resolve）

`backend/app/agent/nodes/resolve/`：调度器 + 按阶段拆分的处理器（open / collect / evidence / quote / confirm / handoff）。

请输出：

1. 分派结论：继续收集 / 报价引用 / 等顾客确认 / 等补充材料 / 建工单 / 转人工
2. 退款链路产出：退款申请工单（`create_ticket`，含订单、金额、政策版本快照、材料清单），模拟执行并记录审计事件；工单号
3. 模式切换：`collecting` / `awaiting_confirmation` / `awaiting_evidence`
4. 任务级回复草稿 `reply`、`ticket_ids`、`pending_question` 更新

约束：bot 不执行资金操作，退款为模拟执行并记录审计，所有退款由客服在工作台手动确认；材料由 bot 先收集，提供不了追问一次；投诉或情绪升级立即转人工；顾客明确要人时按真人接待继续，不向顾客宣布转接；工单、会话、审计事件持久化到 SQLite。

---

## 第八步：次任务处置（secondary）

`backend/app/agent/nodes/secondary.py`：主任务结果固定后，逐个处置其余任务。

请输出：

1. 每个次任务的处置结果 `reply` 与 `ticket_ids`
2. 次任务的模式与 `pending_question` 更新

约束：主任务结果先固化进 `task_contexts[0]`，次任务不得覆盖；次任务复用同一套场景卡 lookup / verify / resolve 阶段。

---

## 第九步：覆盖核对（coverage）

`backend/app/agent/nodes/coverage.py`：回复合成前核对本轮任务是否都有处置结果。

请输出：

1. 覆盖检查结论：每个任务都有 reply 或工单或明确转人工
2. 缺失任务名单：回任务循环补一次处置；仍缺失给安全说明（固定文案）

约束：不允许本轮有任务被静默丢掉；被拦截（blocked / screening_stop）时跳过覆盖核对。

---

## 第十步：回复合成（respond）

`backend/app/agent/nodes/respond.py` + `reply_policy.py` + `guard.py`：R0–R3 分层决策，模型优先、事实固定（ADR-013/014）。

请输出：

1. 回复层级判定：R0 安全与合规 / R1 事实 / R2 任务推进 / R3 开放对话 / 模型失败兜底
2. R0、R1 走确定性文案：订单号、金额、规则原文与版本、退款时限、确认选项、工单号、材料类型
3. R2、R3 由模型带上下文生成（系统提示含人设、场景、任务、事实包 `context_packet`）
4. 发送前输出守卫 `validate_reply`：校验事实、承诺、内部称谓、身份、长度、敏感内容；不通过则改用模板兜底
5. 最终回复文本 `reply`、`mode` 标签

约束：对话像真人、不承诺（不说「可以的」）；对顾客说「交给供应商/领导」，不说「客服」等内部称呼；顾客侧纯语言，不用按钮与卡片；不编造事实。

---

## 收尾：落库与审计（run_chat）

`backend/app/agent/graph.py: run_chat` 收尾段。

请输出：

1. 接管竞争检查：生成期间客服接管（`handling_mode` 变更）则丢弃本轮 bot 消息
2. 回复落库 `ConversationMessage`（role=bot），回写会话状态（`flow`、`pending_human_request` 等字段保留逻辑）
3. 复用已有工单时走人设文案（`ticket_reused`）
4. 评测摘要 `judge_summary`，审计 trace 落 SQLite
5. 返回 API：`session_id`、`reply`、`ticket_id` / `ticket_status`、`intent`、`mode`、`rewrite_level`、`screening`

约束：工单、会话、审计事件全部持久化；不用 localStorage 作为业务存储；API Key 加密存储、脱敏返回、不写日志。
