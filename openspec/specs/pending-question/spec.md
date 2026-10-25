# pending-question Specification

## Purpose

定义任务级问题契约，记录 bot 正在等待哪些槽位、已经问了几次以及何时清空，避免顾客回答后仍被重复追问。

## Requirements

### Requirement: 任务级问题契约

系统 SHALL 在任务上保存 `pending_question`，至少包含任务 id、场景、正在等待的槽位、缺失列表、问题文本、提问时间和已问次数；`session.state` SHALL 只缓存当前 active task 的那一份。

#### Scenario: 提问后写入
- **WHEN** bot 追问城市和人数
- **THEN** 系统 SHALL 在对应任务上写入 `pending_question`，记录城市、人数、问题文本和首次提问时间

#### Scenario: 切换任务不丢
- **WHEN** 顾客从售前任务切到退款任务
- **THEN** 售前任务的 `pending_question` SHALL 保留在任务上，不得被会话级状态覆盖

#### Scenario: 当前任务缓存
- **WHEN** 会话恢复到某个任务
- **THEN** `session.state` SHALL 读取该任务的 `pending_question`，不得使用其他任务的待答问题

### Requirement: 回答命中

下一轮顾客消息 SHALL 优先被视为 `pending_question` 的答案；命中槽位时系统 SHALL 写入槽位、清零该槽位追问次数并推进到下一个缺失项，SHALL NOT 原样重复上一问。

#### Scenario: 回答城市和人数
- **WHEN** bot 问「您在哪个城市，大概几个人」，顾客回答「深圳，两个人」
- **THEN** 系统 SHALL 记录城市=深圳、人数=2，并询问下一个缺失项或直接给出候选

#### Scenario: 顾客重复已回答的信息
- **WHEN** 顾客说「不是说过了吗？深圳，两个人」
- **THEN** 系统 SHALL 先说明已经记下深圳和两个人，再继续推进，不得回通用问候

#### Scenario: 换话题
- **WHEN** 顾客在售前问题待答时改问退款
- **THEN** 系统 SHALL 记录新任务，同时保留售前的 `pending_question`，待售前恢复时继续

### Requirement: 追问上限

同一槽位 SHALL 最多追问两次：首次提问与一次确认；第二次仍拿不到答案时，系统 SHALL 停止追问并转人工或给出语言引导。

#### Scenario: 第一次答非所问
- **WHEN** 顾客没有回答城市，而是继续闲聊
- **THEN** 系统 SHALL 复用上下文再确认一次城市，追问次数加一

#### Scenario: 第二次仍未回答
- **WHEN** 同一槽位已经追问两次仍未得到答案
- **THEN** 系统 SHALL 停止追问，转人工或给出下一步语言引导，不得继续循环

#### Scenario: 答对后清零
- **WHEN** 顾客提供了该槽位的有效答案
- **THEN** 该槽位的追问次数 SHALL 清零

### Requirement: 清空规则

任务完成、关闭或转人工时，系统 SHALL 清空该任务的 `pending_question`；任务仅排队时 SHALL 保留。

#### Scenario: 任务完成
- **WHEN** 售前任务已给出候选或完成交接
- **THEN** 系统 SHALL 清空该任务的 `pending_question`

#### Scenario: 转人工
- **WHEN** 任务因争议、投诉或顾客明确要人而转人工
- **THEN** 系统 SHALL 清空该任务的 `pending_question`

#### Scenario: 任务排队
- **WHEN** 任务因其他更高优先级任务而排队
- **THEN** 系统 SHALL 保留 `pending_question`，恢复时继续使用

### Requirement: 模型不可用时的回答抽取

模型不可用时，系统 SHALL 仍能对售前与行程的常见回答做确定性抽取，至少覆盖人数、常见城市、同行人、日期和天数；抽不到时 SHALL 保留原话，不得丢失顾客信息。

#### Scenario: 无模型抽取人数
- **WHEN** 模型未配置，顾客在售前问题后回答「两个人」
- **THEN** 系统 SHALL 通过确定性规则记录人数=2

#### Scenario: 无模型抽取城市与同行人
- **WHEN** 模型未配置，顾客回答「深圳，情侣」
- **THEN** 系统 SHALL 记录城市=深圳、同行人=情侣，并询问剩余缺失项

#### Scenario: 抽取失败保留原话
- **WHEN** 确定性规则无法识别回答中的槽位
- **THEN** 系统 SHALL 保留顾客原话并在下一次追问中引用，不得把消息丢掉
