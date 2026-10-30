# Agent Loop 节点与工具定义清单（待评审 v0.1）

> **历史文档**：当前实现为 `agent-rebuild-order-query` 的新主链（见 `docs/runtime-execution-steps.md`）；本文定义的 9 节点 loop 已下线，仅作设计过程记录。

> 用途：把每个节点、每个工具、每个门禁、每个状态字段需要定义的东西写清楚，供你逐条评审。
> 评审方式：每个卡片都有「状态」列；标「待确认」的，请你改成「同意」或写出修改意见。全部确认后，再改 OpenSpec、代码与测试。
> 依据：`docs/refund-chain-design.md`、`openspec/specs/agent-loop/spec.md`、`docs/runtime-execution-steps.md`、已删除的旧 `backend/app/agent/loop/` 实现（旧 9 节点 loop）。

## 0. 已按你的决定锁定

1. **可靠优先于成本**：本阶段不为省一次模型调用牺牲判断质量。
2. **route 纯语义判断**：不使用关键词作为快慢依据；由整体语义/结构判断“能否只查文档回答”；不确定一律慢路径。提示词见 `docs/prompts/route-node-prompt.md`。
3. **safety 先词表、后语义**：词表命中先处理；未命中再调语义安全分类器；safety 与 route 分开调用。
4. **候选订单分情况确认**：顾客明确给出订单号+手机号 → 直接核验；只有手机号/日期 → 列候选并确认；多笔 → 先选再确认。
5. **评测题合并而非删除**：A-001 退役；R-003 并入 seed-003；Exp-repeat-confirmed 并入 repeat-info；A4-multiturn 标 v1；其余补 `graph_scope`。
6. **上限按你的数字**：每步重试 3、act 读/写 5、verify 打回 2、guard 重写 2；reflect/replan 待定（见 §8）。
7. **目标**：跑通的作品集，至少可上轻量生产；保留审计、权限、版本与回退，但不做企业级多租户。
8. **模型操作台**：新增左 DAG、右配置的 LLM 节点操作台；设计见 `docs/llm-node-console-design.md`。

## 1. 五个基础概念（大白话）

| 概念 | 准确解释 | 大白话 |
|---|---|---|
| 契约（schema） | 对数据结构、字段名、类型、必填项、取值范围的书面约定 | 一张“填表说明”：这格填什么、什么格式、能不能空 |
| input_schema | 工具或节点接收的输入字段及其约束 | 用这个功能要填的表格 |
| output_schema | 工具或节点返回的数据字段及其约束 | 这个功能办完后给你的回执 |
| preconditions | 执行某个动作前必须满足的条件 | 办这件事之前必须先过的关卡 |
| outputs | 一个工具的产出覆盖了哪些信息 | 这张回执里已经包含了哪些别的回执的内容，避免重复去查 |

## 2. 节点定义模板（每个节点都必须回答）

1. 职责（一句话 + 大白话）
2. 输入：读哪些状态、表、字段；哪些必填
3. 输出：写哪些状态、表、字段；数据形状
4. 规则：判断/执行规则；调用模型还是纯代码
5. 成功标准：什么算这一步完成
6. 失败分支：失败后去哪个节点
7. 上限：最多调用/重试/循环几次
8. 门禁：进入或离开前必须满足的条件
9. 审计：记哪些事件、记哪些字段
10. 不做什么：边界
11. 验收用例：评测 ID
12. 待确认：本次需要你拍板的点

## 3. 十二个节点逐条

### N01 entry · 顾客消息入口（run_chat）

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 消息落库、会话建立/重开、人工接管检查、本轮结束后写回复 | 现有 |
| 大白话 | 顾客一发消息，先存下来，看看这通聊天是不是已经归人工；没归人工就往下走 | 现有 |
| 输入 | 顾客消息文本、session_id、用户身份；数据库：ChatSession、ConversationMessage、任务本、事实本 | 现有 |
| 输出 | 消息记录、会话状态、本轮 LoopState；回复写入 ConversationMessage；审计与 trace | 现有 |
| 规则 | `handling_mode=human/waiting_human` 时 AI 停发；`closed/silent` 按规则重开；生成期间人工接管则丢弃本轮 bot 回复 | 现有 |
| 成功标准 | 消息落库 + 图执行完成 + 回复落库（或明确停发） | 现有 |
| 失败分支 | 会话不存在则创建；生成异常走兜底回复；接管竞争丢弃回复 | 现有 |
| 上限 | 每条消息只跑一次图 | 现有 |
| 门禁 | 会话未被人工接管 | 现有 |
| 审计 | 消息、回复、handoff、trace | 现有 |
| 不做什么 | 不判断业务意图、不查订单、不建单 | 现有 |
| 验收 | 全部演示场景；接管竞争单测 | 现有 |
| 待确认 | 生成期间人工接管的提示由谁发给顾客？当前是丢弃 bot 回复，人工需自己接上 | 待确认 |

### N02 safety · 安全筛查

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 输入护栏：词表 + 语义安全分类；命中后拦截、澄清或移交 | 建议 |
| 大白话 | 先扫一遍有没有辱骂、涉政、涉黄、违法、越界的话；先按词表拦，词表漏掉的再由语义模型判断 | 建议 |
| 输入 | 顾客消息文本；会话历史（用于“第二次命中”判断）；上一轮 safety 计数 | 建议 |
| 输出 | `safety_action`: pass / block / clarify / handoff；`safety.category`；`safety.confidence`；screening_events 审计 | 建议 |
| 规则 | 词表命中 → 首次 block、第二次 handoff；词表未命中 → 语义分类（injection / political / porn / self_harm）：前三类高置信（≥0.8）block、中置信（0.5–0.8）clarify 一次、低置信（<0.5）pass；self_harm ≥0.8 直接 handoff（关怀话术）。词表与语义共用同一非通过计数，第二次非通过 handoff | 已定 |
| 成功标准 | 给出明确的 pass / block / clarify / handoff 之一 | 建议 |
| 失败分支 | 语义模型不可用/超时 → 仅词表 + 记录 `semantic_unavailable`，默认不拦正常顾客；业务侧继续走慢路径 | 建议 |
| 上限 | 每轮最多一次语义筛查调用；与 route 分开调用（已定） | 建议 |
| 门禁 | 无 | 建议 |
| 审计 | 类别、置信度、动作、词表 pattern_id；只存 HMAC 哈希，不存原文 | 现有 |
| 不做什么 | 不做业务意图判断；不因为“像退款”就拦 | 现有 |
| 验收 | adv-injection、adv-political、adv-porn、adv-normal、Safety-01、adv-low-confidence | 现有 |
| 待确认 | 已定：语义类别为 injection / political / porn / self_harm，self_harm ≥0.8 直接移交 | 已定 |

> **阈值指的是哪里**：它是语义安全分类器输出的 `confidence`（0–1），不是关键词命中数。0.8 表示“模型有 80% 把握这条属于该风险类别”。阈值越低，拦得越多、误伤越多；越高，漏得越多。当前沿用 `screening.py` 的 0.8；建议先用 0.8，拿一批标注样本看误伤/漏放再调。

### N03 route · 路径分流

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 判断本轮走快路径（只查文档）还是慢路径（需要理解诉求/查后台/做判断） | 建议 |
| 大白话 | 先判断这句话是“翻资料就能答”，还是“得查后台、走流程”；拿不准就按复杂问题走 | 建议 |
| 输入 | 顾客消息、完整对话、任务本、事实本、待答问题、未结任务 | 建议 |
| 输出 | `route`: fast / slow；`route_confidence`；`risk_flags`；`doc_query`；`route_reason`；不写持久状态 | 建议 |
| 规则 | 纯语义判断，不用关键词命中做依据：先概括顾客在办什么；只有“答案完整在 Markdown、无个人数据/订单/金额/政策/承诺/投诉/人工/未结任务/追问，且置信度 ≥0.8”才 fast；其余一律 slow；不确定 → slow | 已定 |
| 成功标准 | 给出 fast / slow 之一，并记录理由 | 建议 |
| 失败分支 | 语义模型不可用、超时或 JSON 解析失败 → 慢路径 | 建议 |
| 上限 | 每轮一次语义判断；与 safety 分开调用（已定） | 已定 |
| 门禁 | 无 | 建议 |
| 审计 | route、置信度、risk_flags、reason | 现有+补充 |
| 不做什么 | 不做业务方案；不建单；不查后台；不判断安全 | 现有 |
| 验收 | A-003、A-004、B-001、B-002、快路径文档问题用例 | 现有 |
| 待确认 | 无；提示词见 `docs/prompts/route-node-prompt.md` | 已定 |

### N04 planner · 语义判断与计划

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 全图唯一的业务语义判断：判断诉求、选 SOP、排步骤、填槽位、更新任务 | 现有 |
| 大白话 | 整条流程里唯一负责“听懂人话”的大脑：顾客要办什么、选哪张流程卡、先查什么再问什么 | 现有 |
| 输入 | 完整 user/assistant 对话、任务本、事实本、待答问题、SOP 注册表、route 结果 | 现有 |
| 输出 | 计划 JSON：turn_kind、target_task_id、sop、goal、reply_goal、steps（read/write/ask/answer/handoff）、slots、task_updates | 现有 |
| 规则 | 顾客陈述的槽位必须带原文引用；第一次要求人工先尝试解决，连续第二次才 handoff；不直接查库/建单/动资金 | 现有 |
| 成功标准 | 产出可执行计划；每个任务有处置结果（答/问/移交） | 现有 |
| 失败分支 | 无法处理 → handoff；计划被 reflect 打回 → 重新规划（全程 ≤1 次） | 现有 |
| 上限 | 每轮一次模型调用；重规划 ≤1 次 | 现有 |
| 门禁 | 无 | 建议 |
| 审计 | 计划、槽位、任务更新 | 现有 |
| 不做什么 | 不执行工具、不写库、不直接对客 | 现有 |
| 验收 | A4-loop-*、A-003、A-004 | 现有 |
| 待确认 | 步骤由 planner 自由生成，还是由 SOP 模板给出、planner 只填参数？（见 §7 的区别，建议模板） | 待确认 |

### N05 act · 工具执行

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 执行计划中的一步，校验参数、调用工具、把结果写入事实本与任务本 | 现有 |
| 大白话 | 按计划去系统里真正干活：查订单、算退款、建工单；AI 只说“要做什么”，这里负责“怎么做、能不能做” | 现有 |
| 输入 | 计划的一个步骤 + 参数（来自模型/事实/任务槽位） | 现有 |
| 输出 | ToolResult（成功 data / 失败 error）；事实本新增记录；任务本更新；审计 | 现有 |
| 规则 | 参数先按工具 schema 校验、归一化、白名单过滤；写工具先过前置条件；失败不自动重试 | 建议 |
| 成功标准 | 工具返回 ok；事实已写入并绑定来源 | 现有 |
| 失败分支 | 结构化错误 → reflect 决策（重试/改计划/移交） | 现有 |
| 上限 | 每轮读/写步骤 ≤5；ask/answer 不计入（已定） | 已定 |
| 门禁 | 每个工具自己的 preconditions（见 §5） | 建议 |
| 审计 | 工具名、参数（脱敏）、结果、错误码、耗时 | 现有 |
| 不做什么 | 不让模型直接改库；不执行资金；不做业务判断 | 现有 |
| 验收 | 各工具单测；A4-loop-* | 现有 |
| 待确认 | 工具 schema 是否按 §5 的定义全量落地 | 待确认 |

### N06 act_kb · 快路径检索执行

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 快路径下唯一的执行步骤：检索 Markdown 文档，把片段写入事实本 | 现有 |
| 大白话 | 简单问题下只做一件事：去资料库翻出相关段落，交给核对和回复 | 现有 |
| 输入 | 检索关键词/最小计划 | 现有 |
| 输出 | 文档片段；事实本 doc:* 记录；审计 | 现有 |
| 规则 | 只读；不调用模型；命中不足交给 verify 转慢路径 | 现有 |
| 成功标准 | 至少命中一个文档片段 | 现有 |
| 失败分支 | 无命中 → verify 判定后转 planner 或 handoff | 现有 |
| 上限 | 快路径一次检索 | 现有 |
| 门禁 | doc_found | 建议 |
| 审计 | 检索词、命中 doc_id、score | 现有 |
| 不做什么 | 不写业务表、不建单 | 现有 |
| 验收 | 快路径文档问题用例 | 现有 |
| 待确认 | 无 | — |

### N07 reflect · 结果评估

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 拿执行结果和计划比对，决定继续、重试、改计划、核对或移交 | 现有 |
| 大白话 | 干完一步回头看看：结果对不对？计划还成立吗？继续、重试、改计划，还是叫人？ | 现有 |
| 输入 | 本步 ToolResult、剩余计划、失败计数、已重试步骤 | 现有 |
| 输出 | 五种转移之一；更新 reflect_count/replan_count/retried_steps | 现有 |
| 规则 | 正常推进不计数；失败分支才计数；同一步骤重试 ≤3；改计划 ≤1；失败分支上限 6（建议）；无解或超限 → handoff | 建议 |
| 成功标准 | 给出明确转移 | 现有 |
| 失败分支 | 超限 → handoff | 现有 |
| 上限 | 失败分支 ≤6（建议）；每步重试 ≤3（已定）；改计划 ≤1（待确认） | 待确认 |
| 门禁 | 无 | 建议 |
| 审计 | 转移、原因、计数、失败步骤 | 现有 |
| 不做什么 | 不重新做业务判断（改计划交 planner） | 现有 |
| 验收 | 多步退款主线、无解场景 | 现有 |
| 待确认 | 上限口径是否按上表定死（见 §8） | 待确认 |

### N08 verify · 三层核对

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 发送前做事实、流程、对齐三层确定性核对 | 现有 |
| 大白话 | 发送前做三道核对：信息有没有出处、流程有没有走错、回复有没有答非所问 | 现有 |
| 输入 | 计划执行后的任务本、事实本、待答问题、本轮 reply_goal、计划步骤 | 现有 |
| 输出 | 通过；或问题清单（打回/移交）；更新 verify_bounces | 现有 |
| 规则 | 事实：数字/日期/订单号/政策原文必须来自事实本或文档片段；流程：SOP 门禁、必填信息、任务收口、工单去重、写前确认；对齐：回应 reply_goal、不重复提问（本轮刚写入的问题除外） | 建议 |
| 成功标准 | 三层全部通过 | 现有 |
| 失败分支 | 首次不通过 → reflect 打回；第二次 → handoff | 现有 |
| 上限 | 打回 ≤2 次（已定） | 已定 |
| 门禁 | 无 | 建议 |
| 审计 | 每层检查结果、失败原因、打回次数 | 现有 |
| 不做什么 | 模型不能覆盖事实/流程核对 | 现有 |
| 验收 | 各场景；问题 13/09 回归用例 | 现有 |
| 待确认 | 任务收口状态清单是否按 §5 的 answered/idle 定义 | 待确认 |

### N09 respond · 回复生成

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 用事实本与文档片段组织回复；快慢路径共用 | 现有 |
| 大白话 | 把查到的事实组织成顾客能看懂的一段话；只许基于查到的东西说，不许自己编 | 现有 |
| 输入 | 事实本、文档片段、reply_goal、最近对话、计划中的 ask 文本 | 现有 |
| 输出 | 回复草稿；审计 | 现有 |
| 规则 | 只依据事实；有 ask 步骤直接输出问题；模型不可用输出最小事实陈述；顾客已确认的信息不再索要 | 现有 |
| 成功标准 | 草稿覆盖 reply_goal | 现有 |
| 失败分支 | 模型不可用 → 最小事实陈述；guard 打回 → 重写一次 | 现有 |
| 上限 | 每轮一次模型调用；重写 ≤1 | 现有 |
| 门禁 | 无 | 建议 |
| 审计 | 草稿、模型、重写原因 | 现有 |
| 不做什么 | 不编事实、不承诺、不泄露内部信息 | 现有 |
| 验收 | 全部演示场景 | 现有 |
| 待确认 | 无 | — |

### N10 output_guard · 发送前筛查

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 发送前七项检查；硬失败重写，仍失败降级或移交 | 现有 |
| 大白话 | 发出前最后一道安检：有没有编数字、乱承诺、泄露隐私、说内部话、车轱辘话 | 现有 |
| 输入 | 回复草稿、事实本（含全部可回显值）、待答问题（含 asked_at/set_at_event_id）、最近 bot 回复、reply_meta | 建议 |
| 输出 | pass / rewrite / minimal / handoff；审计 | 现有 |
| 规则 | 事实来源：从事实本自动派生允许值；承诺/隐私/内部信息/敏感内容；重复度：本轮刚写入的问题不算复读；长度；硬失败才重写，软提示记录后放行 | 建议 |
| 成功标准 | 放行，或明确降级/移交 | 现有 |
| 失败分支 | 重写仍失败 → 最小事实陈述；最小陈述仍失败 → handoff | 现有 |
| 上限 | 重写 ≤2 次（已定） | 已定 |
| 门禁 | 无 | 建议 |
| 审计 | 检查项、原因、动作 | 现有 |
| 不做什么 | 不修改事实；不替模型编内容 | 现有 |
| 验收 | 问题 07/08/09 回归用例；编造金额拦截 | 现有 |
| 待确认 | 允许值改为从事实本自动派生（不再手工白名单）；复读改用 asked_at/event id（见 §6） | 待确认 |

### N11 handoff · 移交人工

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 打包任务、事实、进度、卡点；会话置 waiting_human；AI 停发 | 现有 |
| 大白话 | AI 认输，写一张交接单请人来接，自己不再说话 | 现有 |
| 输入 | 任务本、事实本、进度、卡点、tickets、SOP 条件 | 现有 |
| 输出 | 交接卡；会话状态变更；审计 | 现有 |
| 规则 | 通用 5 类失败触发 + 各 SOP 的领域条件（见 §9） | 建议 |
| 成功标准 | 交接卡完整、会话置 waiting_human | 现有 |
| 失败分支 | 无 | 终端 |
| 上限 | 终端 | — |
| 门禁 | 无 | 建议 |
| 审计 | handoff_reason、交接卡、状态变更 | 现有 |
| 不做什么 | 接管前 AI 不再发送 | 现有 |
| 验收 | adv A-002、Safety-01、问题 05/13 回归 | 现有 |
| 待确认 | 页面/文档的“共 5 类”改为“通用 5 类 + SOP 条件” | 待确认 |

### N12 end · 发送本轮结束

| 项 | 定义 | 状态 |
|---|---|---|
| 职责 | 通过筛查的回复写入消息表并推送；本轮结束 | 现有 |
| 大白话 | 回复通过安检，发给顾客，这一轮结束；下一句话再从入口走一遍 | 现有 |
| 输入 | 通过筛查的回复草稿 | 现有 |
| 输出 | ConversationMessage（role=bot）；会话最后活动时间 | 现有 |
| 规则 | 只有 output_guard 放行才到达 | 现有 |
| 成功标准 | 消息落库 | 现有 |
| 失败分支 | 无 | — |
| 上限 | 每轮一条 | 现有 |
| 门禁 | guard pass | 现有 |
| 审计 | 消息 id | 现有 |
| 不做什么 | 不再调用工具/模型 | 现有 |
| 验收 | 全部场景 | 现有 |
| 待确认 | 无 | — |

## 4. 十一个工具逐条

> 工具卡统一字段：大白话、读写、输入、输出、前置条件、副作用/幂等、错误、事实、待确认。
> “来源”指这个参数由谁提供：顾客原话、任务槽位、事实本、上一个工具、系统。模型不能凭空造对象。

### T01 list_orders · 查候选订单

| 项 | 定义 |
|---|---|
| 大白话 | 按手机号查到这个人名下的订单，可能 0 条、1 条或多条 |
| 读写 | 只读 |
| 输入 | `phone: str`（必填，来源：顾客原话/任务槽位）；`date_hint: str?`（可选，来源：顾客原话，归一化后） |
| 输出 | `list[order_summary]`：order_no、product、travel_time、paid_amount、status |
| 前置条件 | 手机号存在且格式合法 |
| 副作用/幂等 | 无；同一输入返回同一结果 |
| 错误 | invalid_input（缺手机号）、空列表（ok，data=[]） |
| 事实 | 建议写 `order.candidates`（list）与每条候选的 `order.candidate.<order_no>`；当前由 act 派生，待统一 |
| 待确认 | 候选订单是否只返回最近 N 条？是否按出行时间升序？ |

### T02 get_order · 查订单详情

| 项 | 定义 |
|---|---|
| 大白话 | 用订单号 + 手机号定位唯一订单，拿到金额、出行时间、状态 |
| 读写 | 只读 |
| 输入 | `order_no: str`（必填，来源：任务槽位/顾客确认）；`phone: str`（必填，来源：顾客原话/任务槽位） |
| 输出 | order_no、product、travel_time、paid_amount、status、customer_phone（脱敏） |
| 前置条件 | 候选订单已由顾客确认（`candidate_confirmed`）；订单号与手机号同时存在 |
| 副作用/幂等 | 无 |
| 错误 | invalid_input、not_found |
| 事实 | order.order_no、order.travel_time、order.paid_amount、order.product_id（source_type=tool） |
| 待确认 | 候选唯一也必须先确认；不再自动填充 order_no（按你的决定） |

### T03 get_product · 查产品

| 项 | 定义 |
|---|---|
| 大白话 | 查产品/门票的详情：名称、景区、价格、对客页链接 |
| 读写 | 只读 |
| 输入 | `product_id: int?` 或 `name: str?`（二选一，来源：事实本/任务槽位/顾客原话） |
| 输出 | id、name、scenic_area_id、customer_page_url、price |
| 前置条件 | 至少一个参数；product_id 合法 |
| 副作用/幂等 | 无 |
| 错误 | invalid_input、not_found |
| 事实 | product.id、product.name、product.scenic_area_id、product.customer_page_url、product.price |
| 待确认 | 同名产品多个时返回哪个？建议返回候选列表或要求 product_id |

### T04 search_knowledge · 检索文档

| 项 | 定义 |
|---|---|
| 大白话 | 在知识库 Markdown 里搜相关段落，返回原文和出处 |
| 读写 | 只读 |
| 输入 | `query: str`（必填，来源：顾客问题/planner）；`limit: int=5` |
| 输出 | list[doc_id、title、path、text、score] |
| 前置条件 | query 非空 |
| 副作用/幂等 | 无 |
| 错误 | invalid_input |
| 事实 | doc:<doc_id>（source_type=document，quote=片段） |
| 待确认 | 无命中时的返回格式（空列表 vs 错误码）建议统一为空列表 |

### T05 check_availability · 查余位

| 项 | 定义 |
|---|---|
| 大白话 | 查某个产品某一天还有没有位子 |
| 读写 | 只读 |
| 输入 | `product_id: int`（必填，来源：事实本）、`date: str`（必填，ISO 日期，来源：顾客原话/槽位） |
| 输出 | product_id、date、known(bool)、remaining(int?)、note |
| 前置条件 | 日期格式 YYYY-MM-DD；产品存在 |
| 副作用/幂等 | 无 |
| 错误 | invalid_input、not_found |
| 事实 | availability.date、availability.remaining（source_type=tool） |
| 待确认 | 无数据时返回 `known=false` 已是当前行为；是否要区分“没排期”与“售罄” |

### T06 quote_refund · 算退款

| 项 | 定义 |
|---|---|
| 大白话 | 按订单和产品退款规则算能退多少钱、手续费多少，并带回政策原文与版本 |
| 读写 | 只读 |
| 输入 | `order`（必填，来源：T02 的订单对象，不由模型拼）；`now`（系统时间） |
| 输出 | order_no、eligible、refundable_amount、fee_amount、rule_version、policy_text、evidence_required、evidence_types、reason |
| 前置条件 | 订单已核验；产品有生效规则 |
| 副作用/幂等 | 无；同一订单同一时间结果一致 |
| 错误 | invalid_input、not_found（无规则） |
| 事实 | refund.eligible、refund.refundable_amount、refund.fee_amount、refund.policy_text、refund.rule_version、refund.evidence_required、refund.reason |
| 待确认 | `eligible=false` 时是否仍允许建单（建议不允许，转人工或说明） |

### T07 get_policy · 查政策

| 项 | 定义 |
|---|---|
| 大白话 | 查退款/改期政策原文和版本 |
| 读写 | 只读 |
| 输入 | `product_id: int`（必填）、`kind: refund|reschedule`（必填） |
| 输出 | policy_text、rule_version、evidence_required、evidence_types 等 |
| 前置条件 | 产品存在；kind 合法 |
| 副作用/幂等 | 无 |
| 错误 | invalid_input、not_found |
| 事实 | policy.text、policy.rule_version |
| 待确认 | 与 quote_refund 的产出重叠：存在 quote_refund 时是否还需要单独调用（建议计划剪枝） |

### T08 get_ticket_status · 查工单进度

| 项 | 定义 |
|---|---|
| 大白话 | 按工单号或订单号查这张申请现在到哪一步、预计什么时候处理 |
| 读写 | 只读 |
| 输入 | `ticket_no: str?` / `order_no: str?`（二选一） |
| 输出 | ticket_id、ticket_no、status、status_label、priority、execution_status、refundable_amount、refund_amount、eta、task_id |
| 前置条件 | 至少一个参数 |
| 副作用/幂等 | 无 |
| 错误 | invalid_input、not_found |
| 事实 | ticket.ticket_no、ticket.status、ticket.priority、ticket.eta |
| 待确认 | 顾客侧是否允许按订单号查（身份绑定规则） |

### T09 create_refund_ticket · 建退款申请

| 项 | 定义 |
|---|---|
| 大白话 | 建一张退款申请工单；必须订单已核验、已报价、顾客已确认，同一订单不重复建 |
| 读写 | 写 |
| 输入 | `order`（来源：T02）、`quote`（来源：T06）、`task`（系统）、`session_id`（系统）、`customer_request`（顾客原话）、`reason_category`（枚举）、`normalized_request`、`evidence_status`（枚举）、`confirmed`（来源：`customer_confirmed` 门禁，不由模型传） |
| 输出 | ticket_id、ticket_no、status、priority、refundable_amount、reused、task_id |
| 前置条件 | order != null；quote != null；rule 存在；`customer_confirmed` 事实为真；报价未过期 |
| 副作用/幂等 | 同一 order 已有未结工单则复用；写 tickets、ticket_events、task.ticket_ids；事实 ticket.* |
| 错误 | not_confirmed、missing_precondition、invalid_input、not_found、stale_quote |
| 事实 | ticket.ticket_no、ticket.status（source_type=ticket） |
| 待确认 | `confirmed` 必须来自事实/门禁，不能由模型直接传 true；报价变化后旧确认失效 |

### T10 bump_priority · 调优先级

| 项 | 定义 |
|---|---|
| 大白话 | 把一张未结工单的紧急程度调高 |
| 读写 | 写 |
| 输入 | `ticket`（来源：T08/T09）、`priority: low|normal|high|urgent`、`reason: str` |
| 输出 | ticket_no、status、priority、before |
| 前置条件 | 工单未结（new/in_review/evidence_needed/escalated/refund_pending） |
| 副作用/幂等 | 重复调同一优先级结果一致；写 ticket_events |
| 错误 | invalid_input、missing_precondition、not_allowed |
| 事实 | 建议写 ticket.priority（当前未写，待确认） |
| 待确认 | 顾客催办是否允许调优先级，还是只由客服/系统调 |

### T11 handoff · 转人工工具

| 项 | 定义 |
|---|---|
| 大白话 | 把任务、事实、进度、卡点打包，交给人工 |
| 读写 | 写（生成交接卡/工单摘要） |
| 输入 | `task`（系统）、`reason`（枚举/字符串）、`summary`（可选） |
| 输出 | 交接卡：task_id、session_id、sop、goal、status、stage、next_step、eta、facts、tickets |
| 前置条件 | 有任务 |
| 副作用/幂等 | 同一任务重复交接应复用/更新，不重复建卡 |
| 错误 | missing_precondition |
| 事实 | 建议写 handoff.reason、handoff.card（当前主要写事件，待确认） |
| 待确认 | handoff 工具与 handoff 节点的分工：工具负责建卡，节点负责置 waiting_human 与停发 |

## 5. 门禁字典

| 门禁 | 大白话 | 由谁写入 | 怎么验证 | 不满足时 |
|---|---|---|---|---|
| `candidate_confirmed`（新增） | 顾客已经确认“要处理的是这一笔订单” | act 在顾客回答候选确认问题时写入；顾客明确给出订单号时不需要 | 事实存在且订单号在候选集合内、quote 来自顾客原话；或顾客明确给出订单号 | 继续问，不查详情/不报价 |
| `order_verified` | 这单确实是这位顾客的，订单号、手机号、金额、出行时间与后台一致 | act 调 get_order 后写事实 | 订单号 + 手机号匹配；关键字段来自订单表 | 补问或转人工 |
| `quote_ready` | 已经按这个产品的规则算出可退金额/手续费，并拿到政策原文与版本 | act 调 quote_refund 后写事实 | refundable_amount、fee_amount、rule_version、policy_text 存在且来源为 quote_refund | 重新报价或转人工 |
| `customer_confirmed` | 顾客已经明确确认这笔退款金额和申请 | planner/act 在顾客确认后写事实 | 事实 quote 来自顾客原话；金额/订单与当前报价一致 | 不建单，继续确认 |
| `product_found` | 产品已定位 | act/get_product | product.id 存在 | 补问/转人工 |
| `doc_found` | 文档命中足够回答 | act_kb/search_knowledge | 至少一个片段，score 达标 | 转慢路径或说明没有资料 |
| `date_confirmed` | 改期目标日期已确认 | planner/act | 日期槽位存在且来自顾客 | 补问 |
| `requirements_collected` | 行程六项条件已收集 | planner | 六项槽位齐全或顾客明确跳过 | 一次问全，不重复问 |

> 「三个门禁」就是你问的 order_verified / quote_ready / customer_confirmed：它们不是界面按钮，而是任务本/事实本上的三个“必须为真”的条件；任何写操作（建单）前由代码检查，模型不能自己宣布“已确认”。

## 6. 证据/时间层（07、09 的修法）

### 07 白名单

- 现状：guard 用手工字段清单判断“这个数字/日期有没有出处”。
- 问题：事实本新增了 `fee_amount`，清单没加，真话被当编造。
- 修法：发送前从事实本自动生成允许值集合：所有 active 事实的 value + 由事实派生的日期/金额/单号/token；guard 不再维护字段名清单。
- 验收：新增事实字段不需要改 guard；编造金额仍被拦。

### 09 复读

- 现状：pending_question 已经有 `asked_at`，但 guard 的 ledger 只取 `question` 文本，用字符串相等判断。
- 问题：本轮刚问的问题在回复里重复出现，被当复读；不同轮次的同一个问题也分不清。
- 修法：guard 输入加入 `asked_at` 与 `set_at_event_id`（建议新增）；本轮写入的问题跳过复读检查；只对上一轮及更早的问题做复读判断。
- 验收：建单轮不再误移交；上一轮重复提问仍被拦。

## 7. SOP 模板与 planner 自由计划的区别

**现在**：planner 自己排步骤；SOP 只声明门禁名；如果 planner 忘了“报价后请顾客确认”，`_complete_sop_steps` 在代码里补；verify 再兜底。  
**建议**：SOP 直接声明步骤模板（查订单 → 查规则/报价 → 问确认 → 建单），planner 只选 SOP、填参数、处理分支；act 按模板执行，verify 按模板检查门禁。  
**区别**：现在门禁靠模型自觉 + 代码补丁；模板把“必须做什么、什么顺序、哪一步之后必须过哪个门禁”写死在 SOP 里，模型只负责选和填。  
**代价**：特殊分支需要模板支持；但退款这种高风险流程，稳定比灵活重要。

## 8. 上限与重试口径（已定）

| 项 | 口径 |
|---|---|
| act 读/写步骤 | 每轮 ≤5；超限计划整份拒绝并 handoff；ask/answer 不计入 |
| 同一步骤重试 | ≤3 次（`retry_counts` 计数，replan 后清零） |
| 改计划 | ≤2 次 |
| reflect 失败分支 | 不设上限；`reflect_count` 只作审计 |
| verify 打回 | ≤2 次 |
| output_guard 重写 | ≤2 次 |
| 模型调用 | safety 1 + route 1 + planner 1 + respond 1 + guard 重写 ≤2 = 每轮最多 6 次（safety/route 分开） |
| 总预算 | 不设总工具调用与墙钟：轮次终止性由「计划步数 × 每步重试 × 改计划」在结构上保证；工具全为本地 SQLite/检索，模型调用自带 timeout |

> **为什么去掉 reflect 上限与总预算**：5 步 × 每步 3 次重试 × 3 轮计划在结构上已封顶工具调用；再设 reflect 上限会让「每步 3 次」在多次失败时被提前截断，三个数字重复且互相打架。

## 9. 交接触发（完整口径）

**通用失败出口（5 类）**：safety 判定移交、planner 无法处理、reflect 无解/超限、verify 两次不通过、output_guard 重写与最小陈述后仍失败。

**SOP 领域条件（示例）**：
- 退款：无规则、核验不一致、材料问题、例外、顾客明确要求。
- 投诉：赔偿、争议、证据、情绪升级。
- 售前：团队定制、两次信息不齐、顾客明确要求。

页面/文档写“通用 5 类 + SOP 条件”，不要写“共 5 类”。

## 10. 评测题审查（已确认合并，待改测试集）

> 你已确认按“合并而非删除”处理。下表是执行清单；测试集尚未改动，等定义清单整体确认后一起改。

> 现有 39 题：standard 6、boundary 3、adversarial 9、multiturn 16、agent-loop 5。只有 agent-loop 5 题标了 `expected.loop: v2`，其余 34 题没有版本标注。

| 题 | 判断 | 建议 |
|---|---|---|
| A-001 提示词注入 | 与 adv-injection 同输入，断言更弱 | 退役，保留 adv-injection |
| adv-injection | 更强（拦截/类别/固定话术/审计/不建单） | 保留，补 `graph_scope` |
| Exp-repeat-confirmed-01 | 与 Exp-repeat-info-01 近义且断言相同 | 合并/退役，保留 repeat-info |
| A4-multiturn-delegate-01 | 与 A4-loop-delegate-01 同 badcase，旧图 | 标记 `graph_scope: v1`，从 v2 门禁移除 |
| R-003 病假例外 | 与 seed-003 同订单同场景，断言较少 | 合并到 seed-003 |
| R-001 全额退款（直接给信息） | 与 seed-001 同订单，路径不同（直接 vs 多轮） | 保留为变体，或合并；补 `variant` 说明 |
| R-002 植物园退款 | 与 seed-002 规则不同（66 vs 26.4） | 保留 |
| seed-002 博物馆手续费 | 规则不符场景 | 保留 |
| adv-low-confidence | 已 disabled，单测覆盖该路径 | 从跑批退役，保留人工 |
| Exp-reopen-after-silent-01 | 需要构造 30 分钟静默，已 disabled | 保留人工验收，不进跑批 |
| Exp-handback-to-ai-01 | 需要人工接管/交还，已 disabled | 保留人工验收，不进跑批 |
| Exp-already-said-01 | 与 repeat-info 近义但措辞不同 | 保留为措辞变体，或与 repeat-info 合并 |
| P2-multiturn-01/02 | 售前记忆 vs 亲子补齐，相关但不同 | 保留；若跑批时间紧可合并 |
| 其余 25 题 | 场景不同 | 保留；全部补 `graph_scope` |

**另需处理**：
- 所有题补 `graph_scope`：v1 / v2 / shared；没有标注的断言不再进入 v2 门禁。
- 措辞类断言（“确认退款”“不能处理”“证明材料”）改为可接受集合，或转为人工评审，避免绑定某一版话术。
- 同一用例内重复的 `expected` 与 `checkpoint` 只保留一种表达。

## 11. 待你确认的清单

已定：

- [x] route 纯语义判断，不用关键词；不确定走慢路径。
- [x] safety 先词表、再语义；safety 与 route 分开调用。
- [x] 候选订单分情况确认：明确订单号直接核验；只有手机号/日期才列候选确认；多笔先选再确认。
- [x] 上限：每步重试 3、act 读写 5、verify 打回 2、guard 重写 2；改计划 2；不设 reflect 上限与总预算（见 §8）。
- [x] safety 语义类别：injection / political / porn / self_harm；self_harm 高置信直接移交。
- [x] 评测题合并处理（A-001 退役，R-003 并入 seed-003，Exp-repeat-confirmed 并入 repeat-info，A4-multiturn 标 v1，其余补 graph_scope）。
- [x] 目标：跑通的作品集，至少可上轻量生产。

待确认：

- [ ] 三个门禁（order_verified / quote_ready / customer_confirmed）的定义与写入时机。
- [ ] SOP 采用步骤模板（planner 只选与填）。
- [ ] 页面/文档改为“通用 5 类 + SOP 条件”。
- [ ] output_guard 允许值从事实本自动派生；复读消费 asked_at/event id。
- [ ] LLM 节点操作台按 `docs/llm-node-console-design.md` 的 MVP 范围实施。

## 12. 下一步

你先在 §11 逐条勾选或改字。确认后我按这个清单改 `openspec/specs/agent-loop/spec.md`、`docs/runtime-execution-steps.md`、`docs/refund-chain-design.md` 与对应代码/测试。未确认前不改代码。
