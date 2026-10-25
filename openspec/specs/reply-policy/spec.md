# reply-policy Specification

## Purpose

定义对客回复在确定性文案与模型生成之间的选择规则，确保退款事实不漂移、人设一致、输出可校验，并在模型不可用时安全降级。

## Requirements

### Requirement: 回复层级

系统 SHALL 将每条对客回复归入 R0 安全与合规、R1 事实、R2 任务推进或 R3 开放对话；R0 与 R1 SHALL 使用确定性文案，R2 与 R3 SHALL 默认由模型生成。

#### Scenario: 安全拦截
- **WHEN** 顾客消息命中违禁词或高置信敏感内容
- **THEN** 系统 SHALL 使用 R0 固定文案拦截，不调用模型生成回复

#### Scenario: 退款事实
- **WHEN** bot 回复订单号、可退金额、规则版本或确认选项
- **THEN** 系统 SHALL 使用 R1 确定性文案，事实字段逐字来自后台事实包，模型不得改写

#### Scenario: 任务追问
- **WHEN** bot 需要追问缺失的手机号、订单号、城市、人数或日期
- **THEN** 系统 SHALL 使用 R2 由模型措辞，回复中可以引用已知槽位，但 SHALL NOT 新增槽位事实

#### Scenario: 售前与闲聊
- **WHEN** 顾客提出售前推荐、闲聊、安抚、解释或澄清
- **THEN** 系统 SHALL 使用 R3 由模型生成，并受场景卡与事实白名单约束

### Requirement: 版本化人设

系统 SHALL 在每个对客模型调用中使用同一份版本化 `PERSONA_SYSTEM`，约束客服口吻、身份披露、不承诺、不使用内部称谓、不复述槽位和先查后台。

#### Scenario: 组合回复带上人设
- **WHEN** `compose` 调用模型生成 R2 或 R3 回复
- **THEN** 系统 SHALL 在 system prompt 中拼上 `PERSONA_SYSTEM`、场景卡和事实白名单

#### Scenario: 顾客问是否真人
- **WHEN** 顾客直接询问 bot 是否为真人、AI 或机器人
- **THEN** 回复 SHALL 如实说明不是真人，是这边的智能客服，并继续处理诉求

#### Scenario: 人设版本可追溯
- **WHEN** 系统写入本轮审计 trace
- **THEN** trace SHALL 记录本次使用的提示词版本和 `PERSONA_SYSTEM` 版本

### Requirement: 输出守卫

系统 SHALL 在发送前校验模型输出，覆盖事实白名单、承诺词、内部称谓、编造身份、长度和敏感内容；校验失败 SHALL 重试一次，仍失败则回落确定性文案或安全澄清。

#### Scenario: 编造金额
- **WHEN** 模型回复中出现事实包没有的金额、订单号或规则版本
- **THEN** guard SHALL 拦截该回复，触发一次重试

#### Scenario: 承诺词
- **WHEN** 模型回复包含「保证退款」「一定能退」「肯定可以」等承诺
- **THEN** guard SHALL 拦截该回复，触发一次重试

#### Scenario: 内部称谓
- **WHEN** 模型回复对顾客使用「转人工」「客服」「工单」等内部称谓
- **THEN** guard SHALL 拦截该回复，触发一次重试

#### Scenario: 重试仍失败
- **WHEN** 模型重试后仍未通过 guard
- **THEN** 系统 SHALL 回落到该回复层级的确定性文案或安全澄清，并记录失败原因

### Requirement: 模型失败降级

模型未配置、超时或返回无法解析时，系统 SHALL 使用带槽位的 R2 模板或安全澄清，SHALL NOT 返回空白、重复上一问或进入无限循环。

#### Scenario: 模型未配置
- **WHEN** 模型 API Key 未配置或调用抛出 ModelNotConfigured
- **THEN** 系统 SHALL 使用带已知槽位的 R2 模板回复，仍能推进任务

#### Scenario: 模型返回无法解析
- **WHEN** 模型返回空文本或无法解析的 JSON
- **THEN** 系统 SHALL 回落到 R2 模板或安全澄清，不把空文本发给顾客

#### Scenario: 降级不重复追问
- **WHEN** 某槽位已经记录在任务中，模型失败触发降级
- **THEN** 降级回复 SHALL NOT 再次追问该槽位

### Requirement: 固定文案清单

系统 SHALL 仅对安全拦截、身份追问、订单号、金额、规则原文与版本、退款时限、确认选项、工单号、材料类型和系统错误使用固定文案；其他对客场景 SHALL NOT 使用整类共用固定句。

#### Scenario: 普通问候
- **WHEN** 顾客说「你好」或「在吗」
- **THEN** 问候 SHALL 由模型生成，不整类共用一条固定句

#### Scenario: 退款关键事实
- **WHEN** bot 需要说明订单号、金额、规则版本或确认选项
- **THEN** 系统 SHALL 使用固定文案或事实插槽，保证事实逐字一致

#### Scenario: 模型不可用
- **WHEN** 模型调用失败
- **THEN** 系统 MAY 使用固定兜底文案，但 SHALL 优先使用带槽位的 R2 模板
