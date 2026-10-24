# Proposal: 客服/主管工作台改为 AI 协作台

## Why

当前工作台只有「左工单队列 + 右工单详情」，没有聊天窗口。顾客与 AI 的对话发生在顾客页，客服看不到，也无法接管；工单虽然自动分配，但分配发生在建单之后，AI 接待阶段没有归属人。主管只能看工单表，看不到实时会话、谁在接管、谁超时。用户已从三版视觉原型中选定 B 方案（对话优先 + 会话信息 + 主管实时墙），并把设计写入 `docs/designs/workbench-ai-first-redesign.md`。

## What Changes

- **会话从第一句就有主人**：顾客首条消息时按在线客服负载分配 owner；没有在线客服时 owner 为空，AI 继续接待，主管可见并改派。
- **四种接待状态**：`ai` / `waiting_human` / `human` / `closed`；支持客服接管、交还 AI，主管接管与改派。
- **客服工作台改为 B 布局**：左侧会话栏、中间聊天与 ThoughtChain/Sources、右侧通用案卷（诉求 → 基本信息 → 关键信息 → 展开项）；工单详情放进右侧 Drawer；中栏与右栏共用一个白色渐隐顶栏。
- **主管模块化工作台**：与客服同一套外壳，模块切换在左栏（实时会话 / 异常队列 / 客服负载 / 工单）；左栏支持「分组：状态 / 客服」，按客服分组时只显示有会话的客服与未分配，每行写明跟单客服；右侧同一案卷，底部接管、改派、关闭。
- **顾客端人工模式**：`human` 状态下 bot 不再回复；顾客页每 2 秒拉取增量消息，显示「人工接待中」；客服消息通过新接口发送并落库。
- **新数据与审计**：ChatSession 增加 owner/状态/intent/request_summary/progress_summary/时间/未读字段；新增 ConversationEvent 表；消息 role 扩展 `agent`。
- **组件库**：工作台只引入 antd 5 的 Drawer/Tooltip/message，聊天、列表与案卷自定义；顾客聊天、登录、设置保持现状。
- **元素风格**：工作台改为 ChatGPT 式纸面（纸白画布、纯白内容面、胶囊控件、单一浅蓝强调、共享顶栏白色渐隐）；三项核验不在界面展示。
- **BREAKING**：`/workbench` 的界面结构从「队列 + 工单详情」替换为「会话 + 聊天 + 案卷」，客服操作路径改变；API 只做向后兼容新增。

## Capabilities

### New Capabilities

- `conversation-handling`: AI 与人工之间的会话归属、接待状态、接管/交还/改派、人工消息与审计。

### Modified Capabilities

- `refund-workbench`: 工作台改为左栏 + 共享顶栏 + 聊天 + 通用案卷；主管支持按客服分组；工单详情改为抽屉。
- `refund-intake`: 新增人工接待模式下的顾客端轮询与 bot 停发；AI 转人工时写入待接管状态。
- `refund-ticket`: 会话 owner 与工单 assignee 同步；接管/交还/改派写会话与工单审计。

## Impact

- 前端：`frontend/src/pages/Workbench.tsx`、新增会话/聊天/案卷/共享顶栏/主管分组组件；`package.json` 新增 `antd@^5`（仅基础组件）；`styles.css` 增加工作台主题与作用域隔离。
- 后端：`models.py`（ChatSession 扩展、ConversationEvent、ConversationMessage.role）、`services/tickets.py`（owner 同步/assign preferred）、`api/conversations.py`（新）、`api/chat.py`（human 模式）、迁移脚本。
- 数据库：SQLite 加列/新表；旧会话可读。
- 顾客端：`CustomerChat.tsx` 增加 2 秒轮询与人工状态提示。
- 测试：后端 pytest 新增会话状态/权限/审计；前端 build；双窗口联调。
- 文档：`docs/designs/workbench-ai-first-redesign.md`、`docs/refund-chain-design.md` 工作台章节、`context.md` 术语、ADR（若确认 antd 版本）。
