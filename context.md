# 核心术语

> 从 `docs/refund-chain-design.md` 提炼。每个术语给出中文、English 与一句话定义。新增术语先改这里，再改设计文档。

| 中文 | English | 一句话定义 |
|---|---|---|
| 退款申请工单 | Refund Application Ticket | bot 核验后生成的备料单据，写清诉求、订单、产品规则、核验结果、材料与原始上下文，交客服执行。 |
| 规则引擎 | Rules Engine | 按产品政策判定可退性与金额的确定性系统，bot 只读取结果，不自行计算。 |
| 快照一致性校验 | Snapshot Consistency Check | 把 bot 生成的申请与规则引擎返回的订单号、金额、产品规则快照逐字段比对，不一致就转人工。 |
| 产品规则 | Product Rule | 每个产品自己的退款规则，包含规则原文与更新时间；不存在独立的「政策版本」概念，建单时以规则快照留档。 |
| 规则快照 | Rule Snapshot | 建单时复制的产品规则原文、规则 id 与更新时间；后续规则修改不影响旧工单。 |
| 提示词筛查 | Prompt Screening | 在模型处理前拦截注入、敏感与越界请求的输入护栏；词表命中直接拦，LLM 语义高置信拦，低置信澄清一次后转人工。 |
| 语义筛查 | Semantic Screening | 用 LLM 判断输入是否含敏感内容；高置信拦截，低置信澄清一次后转人工。 |
| 用户语言重写 | Query Rewriting | 把口语、错别字与省略补成规范查询，再做意图识别；v1 由独立的 rewrite 节点执行，四级降级。 |
| 改写节点 | Rewrite Node | 七节点图中的语言重写步骤，输出规范查询，只服务意图识别。 |
| 意图识别 | Intent Recognition | 判断用户这句话属于退款、改期、查询、投诉还是闲聊。 |
| 混合路由 | Hybrid Routing | 确定性流程处理退款主链路，LLM 处理闲聊与开放表达，投诉与低置信度转人工。 |
| 权限分级 | Permission Ladder | L0 只读、L1 可逆写、L2 核验与备料、L3 人工专属的四级权限；v1 只实现 L2/L3。 |
| 人工接手 | Human Handoff | 把会话、工单、材料与完整上下文交给人工客服的动作。 |
| 情况摘要 | Situation Summary | 对顾客原话、争议点、已核实项与待确认项的简短整理。 |
| 完整上下文窗口 | Full Context Window | 转人工时一并交付的原始对话，人工不用顾客重述。 |
| 材料获取状态 | Evidence Status | 证明材料的状态：未请求、已请求、已提供、追问一次未提供、疑似编造停止追问。 |
| 工单信息完整率 | Ticket Completeness Rate | 必填字段齐全的工单数 ÷ 工单总数。 |
| 核验一致率 | Verification Match Rate | 三项核验全部一致的工单数 ÷ 工单总数。 |
| 人工重问率 | Human Re-ask Rate | 人工接手后再次询问订单号或已答信息的会话数 ÷ 转人工会话数。 |
| 首响时延 | First Response Latency | 用户消息到 bot 首条有效回复的时间。 |
| 越权次数 | Unauthorized Action Count | bot 执行了本应由人工执行的动作的次数，目标为 0。 |
| 场景×诉求×权限清单 | Scenario × Need × Permission Matrix | 按用户、场景、现状、期望、能力与权限级别整理的需求清单。 |
| 示例对话 · 记忆重建 | Memory-reconstructed Example Dialogue | 按作者记忆重构的示例对话，不是真实客服记录。 |
| 待业务确认 | Pending Business Confirmation | 来自记忆、需要业务方核实的口径或数字。 |
| 会话记录 | Conversation Record | 每条咨询都留的记录，用于回溯、分析与评测，不等于退款工单。 |
| 会话归属 | Conversation Ownership | 会话从第一条顾客消息起分配给在线客服；普通未结工单的 assignee 跟随会话 owner，投诉与升级工单保留主管。 |
| 接待状态 | Handling Mode | 会话的归属状态：ai（AI 接待中）、waiting_human（待接管）、human（人工接待中）、closed（已关闭）；与图内部的 flow mode 不同。 |
| 接管 | Takeover | 客服或主管把会话转为自己人工接待；AI 停发，归属人与时间写入审计。 |
| 交还 | Handback | 客服把人工接待中的会话交还 AI；工单状态不回退，资金阶段不可交还。 |
| 会话信息 / 案卷 | Case Panel | 工作台右侧的会话信息栏，按诉求、基本信息、关键信息、订单详情与咨询历史组织；由规则与模板生成，不调用模型。 |
| 会话编号 | Conversation Number | 展示用编号（如 C-1043），不是鉴权标识；接口鉴权仍用 session_id。 |
| 常用回复 | Quick Reply | 输入框上方的固定话术，点选后填入输入框，不自动发送；v1 为前端常量。 |
| 退款工单状态机 | Ticket State Machine | 退款工单从待处理、材料待补、已转主管、已退款、已拒绝到已关闭的状态流转。 |
| 客服工作台 | Agent / Supervisor Workbench | 客服与主管处理会话与退款工单的界面：左栏会话、中间聊天、右侧案卷，工单在抽屉中查看与操作。 |
| 摘要核对 | Summary Fidelity Check | 检查 AI 摘要是否忠实于顾客原话。 |
| 规则核对 | Policy Compliance Check | 检查订单是否满足系统里该产品的退款规则。 |
| 证据绑定 | Evidence Binding | 摘要的每条关键事实带来源类型、来源引用与原话片段，由程序逐条校验。 |
| 判断模型 | Judge Model (Jev) | 独立模型（TypeSafe SystemOne），复核摘要是否有原文依据；v1 默认关闭，可配置启用，不覆盖程序校验。 |
| 工单补充 | Ticket Supplement | 同一订单追加的信息，作为独立条目写入原工单，带时间戳，不并入原摘要。 |
| 审计留痕 | Audit Trail | 记录谁在什么时间看了什么、改了什么、做了什么决定与执行结果，不可改。 |
| 标准集 / 对抗集 / 边界集 | Golden / Adversarial / Boundary Test Sets | 自动评测的三类测试集，分别覆盖常见、攻击性、边界情况。 |
| 程序断言 | Deterministic Assertion | 用代码直接比对预期值，不依赖模型判断的评测方式。 |
| Jev judge | Jev Judge | 用模型给摘要忠实度、对话自然度等主观指标打分，需先人工校准。 |
| 幻觉率 | Hallucination Rate | 模型编造政策、金额或承诺的比例，目标低于 1%；按事实或断言口径计算。 |
| 事实口径 | Fact-level Metric | 以关键事实或断言为单位计算摘要忠实度与幻觉率，而不是按整条用例。 |
| 错误解决率 | False Resolution Rate | 看起来解决了但实际未解决的比例。 |
| 部署门禁 | Deployment Gate | 上线前必须达到的指标阈值。 |
| 提示词注入 | Prompt Injection | 用户通过输入诱导模型偏离规则的攻击方式。 |
| 偏离剧本 | Off-Script Handling | 用户不按设计链路走时的澄清、补问、改口与转人工处理。 |
| 天天周末客服 agent | TTZM CS Agent | 客服现在使用的内部 agent，清楚天天周末后台；chatbot 可能与它交接工单。 |
| 双检 | Double Check | 确定性证据绑定、规则双检与人工签核的组合，目标是在钱动之前拦住错误。 |
| 证据链 | Evidence Chain | 摘要里的每条关键事实都能指回原始对话或订单字段的链路。 |
| 首次响应时限 | First Response SLA | 工单创建后要求客服首次响应的时间上限；v1 只显示，不提醒。 |
| 处理时限 | Resolution SLA | 客服接单后完成处理的时间上限；v1 只显示，不提醒。 |
| 超时升级 | Overdue Escalation | 工单超时后按阶梯提醒、改派或由主管接管的机制；v1 不实现。 |
| 自动改派 | Auto-reassignment | 超时且无人处理时，系统把工单转给在线客服或主管；v1 不实现。 |
| 工单老化 | Ticket Aging | 工单在队列中等待的时间分布，用来发现长期积压。 |
| 工单 | Ticket | 一张退款申请的工作单，记录诉求、订单、规则、核验、材料、处理与审计；创建者可以是 bot、人工或系统。每个订单号一张工单。 |
| 一单一工单 | One Order, One Ticket | 每个订单号对应一张工单；多订单一起退时生成多张工单，由同一个任务串联，不做一张工单挂多个订单。 |
| 任务 | Conversation Task | 顾客在一次会话里要办的一件事；一个任务可以关联多张工单（每个订单号一张），也可以没有工单。 |
| 任务账本 | Task Ledger | 记录会话中所有任务的表（conversation_tasks），含场景、状态、优先级、槽位、阶段与关联工单；工作台与审计共用。 |
| 多任务同轮 | Multi-task Turn | 一条消息里识别多个诉求；每轮最多处理 `max_tasks_per_turn`（默认 2）个任务，先第一件实质诉求，其余按优先级或排队；次任务由 `secondary` 节点独立处理，回复以「另外，…」追加。 |
| 排事节点 | Plan Node | 在理解之后决定继续旧任务、切换新任务、排队或关闭，并按优先级选出本轮先办的事；规则计算，不调模型。 |
| 问题契约 | Pending Question | 任务级字段，记录 bot 正在等哪些槽位、缺失列表、问题文本与已问次数；同一槽位最多问两次，任务完成/关闭/转人工时清空，仅排队保留。 |
| 场景卡 | Scenario Card | 每个任务组的声明式卡片：触发条件、必填/可选槽位、lookup/verify/resolve 三个适配器、转人工条件与实现状态；新增任务组只加卡与适配器。 |
| 回复层级 | Reply Tier | R0 安全与合规、R1 事实使用确定性文案；R2 任务推进、R3 开放对话默认由模型生成，并受场景卡与事实白名单约束。 |
| 上下文包 | Context Packet | 每轮带给模型的会话摘要、最近消息、当前消息、任务、槽位、待答问题、事实、场景卡与安检结果；关键状态不截断。 |
| 输出守卫 | Output Guard | 发送前校验模型输出的事实白名单、承诺词、内部称谓、编造身份、长度与敏感内容；失败重试一次，仍失败回落确定性文案或安全澄清。 |
| 影子模式 | Shadow Mode | 开启后额外生成模型回复并写入 trace，与确定性模板回复一起留存对比，但对客仍发送原回复；由 `REPLY_POLICY_SHADOW` 控制。 |
| P2-lite | P2-lite | 售前的最小实现：收集城市、人数、日期、同行人与偏好，用现有产品库关键词检索给 2–3 个候选或说明范围，不编造本地景点、价格与余位。 |
| 审计 trace | Agent Trace | 每轮 AI 回复一行的审计表（agent_traces），含消息 id、规范句、改写级别、场景、置信度、查询/核验结果、回复、模型与提示词版本。 |
| 多订单 | Multi-order | 一个订单号一张工单，多张工单挂同一个任务；顾客确认一次，客服一张一张审批。 |
| 对话摘要 | Conversation Summary | 长对话的压缩记忆，超过 10 条消息才写，之后每 5 条更新；带原话 id 范围，可回查。 |
| 客服工作状态 | Agent Status | 在线（接新单）、忙碌（在线但不接新单）、离开/离线（不接新单），影响派单与提醒。 |
| 自动分配 | Auto-assignment | 系统按在线客服当前未结工单最少 + 轮转分配新工单，不按处理速度派单；分配不改变工单状态。 |
| 关闭原因 | Close Reason | 关闭工单时选择的简短原因，如已退款、已拒绝、顾客撤回、重复、无法联系。 |
| 纯语言交互 | Text-only Conversation | 顾客侧只用文字消息，不使用按钮、卡片或弹层，兼容企业微信；证明材料由顾客主动发送图片。 |
| 对客身份 | Customer-facing Persona | 顾客侧用客服口吻接待，不主动挑明是 chatbot；被直接问是否真人时如实说明不是真人。 |
| 措辞层 | Wording Layer | 在不改订单号、金额、规则与确认选项的前提下，按顾客原话选择不同说法的回复层。 |
| 评测机 | Evaluation System | 独立仓库 ttzmchatbot-eval，有自己的后端与前端，用于管理用例、跑批、评审与校准；不属于产品角色功能。 |
| badcase | Bad Case | 评测或生产中发现的失败用例，可加入测试集防止回归。 |
| FastAPI | FastAPI | Python Web 框架，提供后端 JSON API 与 OpenAPI 文档。 |
| LangGraph | LangGraph | 用图编排对话状态与工具调用的 Agent 框架；当前为九节点图（screen → rewrite → understand → plan → lookup → verify → resolve → coverage → respond），coverage 在回复合成前核对任务覆盖。 |
| JWT | JSON Web Token | 客服/主管登录令牌，带角色与过期时间。 |
| 模型设置 | Model Settings | 主管配置 provider、Base URL、模型名与 API Key 的页面；Key 加密、脱敏。 |
| 工单持久化 | Ticket Persistence | 工单、状态与审计事件写入 SQLite，刷新和重启不丢。 |
| 角色 | Role | customer（顾客）、agent（客服）、supervisor（主管）三种权限身份。 |
