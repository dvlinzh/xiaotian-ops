# Design

## Context

设计来源：`docs/designs/workbench-ai-first-redesign.md`（B 方案，已由用户选定，并根据规格评审修订）。当前工作台是「左工单队列 + 右工单详情」，没有聊天窗口；工单在 AI 接待后才分配，AI 与顾客的对话客服不可见。本 change 把工作台改为 AI 协作台，并补齐会话归属、接管、关闭与主管监控。

## Goals / Non-Goals

- Goals：会话从第一句起有 owner；AI 先接待、客服可见可接管；主管模块化工作台（实时会话/异常队列/客服负载/工单）；人工消息直达顾客；工单详情抽屉保留证据与操作；会话信息面板提供摘要/风险/工单，常用回复在输入框上方点选。
- Non-Goals：WebSocket/SSE 长连接（v1 轮询）；主管绩效报表；顾客侧 antd 化；多租户；语音/视频；真实企业微信接入；完整图 trace。

## Decisions

### D1 布局（B 方案）
三栏：左会话栏 284px + 工作区（聊天 flex + 右侧会话信息栏 372px）；工单详情用 Drawer。中栏与右栏共用一条 64px 顶栏，纯白向下 20px 渐隐；顶栏左侧顾客名与产品，右侧跟单客服（头像 + 名字），不显示会话状态。聊天区顾客在左、服务方在右；AI 浅蓝气泡、人工墨色气泡；AI 接待显示「AI 接管中」卡，待接管显示「待接管」卡，human 显示输入框与常用回复；聊天窗不加光晕。右栏为通用案卷：诉求（客户原话 + 模板生成的进展 + 状态）→ 基本信息（顾客/接待/订单/出行）→ 关键信息（随 intent 变化）→ 订单详情/咨询历史（默认收起）→ 底部动作。三项核验不在界面展示。案卷与工作台不调用模型；常用回复为前端常量。客服台与主管台都有「历史」视图。主管视图与客服同壳；左栏模块（实时会话/异常队列/客服负载/工单）+ 视图分段（待接管/超时/未分配/历史）+「分组：状态/客服」。按客服分组时只显示有会话的客服与未分配组，组按会话数降序、未分配最后，每行写明「客服 X」。动作只保留接管/改派/关闭，批量只做改派与关闭；顶部「排版」保留。

**色彩 token**：纸白画布 `#f7f8fa` + 纯白内容面 `#ffffff` + 侧栏 `#f5f6f8` + 墨色正文 `#1b1f24` + 单一浅蓝 `#4a7fa8` + 待办橙 `#d9772f` + 超时红 `#b4544a`。层次靠底色、1px `#e9ecf1` 细线与留白，不使用玻璃、渐变底或大阴影。**元素风格**：列表行 10px 圆角、卡片 12px、按钮/分段/标签 999px 胶囊、输入条 24px；仅会话号/订单号/金额/时间用等宽 + `tabular-nums`；顶栏白色渐隐。右侧栏统一叫「会话信息」，不使用「Copilot/副驾驶」。

### D2 组件库
工作台只引入 `antd@^5` 的 Drawer、Tooltip、message，不引入 `@ant-design/x`；用 `ConfigProvider` 设主色 `#4a7fa8`、圆角 10。聊天、列表、会话信息、顶栏全部自定义，以匹配纸面风格。工作台路由懒加载，构建检查顾客入口不加载 antd。若 Drawer 样式冲突，改为自绘抽屉并记录 ADR。

### D3 状态机与归属
会话状态：`ai` / `waiting_human` / `human` / `closed`。首条消息按在线客服负载分配 owner；无人在线则未分配。AI 转人工触发：投诉、明确要人、低置信筛查二次命中、例外材料、三项核验失败（后台规则，界面不展示）、escalated 工单。`waiting_human` 时 AI 已停止继续回复；接管后进入 human；交还后回到 ai；owner 或主管可在任意非 closed 状态关闭（原因必填）；closed 收到新顾客消息重开为 ai 并重新分配 owner。

### D4 数据模型
ChatSession 增加 `owner_id`、`conversation_no`（如 C-1043，唯一）、`handling_mode`（默认 ai）、`intent`、`request_summary`、`progress_summary`、`assigned_at`、`last_message_at`、`waiting_since`、`unread_for_agent`、`closed_at`、`close_reason`；新增 `ConversationEvent`（session_id, actor_id, action, before, after, note, created_at；action 含 assign/takeover/handback/reassign/close/reopen）；ConversationMessage.role 扩展 `agent`，agent 消息带 `actor_id`。迁移回填：旧会话 `handling_mode='closed'`、`conversation_no` 按 `C-` + 短码生成、`last_message_at` 取最后消息时间、`unread=0`、owner/assigned_at/waiting_since/intent/request_summary/progress_summary 为空；新会话默认 ai。

### D5 API 与权限
`GET /api/conversations`、`GET /api/conversations/{id}`、`POST .../takeover`、`POST .../handback`、`POST .../reassign`、`POST .../messages`、`POST .../close`、`GET /api/customers/{phone}`、`GET /api/agents`、`GET /api/conversations/summary`。
- 对象级权限：agent 只能访问自己 owner 的会话（列表/详情/接管/交还/发送/建议/关闭）；supervisor 不受限；reassign 仅 supervisor；messages 仅 owner，supervisor 必须先接管。
- 接管把 owner 写为接管人；主管接管也写为主管；未分配会话接管直接归属接管人；旧 owner 变化写审计。
- 交还仅 human 状态；工单状态不回退；内部 flow mode 重置 collecting。允许交还的工单状态：new/in_review/evidence_needed/escalated；refund_pending/refunded/rejected/closed 不允许。escalated 工单交还后 AI 只解释、不承诺、不重复转人工；`ticket.status=escalated` 的转人工触发只在当轮刚升级时生效，不作为持续条件。
- 关闭写 `closed_at`/`close_reason`，不自动关闭工单；顾客撤回用 `customer_withdrew`，v1 手动。
- 列表返回 `waiting_seconds`、`overdue`、`conversation_no` 与 `owner_name`；`overdue = waiting_human 且 waiting_since 超过 CONVERSATION_WAIT_TIMEOUT_MINUTES`（默认 10，可配置）。详情返回 `intent`（refund/reschedule/invoice/inquiry/complaint/order_query/other）、`request_summary`、`progress_summary`、`owner {id,name}`、`customer {name, phone_masked, history_count}`、`order {no, product_name, product_url, travel_date, quantity, paid_amount, payment_method, ordered_at, status}`、`key_facts[]`、`tickets[]`、`history[]`、`events` 与模板化 `steps`；`key_facts` 按 intent 生成（退款：可退金额/规则/缺少材料；改期：原日期/可改日期/差价；开票：抬头/金额/邮箱；咨询：主题/已答复；投诉：对象/诉求/升级状态；订单查询：状态/出行日期/退款政策）；无订单 `order=null`，无工单 `key_facts` 为空。`intent`、`request_summary`、`progress_summary` 由规则与模板生成，不调用模型。全局搜索不实现，左栏只保留本地筛选。v1 不显示未读角标；多工单默认取最新未结，无未结取最新一张。
- 主管分组：`GET /api/conversations` 返回 `owner_id/owner_name`，前端按客服分组；只显示有会话的客服与未分配组，组按会话数降序、未分配最后，组内按等待与风险排序。
- 顶栏：不显示会话状态；客服从顶栏看到跟单客服，主管看到团队脉搏 + 跟单客服；≤1440 收起脉搏。
- 历史会话：`GET /api/conversations?status=closed&from=&to=&q=`；客服只看自己的，主管看全部；历史只读。
- 客服台 AI 接管中态：`handling_mode=ai` 时不显示输入框，显示「AI 接管中」卡片与「人工接管」按钮；`waiting_human` 显示「待接管」卡片；卡片有呼吸点，聊天窗不加光晕；接管后恢复输入框与常用回复。
- 主管排版：密度、字号、布局（三栏/两栏/专注）、右侧显示隐藏；偏好只存 `localStorage`，不作为业务数据。
- 主管左栏固定视图分段（待接管/超时/未分配/历史）、会话列表、SLA 倒计时、「分组：状态 / 客服」与批量选择；不做表格/列表切换与优先级标签；批量动作前端逐条调用单条接口，失败逐条提示，v1 不做事务批量接口。
- `GET /api/customers/{phone}` 返回姓名、订单历史、历史工单与标签；主管动作只保留接管/改派/关闭，批量只做改派与关闭。

### D6 常用回复
输入框上方提供按场景分组的固定话术（退款/改期/材料/投诉/结束语），点选填入 Sender，不自动发送；v1 内容为前端常量 `quickReplies.ts`，不调用模型、不落库、不写审计；仅 human 显示；建议回复功能不做。

### D7 实时方式与顾客端
v1 轮询 2 秒：工作台列表、当前会话、顾客端消息。`GET /api/chat/{session_id}?after_id=` 返回增量消息、`handling_mode` 与可选 `reply`；顾客页按 id 去重。`POST /api/chat` 在 human/waiting_human 只存用户消息、不跑图、不返回 bot 回复；closed 先重开再走 AI；`run_chat` 写入 bot 消息前二次检查 handling_mode，接管竞态时丢弃 bot 消息。`upload_evidence` 在非 ai 状态只保存材料、更新工单，不生成 bot 消息。

### D8 工单同步
以 ChatSession.owner_id 为权威；建单优先用会话 owner 作为 ticket.assignee_id；会话改派同步未结工单 assignee；v1 不新增工单独立改派，若后续新增必须反向同步。接管/交还/改派/关闭写 ConversationEvent，有工单时同步 TicketEvent；工单金额操作不要求接管，但建议在工单抽屉内完成并写审计。

## Risks / Trade-offs

- 只使用 antd 5 的 Drawer/Tooltip/message，不引入 Ant Design X；样式冲突时改为自绘抽屉并记录 ADR。
- 2 秒轮询带来请求量 → 列表只拉摘要，详情只拉增量；后续 SSE。
- 会话 owner 与工单 assignee 双写可能不一致 → 以会话 owner 为准，测试覆盖。
- human 模式顾客端体验变慢 → 显示「人工接待中」与轮询，后续 SSE。
- AI 建议质量不稳定 → 只做草稿、必须接管后采用、模型不可用隐藏。
