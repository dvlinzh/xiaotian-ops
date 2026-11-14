# Observe：线上会话观察与信号入队

- 版本：v2.0（2026-11-14 拆分观察与评审；v1.1 补评测会话过滤；v1 于 2026-11-09 实现）
- 位置：后端 `backend/app/api/observe.py`，接口前缀 `/api/observe`；前端 `frontend/src/admin/pages/Observe.tsx`，页面路径 `/admin/observe`（旧地址 `/admin/ops` 重定向过来并保留 query）。
- 归属：管理后台「评测体系 → Observe」。人工评审在隔壁「Review · 评审台」（`/admin/review`，见 `docs/review.md`）。

## 一句话

Observe 把线上真实会话连同 bot 每轮的运行轨迹摊开，按信号规则标记可疑会话并送入评审队列；本页负责「看」，评审台负责「评」。

## 分层口径（对齐 LangSmith）

- **采集层全量**：所有非 `EVAL-` 会话与 trace 照旧全量落库，不做「只采有信号的」——信号会漏，事后要查的数据不能没有。
- **评审层入队制**：会话命中信号、被人手动加入、或被抽样兜底命中时，才进入评审队列（`session_reviews`）。队列是挑出来的子集，不再把全部会话默认算「待标注」。

## 数据来源

| 表 | 用途 |
|---|---|
| `chat_sessions` | 会话主记录 + 命中信号 `signal_keys`（JSON 数组；NULL=未评估，[]=评估过无信号） |
| `conversation_messages` | 顾客 / Bot / 客服三方消息原文 |
| `agent_traces` | Bot 每轮的回复、耗时、token、模型、提示词版本 |
| `agent_traces.reply_meta.debug` | 该轮的节点耗时、模型调用、快照、事件（仅新版本 trace 有） |
| `session_reviews` | 评审队列：状态（pending/done/dismissed）、来源（signal/manual/sample）、信号快照、忽略原因 |
| `signal_rules` | 信号规则（启停 + 参数 + 词表），读库回落代码默认值 |
| `session_annotations` | 人工标注（在评审台写入） |
| `eval_rubrics` | 评分项定义 |

## 信号规则（内置六条，可在「配置 · 信号规则」页调整）

| key | 名称 | 判定 | 参数 |
|---|---|---|---|
| `handoff` | 转人工 | 会话进入转人工等待 | — |
| `tool_error` | 工具异常 | 任意一轮工具调用报错 / 超时 / 空返回 | — |
| `repeat_question` | 重复追问 | 顾客同一问题发言次数达阈值（消息归一化后计数） | `threshold: 2` |
| `ticket_rejected` | 工单驳回 | 会话关联工单被客服驳回 | — |
| `negative_feedback` | 顾客不满 | 顾客消息命中不满词表 | `keywords: [投诉, 要投诉, 骗子, 垃圾, 态度差, 差评, 忽悠, 坑人, 12315]` |
| `sample` | 抽样兜底 | 未命中信号时按确定性哈希比例入队（md5，重跑不变） | `ratio: 5` |

- 评估时机：每轮 trace 落库后、工单状态变更后重算该会话（幂等）；规则被修改后全量重算一次（改阈值/启停立即生效）。
- `EVAL-` 前缀评测会话不参与信号评估与入队（沿用前缀过滤口径）。
- 抽样只在没命中任何其他信号时兜底；命中即来源 `signal`，纯抽样来源 `sample`。

## 页面

- **左栏 · 会话大列表**：全部线上会话按最后消息时间倒序，每条带信号标签（转人工 / 工具异常 / 重复追问 / 工单驳回 / 顾客不满；抽样不入标签）与「转人工 / 已标注」标记。
- **右栏 · 观察窗**：选中会话的回溯（消息流、工具调用、每轮 trace 的节点耗时 / 快照 / 模型调用 / 事件），与评审台共用 `SessionTrace` 组件。
- **动作**：只有「加入评审」（手动入队）。标注面板与「存为用例」在评审台；信号统计（命中 / 入队 / 误报）在「配置 · 信号规则」页。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/observe/sessions` | 会话流；`signal` 可按信号筛选（`none`=无信号）；行内带 `signal_keys` |
| GET | `/api/observe/sessions/{session_id}` | 单会话：消息流、每轮 trace、历史标注 |
| GET | `/api/observe/queue` | 评审队列；`status` / `source` / `signal` 筛选，`counts` 全量计数 |
| POST | `/api/observe/queue/{session_id}` | 手动入队（已在队列则不重复创建） |
| PATCH | `/api/observe/queue/{session_id}` | 状态流转：`complete` / `dismiss`（必选原因）/ `restore` |
| GET | `/api/observe/signals/stats` | 各信号命中数、入队数、误报数 |
| GET | `/api/observe/signals/rules` | 信号规则列表（表空自动补默认六条） |
| PUT | `/api/observe/signals/rules/{key}` | 改规则（启停 / 参数 / 词表），仅主管；改完全量重算 |
| POST | `/api/observe/signals/backfill` | 存量会话一次性补算信号，仅主管 |
| GET/POST/PATCH | `/api/observe/rubrics…` | 评分项管理（评审台使用） |
| POST | `/api/observe/sessions/{session_id}/annotations` | 写人工标注（评审台使用） |

## 口径

- **信号**：一条会话可命中多个信号；`signal_keys` 只反映当前规则下的命中集合，规则变了会重算。
- **入队快照**：队列记录保存入队时的信号集合（`signal_keys`），误报统计按它归因；后续信号消失不删队列记录。
- **误报**：忽略原因选 `false_positive` 时，按信号快照计入每个命中信号的误报数——这是调阈值与词表的依据。

## 权限

客服（`agent`）与主管（`supervisor`）可读、可入队、可流转队列；信号规则与补算仅主管；顾客（`customer`）不可访问。

## 已知限制

- 列表接口一次性把全部会话、轨迹、标注查出来在内存里聚合，真实线上数据量大时会变慢（评测 demo 规模可接受）。
- 老会话没有 `reply_meta.debug`，工具异常信号探测不到（无事件可查）。
- `repeat_question` 用消息归一化后的完全一致计数近似「同一问题」，换说法的追问识别不到；误报/漏报靠统计与调参缓解。
- 信号重算在改规则时同步执行，会话量很大时会慢；demo 规模无感。
