# Observe 拆分与信号评审方案（设计稿）

- 版本：v0.1（2026-11-14，待评审）
- 状态：方案已与需求方对齐方向，本文是完整落地设计；实现前如需走 OpenSpec，再补 change。
- 参照：LangSmith Observability（全量 trace）与 Annotation Queues（指派制人工评审）分离的模式。
  - https://docs.langchain.com/langsmith/annotation-queues
  - https://docs.langchain.com/langsmith/annotation-queues-sdk

## 一、背景与问题

现有 Observe 页（`/admin/ops`）把两件事混在一页：

1. **观察**：会话回溯（消息流、trace、工具调用、快照）；
2. **标注**：评分项打分、评审备注、参考答案、存为用例。

且队列把所有非 `EVAL-` 会话默认算「待标注」，出现「44 条会话、43 条待标注」的观感——人工评审等于全量过一遍，不可扩展，也稀释注意力。

结论：**采集层保持全量不动，评审层改为入队制**。采集丢了就找不回来；评审只看被信号、人工或抽样挑出来的子集。

## 二、目标 / 非目标

**目标**

- Observe 收敛为「观察」：信号统计 + 全量会话流 + 回溯 + 入队动作；
- 新增「评审台」：评审队列 + 标注工作台 + 存为用例；
- 信号规则可配置（新配置页），规则读库、回落代码默认值；
- 评审三出口：快速通过 / 完整评审 / 忽略（带原因、可恢复、误报留痕）。

**非目标（v1 不做）**

- 多人认领与预留锁（LangSmith reservation）——当前单评审者，状态机不设 claimed；
- Pairwise 对比评审；
- 复杂 NLP：重复追问、不满识别只用关键词/计数/状态等确定性规则；
- 自动调阈值：误报统计只展示，不自动改规则；
- 向量检索 / 相似度模型。

## 三、信息架构与路由

导航（`frontend/src/admin/nav.ts`）：

- 评测体系组（5 项）：Dataset、Studio、Evaluator、**Observe**（`/admin/observe`）、**Review**（`/admin/review`，新增）；
- 配置组（3 项）：LLM 节点、资源与工具、**信号规则**（`/admin/config/signal-rules`，新增）。

路由（`frontend/src/App.tsx`）：

| 路径 | 页面 | 说明 |
|---|---|---|
| `/admin/observe` | Observe 观察页 | 由 `/admin/ops` 改名 |
| `/admin/review` | Review 评审台 | 新增 |
| `/admin/config/signal-rules` | 信号规则配置页 | 新增 |
| `/admin/ops` | 重定向 → `/admin/observe` | 保留 query（含 `?session=` 深链） |

改名理由：`ops` 语义已不准确；项目有重定向先例（`/admin/run-config`、`/admin/release`）。`ExampleCard` 里的来源会话深链 `/admin/ops?session=` 同步改为 `/admin/observe?session=`。

## 四、页面职责

### Observe · 观察页

回答「线上发生了什么、哪些会话可疑」：

- 顶部信号统计卡：各信号今日/累计命中数、入队数、误报数；旁放「信号规则 →」入口链接；
- 会话流：全量会话按时间倒序，每行带信号标签；筛选：全部 / 有信号 / 无信号 / 转人工 / 已标注；
- 点开单条：回溯视图（消息流 + 每轮 trace + 节点耗时 + 工具调用 + 快照），动作只有「加入评审」「忽略信号」；
- **不再有**评分项、参考答案、保存标注。非队列会话要标 = 手动加入评审后在评审台标（对应 LangSmith 的手动入队）。

### Review · 评审台

回答「这条答得对不对、该怎么改」：

- 左栏评审队列：待处理 / 已评审 / 已忽略三个页签；每行显示来源（哪个信号 / 手动 / 抽样）与信号标签；
- 右栏工作区：回溯视图（复用组件）+ 评审面板（评分项、评审备注、参考答案、保存标注）+「存为用例」；
- 评分项（rubric）的增删改入口随标注搬进评审台；
- 存为用例流程原样保留（`createEvalExample`，source=线上 Run，成功后跳 `/admin/evalset?example=`）。

### 信号规则 · 配置页

- 规则列表：key、名称、说明、启用开关、参数（阈值/词表/比例）、最后修改人与时间；
- 不满词表支持增删改；抽样比例在此调整；
- 写操作限 supervisor；每条规则可独立启停。

## 五、数据模型

现有表（`chat_sessions`、`conversation_messages`、`agent_traces`、`session_annotations`、`eval_rubrics`）结构不动。新增：

```sql
-- chat_sessions 加一列
ALTER TABLE chat_sessions ADD COLUMN signal_keys TEXT;  -- JSON 数组，如 ["handoff","sample"]

CREATE TABLE session_reviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL UNIQUE,          -- 引用 chat_sessions.id
  status TEXT NOT NULL DEFAULT 'pending',   -- pending | done | dismissed
  source TEXT NOT NULL,                     -- signal | manual | sample
  signal_keys TEXT,                         -- JSON，入队时命中的信号快照
  dismiss_reason TEXT,                      -- false_positive | invalid_session | duplicate | other
  dismiss_note TEXT,
  completed_by TEXT,
  completed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE signal_rules (
  key TEXT PRIMARY KEY,                     -- handoff | tool_error | repeat_question | ticket_rejected | negative_feedback | sample
  name_zh TEXT NOT NULL,
  description TEXT,
  enabled INTEGER NOT NULL DEFAULT 1,
  params TEXT,                              -- JSON：threshold / keywords / ratio
  sort_order INTEGER NOT NULL DEFAULT 0,
  updated_by TEXT,
  updated_at TEXT
);
```

`signal_rules` 默认行由服务启动 seed 补齐（同 `eval_rubrics` 默认值模式）；信号评估读库，取不到回落代码常量。

## 六、信号规则 v1

| key | 名称 | 判定逻辑 | 参数 |
|---|---|---|---|
| `handoff` | 转人工 | 会话处理模式为转人工（复用现有 waiting_human 口径） | — |
| `tool_error` | 工具异常 | 任意一轮工具调用报错 / 超时 / 空返回 | — |
| `repeat_question` | 重复追问 | 顾客对同一问题的发言次数 ≥ 阈值（同意图或关键词重合） | `threshold: 2` |
| `ticket_rejected` | 工单异常 | 会话关联工单被驳回 / 异常关闭 | — |
| `negative_feedback` | 顾客不满 | 顾客消息命中不满词表 | `keywords: [投诉, 要投诉, 骗子, 垃圾, 态度差, 12315, …]` |
| `sample` | 抽样兜底 | 未命中上述启用信号，且 `hash(session_id) % 100 < ratio` | `ratio: 5` |

- **评估时机**：每轮 agent trace 落库后、工单状态变更后，重算该会话 `signal_keys`（幂等覆盖）；
- **入队**：命中任一启用信号（或抽样命中）且无 review 记录 → 插入 `session_reviews(pending)`，`signal_keys` 存当时快照；
- 抽样用确定性哈希，重跑结果稳定；
- `EVAL-` 前缀会话跳过信号评估与入队（沿用现有前缀过滤口径）；
- 关键词表只在 `signal_rules.params` 与本文出现，不散落硬编码。

## 七、评审队列状态机

```
pending ──提交评审──▶ done          （快速通过：只判通过；完整评审：细项+备注+参考答案）
   │
   └──忽略（原因+备注）──▶ dismissed ──恢复──▶ pending
```

- 「提交评审」= 保存标注（现有 annotations 接口）+ 队列项置 done；
- 「快速通过」是正式出口：只点通过、不填细项，保证覆盖数据不丢；
- 「忽略」必须选原因：`false_positive`（信号误报）/ `invalid_session`（无效会话）/ `duplicate`（重复）/ `other` + 备注；
- 已忽略条目在「已忽略」页签可见、可恢复；dismissed 且原因为误报的记录进信号误报统计；
- 标注本身仍追加式（`session_annotations` 不变），done 后可继续补标。

## 八、API（前缀 `/api/observe`，标注与 rubric 接口不变）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/observe/sessions` | 会话流；响应增加 `signal_keys`；筛选增加 `signal` |
| GET | `/api/observe/sessions/{id}` | 回溯详情，不变 |
| POST | `/api/observe/sessions/{id}/annotations` | 标注，不变 |
| GET/POST/PATCH | `/api/observe/rubrics…` | 评分项，不变 |
| GET | `/api/observe/queue?status=&source=` | 评审队列（联会话摘要与信号标签） |
| POST | `/api/observe/queue/{session_id}` | 手动入队（source=manual） |
| PATCH | `/api/observe/queue/{session_id}` | 状态流转：`complete` / `dismiss` / `restore` |
| GET | `/api/observe/signals/stats` | 各信号命中数、入队数、误报数 |
| GET | `/api/observe/signals/rules` | 规则列表 |
| PUT | `/api/observe/signals/rules/{key}` | 更新单条规则（启停、参数、词表），限 supervisor |

权限沿用：读与标注 agent + supervisor；队列流转 agent + supervisor；规则写仅 supervisor；customer 不可访问。

## 九、前端结构

```
frontend/src/admin/
  pages/Observe.tsx          观察页（由 Ops.tsx 拆出队列浏览与回溯）
  pages/Review.tsx           评审台（标注面板、评分项管理、存为用例搬入）
  pages/SignalRules.tsx      信号规则配置页
  components/SessionTrace.tsx  消息流 + trace + 快照展示，两页复用
```

拆分策略：先抽 `SessionTrace` 组件（不改行为），再拆页面，分两步提交，降低大改风险。

## 十、迁移与兼容

- `/admin/ops` → `/admin/observe` 重定向，query 原样保留；
- `ExampleCard` 深链改 `/admin/observe?session=`；
- 存量会话无 `signal_keys`：提供一次性补算（启动时或脚本），只对无标记会话跑一遍规则；
- 旧「待标注 / 已标注 / 有问题」筛选语义：观察页保留「已标注」（按 annotations 是否存在）与「转人工」筛选；「待标注 / 有问题」由评审队列状态替代，不再出现在观察页；
- 已有 `session_annotations` 数据不动，评审台直接可见。

## 十一、测试要点

- 信号规则单测：每条规则命中/不命中；`repeat_question` 阈值边界；`negative_feedback` 词表逐词；`sample` 确定性（同 id 同结果、比例正确）；
- 队列状态机：pending→done、pending→dismissed→restore、重复入队幂等、`EVAL-` 不入队；
- API 权限：customer 403；规则写仅 supervisor；
- 路由：`/admin/ops` 重定向带 query；
- 前端 `npm run build` + TypeScript 检查；后端 pytest。

## 十二、文档同步

- 改写 `docs/observe.md`：观察 + 信号 + 入队口径；
- 新增 `docs/review.md`：评审台（队列状态机、评审三出口、存为用例）；
- `docs/后台信息架构-v2.md` 记版本（v2.10）；
- `context.md` 加词条：信号、评审队列、误报。

## 十三、实施顺序

1. **数据层 + 规则引擎**：两张新表 + `signal_keys` 列 + 信号评估与入队逻辑 + 一次性补算 + seed 预置信号样例会话；
2. **信号规则配置页 + API**：规则 CRUD、词表编辑、启停、统计展示；
3. **Review 评审台**：标注面板从 Ops 搬入、接队列接口、三出口状态机、存为用例；
4. **Observe 观察页**：信号统计 + 会话流 + 入队动作；路由改名与重定向、深链修正；
5. **文档同步 + 测试补齐**。

## 十四、风险与取舍

- 信号规则必有漏报（看不出「看起来正常」的坏会话）→ 抽样兜底 + 全量会话流可查 + 手动入队补救；
- `repeat_question` 的「同一问题」用确定性规则近似，可能误报 → 误报统计暴露问题，人工调阈值；
- 一次性补算在大库上偏慢 → 只在启动/脚本时跑一次，且仅处理无标记会话；
- Ops.tsx 拆分涉及 1500 行文件 → 组件抽取与页面拆分分步提交。

## 十五、已定默认值

- 评审页面中文名：**评审台**（Review）；
- 路由改为 `/admin/observe` 与 `/admin/review`，`/admin/ops` 重定向；
- 抽样比例默认 **5%**（规则页可调）；
- 忽略原因四类：误报 / 无效会话 / 重复 / 其他。
