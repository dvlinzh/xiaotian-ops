# Spec Delta

## ADDED Requirements

### Requirement: 工单意图与入口字段
The system SHALL record on every ticket the customer intent that produced it and the intake channel it came from, both with safe defaults for legacy rows.

#### Scenario: bot 建单
- **WHEN** bot 生成一张工单
- **THEN** 工单 SHALL 记录产生它的意图（refund/change/query/complaint/other）与入口渠道（wecom/phone/other，默认 other）

#### Scenario: 旧数据迁移
- **WHEN** 存量数据库执行加列迁移
- **THEN** 已有工单 SHALL 保留可读，新列取安全默认值，SHALL NOT 因缺列启动失败

### Requirement: 规则快照完整性
The system SHALL snapshot the rule id, source, version, policy text, evidence requirement, evidence types, refund window, and fee rate onto the ticket at creation, and the workbench SHALL display the rule id and source.

#### Scenario: 建单快照
- **WHEN** bot 依据某产品规则生成工单
- **THEN** 工单 SHALL 带有该规则的完整快照字段，后续规则变更 SHALL NOT 影响已建工单

### Requirement: 优先级风险规则
The system SHALL derive ticket priority from explicit risk rules (amount thresholds, exception categories, complaints, verification failures) instead of hardcoded status mapping, and urgent SHALL be reachable.

#### Scenario: 高金额
- **WHEN** 一笔工单的可退金额超过配置阈值
- **THEN** 优先级 SHALL 至少为 high

#### Scenario: 投诉或核验失败
- **WHEN** 工单来自投诉或三项核验不一致
- **THEN** 优先级 SHALL 按风险规则提升，规则表 SHALL 可配置且有测试覆盖

### Requirement: 状态机补全
The system SHALL complete the ticket state machine: rejected SHALL be reachable from refund_pending (execution failure or withdrawal), and bot-created escalated/evidence-needed tickets SHALL go through the state transition service with a system actor instead of writing final states directly.

#### Scenario: 执行失败或撤回
- **WHEN** 一张 refund_pending 工单执行失败或被顾客撤回
- **THEN** 客服或主管 SHALL 能将其转为 rejected，并记录审计事件

#### Scenario: bot 建单走状态机
- **WHEN** bot 需要建出转主管或待补材料的工单
- **THEN** 系统 SHALL 先建 new 工单，再通过状态机允许的 system 角色转换到达目标状态，每次转换 SHALL 留审计事件

### Requirement: 关闭规则与自动附加
The system SHALL restrict ticket closing to the ticket assignee (supervisor override allowed) and SHALL auto-attach the refund reference, customer messages, and rule snapshot evidence on close where available.

#### Scenario: 非处理人关闭
- **WHEN** 一名非当前处理人的客服尝试关闭工单
- **THEN** 系统 SHALL 拒绝并提示；主管 SHALL 可以关闭

#### Scenario: 关闭自动附加
- **WHEN** 工单以已退款或重复原因关闭
- **THEN** 关闭备注 SHALL 自动附上退款单号、顾客消息与规则快照等已有证据

### Requirement: SLA 配置化与超时可见
The system SHALL read first-response and resolution SLA targets from configuration, record first responded time, and mark overdue tickets in the workbench queue.

#### Scenario: 队列超时标记
- **WHEN** 一张未结工单超过其 SLA 目标时间
- **THEN** 工作台队列 SHALL 显示超时标记，无需打开详情

#### Scenario: 首响落库
- **WHEN** 客服首次打开或回复一张工单
- **THEN** 系统 SHALL 记录首响时间，供评测计算首响时延

### Requirement: 转人工摘要含材料状态
The system SHALL include the evidence status in every handoff summary delivered to the human.

#### Scenario: 例外转人工
- **WHEN** 例外或争议转人工
- **THEN** 交接摘要 SHALL 写明材料状态（无需材料/待补充/已提供/追问未提供/疑似编造）
