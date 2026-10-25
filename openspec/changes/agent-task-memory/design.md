# Design

## Context

- 改造前基线：`B-20261025-080502-6ba235`，17/17，pass_rate 1.0，p90 1867ms。
- 当前图：`screen → rewrite → understand → lookup → verify → resolve → respond`，每轮重编译；会话状态在 `chat_sessions.state`，只有一组 `flow / slots / mode / pending`。
- 当前 `understand` 只输出 `intent / phone / order_no / reason / wants_human / emotion`；`lookup`、`verify` 只处理一单；`confirm` 只创建一个工单；模型只看最近 10 条消息。
- 相关：`docs/designs/agent-architecture-v2.md`、`docs/designs/presale-aftersale-scenario-map.md`、`context.md` 的任务/账本术语。
- 约束：不接真实支付/退款；bot 不执行资金操作；单订单退款行为必须保持；不把未脱敏数据写入 trace。

## Goals / Non-Goals

**Goals:**

- 会话内多任务可追踪：任务账本一行一个任务，工单挂任务。
- 每轮先排事：plan 规则决定继续/切换/排队/关闭，按优先级选本轮任务。
- 每轮 AI 回复可审计：trace 记录改写、场景、置信度、查询/核验结果、回复、模型与提示词版本。
- 长对话有摘要：任务一份 + 会话一份，带消息 id 范围，注入理解提示词。
- A4 多订单：一个订单号一张工单，多张工单挂同一任务；顾客确认一次，客服一张一张审批。
- 改造前后用同一套评测对比。

**Non-Goals:**

- 不合并改写与理解模型调用（留给后续性能 change）。
- 不做工作台 trace 面板/筛选 UI（本 change 只落表与查询 API）。
- 不实现 A1/A2/A3/A5/P2/P3 的完整场景；按用户决定暂不做场景扩张，任务账本只记录，回复仍走现有 open 分支。
- 不改退款规则、工单状态机、权限、资金动作。

## Decisions

### D1 任务账本：`conversation_tasks`

```text
conversation_tasks
  id             PK
  session_id     str, index
  scenario       str      # A4 / A5 / A1 / A2 / A3 / P2 / complaint / other
  status         str      # active / queued / waiting / done / closed
  priority       int      # 越小越先办
  slots          JSON     # phone / order_no / order_nos / orders / reason
  stage          str      # collecting / awaiting_confirmation / awaiting_evidence / done
  created_at     datetime
  updated_at     datetime
```

- `slots` 是任务级真相；`chat_sessions.state.slots` 是当轮工作副本。plan 每轮把新提取的手机号/订单号合并进任务，再同步回会话。
- `orders` 是 `[{phone, order_no}]` 列表，允许同一任务里不同订单带不同手机号；`order_nos` 是去重后的订单号列表。
- 工单通过 `tickets.task_id` 指向任务；一个任务可以有多张工单，一个订单一张工单。
- 任务状态：`active` 本轮在办；`queued` 已知但等主任务；`waiting` 已建单等人工；`done` bot 处理完且无未结工单；`closed` 顾客撤回/明确结束。

### D2 plan 节点：规则排事，不调模型

图改为八节点：

```text
screen → rewrite → understand → plan → lookup → verify → resolve → respond
```

`plan` 的职责：

1. 从 `intent`、`wants_human`、`message` 规则映射场景：退款 A4、改期 A5、订单/出票查询 A1、退款进度 A2、可退性 A3、投诉 complaint、售前 P2、其他 other。
2. 找同场景未结束任务；有则继续，没有则新建。
3. 按优先级选本轮任务：投诉/生气 10 > 退款 A4 20 > 改期 A5 30 > 订单查询 A1/A2/A3 40 > 售前 P2/P3 50 > 其他 60。高优先级任务抢当前轮；低优先级任务排队。
4. 合并本轮新槽位；A4 把新订单号追加到 `order_nos` 与 `orders`，重复订单号不重复加。
5. 输出 `scenario`、`active_task_id`、`ordered_tasks`，并写 `session_state.task_id`。

约束：

- `mode == awaiting_confirmation / awaiting_evidence` 时，plan 不按新 intent 切任务，继续当前 A4 任务；确认/材料阶段的短消息不应被当成新任务。
- 投诉/明确要人可以抢占；退款任务保留在账本，处理完投诉后可回到退款。
- plan 不建工单、不改金额、不调模型；只读写任务账本。

### D3 审计 trace：`agent_traces`

```text
agent_traces
  id               PK
  session_id       str, index
  message_id       int, FK conversation_messages.id
  task_id          int, FK conversation_tasks.id, nullable
  normalized_query text
  rewrite_level    str
  scenario         str
  confidence       float
  lookup_result    JSON   # order_id / rule_id / quote / missing / lookup_error
  verify_result    JSON   # 三项核验
  reply            text
  model            str
  prompt_version   str
  created_at       datetime
```

- `run_chat` 在 bot 消息落库后、提交前写一行 trace；human 接管轮不写 AI trace（人工消息已在 `conversation_messages`）。
- `confidence` 来自 understand：模型输出 0–1；规则兜底为 1.0；确认/材料阶段为 1.0。
- `lookup_result` 与 `verify_result` 只存结构化结果，不存顾客原文；原文在 `conversation_messages`，用 `message_id` 回查。
- 新增 `GET /api/conversations/{session_id}/traces` 只读接口，供工作台后续接面板与筛选；本 change 不做 UI。

### D4 摘要：`conversation_summaries`

```text
conversation_summaries
  id                 PK
  session_id         str, index
  scope              str      # session / task
  task_id            int, FK conversation_tasks.id, nullable
  content            text
  message_id_start   int
  message_id_end     int
  created_at/updated_at
```

- 超过 10 条消息才写；之后每新增 5 条更新一次。计数按会话消息 id。
- 每次写两份：会话摘要（所有未结束任务 + 最近对话）与当前任务摘要（场景/阶段/槽位/关联工单 + 最近对话）。
- v1 用确定性摘要，不调模型：任务行由账本生成，最近对话取最近 12 条按角色拼接，避免额外模型调用与事实漂移。
- `understand` 在最近 10 条历史前注入最新会话摘要，并标注消息 id 范围；摘要覆盖的早期消息不再重复塞进提示词。
- 摘要只写任务状态、槽位、工单号与顾客原话片段，不写内部判断或密钥。

### D5 A4 多订单

- 任务 `slots.order_nos` 保存本批订单；`orders` 保存每单手机号。
- 第一次报价后，bot 问一次「还有其他订单要一起退吗？如果就这些，回复「确认退款」」。
- 顾客再给一个订单号时：
  - understand 只提取当前订单号；plan 把它追加到任务；
  - lookup/verify 查当前订单；
  - quote 把当前 pending 追加到 `session_state.pending_orders`；
  - 有两单及以上时，回复「好的，一共 N 单：订单 9913 可退 ¥100.00；订单 9914 可退 ¥100.00。都确认要退的话，回复「确认退款」…」。
- 顾客确认一次：`confirm` 遍历 `pending_orders`，每个订单创建一个工单，全部带 `task_id`；回复每个订单对应的工单号。
- 重复确认：工单已存在时，顾客再次说「确认退款」，回复「嗯嗯，好的」，不重复建单、不重复补记。
- 顾客撤回：工单已存在且仍为 `new` 时，顾客说「不退了 / 取消」，系统关闭工单（`close_reason=customer_withdrew`）并写审计；已进入处理中的工单只追加撤回备注，交人工。
- 客服在工作台逐张审批、逐张退款；bot 不合并工单、不改金额。
- 单订单路径保持现有行为：pending_orders 只有一单时，回复与建单跟改造前一致（多一句「还有其他订单」询问）。
- 不同手机号的多订单：`orders` 每项带自己的手机号；查询/核验/建单按各自手机号；同一任务仍可合并确认。
- 订单号单独定位：lookup 有订单号时不再强制手机号；只有当前消息提供手机号时才用它参与匹配；任务里的订单手机号由 quote 查到订单后回填真实值。只给手机号仍补问订单号，手机号列表能力留给后续。

### D6 SQLite 迁移

- `Base.metadata.create_all` 会创建新表；`tickets.task_id` 需要补列。
- 在 `db.ensure_schema()` 中：先 `create_all`，再检查 `PRAGMA table_info(tickets)`；没有 `task_id` 就 `ALTER TABLE tickets ADD COLUMN task_id INTEGER`。
- `main.py` 启动、`seed_if_empty`、评测内存库都调用 `ensure_schema`；现网/本地旧库无需重建。
- 回滚：本 change 不需要回滚数据；revert 代码后新表可保留，旧代码忽略它们。

### D7 评测与测试

- 改造前基线 `B-20261025-080502-6ba235` 已记录；改造后跑同一套 `standard,adversarial,boundary`，通过率不得下降，p90 记录对比。
- 新增测试：
  - 任务账本：创建/复用/优先级/切换/关闭；A4 多订单追加、去重、不同手机号。
  - plan：退款、投诉抢占、确认阶段不切任务、低优先级排队。
  - trace：每轮 AI 回复一行，message_id/task_id/scenario/reply 正确；human 轮不写。
  - 摘要：10 条内不写，第 11 条写，第 16 条更新；任务/会话各一份；消息 id 范围正确。
  - 多订单：同手机号两单确认一次建两张工单；不同手机号两单；单订单不回归。
- QA 矩阵：重点复测 `flow-multi_order`、`boundary-B13/B14`、`boundary-B16/B17`；B16/B17 的重复确认与撤单仍可能留缺口，按实际结果记录。

## 与现有 change 的关系

- `customer-persona` 已落地，基线包含人设与话术；本 change 不改对客身份规则。
- `agent-structure-refactor` 的节点拆分保留；plan 作为新节点插入，不改 resolve 的处理器边界。
- 多订单只改 A4 的报价/确认/建单；不新增 ticket_type，不碰工单状态机。
- 改写+理解合并、工作台 trace 面板不在这里做。

## Risks / Trade-offs

- **多订单改确认路径**：可能破坏单订单建单。缓解：单订单 pending_orders 长度 1 时走原逻辑；新增单订单回归测试与评测。
- **plan 抢任务导致上下文丢失**：投诉插队后退款任务可能被搁置。缓解：任务账本保留 slots；投诉处理完可回到退款；测试覆盖切换。
- **摘要事实漂移**：确定性摘要只拼任务账本与最近原话，不生成新事实；不调模型。
- **trace 写库失败**：不能让 trace 阻断回复；写 trace 用 try/except，失败只记日志。
- **SQLite 补列**：ALTER 只在缺列时执行；并发启动可能重复执行，用 try/except 容错。
- **不同手机号多订单**：同一任务里订单带各自手机号；如果后续产品要求一个任务只允许一个手机号，再收紧。

## Migration Plan

1. 记录基线（已完成）。
2. 写 ADR-012 与 OpenSpec。
3. 加模型与 `ensure_schema`；跑现有测试。
4. 加任务服务与 plan 节点；接图；跑单订单测试。
5. 加 trace 与摘要；跑测试。
6. 改多订单报价/确认/建单；跑多订单测试。
7. 跑后端全量、前端 build、评测门禁；对比基线。
8. 更新 QA 矩阵中的多订单边界；记录结果。
9. 无数据回滚；revert 代码即可。

## Open Questions

- 摘要 v1 用确定性拼接；如果后续需要模型摘要，再单独提案。
- 任务账本是否要在工作台 UI 展示，本 change 只提供 trace 查询 API，面板留给后续。
- 不同手机号多订单的产品口径是否允许合并确认；本 change 先按「同一任务可合并」实现，评测里记录。
