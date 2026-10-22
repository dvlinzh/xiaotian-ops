# Spec Delta

## Purpose

定义客服工作台退款模块的队列、工单详情、证据绑定与规则核对、手动退款、截止时间显示与审计行为。

## ADDED Requirements

### Requirement: 工单队列
The workbench SHALL show a ticket queue ordered by creation time, with status filters and each item showing ticket id, customer, order id, amount, waiting time, and status.

#### Scenario: 按状态筛选
- **WHEN** 客服选择「材料待补」
- **THEN** 队列 SHALL 只显示该状态的工单，并保留时间顺序

#### Scenario: 自动分配可见
- **WHEN** 新工单由系统自动分配
- **THEN** 队列 SHALL 显示负责人与分配时间，不需要主管手动派单

### Requirement: 工单详情
The workbench SHALL show customer and order information, product rule and version, three verification results, evidence and evidence status, AI summary with claim-level sources, full context link, actions, and audit timeline.

#### Scenario: 打开工单
- **WHEN** 客服点开一张工单
- **THEN** 上述区块 SHALL 全部可见，金额与政策版本 SHALL 显示来源

### Requirement: 摘要证据核对
The workbench SHALL mark each key fact in the AI summary as traceable or not; untraceable facts SHALL block approval.

#### Scenario: 事实可回溯
- **WHEN** 关键事实能指向原始对话或订单字段
- **THEN** 系统 SHALL 标记为可回溯，并显示来源

#### Scenario: 事实不可回溯
- **WHEN** 关键事实找不到来源
- **THEN** 系统 SHALL 标红并阻止批准，要求人工补充或转主管

### Requirement: 规则核对
The workbench SHALL show the product rule id, version, source, and refundable amount, and the human SHALL confirm the rule match before approval.

#### Scenario: 规则一致
- **WHEN** 订单号、金额、政策版本三项一致
- **THEN** 客服 SHALL 能确认规则核对通过

#### Scenario: 规则不满足
- **WHEN** 订单不满足该产品退款规则
- **THEN** 客服 SHALL 不能直接批准，只能拒绝或转主管

### Requirement: 证据绑定与批准门禁
The workbench SHALL require deterministic evidence binding and rule check before approval, and the server SHALL reject approval when blocked is true. The v1 workbench SHALL NOT implement four-eyes review.

#### Scenario: 普通退款
- **WHEN** 摘要事实全部有来源、quote 校验通过、三项核验一致
- **THEN** 客服 SHALL 可以进入 refund_pending

#### Scenario: 证据绑定失败
- **WHEN** 任一事实无来源或 quote 校验失败
- **THEN** 系统 SHALL 标记 blocked，服务端 SHALL 拒绝批准

### Requirement: 人工核对
In v1, every ticket SHALL receive full human review of summary and rule; the workbench SHALL NOT implement automatic sampling or a trust-period switch.

#### Scenario: 所有工单
- **WHEN** 客服打开任意退款工单
- **THEN** 摘要与规则 SHALL 都需要人工核对后才能批准

#### Scenario: 不自动抽样
- **WHEN** 连续多单无错误
- **THEN** 系统 SHALL 不自动切换为抽样核对

### Requirement: 手动退款
The workbench SHALL let a human execute the refund manually and record the execution reference; the bot SHALL NOT execute refunds.

#### Scenario: 执行退款
- **WHEN** 客服在 refund_pending 状态执行退款成功
- **THEN** 工单 SHALL 进入 refunded，并记录 execution_ref、executed_by 与 executed_at

#### Scenario: bot 尝试退款
- **WHEN** bot 尝试执行退款
- **THEN** 系统 SHALL 拒绝并记录越权尝试

### Requirement: 关闭原因
The workbench SHALL require a short close reason from refunded, rejected, customer_withdrew, duplicate, unreachable, or other, and SHALL auto-attach available evidence.

#### Scenario: 关闭为已退款
- **WHEN** 客服选择「已退款」并关闭工单
- **THEN** 系统 SHALL 记录原因，并自动附上退款单号

#### Scenario: 重复工单
- **WHEN** 客服选择「重复」并关闭工单
- **THEN** 系统 SHALL 记录原因，并关联原工单号

### Requirement: 客服状态
The workbench SHALL let agents set online, busy, away, or offline status; assignment SHALL respect the status.

#### Scenario: 忙碌状态
- **WHEN** 客服设为忙碌
- **THEN** 系统 SHALL 不再向其分配新工单，已有工单保留

#### Scenario: 离开状态
- **WHEN** 客服设为离开或离线
- **THEN** 已接工单 SHALL 保留，可转交或留在队列

### Requirement: 截止时间显示
The workbench SHALL show first response target, resolve target, remaining time, and overdue flag. v1 SHALL NOT send reminders, escalate, or auto-reassign.

#### Scenario: 超时可见
- **WHEN** 工单超过目标时间
- **THEN** 工作台 SHALL 标记超时，但不提醒、不改派、不处罚

#### Scenario: 接近目标
- **WHEN** 工单接近目标时间
- **THEN** 工作台 SHALL 只更新剩余时间显示，不发送提醒

### Requirement: 审计时间线
The workbench SHALL show an immutable audit timeline of creation, assignment, checks, decision, refund execution, and close.

#### Scenario: 查看时间线
- **WHEN** 客服打开工单详情
- **THEN** 时间线 SHALL 按时间顺序显示操作人、动作与结果

### Requirement: 完整上下文
The workbench SHALL provide a link to the complete conversation and show the handoff summary.

#### Scenario: 查看完整对话
- **WHEN** 客服点击「查看完整对话」
- **THEN** 系统 SHALL 打开包含全部消息的上下文窗口，不需要顾客重述

### Requirement: 工单补充展示
The workbench SHALL show customer supplements as separate entries with timestamps, not merged into the original summary.

#### Scenario: 同一订单追加信息
- **WHEN** 顾客在同一订单已有未结工单时再次发言
- **THEN** 工作台 SHALL 在原工单下显示一条独立补充，带时间与来源

### Requirement: 材料下载
The workbench SHALL let authenticated agents and supervisors download evidence files stored for the ticket.

#### Scenario: 下载证明材料
- **WHEN** 客服在工单详情点击材料文件
- **THEN** 系统 SHALL 通过需要登录的接口返回文件，不暴露公开静态地址

### Requirement: 服务端队列
The workbench SHALL load tickets from the backend API and SHALL refresh the queue periodically so new tickets appear without a manual reload.

#### Scenario: 顾客生成工单
- **WHEN** 顾客完成退款申请并生成工单
- **THEN** 工作台 SHALL 在下一次轮询后显示该工单

#### Scenario: 刷新
- **WHEN** 工作台刷新
- **THEN** 工单 SHALL 从后端数据库恢复，不丢失

### Requirement: 登录与角色
The workbench SHALL require authentication and SHALL enforce agent and supervisor roles.

#### Scenario: 未登录
- **WHEN** 未登录用户访问工作台
- **THEN** 系统 SHALL 跳转登录页，不返回工单数据

#### Scenario: 主管权限
- **WHEN** 主管登录
- **THEN** 系统 SHALL 允许处理 escalated 工单、进入评测页面与模型设置

#### Scenario: 客服无权设置
- **WHEN** 客服访问模型设置
- **THEN** 系统 SHALL 返回无权限，不显示 API Key 配置

### Requirement: 人工建单
The workbench SHALL allow a human to create a ticket manually when the bot is unavailable or the customer contacts by phone.

#### Scenario: bot 故障
- **WHEN** bot 不可用，客服从电话咨询手动建单
- **THEN** 系统 SHALL 允许创建工单，创建者为人工，session_id 可为空
