# conversation-handling Specification

## Purpose

定义 AI 与人工共同接待同一顾客会话时的归属、状态、接管与审计行为，确保每条会话从第一句起就有明确负责人，AI 接待阶段客服可见，转人工后不丢上下文。

## Requirements

### Requirement: 会话归属
The system SHALL assign every customer conversation to an online agent at the first customer message, using the same load-aware rotation as ticket assignment, and SHALL leave it unassigned when no agent is online.

#### Scenario: 首条消息分配
- **WHEN** 顾客发出会话的第一条消息，且至少一名客服在线
- **THEN** 系统 SHALL 为该会话设置 owner，并记录 assigned_at 与审计事件

#### Scenario: 无人在线
- **WHEN** 顾客发出第一条消息，但没有客服在线
- **THEN** 会话 SHALL 保持未分配，AI 继续接待，主管视图 SHALL 能看到该会话并手动改派

### Requirement: 接待状态
The system SHALL maintain exactly one handling state per conversation: ai, waiting_human, human, or closed, and SHALL expose the state to the workbench and supervisor views.

#### Scenario: 状态可见
- **WHEN** 客服或主管查看会话列表
- **THEN** 每条会话 SHALL 显示当前接待状态、owner 与最后消息时间

#### Scenario: 关闭
- **WHEN** 会话关闭
- **THEN** 状态 SHALL 变为 closed，聊天与工单保留只读

### Requirement: AI 转人工
The system SHALL move a conversation to waiting_human when the customer complains, explicitly asks for a human, triggers the low-confidence screening rule, needs exception evidence, fails the three-item verification, or produces an escalated ticket.

#### Scenario: 投诉或明确要人
- **WHEN** AI 判断顾客投诉或明确要求人工
- **THEN** 系统 SHALL 发送转人工话术，将会话置为 waiting_human，并写审计

#### Scenario: 普通退款建单
- **WHEN** AI 正常完成退款建单且没有上述触发条件
- **THEN** 会话 SHALL 保持 ai 状态，不自动转人工

### Requirement: 接管与交还
The system SHALL allow the conversation owner or a supervisor to take over a conversation, and SHALL allow the owner or supervisor to hand it back to AI; AI SHALL stop sending customer-facing messages while the conversation is in human state.

#### Scenario: 客服接管
- **WHEN** 客服点击接管
- **THEN** 状态 SHALL 变为 human，AI SHALL 停止发送，接管人与时间 SHALL 写入审计

#### Scenario: 交还 AI
- **WHEN** 客服或主管点击交还 AI
- **THEN** 状态 SHALL 回到 ai，AI 恢复接待，交还 SHALL 写入审计

#### Scenario: 非 owner 接管
- **WHEN** 非 owner 的客服尝试接管且不是主管
- **THEN** 系统 SHALL 拒绝并提示先由主管改派

### Requirement: 交还前置条件
The system SHALL allow handback only when the linked ticket is new, in_review, evidence_needed or escalated, and SHALL reject handback when the ticket is refund_pending, refunded, rejected or closed. An escalated ticket SHALL stay escalated after handback and SHALL NOT re-trigger handoff on later turns.

#### Scenario: 交还已升级工单
- **WHEN** 客服把一条关联 escalated 工单的 human 会话交还 AI
- **THEN** 系统 SHALL 允许交还，工单保持 escalated，AI 只解释不再承诺；后续顾客消息 SHALL NOT 仅因工单状态再次自动转人工

#### Scenario: 交还已批准或已退款工单
- **WHEN** 工单处于 refund_pending、refunded、rejected 或 closed
- **THEN** 系统 SHALL 拒绝交还并提示工单已进入资金或关闭阶段

### Requirement: 人工消息
The system SHALL accept customer-facing messages only from the conversation owner while the conversation is in human state, and SHALL deliver them to the customer without AI rewriting; a supervisor SHALL take over first before sending.

#### Scenario: 人工回复
- **WHEN** 客服在 human 状态发送一条消息
- **THEN** 系统 SHALL 以 agent 角色落库、更新最后消息时间，并在顾客端 2 秒轮询内可见

#### Scenario: AI 接待中发送
- **WHEN** 会话仍在 ai 状态，客服尝试直接发送
- **THEN** 系统 SHALL 拒绝，并提示先接管

### Requirement: 主管监控
The system SHALL provide supervisors with a live view of all conversations, including handling state, owner, waiting time and overdue markers, and SHALL allow supervisors to take over or reassign any conversation.

#### Scenario: 实时墙
- **WHEN** 主管打开主管视图
- **THEN** 系统 SHALL 展示 AI 接待中、待接管、人工中、超时与今日关闭的数量，以及全部进行中会话

#### Scenario: 改派
- **WHEN** 主管把会话改派给另一名客服
- **THEN** 会话 owner 与工单 assignee SHALL 同步更新，并写审计

### Requirement: 会话审计
The system SHALL record assign, takeover, handback, reassign and close actions with actor, time, before and after state; when a ticket exists, the same action SHALL also appear in the ticket audit timeline.

#### Scenario: 追溯接管
- **WHEN** 主管查看一条会话的审计
- **THEN** 系统 SHALL 显示谁在什么时间接管、交还或改派，以及状态变化

### Requirement: 关闭与重开
The system SHALL allow the conversation owner or a supervisor to close a conversation with a required reason, SHALL make closed conversations read-only, and SHALL reopen a closed conversation as ai when a new customer message arrives.

#### Scenario: 关闭会话
- **WHEN** owner 或主管关闭会话并填写原因
- **THEN** 系统 SHALL 置 handling_mode=closed、记录 closed_at/close_reason 与 ConversationEvent；客服操作 SHALL 被拒绝

#### Scenario: 关闭后新消息
- **WHEN** 顾客在 closed 会话发送新消息
- **THEN** 系统 SHALL 将会话重开为 ai、重新分配 owner、写 reopen 审计，再走 AI 流程

### Requirement: 超时与等待时长
The system SHALL compute waiting time from the moment a conversation enters waiting_human, and SHALL mark it overdue when the wait exceeds a configurable threshold (default 10 minutes); ai and human conversations SHALL NOT be counted as conversation-overdue.

#### Scenario: 待接管超时
- **WHEN** 会话在 waiting_human 超过阈值
- **THEN** 会话列表与主管 KPI SHALL 显示超时，等待时长以 waiting_since 计算

### Requirement: 对象级权限与改派目标
The system SHALL restrict agents to conversations they own, SHALL allow supervisors to access all conversations, and SHALL provide supervisors with an eligible-agent list for reassignment.

#### Scenario: 跨客服访问
- **WHEN** 客服尝试读取或操作非自己 owner 的会话
- **THEN** 系统 SHALL 返回 403

#### Scenario: 主管改派
- **WHEN** 主管打开改派选择器
- **THEN** 系统 SHALL 返回在线 agent 列表及各自未结会话数；改派后会话 owner 与未结工单 assignee SHALL 同步

#### Scenario: 主管直接发送
- **WHEN** 主管在未接管的 human 会话尝试发送消息
- **THEN** 系统 SHALL 拒绝，并提示先接管
