# Spec Delta

## Purpose

定义 demo 中的模型设置能力：使用者可以在工作台配置模型提供方、端点、模型名与 API Key，测试连接，并让后续对话使用新配置。

## ADDED Requirements

### Requirement: 模型配置字段
The settings page SHALL support provider, base URL, model name, API key, and temperature for an OpenAI-compatible chat model.

#### Scenario: 保存配置
- **WHEN** 主管填写 provider、base URL、模型名与 API Key 并保存
- **THEN** 系统 SHALL 持久化配置，并在后续 Agent 调用中使用

#### Scenario: 缺少必填字段
- **WHEN** 主管保存时缺少 base URL 或模型名
- **THEN** 系统 SHALL 返回明确校验错误，不保存半套配置

### Requirement: 密钥保护
The system SHALL encrypt stored API keys, SHALL NOT return the full key in any API response, and SHALL NOT write it to logs.

#### Scenario: 读取配置
- **WHEN** 主管打开设置页
- **THEN** 系统 SHALL 只返回 `api_key_set` 与末四位，不返回完整 Key

#### Scenario: 日志
- **WHEN** Agent 调用或设置保存失败
- **THEN** 日志 SHALL 不包含 API Key 明文

### Requirement: 权限
Only supervisors SHALL read or update model settings; agents and customers SHALL receive no-permission errors.

#### Scenario: 客服访问
- **WHEN** 客服请求 `/api/settings/model`
- **THEN** 系统 SHALL 返回无权限

### Requirement: 连接测试
The settings page SHALL provide a connection test that sends a minimal request to the configured model and reports success or a clear failure reason.

#### Scenario: 测试成功
- **WHEN** 主管点击「测试连接」且配置有效
- **THEN** 系统 SHALL 返回成功与模型响应摘要

#### Scenario: 测试失败
- **WHEN** Key 无效、端点不可达或模型名错误
- **THEN** 系统 SHALL 返回可读的失败原因，不泄露密钥

### Requirement: 默认配置
The system SHALL fall back to environment variables when no saved model configuration exists, and SHALL show a clear prompt when neither is configured.

#### Scenario: 无配置
- **WHEN** 数据库没有模型配置且环境变量缺失
- **THEN** 系统 SHALL 提示「请先在设置中配置模型」，不返回伪造回复
