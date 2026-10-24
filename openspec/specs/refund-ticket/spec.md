# refund-ticket Specification

## Purpose

定义会话 owner 与工单 assignee 的同步关系，以及接管、交还、改派在会话审计与工单审计中的一致记录，确保接待责任与工单责任始终对得上。

## Requirements

### Requirement: 会话 owner 与工单 assignee 同步
The system SHALL use the conversation owner as the preferred assignee when creating a ticket, and SHALL keep the conversation owner and ticket assignee in sync when a supervisor reassigns either.

#### Scenario: 从会话建单
- **WHEN** bot 为一条已有 owner 的会话创建工单
- **THEN** 工单 assignee SHALL 优先设为该 owner，而不是重新轮转分配

#### Scenario: 主管改派
- **WHEN** 主管把会话改派给另一名客服
- **THEN** 该会话关联的未结工单 assignee SHALL 同步更新

### Requirement: 接管与交还审计
The system SHALL write takeover, handback and reassign actions to the conversation audit, and SHALL also write them to the ticket audit when a ticket exists.

#### Scenario: 接管有单会话
- **WHEN** 客服接管一条已关联工单的会话
- **THEN** 会话审计与工单审计 SHALL 都能看到接管人、时间与状态变化

#### Scenario: 交还 AI
- **WHEN** 客服把会话交还 AI
- **THEN** 系统 SHALL 记录交还动作，工单状态 SHALL 不因交还而回退
