# 退款工单字段与状态机

> 状态：ALIGNED（2026-10-22）。字段名用于 showcase 与后续接口映射；当前运行链见 `docs/runtime-execution-steps.md`，真实后台与 agent 的字段名待确认。
>
> 2026-10-23 v1.1：tickets 表已补 `intent`/`source`、规则快照（`rule_source`/`rule_refund_window_hours`/`rule_fee_rate`/`rule_evidence_required`/`rule_evidence_types`）与可选字段（`verified_at`/`snapshot_ref`/`uncertainty_flags`/`confidence`/`model_version`/`evidence_notes`/`execution_status`/`first_responded_at`/`assigned_by`/`customer_id`/`payment_method`/`order_channel`）。升级旧库请先运行 `backend/scripts/migrate_ticket_columns.py`。

## 1. 工单字段

### 基本信息

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| ticket_id | string | 是 | 工单号，例如 T-1042 |
| created_at | datetime | 是 | 创建时间 |
| updated_at | datetime | 是 | 最后更新时间 |
| status | enum | 是 | 见状态机 |
| priority | enum | 是 | normal / high / urgent，由风险规则生成 |
| assignee | string | 否 | 当前处理人，由系统自动分配 |
| assigned_by | enum | 否 | system / human |
| assignment_rule | string | 否 | 例如 least_open_round_robin |
| source | enum | 是 | 企业微信 / 电话 / 其他入口 |
| created_by | enum | 是 | bot / human / system |
| session_id | string | 否 | 关联的会话记录 ID；人工建单时可为空 |

### 客户

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| customer_name | string | 否 | 姓名，展示时脱敏 |
| customer_phone | string | 是 | 手机号，展示时脱敏 |
| customer_id | string | 否 | 后台客户 ID，如有 |
| contact_channel | string | 否 | 企业微信 / 电话 / 其他 |

### 订单

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| order_id | string | 是 | 订单号 |
| product_id | string | 是 | 产品 ID |
| product_name | string | 是 | 产品名称 |
| travel_time | datetime | 是 | 出行时间 |
| order_status | string | 是 | 待出行 / 已出行 / 已消费 / 已取消等 |
| paid_amount | decimal | 是 | 实付金额 |
| refundable_amount | decimal | 是 | 规则引擎算出的可退金额 |
| payment_method | string | 否 | 支付方式 |
| order_channel | string | 否 | 下单渠道 |

### 规则

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| rule_id | string | 是 | 该产品退款规则 ID |
| rule_version | string | 是 | 政策版本，例如 v2026-09 |
| rule_source | string | 是 | 后台 / 规则引擎 |
| policy_text | text | 是 | 条款原文 |
| refund_window | string | 否 | 时效规则，例如出行前 24h |
| fee_rate | string | 否 | 费率或扣费规则 |
| evidence_required | boolean | 是 | 该产品退款是否需要证明材料 |
| evidence_types | array | 否 | 需要的材料类型，例如就诊记录、付款凭证 |

### 核验

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| order_match | boolean | 是 | 工单订单号与后台是否一致 |
| amount_match | boolean | 是 | 工单金额与规则引擎是否一致 |
| policy_version_match | boolean | 是 | 工单政策版本与后台是否一致 |
| verification_notes | text | 否 | 不一致时的差异说明 |
| verified_at | datetime | 否 | 核验时间 |
| snapshot_ref | string | 否 | 规则引擎快照 ID |
| blocked | boolean | 是 | 证据绑定或规则校验是否阻止批准 |
| blocked_reasons | array | 否 | 每条失败事实的 case、来源与原因 |
| judge_status | enum | 是 | not_run / passed / failed / judge_unavailable |
| judge_model | string | 否 | Jev 判断模型名与版本（例如 jev-latest） |
| judge_checked_at | datetime | 否 | 判断模型复核时间 |

**批准门禁**：`approve` 操作在服务端要求 `blocked = false`；`judge_status = judge_unavailable` 不阻止人工批准，但必须在工单上可见。

### 顾客诉求

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| customer_original_words | text | 是 | 顾客原话，保留上下文 |
| normalized_request | text | 是 | 规范后的诉求 |
| intent | enum | 是 | refund / change / query / complaint / other |
| reason_category | enum | 否 | change_of_plan / illness / weather / consumed / other |
| requested_amount | decimal | 否 | 顾客希望退的金额 |

### AI 摘要

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| summary | text | 是 | 情况摘要 |
| key_facts | array | 是 | 每条关键事实包含 text、source_type、source_ref、quote、supported |
| uncertainty_flags | array | 否 | AI 不确定的点 |
| confidence | number | 否 | 置信度，仅作参考 |
| model_version | string | 否 | 生成摘要的模型版本 |

`source_type`：conversation / order / rule / rules_engine。`source_ref`：对话轮次 ID、订单字段名或规则 ID。`quote`：原话片段。`supported` 由程序校验后写入，不接受模型自报。

### 材料

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| evidence_status | enum | 是 | none / requested / provided / asked_once_not_provided / suspected_fabrication |
| evidence_items | array | 否 | file_id、file_name、mime、size、uploaded_at、storage_ref |
| evidence_notes | text | 否 | 材料说明 |

**存储**：源文件存 `backend/data/evidence/<ticket_no>/<uuid>.<ext>`；下载需要客服或主管登录，不做公开静态目录。EXIF 剥离、病毒扫描与保留期策略为 v2。

### 工单补充

同一订单已有未结工单时，顾客追加的信息作为独立条目写入原工单，不并入原摘要。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| supplement_id | string | 是 | 补充编号 |
| ticket_id | string | 是 | 所属工单 |
| session_id | string | 否 | 来源会话 |
| content | text | 是 | 顾客追加的原话 |
| source | enum | 是 | customer / agent / system |
| created_at | datetime | 是 | 追加时间 |

### 上下文

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| conversation_id | string | 是 | 会话 ID |
| full_context_link | string | 是 | 完整对话入口 |
| handoff_summary | text | 否 | 转人工时的情况摘要 |

### 处理与审计

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| decision | enum | 否 | refund / partial_refund / reject / escalate |
| decision_reason | text | 否 | 决定理由 |
| decided_by | string | 否 | 决定人 |
| decided_at | datetime | 否 | 决定时间 |
| refund_amount | decimal | 否 | 实际退款金额 |
| execution_status | enum | 否 | pending / executed / failed |
| execution_ref | string | 否 | 后台退款单号 |
| executed_by | string | 否 | 执行人 |
| executed_at | datetime | 否 | 执行时间 |
| audit_events | array | 是 | actor、action、before、after、timestamp |
| first_response_due_at | datetime | 是 | 首次响应时限 |
| first_responded_at | datetime | 否 | 实际首次响应时间 |
| resolve_due_at | datetime | 是 | 处理完成时限 |
| overdue_level | enum | 是 | none / reminded / escalated / reassigned / supervisor |
| reassigned_from | string | 否 | 改派前负责人 |
| reassigned_at | datetime | 否 | 改派时间 |
| escalation_events | array | 否 | 每次提醒、升级、改派的记录 |
| customer_waiting_notified_at | datetime | 否 | 最近一次告知顾客等待进展的时间 |
| customer_notified_at | datetime | 否 | 通知顾客结果的时间 |
| close_reason | enum | 否 | refunded / rejected / customer_withdrew / duplicate / unreachable / other |
| close_note | text | 否 | 关闭的简短说明；能自动附上的证据自动附上，不要求额外上传 |
| closed_by | string | 否 | 关闭人；由处理该工单的客服或主管填写 |
| closed_at | datetime | 否 | 关闭时间 |
| assigned_at | datetime | 否 | 接单时间 |

**v2 预留字段**：`overdue_level`、`reassigned_from`、`reassigned_at`、`escalation_events`、`customer_waiting_notified_at`、`customer_notified_at`。v1 只写入 `first_response_due_at` 与 `resolve_due_at`，不做提醒、升级或改派。

## 2. 状态机

### 状态

| 状态 | 含义 | 谁能设置 |
|---|---|---|
| new | 待处理，可由系统自动分派 | bot 或人工创建工单 |
| in_review | 核对中，客服已接单 | 客服 |
| evidence_needed | 材料待补 | 客服或 bot |
| escalated | 已转主管 | 客服 |
| refund_pending | 已批准，待执行退款 | 客服或主管 |
| refunded | 已退款 | 客服 |
| rejected | 已拒绝 | 客服或主管 |
| closed | 已关闭，不再处理 | 客服或主管 |

### 流转

| 从 | 到 | 触发 | 执行者 | 必要检查 |
|---|---|---|---|---|
| new | in_review | 客服打开/接单 | 客服 | 工单已自动分派 |
| in_review | evidence_needed | 材料缺失 | 客服或 bot | 该产品需要材料 |
| evidence_needed | in_review | 材料补齐，或追问一次结束 | 客服 | 材料状态已更新 |
| in_review | escalated | 例外、争议、材料存疑 | 客服 | 已写转主管原因 |
| escalated | refund_pending | 主管批准 | 主管 | 摘要核对 + 规则核对 |
| escalated | rejected | 主管拒绝 | 主管 | 拒绝原因 |
| in_review | refund_pending | 客服批准 | 客服 | 摘要核对 + 规则核对 + 权限内 |
| in_review | rejected | 客服拒绝 | 客服 | 拒绝原因 |
| refund_pending | refunded | 手动退款完成 | 客服 | execution_ref 已回填 |
| refund_pending | rejected | 执行失败或撤回 | 客服或主管 | 失败原因 |
| 任意状态 | closed | 重复、顾客撤回、无响应 | 客服或系统 | 关闭原因 |

### 权限

- **bot**：创建工单；写入 AI 摘要、关键事实、核验结果、材料状态；不能批准、拒绝、关闭或执行退款。
- **客服**：接单、核对、请求补充材料、在权限内批准或拒绝、执行退款、关闭工单。
- **主管**：处理 escalated 工单；关闭升级工单。
- **系统**：记录时间戳、审计事件、通知状态；不自动关闭工单。

## 3. 与后台 / agent 的映射

| 工单字段 | 来源 | 备注 |
|---|---|---|
| order_id / product_id / travel_time / paid_amount | 天天周末后台 | 字段名待确认 |
| refundable_amount / rule_id / rule_version / policy_text | 规则引擎或后台 | 以规则引擎快照为准 |
| execution_ref | 后台退款单 | 手动退款后回填 |
| ticket_id / summary / key_facts / evidence_status | chatbot 与工单系统 | 本设计新增 |
| assignee / decision / refund_amount / execution_status | 客服工作台 | 人工操作产生 |

**待确认**：天天周末客服 agent 是否提供工单接口；工作台是否就是 agent 的界面；字段能否直接映射，还是需要中间层。

**自动分配**：系统只设置 assignee 与 assigned_by，不改变工单状态；客服打开工单后进入 in_review。分配规则为「在线客服中当前未结工单最少；数量相同则轮转」，不看处理速度。

## 4. 开放问题

- 真实后台与规则引擎的字段名、类型与枚举值。
- 材料文件的保留期与脱敏策略（v1 本地落盘、登录后下载）。
- 工单通知机制：创建、转主管、退款完成分别通知谁（v2）。
- 从工单导入 badcase 时的脱敏规则与评测用例关联方式。
