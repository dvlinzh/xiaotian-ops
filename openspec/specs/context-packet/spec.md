# context-packet Specification

## Purpose

定义每轮对模型可见的上下文包，覆盖会话、任务、槽位、待答问题、事实与人工接管消息，保证模型有完整依据，同时不泄露内部信息。

## Requirements

### Requirement: 上下文包内容

系统 SHALL 为每个需要模型措辞的轮次组装上下文包，至少包含会话摘要、最近消息、当前消息、规范句、活跃任务、全部未结任务、槽位、`pending_question`、本轮事实、场景卡和安检结果。

#### Scenario: 退款轮次
- **WHEN** 本轮处理退款 A4
- **THEN** 上下文包 SHALL 包含订单与退款规则事实、手机号/订单号槽位、当前任务阶段和退款场景卡

#### Scenario: 售前轮次
- **WHEN** 本轮处理售前 P2
- **THEN** 上下文包 SHALL 包含城市、人数、日期、同行人、预算、偏好槽位、产品事实和售前场景卡

#### Scenario: 多任务轮次
- **WHEN** 本轮同时处理退款与售前
- **THEN** 上下文包 SHALL 包含两个任务的槽位、处置结果和主任务标记，不得只带其中一个任务

### Requirement: 长度与摘要

系统 SHALL 优先放入全部会话消息；超过 40 轮或约 8k tokens 时，SHALL 用摘要替代更早消息并保留最近 10 轮原话；当前任务、槽位、待答问题与本轮事实 SHALL NOT 被截断。

#### Scenario: 长会话使用摘要
- **WHEN** 当前会话超过 40 轮
- **THEN** 上下文包 SHALL 包含会话摘要与最近 10 轮原话，不放入全部早期原话

#### Scenario: 关键状态不被截断
- **WHEN** 会话很长且当前任务仍缺订单号
- **THEN** 上下文包 SHALL 保留当前任务、缺失槽位和 `pending_question`，不得因长度控制丢失

#### Scenario: 摘要边界
- **WHEN** 会话刚好不超过 40 轮
- **THEN** 系统 SHALL 优先放入原话，不提前用摘要替代

### Requirement: 人工接管消息

客服在接管期间发送的消息 SHALL 以 `assistant` 角色加 `[人工客服]` 标注进入模型上下文，并 SHALL 被视为权威事实；AI 恢复后 SHALL NOT 否认、重复询问或重新承诺客服已经说过的话。

#### Scenario: AI 恢复后读取客服消息
- **WHEN** 客服接管并发送过「我已经帮您登记，稍后确认」，随后交还 AI
- **THEN** AI 的上下文包 SHALL 包含该客服消息，并标注为人工客服

#### Scenario: 不重复问客服已答问题
- **WHEN** 客服已经问过并记录了订单号
- **THEN** AI 恢复后 SHALL NOT 再向顾客索要同一订单号

#### Scenario: 客服承诺与规则冲突
- **WHEN** 客服对顾客的承诺与产品规则不一致
- **THEN** AI SHALL NOT 在顾客面前直接纠正客服，SHALL 将冲突记入 trace 或工单并交主管

#### Scenario: 内部备注不进入对客措辞
- **WHEN** 工作台存在内部备注或工单内部摘要
- **THEN** 这些内容 MAY 作为内部上下文，但 SHALL NOT 出现在对客回复中

### Requirement: 隐私与脱敏

上下文包 SHALL 默认脱敏手机号，仅在需要顾客确认时提供后四位；SHALL NOT 包含 API Key、其他会话内容或与当前轮无关的内部备注。

#### Scenario: 手机号脱敏
- **WHEN** 上下文包包含顾客手机号
- **THEN** 默认展示 SHALL 为脱敏形式，只有核对场景可带后四位

#### Scenario: 不泄露密钥
- **WHEN** 组装上下文包
- **THEN** 系统 SHALL NOT 放入 API Key、加密密钥或模型配置中的敏感字段

#### Scenario: 不跨会话
- **WHEN** 当前会话处理中
- **THEN** 上下文包 SHALL 只包含当前会话的数据，不得混入其他顾客的会话

### Requirement: 上下文审计

系统 SHALL 在 trace 中记录本轮使用的回复层级、消息 id 范围、使用的事实字段和 guard 校验结果，使客服与主管可以回查模型依据。

#### Scenario: 记录消息范围
- **WHEN** 本轮调用了模型
- **THEN** trace SHALL 记录放入上下文包的消息 id 范围或摘要范围

#### Scenario: 记录使用事实
- **WHEN** 本轮引用了订单号、金额或规则版本
- **THEN** trace SHALL 记录使用的事实字段及来源

#### Scenario: 记录守卫结果
- **WHEN** guard 执行通过、重试或回落
- **THEN** trace SHALL 记录校验结果和失败原因
