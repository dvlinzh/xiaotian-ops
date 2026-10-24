# refund-workbench Specification

## Purpose

定义客服与主管工作台的布局、工单抽屉、会话审计、视图分组、常用回复、历史与可访问性行为，确保 AI 接待与人工接管在同一界面内可观察、可操作。

## Requirements

### Requirement: AI 协作工作台布局
The workbench SHALL use a left conversation rail and a workspace with a shared header, a chat area, and a case panel; the shared header SHALL show the customer and product on the left and SHALL NOT show the handling state or the assigned agent. The assigned agent SHALL be shown in the case panel's 接待 field and the rail footer. The case panel SHALL use the same structure for all intents: request, basic information, key information, then collapsible order details and consultation history.

#### Scenario: 客服查看 AI 接待中的会话
- **WHEN** 客服打开一条 ai 状态的会话
- **THEN** 工作台 SHALL 显示完整聊天、AI 处理步骤、诉求、基本信息、关键信息与接管按钮

#### Scenario: 共享顶栏
- **WHEN** 客服或主管打开任意会话
- **THEN** 中栏与右栏 SHALL 共用一条顶栏，左侧显示顾客与产品；顶栏 SHALL NOT 显示会话状态或跟单客服

#### Scenario: 诉求与基本信息
- **WHEN** 客服打开一条会话
- **THEN** 案卷 SHALL 先显示客户原话诉求与模板生成的进展，再显示顾客、接待、订单、出行

#### Scenario: 消息角色可区分
- **WHEN** 聊天区展示消息
- **THEN** 顾客、AI、人工客服三种角色 SHALL 有清晰区分，人工消息 SHALL 带客服身份

#### Scenario: 桌面宽度
- **WHEN** 视口宽度低于 1280
- **THEN** 工作台 SHALL 横向滚动而不是挤压三栏；≤1440 时左栏与案卷收窄，主管顶栏收起团队脉搏

### Requirement: 工单详情抽屉
The workbench SHALL open ticket details in a side drawer instead of a permanently visible panel, and the drawer SHALL show the AI summary, evidence sources, evidence status and ticket actions. The drawer SHALL NOT display a three-item verification block.

#### Scenario: 打开工单
- **WHEN** 客服从案卷打开工单详情
- **THEN** 抽屉 SHALL 展示摘要、来源、材料状态与批准/转主管/关闭操作

#### Scenario: 证据优先
- **WHEN** 工单摘要存在无法回溯的事实
- **THEN** 抽屉 SHALL 显示 blocked 原因，批准操作 SHALL 不可用

### Requirement: 主管模块化工作台
The supervisor workbench SHALL use the same three-column shell as the agent workbench, with a module switcher in the left rail for live conversations, exception queue, agent load, and tickets; the exception queue SHALL be grouped by risk.

#### Scenario: 切换模块
- **WHEN** 主管选择顶部模块
- **THEN** 左侧列表、中间内容与右侧详情 SHALL 切换到对应模块，不离开工作台

#### Scenario: 异常队列
- **WHEN** 主管打开异常队列
- **THEN** 会话 SHALL 按待接管/超时/低置信/核验失败分组并按风险排序，提供接管、改派、关闭操作

#### Scenario: 客服负载
- **WHEN** 主管打开客服负载
- **THEN** 每名在线客服 SHALL 显示各状态未结会话数与等待时长，并可改派最久会话

#### Scenario: 工单模块
- **WHEN** 主管打开工单模块
- **THEN** 左侧为工单筛选列表，中间为工单明细，右侧为审计与主管动作

#### Scenario: 主管接管
- **WHEN** 主管在任意模块点击接管
- **THEN** 会话 SHALL 进入 human 状态，owner 记为当前主管，并写审计

#### Scenario: 按客服分组
- **WHEN** 主管在左栏选择「分组：客服」
- **THEN** 列表 SHALL 按跟单客服分组，只显示有会话的客服与未分配组；组按会话数降序、未分配最后；每行 SHALL 显示「客服 X」

### Requirement: 常用回复
The workbench SHALL provide scenario-grouped canned replies above the composer only in human state, SHALL insert the selected reply into the sender, and SHALL NOT auto-send. It SHALL NOT generate suggestions with a model.

#### Scenario: 点选常用回复
- **WHEN** 客服在 human 状态点选一条常用回复
- **THEN** 内容 SHALL 填入输入框，SHALL NOT 自动发送

#### Scenario: AI 接待中
- **WHEN** 会话仍在 ai 或 waiting_human 状态
- **THEN** 常用回复入口 SHALL NOT 显示

#### Scenario: 无内容
- **WHEN** 常用回复为空
- **THEN** 工作台 SHALL 显示「暂无常用回复」并隐藏入口

### Requirement: 会话审计可见
The conversation detail SHALL include the conversation events (assign, takeover, handback, reassign, close, reopen) so agents and supervisors can trace who changed what and when.

#### Scenario: 查看审计
- **WHEN** 客服或主管打开会话详情
- **THEN** 详情 SHALL 返回并按时间展示会话事件；有工单时工单审计仍独立可查

### Requirement: 主管固定视图与分组列表
The supervisor workbench SHALL provide fixed view segments (waiting takeover, overdue, unassigned, history), plus an additional all-active view for the full live wall; the default view SHALL be waiting takeover so the supervisor sees work needing action first. It SHALL show SLA countdown on each conversation row, a status/agent grouping switch, and SHALL support selecting multiple conversations for bulk actions. It SHALL NOT include a table/list toggle or priority labels.

#### Scenario: 固定视图
- **WHEN** 主管切换待接管/超时/未分配/历史视图
- **THEN** 左侧列表 SHALL 按该视图过滤并显示数量，排序按风险与等待时间

#### Scenario: 分组切换
- **WHEN** 主管在「分组：状态 / 客服」之间切换
- **THEN** 列表 SHALL 按所选维度重新分组，组头显示数量；按客服分组时只显示有会话的客服与未分配

#### Scenario: 批量动作
- **WHEN** 主管勾选多条会话并执行批量改派/提醒/关闭
- **THEN** 系统 SHALL 逐条调用单条接口并逐条反馈成功或失败，v1 不做事务批量接口

### Requirement: 主管会话信息与动作
The supervisor case panel SHALL use the same request/basic-information/key-information structure as the agent workbench, and supervisor actions SHALL be limited to takeover, reassign and close.

#### Scenario: 主管查看案卷
- **WHEN** 主管打开一条会话
- **THEN** 右侧案卷 SHALL 显示诉求、基本信息（含接待客服）、关键信息；底部 SHALL 只有接管、改派、关闭三个动作

### Requirement: AI 接管中态
When a conversation is in ai handling mode, the agent workbench SHALL hide the composer and show an AI-holding card; in waiting_human it SHALL show a waiting card. Both cards SHALL carry a breathing dot, and the chat pane SHALL NOT carry a glow.

#### Scenario: AI 接待中
- **WHEN** 客服打开一条 handling_mode=ai 的会话
- **THEN** 输入框 SHALL 不显示，原位置显示「AI 接管中」卡片与「人工接管」按钮，卡片有呼吸点

#### Scenario: 待接管
- **WHEN** 客服打开一条 waiting_human 的会话
- **THEN** 输入框 SHALL 不显示，原位置显示「待接管」卡片与「人工接管」按钮

#### Scenario: 人工接管后
- **WHEN** 客服点击人工接管
- **THEN** 会话 SHALL 进入 human 状态，AI 停发，输入框 SHALL 恢复

### Requirement: 会话历史
The agent and supervisor workbenches SHALL provide a history view for closed conversations, with date and keyword filtering, read-only chat and ticket context, and no takeover/reassign/close actions.

#### Scenario: 查看历史
- **WHEN** 客服或主管切换到历史视图
- **THEN** 左侧 SHALL 显示已关闭会话与关闭原因/时间，点开为只读聊天与工单上下文

#### Scenario: 历史只读
- **WHEN** 用户查看历史会话
- **THEN** 系统 SHALL NOT 显示接管、改派或关闭动作

### Requirement: 主管排版
The supervisor workbench SHALL provide a top layout control for density, font size, three/two/focus column layouts, and showing or hiding the right context panel, and SHALL persist the preference locally only.

#### Scenario: 调整排版
- **WHEN** 主管打开「排版」并选择密度、字号或布局
- **THEN** 工作台 SHALL 立即应用，刷新后 SHALL 保持该偏好；偏好 SHALL NOT 写入业务数据库

### Requirement: 会话分类与会话编号
The workbench SHALL group conversations by handling category and SHALL display a conversation number on every list row and in the conversation detail. Global search is out of scope for this change; the rail SHALL keep a local filter and SHALL NOT render a global search input.

#### Scenario: 会话分类
- **WHEN** 客服查看列表
- **THEN** 会话 SHALL 按「待接管 / AI 接待 / 人工接待 / 历史」分段；主管台 SHALL 按「待接管 / 超时 / 未分配 / 历史」分段

#### Scenario: 会话编号
- **WHEN** 列表展示任意会话
- **THEN** 每行 SHALL 显示 `conversation_no`（如 C-1043），详情页同样显示

### Requirement: 工作台状态与恢复
The workbench SHALL specify loading, empty and error behavior for the conversation list, chat pane, case panel and supervisor modules, and SHALL recover from polling and send failures without losing user input.

#### Scenario: 空列表
- **WHEN** 某分段没有会话
- **THEN** 列表 SHALL 显示一句「暂无…」，不显示引导长文或插画

#### Scenario: 案卷空态
- **WHEN** 会话没有订单或没有工单
- **THEN** 基本信息 SHALL 显示「未关联订单」，关键信息 SHALL 显示「暂无工单」，不隐藏整个案卷

#### Scenario: 轮询失败
- **WHEN** 连续 3 次轮询失败
- **THEN** 工作台 SHALL 显示「连接中断，正在重试」状态条并保留上次数据，恢复后自动消失

#### Scenario: 发送失败
- **WHEN** 人工消息发送失败
- **THEN** 消息气泡下 SHALL 显示「发送失败 · 重试」，输入内容 SHALL 保留

#### Scenario: 接管冲突
- **WHEN** 客服接管时会话已被他人接管
- **THEN** 系统 SHALL 返回 409，工作台 SHALL 提示「已被 X 接管」并刷新详情

### Requirement: 键盘与可访问性
The workbench SHALL support keyboard navigation, visible focus, screen-reader announcements for incoming messages, and reduced-motion behavior.

#### Scenario: 键盘
- **WHEN** 用户只用键盘
- **THEN** 列表 SHALL 支持 ↑/↓ 与 Enter，Sender SHALL 支持 Enter 发送、Shift+Enter 换行，Drawer SHALL 困住焦点并可用 Esc 关闭

#### Scenario: 读屏
- **WHEN** 轮询到新消息或连接状态变化
- **THEN** 消息列表 SHALL 通过 aria-live 播报，状态条 SHALL 使用 role=status

#### Scenario: 减少动效
- **WHEN** 系统开启 prefers-reduced-motion
- **THEN** AI/待接管卡的呼吸点 SHALL 停用，保留静态描边
