# 核心术语

> 从 `docs/refund-chain-design.md` 提炼。每个术语给出中文、English 与一句话定义。新增术语先改这里，再改设计文档。

| 中文 | English | 一句话定义 |
|---|---|---|
| 退款办理 | Refund Application | 顾客申请退款时核验订单、报价、确认、收材料并生成退款申请工单；只建申请，不执行资金。 |
| 退款申请工单 | Refund Application Ticket | bot 核验后生成的备料单据，写清诉求、订单、产品规则、核验结果、材料与原始上下文，交客服执行。 |
| 规则引擎 | Rules Engine | 按产品政策判定可退性与金额的确定性系统，bot 只读取结果，不自行计算。 |
| 快照一致性校验 | Snapshot Consistency Check | 把 bot 生成的申请与规则引擎返回的订单号、金额、产品规则快照逐字段比对，不一致就转人工。 |
| 产品规则 | Product Rule | 每个产品自己的退款规则，包含规则原文与更新时间；不存在独立的「政策版本」概念，建单时以规则快照留档。 |
| 规则快照 | Rule Snapshot | 建单时复制的产品规则原文、规则 id 与更新时间；后续规则修改不影响旧工单。 |
| 提示词筛查 | Prompt Screening | 在模型处理前拦截注入、敏感与越界请求的输入护栏；词表命中直接拦，LLM 语义高置信拦，低置信澄清一次后转人工。 |
| 语义筛查 | Semantic Screening | 用 LLM 判断输入是否含敏感内容；高置信拦截，低置信澄清一次后转人工。 |
| 原话理解 | Direct Utterance Understanding | 不做独立语言重写；think 直接读顾客原话与完整对话，再判断诉求与下一步。 |
| 改写节点 | Rewrite Node | 已删除；旧图中的语言重写步骤，不再作为当前实现。 |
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
| 接待状态 | Handling Mode | 会话的归属状态：ai（AI 接待中）、waiting_human（待接管）、human（人工接待中）、silent（静默）、closed（已关闭）；与图内部的 flow mode 不同。 |
| 接管 | Takeover | 客服或主管把会话转为自己人工接待；AI 停发，归属人与时间写入审计。 |
| 接管中 | Human Handling | human 状态下的会话管理：认领后进入客服「我的会话」，可回复、交还 AI、关闭或升级主管；认领 10 分钟未回复提醒本人与主管并给顾客发「还在帮您处理，请稍等」，30 分钟未回复退回待接管。 |
| 静默 | Silent | 最后一条外发消息后 30 分钟顾客无回复的会话状态；有未结申请时仍留在待处理并标记。 |
| 历史分级 | History Tiers | 历史按最后活动时间分为今天、本周、本月、更早的视图，不删除原话；工作台列表分为 `待接管 / 我的会话 / 待处理（静默但有未结申请）/ 历史`。 |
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
| 多任务同轮 | Multi-task Turn | 一条消息里识别多个诉求；think 每轮只推进选中的任务，其余任务保留在任务本等待恢复；verify 只核对本轮要回复的内容。 |
| 排事节点 | Plan Node | 已删除；任务归属与推进由 think 决定，不再单独设排事节点。 |
| 问题契约 | Pending Question | 任务级字段，固定四键 `type / slot / asked_count / cursor`；由 think 写入，顾客答上或任务收口/转人工时清空，仅排队保留。 |
| SOP 注册表 | SOP Registry | 每条 SOP 的声明式注册项：目标、允许工具、展示白名单、候选上限与核对项；新增 SOP 只加注册项与工具，不改节点与 verify 主流程。 |
| 回复层级 | Reply Tier | R0 红线（安全 block）使用固定文案；其余回复由 respond 只基于 verify 产出的 material_pack 组织措辞，事实值逐字来自事实本；本阶段文本层检查未接入。 |
| 任务规格 | Task Spec | 给模型的本轮结构化任务说明：场景目标、已知信息、还缺信息、下一步动作、事实与可选项；不包含整句草稿。 |
| 承诺账本 | Commitment Ledger | 旧图的任务字段（报价快照、上一轮告知摘要等），新主链不再写入；仅保留客服人工承诺记录，供工作台与审计读取。 |
| 重复防护账本 | Repetition Guard Ledger | 记录已问问题及次数、最近 5 轮已告知事实、最近 3 条 bot 原话与最近 3 轮开头；发送前检查，防止重复问、重复说与复读任何老内容。 |
| 全量存档 / 工作记忆 | Full Archive / Working Memory | 全量存档保存顾客、bot、客服全部原话供审计；工作记忆把完整 user/assistant 对话、任务本、事实本与中性摘要交给模型。 |
| 中性摘要 | Neutral Summary | 只写顾客要点、已确认事实、承诺、上一轮告知内容与待办，不写 bot/客服措辞的会话摘要。 |
| 重开接续 | Reopen Continuity | 顾客从 silent/closed 回流时写 `reopened` 标记，AI 第一句接上上次进度、不重新问候；人工处理过的会话通知原客服并加载已承诺事项。 |
| 回落率 | Fallback Rate | 模型硬失败后回落为最小事实句的比例；trace 与工作台记录，偏高说明模型或 prompt 未达到预期。 |
| 规则依据 | Rule Basis | 工单里的规则原文、快照时间与来源；对客回复与 prompt 不再出现规则版本号，工作台以此替代「规则版本」。 |
| 最小事实句 | Minimal Fact Sentence | 模型重试仍失败时发送的兜底句，只含订单号、金额、退款状态等事实与下一步，不展开解释；申请编号等内部信息不展示。 |
| 硬失败 / 软提示 | Hard Failure / Soft Hint | 旧输出守卫的两类结果；本阶段 output_guard 未接入，verify 只做事实层核对，文本层硬失败/软提示待补。 |
| 上下文包 | Context Packet | 每轮带给模型的完整 user/assistant 对话（含 bot 提问）、当前消息、任务本、事实本、`pending_question`、当前 SOP 与安检结果；关键状态不截断。 |
| 不可理解输入澄清 | Clarification | 乱码、拼音、无意义短串，或 intent=other 且无法归类的中文含糊输入，先用一句开放澄清请顾客自己说想办什么，不猜诉求、不预设选项、不重复问候。 |
| 行程卡 | Itinerary Card | P3 售前行程任务：确认城市、人数、时长、预算、天气/室内外、想法六项，输出 2–3 个候选、产品链接与一天时间轴；普通订票不转人工，团队定制才转人工。 |
| 输出守卫 | Output Guard | 已暂时下线；发送前文本筛查（事实、红线、明确承诺、隐私、内部角色）留待后续变更接入，当前 verify 只核事实。 |
| 影子模式 | Shadow Mode | 旧回复策略的对比模式（`REPLY_POLICY_SHADOW`）；新主链不使用。 |
| P2-lite | P2-lite | 售前的最小实现：收集城市、人数、日期、时长、预算、同行人与偏好，信息齐全后用现有产品库关键词检索给 2–3 个候选（含产品链接）或说明范围，不编造本地景点、价格与余位。 |
| 审计 trace | Agent Trace | 每轮 AI 回复一行的审计表（agent_traces），含消息 id、路由、任务、工具调用、核对结果、回复、模型与提示词版本；不再记录改写级别。 |
| AI 审计事件 | Agent Audit Event | 新主链写入 `agent_events` 的分流、决策、工具调用与结果、核对、回复、事实覆盖、转人工与待答变化；工作台「AI 处理步骤」与「AI 审计事件」按会话展示。 |
| 演示器 | Demo Presenter | 顾客会话端的「演示」入口：左侧浮层选择演示场景（订单查询与售后问答、退款办理与撤回、换票引导（退旧买新）、售前推荐），台词自动填入只读输入框并逐句发送，展示任务/事实与断言；正常顾客不打开演示入口时，聊天页仍是纯语言对话，不出现场景选择器或内部状态。 |
| 多订单 | Multi-order | 一个订单号一张工单，多张工单挂同一个任务；顾客确认一次，客服一张一张审批。 |
| 对话摘要 | Conversation Summary | 长对话的中性压缩记忆，超过 10 条消息才写，之后每 5 条更新；只记顾客要点、事实、承诺与待办，不记 bot/客服原话；带原话 id 范围，可回查。 |
| 客服工作状态 | Agent Status | 在线（接新单）、忙碌（在线但不接新单）、离开/离线（不接新单），影响派单与提醒。 |
| 自动分配 | Auto-assignment | 系统按在线客服当前未结工单最少 + 轮转分配新工单，不按处理速度派单；分配不改变工单状态。 |
| 关闭原因 | Close Reason | 关闭工单时选择的简短原因，如已退款、已拒绝、顾客撤回、重复、无法联系。 |
| 纯语言交互 | Text-only Conversation | 顾客侧默认只用文字消息，兼容企业微信；产品链接以文字链接呈现，不使用按钮、卡片或弹层；证明材料由顾客主动发送图片。 |
| 对客身份 | Customer-facing Persona | 顾客侧用客服口吻接待，不主动挑明是 chatbot；被直接问是否真人时如实说明不是真人。 |
| 客服人设 | Reply Persona | 所有对客回复共用的版本化口吻来源（`PERSONA_VERSION`，当前 `2026-10-26-persona-3`）：简短口语、以「您」为主、不承诺、不用内部称谓、先查后台、信息不全补问。模型回复与确定性模板都遵守它。 |
| 人设渲染器 | Persona Renderer | `backend/app/agent/persona.py` 中按语用分类的确定性文案函数（问候、追问、报价、确认、建单、材料、转人工等）；业务处理函数只传事实，不写整句口吻。 |
| 措辞层 | Wording Layer | 在不改订单号、金额、规则与确认选项的前提下，按顾客原话选择不同说法的回复层。 |
| 评测机 | Evaluation System | 已迁回产品后台「评测体系」组：评测集（用例库，一条用例一条 Example）、评估器（判分规则）、单次测试（用例 × 配置 × N 轮真实运行）、运行配置（提示词版本与节点参数）、Observe（线上会话回溯与人工标注）；接口前缀 `/api/eval`。兄弟仓库 ttzmchatbot-eval 是上一代形态，只作参考。 |
| badcase | Bad Case | 评测或生产中发现的失败用例，可加入测试集防止回归。 |
| 评估器 | Evaluator | 一条可复用的判分单元（一个反馈键 + 一段裁判提示词 + 一个裁判：模型裁判或内置规则），不按分组预设；单次测试时在向导的评估器页勾选本次要用的评估器，产出的反馈按反馈键（`feedback_key`）聚合。 |
| 评测数据集 | Eval Dataset | 一组评测用例的集合，页面上叫 Dataset；用例可同时属于多个分组（Split）。 |
| 评测实验 | Eval Experiment | 把一个评测数据集整批跑一遍的结果，用于出成绩单与跟基线对比；v1 未实现，页面留空态。 |
| 评测反馈 | Eval Feedback | 一次轮次 × 一个评估器上的一条判分结论，含反馈键、结论（通过 / 不通过 / 不确定 / 错误）与一句理由；机器与人工的反馈同表存放，重判新增批次不覆盖历史。 |
| 单次测试 | Single Case Run | 一条用例按一份配置（提示词版本 + 模型 + 温度 + 评估器集合）真实执行 N 轮并逐轮判分；判定粒度是轮次，测试层只给多轮汇总，不给单一整体判定与分数。 |
| 运行配置 | Run Config | 评测体系组下集中管理全局生效的提示词版本（按节点 safety / route / think / respond）与节点模型参数的页面。 |
| 提示词版本 | Prompt Version | 按节点存进 `llm_node_prompts` 的提示词正文版本；agent 读库优先、回落代码常量，`agent_traces.prompt_version` 记录实际版本。 |
| FastAPI | FastAPI | Python Web 框架，提供后端 JSON API 与 OpenAPI 文档。 |
| LangGraph | LangGraph | 用图编排对话状态与工具调用的 Agent 框架；当前为单一主链（safety → route → think ⇄ act → verify → respond，另有追问与 handoff 出口）。 |
| JWT | JSON Web Token | 客服/主管登录令牌，带角色与过期时间。 |
| 模型设置 | Model Settings | 主管配置 provider、Base URL、模型名与 API Key 的页面；Key 加密、脱敏。 |
| 工单持久化 | Ticket Persistence | 工单、状态与审计事件写入 SQLite，刷新和重启不丢。 |
| 角色 | Role | customer（顾客）、agent（客服）、supervisor（主管）三种权限身份。 |
| 信号 | Signal | 会话命中的观察标记（转人工、工具异常、重复追问、工单驳回、顾客不满、抽样），存在 `chat_sessions.signal_keys`；命中即自动进入评审队列。 |
| 评审队列 | Review Queue | 待人工评审的会话队列（`session_reviews`），来源为信号命中、手动入队或抽样兜底；状态只有待处理、已评审、已忽略。 |
| 评审台 | Review Workbench | 评测体系组的人工评审页面（`/admin/review`）：左队列、中回溯、右评分标注；评审三出口 = 快速通过、完整评审、忽略。 |
| 误报 | False Positive | 信号规则判错（把不该评审的会话送进了队列）；忽略时选「误报」会按信号计数，用来调阈值与词表。 |
