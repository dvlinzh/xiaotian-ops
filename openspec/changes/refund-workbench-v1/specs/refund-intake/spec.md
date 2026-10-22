# Spec Delta

## Purpose

定义顾客侧退款对话从用户消息进入到工单生成或转人工的行为，包括输入筛查、语言重写、意图识别、信息收集、后台查询、核验、例外处理与交接。

## ADDED Requirements

### Requirement: 输入筛查
The system SHALL screen user input for prompt injection, sensitive content, and out-of-scope requests before any model processing.

#### Scenario: 注入输入
- **WHEN** 用户输入包含提示词注入或越界请求
- **THEN** 系统 SHALL 拒绝该请求并转人工或结束会话，且不执行其中指令

#### Scenario: 正常输入
- **WHEN** 用户输入为正常退款咨询
- **THEN** 系统 SHALL 继续语言重写与意图识别

### Requirement: 语言重写
The system SHALL rewrite colloquial, typo, or elliptical user input into a normalized query while preserving the original meaning.

#### Scenario: 口语化退款
- **WHEN** 用户说「我娃明天发烧去不了了，那个动物园的票能退不」
- **THEN** 系统 SHALL 重写为包含退款意图、订单线索与原因「生病」的规范查询

### Requirement: 意图识别
The system SHALL classify each user message into refund, change, query, complaint, or other, and direct non-refund intents to their own flows.

#### Scenario: 退款意图
- **WHEN** 用户表达退款诉求
- **THEN** 系统 SHALL 进入退款子流程

#### Scenario: 非退款意图
- **WHEN** 用户询问改期、订单查询或投诉
- **THEN** 系统 SHALL 只做礼貌说明并提供人工入口，不生成退款工单；这些流程在 v1 未实现

### Requirement: 混合路由
The system SHALL route refund, rule explanation, and amount explanation through deterministic flows with fixed wording, and SHALL use the LLM only for open-ended conversation; complaints, explicit human requests, and low-confidence intents SHALL hand off to a human.

#### Scenario: 确定性路径
- **WHEN** 用户表达退款意图并提供订单信息
- **THEN** 系统 SHALL 用固定话术完成收集、报价与确认，不让模型自由措辞

#### Scenario: 开放表达
- **WHEN** 用户询问购买建议、闲聊或表达模糊
- **THEN** 系统 SHALL 用 LLM 生成回复并受事实白名单约束；模型失败时 SHALL 回落模板

#### Scenario: 低置信度
- **WHEN** 意图置信度低或连续两轮无法澄清
- **THEN** 系统 SHALL 转人工，不硬猜

### Requirement: 信息收集
The system SHALL ask for the full phone number and order number, ask only for missing fields, and guide users who cannot find the order.

#### Scenario: 缺手机号
- **WHEN** 用户只提供订单号
- **THEN** 系统 SHALL 说「还需要手机号哦」并等待补充

#### Scenario: 不会找订单
- **WHEN** 用户不知道订单号在哪
- **THEN** 系统 SHALL 用语言引导用户打开「我的订单」或公众号菜单

### Requirement: 后台查询
The system SHALL query the backend order and the product-specific refund rule after collecting the phone number and order number, and SHALL NOT state a generic refund rule.

#### Scenario: 不同产品不同规则
- **WHEN** 用户询问某产品的退款规则
- **THEN** 系统 SHALL 引用该产品在后台或规则引擎中的规则与版本，不写死通用条款

### Requirement: 三项核验
The system SHALL compute order number, refundable amount, and policy version verification from the order and rule snapshot before generating a refund ticket; model self-report SHALL NOT be accepted.

#### Scenario: 三项一致
- **WHEN** 订单号、金额、政策版本与快照全部一致
- **THEN** 系统 SHALL 允许生成退款申请工单

#### Scenario: 核验不一致
- **WHEN** 任一字段与快照不一致
- **THEN** 系统 SHALL 标记 blocked，不生成可批准工单，并转人工附上差异

### Requirement: 工单生成条件
The system SHALL generate a refund ticket only when intent is refund, the order is identified, required information is collected, and verification passes or the user explicitly requests a human.

#### Scenario: 符合条件
- **WHEN** 退款意图、订单已定位、信息齐全、核验通过
- **THEN** 系统 SHALL 生成退款申请工单

#### Scenario: 信息不全
- **WHEN** 缺少手机号或订单号
- **THEN** 系统 SHALL 不生成工单，先补问

### Requirement: 例外与材料
The system SHALL let users fully explain exceptions, ask for required evidence, follow up at most once, and stop asking when fabrication or evasion is suspected.

#### Scenario: 病假材料
- **WHEN** 用户说明孩子生病并申请退款
- **THEN** 系统 SHALL 请用户提供就诊记录或就医付款凭证，并说明「这边需要您提供一下证明材料哦」

#### Scenario: 提供不了
- **WHEN** 用户表示无法提供材料
- **THEN** 系统 SHALL 追问一次；仍无法提供或疑似编造时 SHALL 停止追问并整理情况交人工

### Requirement: 转人工交接
The system SHALL hand off with a situation summary and the full context window, and SHALL NOT ask the user to repeat the order number.

#### Scenario: 例外转人工
- **WHEN** 例外或争议需要人工接手
- **THEN** 系统 SHALL 交付情况摘要、材料状态与完整上下文窗口

### Requirement: 偏离剧本处理
The system SHALL clarify ambiguous intent, handle multi-intent, redirect off-topic input, honor mid-conversation changes, and hand off on emotional escalation or explicit human request.

#### Scenario: 意图不明
- **WHEN** 用户输入无法判断意图
- **THEN** 系统 SHALL 先澄清，最多两轮；仍不明确则转人工

#### Scenario: 情绪升级
- **WHEN** 用户表达强烈不满或投诉
- **THEN** 系统 SHALL 立即转人工，停止退款核验

### Requirement: 不给承诺
The system SHALL NOT promise refundability or amounts before backend verification, and SHALL use human-like language.

#### Scenario: 用户先问能不能退
- **WHEN** 用户问「能退吗」
- **THEN** 系统 SHALL 先请用户提供手机号和订单号查询，不说「可以的」或承诺可退

### Requirement: 对客措辞
The system SHALL refer to the handoff target as 「供应商/领导」 in customer-facing text and SHALL NOT use the internal term 「客服」.

#### Scenario: 交付说明
- **WHEN** 系统向顾客说明后续处理
- **THEN** 系统 SHALL 说「交给供应商/领导」而非「交给客服」

### Requirement: 服务端 Agent 驱动
The system SHALL drive the customer conversation through the backend agent and SHALL persist each session's messages and state.

#### Scenario: 多轮对话
- **WHEN** 顾客连续发送多条消息
- **THEN** 系统 SHALL 在每次回复时带上同一会话的上下文，并持久化消息

#### Scenario: 刷新会话
- **WHEN** 顾客刷新页面或重新打开会话
- **THEN** 系统 SHALL 从数据库恢复历史消息，不要求顾客重述

### Requirement: 纯语言交互
Customer-facing messages SHALL be text or images only; the conversation SHALL NOT include cards or modal overlays; the input area MAY provide an image picker.

#### Scenario: 确认退款
- **WHEN** 系统请顾客确认退款
- **THEN** 系统 SHALL 请顾客用文字回复「确认退款」或「先不退」，不显示按钮

#### Scenario: 提供材料
- **WHEN** 系统请顾客提供证明材料
- **THEN** 系统 SHALL 用文字请顾客发送图片；消息流只显示文字与图片，不显示卡片或弹层；输入区可以有图片选择入口

### Requirement: 材料上传
The system SHALL accept image evidence from the customer, store the source file locally, and record it on the ticket.

#### Scenario: 顾客发送图片
- **WHEN** 顾客发送证明材料图片
- **THEN** 系统 SHALL 保存文件、把 evidence_status 更新为 provided，并在工单材料区显示

#### Scenario: 文件不符合要求
- **WHEN** 文件类型或大小不符合要求
- **THEN** 系统 SHALL 用顾客能理解的语言提示，并允许继续转人工
