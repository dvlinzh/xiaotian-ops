# Observe：线上会话回溯与人工标注

- 版本：v1.1（2026-11-11 补评测会话过滤说明；v1 于 2026-11-09 实现）
- 位置：后端 `backend/app/api/observe.py`，接口前缀 `/api/observe`；前端 `frontend/src/admin/pages/Ops.tsx`，页面路径 `/admin/ops`
- 归属：管理后台「评测体系 → Observe」。客服工作台负责「把工单办完」，Observe 负责「回头看这一轮 bot 答得对不对」。

## 一句话

Observe 把线上真实会话连同 bot 每轮的运行轨迹摊开，人工给这一轮打通过 / 不通过，并写下「应该怎么答」，作为下一步改进的判据。

## 数据来源

不另建采集通道，直接读已有表：

| 表 | 用途 |
|---|---|
| `chat_sessions` | 会话主记录：编号、摘要、意图、处理模式、最后一条消息时间 |
| `conversation_messages` | 顾客 / Bot / 客服三方消息原文 |
| `agent_traces` | Bot 每轮的回复、耗时、token、模型、提示词版本 |
| `agent_traces.reply_meta.debug` | 该轮的节点耗时、模型调用、快照、事件（仅新版本 trace 有） |
| `session_annotations` | 人工标注：各评分项取值 + 批注 + 参考答案 |
| `eval_rubrics` | 评分项定义，可随时增删改 |

## 评测会话（EVAL-）不进入 Observe

单条测试会用 `EVAL-` 前缀的评测会话执行真实 agent，跑完保留该会话、工单、trace 与事件（不再清理）。Observe 的会话队列与统计按前缀排除这些会话，不依赖 `handling_mode=closed`：

- 会话队列（`_session_rows`）、消息与 token 统计（`_message_stats`）都不含 `EVAL-` 会话；
- 会话列表、工单列表与计数、自动分配、客服负载与数据看板同样按前缀排除（见 `docs/后台信息架构-v2.md` 评测一节）；
- 评测运行的过程看「评测集 → 单次测试」结果区里的每轮 trace，不在 Observe 里找；排查时仍可直接查库里的 `EVAL-` 会话。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/observe/sessions` | 会话队列。`status` 取 `pending`（未标注）/ `annotated`（已标注）/ `failed`（已标注且正确性不通过）/ `waiting_human`（转人工）；`limit` 默认 50。返回里 `counts` 是全量计数，不受筛选影响 |
| GET | `/api/observe/sessions/{session_id}` | 单个会话：消息流（工具调用混在它产出的那条 Bot 消息之前）、每轮 trace、历史标注 |
| POST | `/api/observe/sessions/{session_id}/annotations` | 写一次标注：`scores`（评分项取值）+ `note`（批注）+ `reference`（应该怎么答） |
| GET | `/api/observe/rubrics` | 评分项列表。表为空时自动写入默认两条 |
| POST | `/api/observe/rubrics` | 新建评分项，`key` 唯一 |
| PATCH | `/api/observe/rubrics/{key}` | 改评分项，`options` 整份覆盖 |

标注是追加式的：改一次就多一条记录，列表里以最新一条为准，详情里能看到全部历史。

## 口径

- **评分项（rubric）**：一条会话评几项，每项有若干选项，每个选项带一个语气标记（`ok` / `bad` / `muted`）。默认两项：`correctness`（正确性，通过 / 不通过）、`risk_handling`（风险处理，已识别并妥善处理 / 未识别风险 / 本轮无风险）。
- **判定**：只两态，通过 / 不通过。「不通过」取正确性评分项里语气为 `bad` 的那个选项（默认是 `fail`）；运营改了这一档的取值，队列的「有问题」筛选与计数仍按它走，前端显示的也是同一口径。
- **参考答案（reference）**：写「这一条应该怎么答」，只作为人看的判据，不参与自动判定。
- 标注可以先只判通过 / 不通过，细项与批注回头再补。

## 权限

客服（`agent`）与主管（`supervisor`）可读可标；顾客（`customer`）不可访问。

## 已知限制

- 列表接口一次性把全部会话、轨迹、标注查出来在内存里聚合，`limit` 只是最后截断；真实线上数据量大时会变慢，也没有翻页。`limit` 传 0 或负数等于不限制（返回全部）。
- 老会话没有 `reply_meta.debug`，这类 trace 的节点耗时、模型调用、快照是空的，只有回复原文和工具调用。
- 标注只存在本项目库里，尚未回流成评测用例；评测 v1 的原因归类码（`class`）与按 `feedback_key` 聚合的通过率也还没接到人工标注上（见 `docs/eval-scoring-standard.md` v1.3）。
- 评分项的 `required` 字段目前只做展示，不强制必填。
- 评分项默认两条由服务启动后的第一次读写补上；新库上第一次标注会自动补默认值，不会报错。
