# refund-intake Specification

## Purpose

定义顾客在人工接待模式下的消息收发、状态提示、轮询与材料上传行为，确保人工接管后顾客仍能顺畅沟通，且不会被 AI 自动回复打扰。

## Requirements

### Requirement: 人工接待模式
The system SHALL stop generating AI replies for a conversation in human state, SHALL store the customer message, and SHALL deliver agent messages to the customer without AI rewriting.

#### Scenario: 人工接待中顾客发消息
- **WHEN** 会话处于 human 状态，顾客发送消息
- **THEN** 系统 SHALL 只保存消息、不调用 AI 生成回复，顾客端 SHALL 显示「人工接待中」

#### Scenario: 客服回复顾客
- **WHEN** 客服在 human 状态发送消息
- **THEN** 顾客端 SHALL 在 2 秒轮询内显示该消息，且不经过 AI 改写

### Requirement: AI 转人工状态
The system SHALL mark the conversation as waiting_human when a handoff trigger fires, and the customer SHALL receive the fixed handoff message.

#### Scenario: 例外转人工
- **WHEN** AI 因例外、投诉或低置信筛查请求人工
- **THEN** 系统 SHALL 发送固定转人工话术，将会话置为 waiting_human，并保留完整上下文供客服接管

### Requirement: 顾客端消息轮询
The customer chat SHALL poll for new messages at a short interval, SHALL not duplicate messages, and SHALL show the current handling state.

#### Scenario: 轮询增量
- **WHEN** 顾客页保持打开
- **THEN** 系统 SHALL 每 2 秒拉取新消息并按消息标识去重，AI 与人工回复 SHALL 都能出现

#### Scenario: 人工状态提示
- **WHEN** 会话进入 waiting_human 或 human 状态
- **THEN** 顾客页 SHALL 显示「人工接待中」或「正在转接人工」的轻量提示

### Requirement: 人工模式材料上传
The system SHALL accept evidence uploads in human, waiting_human and closed conversations without generating any bot message, and SHALL still record the evidence on the ticket.

#### Scenario: 人工接待中上传材料
- **WHEN** 顾客在 human 或 waiting_human 状态上传图片
- **THEN** 系统 SHALL 保存文件并更新工单材料状态，SHALL NOT 生成 bot 回复

### Requirement: 关闭会话重开
The system SHALL reopen a closed conversation as ai when the customer sends a new message, and SHALL assign a new owner when one is online.

#### Scenario: 关闭后顾客回来
- **WHEN** 顾客在 closed 会话发送新消息
- **THEN** 系统 SHALL 重开为 ai、重新分配 owner、写 reopen 审计，并继续 AI 接待
