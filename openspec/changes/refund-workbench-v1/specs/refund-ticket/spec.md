# Spec Delta

## Purpose

定义退款工单作为独立工作单的字段、状态机、自动分配、权限、关闭与审计行为，作为顾客侧与客服工作台共享的工作单模型。

## ADDED Requirements

### Requirement: 工单持久化
Refund tickets SHALL be persisted in the backend database and SHALL survive API restarts and page refreshes.

#### Scenario: 创建后重启
- **WHEN** 工单创建后后端重启
- **THEN** 工单、状态与审计事件 SHALL 仍然存在

#### Scenario: 页面刷新
- **WHEN** 工作台刷新
- **THEN** 工单 SHALL 从数据库恢复，不依赖浏览器内存

### Requirement: 角色权限
The system SHALL enforce customer, agent, and supervisor roles: customers cannot access the workbench; agents can review and refund; supervisors can handle escalated tickets, evaluation, and model settings.

#### Scenario: 顾客访问工作台
- **WHEN** 顾客角色请求工单列表
- **THEN** 系统 SHALL 拒绝并返回无权限

#### Scenario: 主管升级处理
- **WHEN** 主管登录并打开 escalated 工单
- **THEN** 系统 SHALL 允许处理并批准

### Requirement: 工单定义
A refund ticket SHALL represent a refund work item, independent of the bot; its creator MAY be the bot, a human, or another system, and its session link MAY be empty.

#### Scenario: bot 创建工单
- **WHEN** bot 完成核验并生成退款申请
- **THEN** 工单 SHALL 记录创建者为 bot，并关联会话记录

#### Scenario: 人工建单
- **WHEN** bot 故障或顾客通过电话咨询，客服手动建单
- **THEN** 工单 SHALL 允许创建者为人工，且 session_id 可以为空

### Requirement: 必备字段
A refund ticket SHALL contain the customer request, order information, product rule and version, three verification results, situation summary, evidence status, full context link, and audit events.

#### Scenario: 完整工单
- **WHEN** 工单进入 in_review
- **THEN** 上述必填字段 SHALL 全部存在；缺失时 SHALL 不允许进入处理中状态

### Requirement: 状态机
A ticket SHALL follow the states new, in_review, evidence_needed, escalated, refund_pending, refunded, rejected, and closed, and SHALL only allow the defined transitions.

#### Scenario: 正常退款
- **WHEN** 工单核验通过并由客服批准
- **THEN** 状态 SHALL 从 in_review 进入 refund_pending，执行后退款进入 refunded

#### Scenario: 例外升级
- **WHEN** 工单属于例外、争议或材料存疑
- **THEN** 状态 SHALL 从 in_review 进入 escalated，由主管处理

### Requirement: 自动分配
The system SHALL auto-assign new tickets to online agents with the fewest open tickets, breaking ties by the longest time since last assignment, and SHALL NOT assign by processing speed. Assignment SHALL set the assignee without changing ticket status; the ticket SHALL enter in_review only when an agent opens it.

#### Scenario: 在线客服分配
- **WHEN** 两名客服在线，一人当前未结 2 单，另一人 5 单
- **THEN** 新工单 SHALL 分配给未结 2 单的客服

#### Scenario: 分配不改状态
- **WHEN** 工单被自动分配
- **THEN** 工单 SHALL 保持 new，直到客服打开后才进入 in_review

#### Scenario: 无人值班
- **WHEN** 没有客服在线
- **THEN** 工单 SHALL 留在队列；有人上线后 SHALL 按创建时间从旧到新自动分配

### Requirement: 客服状态
The system SHALL respect agent status: online accepts new tickets; busy stays online but receives no new tickets; away or offline receives no new tickets.

#### Scenario: 忙碌状态
- **WHEN** 客服将状态设为忙碌
- **THEN** 系统 SHALL 不再向其分配新工单，已有工单保留

### Requirement: 权限
The bot SHALL NOT approve, reject, close, or execute a refund; a human agent SHALL make decisions and execute refunds; a supervisor SHALL handle escalated tickets.

#### Scenario: bot 尝试关闭
- **WHEN** bot 尝试关闭工单
- **THEN** 系统 SHALL 拒绝该操作

### Requirement: 关闭规则
A ticket SHALL be closed by the handling agent or a supervisor, with a short close reason selected from refunded, rejected, customer_withdrew, duplicate, unreachable, or other.

#### Scenario: 客服关闭
- **WHEN** 客服完成处理并选择关闭原因
- **THEN** 工单 SHALL 进入 closed，并记录 closed_by、closed_at 与原因

#### Scenario: 关闭证据
- **WHEN** 退款单号、顾客消息或规则快照可用
- **THEN** 系统 SHALL 自动附上这些证据，不要求客服额外上传

### Requirement: 审计
The system SHALL record every ticket transition and key action with actor, action, before and after values, and timestamp; audit events SHALL be immutable.

#### Scenario: 分配与关闭留痕
- **WHEN** 工单被分配、核对、批准或关闭
- **THEN** 审计日志 SHALL 记录对应事件，且不可修改

### Requirement: SLA 截止时间字段
A ticket SHALL store first response due time and resolve due time. Reminder, escalation, reassignment, and customer notification fields are reserved for v2 and SHALL NOT be active in v1.

#### Scenario: 创建工单
- **WHEN** 工单创建
- **THEN** 系统 SHALL 写入 first_response_due_at 与 resolve_due_at

#### Scenario: 超时
- **WHEN** 工单超过截止时间
- **THEN** 工作台 SHALL 显示超时，但系统 SHALL NOT 自动提醒、升级或改派

### Requirement: 工单编号
Ticket numbers SHALL be unique and generated from the database sequence or primary key, not from a row count.

#### Scenario: 并发创建
- **WHEN** 两个工单几乎同时创建
- **THEN** 系统 SHALL 生成不同编号，不因唯一约束冲突失败

### Requirement: 工单去重与补充
The system SHALL NOT create a new ticket when the same order already has an open ticket; customer follow-ups SHALL be recorded as separate supplement entries with timestamps.

#### Scenario: 重复申请
- **WHEN** 同一 order_id 已有未结工单，顾客再次确认或补充
- **THEN** 系统 SHALL 不新建工单，在原工单写入一条补充条目

#### Scenario: 已关闭后再次咨询
- **WHEN** 同一 order_id 的工单已关闭，顾客再次申请
- **THEN** 系统 SHALL 允许新建工单
