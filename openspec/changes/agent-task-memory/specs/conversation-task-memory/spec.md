# Spec Delta

## Purpose

定义会话内的任务账本、排事、审计 trace、摘要与 A4 多订单，让 bot 在多任务、多订单和长对话下保留上下文，并让人工能回看每轮判断依据。

## ADDED Requirements

### Requirement: 任务账本
The system SHALL persist one task row per conversation task, including session, scenario, status, priority, slots and stage, and SHALL link every ticket created for that task through `ticket.task_id`.

#### Scenario: 新建退款任务
- **WHEN** 顾客表达退款诉求且当前会话没有同场景任务
- **THEN** 系统 SHALL 创建一条 A4 任务，写入手机号/订单号槽位、优先级与 `collecting` 阶段

#### Scenario: 继续已有任务
- **WHEN** 顾客在同一会话继续提供订单信息或补充材料
- **THEN** 系统 SHALL 复用该会话的同场景未结束任务，不重复创建任务

#### Scenario: 工单挂任务
- **WHEN** bot 为某任务创建退款或转人工工单
- **THEN** 工单 SHALL 写入该任务的 `task_id`

#### Scenario: 关闭任务
- **WHEN** 顾客明确撤回或任务完成且没有未结工单
- **THEN** 任务状态 SHALL 变为 `closed` 或 `done`

### Requirement: 排事节点
The system SHALL run a deterministic `plan` step between understanding and lookup; the step SHALL read the task ledger, decide whether to continue, switch, queue or close tasks by priority, and SHALL NOT call a model.

#### Scenario: 退款主流程
- **WHEN** 顾客表达退款诉求
- **THEN** plan SHALL 选中或创建 A4 任务，并把本轮手机号/订单号合并进任务槽位

#### Scenario: 投诉抢占
- **WHEN** 顾客在退款任务进行中表达投诉或强烈不满
- **THEN** plan SHALL 以更高优先级选中投诉任务，原退款任务 SHALL 保留在账本中等待恢复

#### Scenario: 低优先级排队
- **WHEN** 当前已有 A4 任务，顾客又提出售前或订单查询
- **THEN** plan SHALL 记录新任务为 `queued`，本轮仍以 A4 为 active task

#### Scenario: 确认阶段不切任务
- **WHEN** 会话处于 `awaiting_confirmation` 或 `awaiting_evidence`，顾客只补充订单号或材料
- **THEN** plan SHALL 继续当前 A4 任务，不因短消息创建新任务

### Requirement: 审计 trace
The system SHALL record one agent trace per AI-handled turn, containing the user message id, normalized query, rewrite level, scenario, confidence, lookup result, verification result, reply, model and prompt version.

#### Scenario: 记录一轮退款
- **WHEN** bot 完成一轮退款回复
- **THEN** 系统 SHALL 写入一条 trace，`message_id` 指向该轮顾客消息，`task_id` 指向 active task，回复与 trace 回复一致

#### Scenario: 人工接管轮
- **WHEN** 会话处于 `human` 或 `waiting_human`，顾客消息只落库由人工处理
- **THEN** 系统 SHALL NOT 写 AI trace

#### Scenario: 回查判断依据
- **WHEN** 客服通过 trace 查询接口读取某会话
- **THEN** 系统 SHALL 按时间返回每轮的场景、置信度、查询/核验结果与回复

### Requirement: 对话摘要
The system SHALL write a session summary and a task summary after a conversation exceeds 10 messages, and SHALL refresh them every 5 additional messages; each summary SHALL record the message id range it covers and SHALL be injected into later understanding.

#### Scenario: 第 11 条消息
- **WHEN** 会话消息数从 10 增加到 11
- **THEN** 系统 SHALL 为会话与当前任务各写一份摘要，`message_id_start/end` 覆盖已总结的消息

#### Scenario: 每 5 条更新
- **WHEN** 已有摘要且会话又新增 5 条消息
- **THEN** 系统 SHALL 更新摘要内容与 `message_id_end`

#### Scenario: 10 条以内不写
- **WHEN** 会话消息数不超过 10
- **THEN** 系统 SHALL NOT 写摘要

#### Scenario: 摘要注入
- **WHEN** 后续轮次做意图理解且存在会话摘要
- **THEN** 系统 SHALL 在最近消息前注入摘要及其消息 id 范围，不重复塞入摘要已覆盖的早期消息

### Requirement: A4 多订单
The system SHALL support multiple orders in one A4 task, create one ticket per order, let the customer confirm the batch once, and leave approval and refund execution to the human workbench one ticket at a time.

#### Scenario: 同一手机号两单
- **WHEN** 顾客先给订单 9913，再补充订单 9914
- **THEN** 系统 SHALL 把两单加入同一 A4 任务，回复两单的订单号与可退金额，并请顾客一次确认

#### Scenario: 确认一次建两张工单
- **WHEN** 顾客对两单回复「确认退款」
- **THEN** 系统 SHALL 为每个订单各建一张工单，两张工单 SHALL 指向同一任务，回复中 SHALL 列出两个工单号

#### Scenario: 不同手机号两单
- **WHEN** 顾客补充的第二个订单使用不同手机号
- **THEN** 系统 SHALL 按该订单自己的手机号查询与核验，并仍允许在同一任务中合并确认

#### Scenario: 单订单不回归
- **WHEN** 顾客只退一单
- **THEN** 系统 SHALL 保持原有报价、确认与建单行为，只多一次「还有其他订单」询问

### Requirement: 订单号单独定位
The system SHALL locate an exact order by order number alone when the customer provides one, and SHALL NOT require a phone number before quoting; a phone number provided in the same message MAY be used to narrow the match.

#### Scenario: 只给订单号
- **WHEN** 顾客只提供订单号「8821」并要求退款
- **THEN** 系统 SHALL 按订单号查到该订单、报价并询问是否确认，不重复索要手机号

#### Scenario: 订单号与手机号都给
- **WHEN** 顾客同时提供订单号和手机号
- **THEN** 系统 SHALL 用两者共同匹配订单；匹配不到时 SHALL 按无效订单处理

#### Scenario: 只给手机号
- **WHEN** 顾客只提供手机号
- **THEN** 系统 SHALL 补问订单号；手机号名下订单列表能力不在本 change

### Requirement: 重复确认与顾客撤回
The system SHALL acknowledge a repeated confirmation without creating another ticket, and SHALL withdraw a still-new ticket when the customer explicitly cancels it.

#### Scenario: 重复确认
- **WHEN** 工单已存在，顾客再次回复「确认退款」
- **THEN** 系统 SHALL 简单回「嗯嗯，好的」或等价应声，且 SHALL NOT 重复建单或重复补记

#### Scenario: 顾客撤回未开工单
- **WHEN** 工单状态为 `new`，顾客说「不退了」或「取消」
- **THEN** 系统 SHALL 把工单关闭，`close_reason=customer_withdrew`，写审计，并回复类似「好的，那这边帮您把申请取消了」

#### Scenario: 撤回已处理工单
- **WHEN** 工单已进入处理中或资金阶段，顾客说「不退了」
- **THEN** 系统 SHALL NOT 关闭工单，只追加撤回备注并交人工确认

#### Scenario: 客服逐张审批
- **WHEN** 多订单任务生成两张工单后进入工作台
- **THEN** 每张工单 SHALL 独立审批、退款与审计，bot SHALL NOT 合并审批或执行资金动作
