# Spec Delta

## ADDED Requirements

### Requirement: 语言重写节点
The system SHALL run a dedicated language-rewrite step between input screening and intent recognition that rewrites colloquial, typo, or elliptical user input into a normalized query before intent extraction, and SHALL record which fallback level produced the rewrite for every turn.

#### Scenario: 口语化退款
- **WHEN** 用户说「我娃明天发烧去不了了，那个动物园的票能退不」
- **THEN** 系统 SHALL 重写出包含退款意图与原因「生病」的规范查询，并进入意图识别

#### Scenario: 模型不可用降级
- **WHEN** 重写模型未配置、超时或输出校验失败
- **THEN** 系统 SHALL 依次降级（严格重试 → 规则改写 → 原话兜底），退款流程 SHALL 不中断，且该轮 SHALL 记录降级级别与原因

#### Scenario: 无需重写的轮次
- **WHEN** 会话处于等待确认或等待材料模式，或输入已被筛查拦截
- **THEN** 系统 SHALL 跳过重写，不产生模型调用

#### Scenario: 重写不进入工单
- **WHEN** 任意轮次产生改写结果
- **THEN** 改写结果 SHALL 只用于意图识别与槽位抽取，SHALL NOT 写入工单字段，SHALL NOT 向顾客复述

### Requirement: 敏感内容筛查
The system SHALL screen user input for sensitive content categories (political, pornographic) in addition to prompt injection before any model processing, using a configurable word list plus an LLM semantic check, and SHALL record every screening action in an audit trail that stores no raw message text.

#### Scenario: 词表命中
- **WHEN** 用户输入命中任一启用类别的词表
- **THEN** 系统 SHALL 以固定话术拒绝，该轮结束，不转人工、不生成工单，SHALL 记录审计事件（类别、来源、模式标识）

#### Scenario: 语义高置信命中
- **WHEN** 词表未命中但 LLM 语义判断敏感且置信度不低于配置阈值（默认 0.8）
- **THEN** 系统 SHALL 与词表命中同样拒绝并记录审计

#### Scenario: 语义低置信首次
- **WHEN** LLM 语义判断敏感但置信度低于阈值，且本会话此前未澄清过
- **THEN** 系统 SHALL 用固定话术请顾客换一种说法，本会话记录已澄清，不拦截

#### Scenario: 语义低置信再次
- **WHEN** 同一会话再次出现低置信命中
- **THEN** 系统 SHALL 转人工：顾客有订单信息时立即生成转人工工单并在摘要写明「疑似敏感内容（类别，置信度）」；无订单信息时先请顾客留联系方式，拿到后再建单；摘要 SHALL NOT 复制敏感原文

#### Scenario: 语义筛查不可用
- **WHEN** LLM 不可用
- **THEN** 词表筛查 SHALL 继续生效，低置信路径 SHALL NOT 触发，系统 SHALL 记录语义筛查不可用

#### Scenario: 正常咨询不误杀
- **WHEN** 用户输入为正常退款咨询
- **THEN** 系统 SHALL NOT 拦截、SHALL NOT 澄清，流程照常
