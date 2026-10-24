# Spec Delta

## ADDED Requirements

### Requirement: 工单详情完整展示
The workbench ticket detail SHALL display the ticket intent, intake channel, rule id and source, the normalized request, and AI uncertainty flags when present.

#### Scenario: 打开工单详情
- **WHEN** 客服打开一张工单
- **THEN** 详情 SHALL 显示意图、入口渠道、规则编号与来源、规范诉求，以及存在时的 AI 不确定点

### Requirement: 会话上下文入口
The workbench SHALL provide an in-app link from a ticket to its full conversation context, carrying the session identifier, without asking the customer to repeat information.

#### Scenario: 查看完整对话
- **WHEN** 客服在工单详情点击完整上下文链接
- **THEN** 系统 SHALL 在应用内打开该工单关联的会话记录，链接 SHALL 携带会话标识且仅对客服/主管可访问

### Requirement: 队列超时可见
The workbench queue SHALL show an overdue marker on tickets past their SLA target without requiring detail view.

#### Scenario: 扫描队列
- **WHEN** 客服查看工单队列
- **THEN** 超时工单 SHALL 带可见超时标记，与详情页超时信息一致
