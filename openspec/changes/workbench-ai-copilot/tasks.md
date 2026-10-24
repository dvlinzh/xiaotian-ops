# Tasks

## 1. 依赖与主题

- [ ] 1.1 `frontend/package.json` 增加 `antd@^5`（仅 Drawer/Tooltip/message），不引入 `@ant-design/x`，安装并确认 React 18 构建通过
- [ ] 1.2 新建工作台主题（ConfigProvider 主色 `#4a7fa8`、圆角 10）与纸面 token（纸白画布、纯白内容面、胶囊控件、等宽数字、共享顶栏白色渐隐），样式限制在工作台容器
- [ ] 1.3 用静态数据做 B 布局页面，验证左栏、共享顶栏、聊天、案卷、Drawer 与 antd 5 基础组件可构建

## 2. 后端数据模型

- [ ] 2.1 ChatSession 加 `owner_id`/`handling_mode`/`intent`/`request_summary`/`progress_summary`/`assigned_at`/`last_message_at`/`unread_for_agent`/`closed_at`
- [ ] 2.2 新增 ConversationEvent 表；ConversationMessage.role 扩展 `agent` 与 `actor_id`
- [ ] 2.3 迁移脚本：备份→加列/建表→旧会话可读；写迁移测试
- [ ] 2.4 首条消息分配 owner（复用 pick_agent 的负载轮转）；无在线客服时留空

## 3. 会话 API

- [ ] 3.1 `GET /api/conversations`（scope=mine/all，状态筛选，owner_name、intent、最后消息、等待时长、未读）
- [ ] 3.2 `GET /api/conversations/{session_id}`（消息、状态、owner、intent/request_summary/progress_summary、customer、order、key_facts、tickets、history、events、steps）
- [ ] 3.3 `POST /takeover`、`POST /handback`、`POST /reassign`、`POST /messages`
- [ ] 3.4 `GET /api/conversations/summary`（AI/待接管/人工/超时/今日关闭）
- [ ] 3.5 权限：agent 仅自己的会话；supervisor 全部；reassign 仅 supervisor
- [ ] 3.6 所有动作写 ConversationEvent；有工单时同步 TicketEvent；测试覆盖

## 4. AI 转人工与工单同步

- [ ] 4.1 `run_chat` 在 handoff 或当轮刚升级为 escalated 时写 `waiting_human` 与审计
- [ ] 4.2 建单优先用会话 owner 作为 assignee；主管改派同步未结工单
- [ ] 4.3 交还 AI 不回退工单状态；AI 在 human 状态停发
- [ ] 4.4 测试：投诉/低置信/例外/普通建单四种路径的状态与 owner

## 5. 客服工作台（B 布局）

- [ ] 5.1 会话列表：分组（待接管/AI 接待中/人工中）、本地筛选、未读、2 秒轮询
- [ ] 5.2 聊天区：消息角色、AI 状态条、自绘 ThoughtChain 与 Sources、接管/交还、发送
- [ ] 5.3 会话信息案卷：诉求（客户原话 + 模板进展）→ 基本信息（顾客/接待/订单/出行）→ 关键信息（按 intent 的 key_facts）→ 订单详情/咨询历史折叠；常用回复入口在输入框上方（仅 human）
- [ ] 5.4 工单 Drawer：复用 TicketDetail 内容，保留摘要/来源/材料/操作；不显示三项核验
- [ ] 5.5 空态、加载、错误、AI 接待中隐藏输入等状态

## 6. 主管工作台（与客服同壳）

- [ ] 6.1 左栏模块切换（本期只做实时会话；异常队列/客服负载/工单下期）；团队脉搏并入共享顶栏
- [ ] 6.2 实时会话：左侧视图分段 + 分组（状态/客服）+ 会话列表；中间只读聊天；右侧同一案卷 + 接管/改派/关闭
- [ ] 6.3 （下期）异常队列：按待接管/超时/低置信/核验失败分组排序；异常原因与操作区
- [ ] 6.4 （下期）客服负载：agent 列表 + 未结统计；中间该客服会话表；右侧改派最久会话
- [ ] 6.5 （下期）工单模块：左侧筛选列表 + 中间工单明细 + 右侧审计与主管动作
- [ ] 6.6 主管视图路由/切换与权限

## 7. 顾客端人工模式

- [ ] 7.1 `POST /api/chat` 在 human 状态只存消息、不跑图、不返回 bot 回复
- [ ] 7.2 顾客页 2 秒轮询增量消息、按 id 去重、显示「人工接待中」
- [ ] 7.3 客服消息通过 `/messages` 落库并在顾客端可见
- [ ] 7.4 测试：AI 回复、转人工话术、人工回复、无重复消息

## 8. 验证

- [ ] 8.1 后端 pytest 全绿；新增会话状态/权限/审计/顾客端轮询测试
- [ ] 8.2 前端 `npm run build` 通过；antd 5 基础组件无样式冲突；顾客入口不加载 antd
- [ ] 8.3 双窗口联调：顾客发消息→AI 接待→客服接管→客服回复→顾客收到→主管墙可见
- [ ] 8.4 更新 `docs/refund-chain-design.md`、`context.md`、README；必要时补 ADR（antd 版本）
- [ ] 8.5 `openspec validate workbench-ai-copilot --strict` 通过

## 9. 规格评审补充

- [ ] 9.1 ChatSession 增加 `waiting_since`、`close_reason`；迁移回填旧会话为 closed、last_message_at/unread 回填；测试
- [ ] 9.2 `POST /api/conversations/{id}/close`：owner/主管、原因必填、ConversationEvent、不自动关工单；closed 只读
- [ ] 9.3 `POST /api/chat` 对 closed 会话重开为 ai、重新分配 owner、写 reopen 审计
- [ ] 9.4 常用回复：前端常量按场景分组（退款/改期/材料/投诉/结束语），点选填入输入框，不自动发送；不调用模型
- [ ] 9.5 `GET /api/agents`：主管可用的在线客服列表与未结会话数；改派使用该列表
- [ ] 9.6 对象级权限：agent 只能访问自己 owner 的会话；跨客服 403；主管不受限；测试
- [ ] 9.7 `upload_evidence` 在 human/waiting_human/closed 下不生成 bot 消息；`run_chat` 写 bot 消息前二次检查 handling_mode
- [ ] 9.8 超时口径：waiting_since + `CONVERSATION_WAIT_TIMEOUT_MINUTES`，列表/主管 KPI 显示 waiting_seconds/overdue；测试
- [ ] 9.9 会话详情返回 events 与模板化 steps；Sources 来自工单 key_facts（不做消息级来源）
- [ ] 9.10 工作台路由懒加载，构建检查顾客入口不加载 antd；记录 antd/X 版本 ADR

- [ ] 9.11 交还前置条件：仅 new/in_review/evidence_needed/escalated 可交还；escalated 交还后不重复触发转人工；测试
- [ ] 9.12 Sources 只在会话信息摘要/工单抽屉展示，不做消息级来源；前端与测试对齐

- [ ] 9.13 主管视图分段 + 「分组：状态 / 客服」；按客服只显示有会话的客服与未分配；每行显示客服；不做表格与优先级标签
- [ ] 9.14 批量选择与批量改派/提醒/关闭；逐条调用单条接口并反馈
- [ ] 9.15 主管案卷与动作：同一诉求/基本信息/关键信息结构；底部只保留接管/改派/关闭

- [ ] 9.17 客服台 AI 托管态：ai 显示「AI 接管中」卡，waiting_human 显示「待接管」卡，均有呼吸点；聊天窗不加光晕；接管后恢复输入框与常用回复
- [ ] 9.18 客服台与主管台「历史」视图：status=closed、日期/关键词筛选、只读聊天与工单上下文、无操作按钮
- [ ] 9.19 主管顶部「排版」：密度、字号、三栏/两栏/专注、右侧显示隐藏；localStorage 持久化，不进业务库

- [ ] 9.20 左栏按待接管/AI/人工/历史分段；列表与详情显示 conversation_no；全局搜索本期不实现，仅保留左栏本地筛选
- [ ] 9.21 配色 token：纸白 #f7f8fa + 纯白 + 浅蓝 #4a7fa8 + 待办橙 #d9772f + 超时红 #b4544a；无玻璃、无大阴影
- [ ] 9.22 元素风格 token：10px 行/12px 卡/999px 胶囊/24px 输入条、等宽数字、共享顶栏白色渐隐
- [ ] 9.23 工作台状态：空态「暂无…」、案卷无订单/无工单、连续 3 次轮询失败状态条、发送失败重试、接管 409 提示；测试
- [ ] 9.24 可访问性：焦点环、列表键盘、Drawer 焦点/Esc、aria-live、prefers-reduced-motion；`#9aa1a9` 不用于文字
- [ ] 9.25 响应式：最低 1280 宽、≤1440 左栏 260/案卷 348 且主管顶栏收起脉搏、Drawer 420→360、主管两栏/专注降级
- [ ] 9.26 共享顶栏：顾客名 + 产品在左，跟单客服（头像+名字）在右；不显示会话状态；白色向下渐隐
- [ ] 9.27 案卷数据：intent/request_summary/progress_summary/customer/order/key_facts/history；按 intent 生成 key_facts（含开票）；无订单/无工单空态；规则与模板生成，不调用模型
- [ ] 9.28 主管按客服分组：只显示有会话的客服与未分配，组按会话数降序、未分配最后；每行「客服 X」
- [ ] 9.29 移除界面三项核验：右栏与工单抽屉都不显示三个打钩；后端核验规则保留
- [ ] 9.30 更新 `design.md` 前端设计指导：左栏 + 共享顶栏 + 通用案卷、纸面 token、移除旧工作台与 `/eval` 描述
