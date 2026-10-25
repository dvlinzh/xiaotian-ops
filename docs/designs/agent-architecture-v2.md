# Agent 架构 v2：多任务、多订单、可审计

> 状态：已实现（2026-10-25）· 分支 `phase-3/scenario-design`
> **架构基准（2026-10-25 更新）**：以 [`agent-architecture-v6.png`](agent-architecture-v6.png)（源文件 `agent-architecture-v6.svg`）与交互草图 [`agent-architecture-sketch.html`](agent-architecture-sketch.html) 为准。本文描述 v2 已落地的任务账本、plan 节点、trace 与摘要；v6 在其上补充场景任务卡、任务处理循环与覆盖核对，详见 `openspec/changes/conversation-reply-policy/` 与 ADR-013、ADR-014。
> 依据：本轮 grilling 决策 + `backend/app/agent/graph.py` 现状
> 已落地任务账本、plan 节点、trace、摘要、A4 多订单；按用户决定暂不做场景扩张，A1/A2/A3/A5/P2/P3 保留为后续可选项；改写+理解合并、工作台 trace UI 仍可另行评估。

## 1. 现在是什么

七节点线性图（LangGraph `StateGraph`）：

```
screen → rewrite → understand → lookup → verify → resolve → respond
```

- 每条顾客消息跑一遍；节点内部用 early-return 跳过不适用的步骤。
- 会话状态存 `ChatSession.state`：一个 `flow`、一组 `slots`、一个 `mode`、一个 `pending`。
- 模型调用点只有三处：`rewrite`、`understand`、`respond`（开放表达）。
- 没有 conditional edges、没有 checkpointer、没有 tool-calling；LangGraph 只做管道编排。
- `respond` 有确定性回复就直接用；没有才调模型，模型失败回落模板。

## 2. 现在的问题

1. **单任务**：换话题会覆盖上一件事的 `flow` / `slots` / `mode`；模型只看最近 10 条消息。
2. **resolve 过大**：约 460 行，混了“办哪件事”和“怎么办”。
3. **没有审计**：rewrite 结果、场景、置信度、查了什么、回了什么没有落表。
4. **单订单**：`Ticket.order_id` 单值，多订单一起退没有位置。

## 3. 目标架构

八节点：

```
screen → rewrite → understand → plan → lookup → verify → resolve → respond
```

> 2026-10-25 起，Phase 1 在 `resolve` 与 `respond` 之间加入确定性 `coverage` 节点（核对本轮任务是否都有处置结果，缺失先回任务循环补一次，仍缺则转人工或安全说明），实际为九节点；`lookup/verify/resolve` 按场景卡分派。见 ADR-014 与 `openspec/changes/conversation-reply-policy/`。

新增 `plan`（排事）：

- 读任务账本，判断继续旧任务、切换新任务、排队或关闭。
- 按优先级排序：投诉/生气 > 退款/履约 > 改期 > 查订单 > 售前。
- 输出 `active_task`、`ordered_tasks`、`customer_notice`。
- 规则计算，不调模型；写 `agent_traces`。

节点职责：

| 节点 | 做什么 | 调模型 |
|---|---|---|
| screen | 词表安检，命中即拦 | 否 |
| rewrite | 口语规范化 + 语义筛查 | 是 |
| understand | 意图、场景、手机号/订单号、情绪 | 是 |
| plan | 任务账本、优先级、本轮先办哪件 | 否 |
| lookup | 查订单与产品规则；按场景扩展能力 | 否 |
| verify | 订单号、金额、产品规则快照三项核验 | 否 |
| resolve | 决定：追问、确认、建单、补料、转人工 | 否 |
| respond | 确定性话术优先；开放表达才调模型 | 是（开放表达） |

## 4. 数据与记忆

- **原话**：`conversation_messages`（已有），永远不删。
- **规范化的话 + 审计**：`agent_traces`，每轮一行：`message_id`、`normalized_query`、`rewrite_level`、`scenario`、`confidence`、`lookup_result`、`verify_result`、`reply`、`model`。它既是记忆，也是客服/主管查阅的审计表。
- **任务账本**：`conversation_tasks`，一行一个任务：`id`、`session_id`、`scenario`、`status`、`priority`、`slots`、`stage`、`created_at`、`updated_at`。
- **工单**：一个订单号一张工单；多订单 = 多张工单，`ticket.task_id` 指向任务；审批一张一张来。
- **摘要**：超过 10 条消息才写，之后每 5 条更新；任务一份 + 会话一份；摘要带消息 id 范围，可回到原话。

## 5. A4 场景卡（第一张）

```yaml
id: A4
family: aftersale
name: 退款申请
triggers: [退, 退款, 去不了, 不去了]
required_slots: [phone, order_nos]
lookup: [order, product_rule]
permission: L2
outcome: ticket_per_order
handoff: [rule_not_refundable, verification_failed, exception, complaint]
```

行为：

- 先收手机号 + 第一个订单号；问一次“还有其他订单要一起退吗？”
- 逐个查订单、逐个报价、逐个三项核验。
- 顾客确认一次，覆盖这一批；bot 回复每个订单一张工单号。
- 客服一张一张审批、退款、审计。

## 6. 已定

- 保留七节点骨架，加 `plan` 节点（八节点）。
- 场景注册表 + 场景卡；29 个场景全部登记，运行时先做 A4 / A3 / P2 / P3 / G1 / G2 / G5。
- P2/P3：产品标签 JSON + 产品链接 URL；P3 模板行程；先问 1–2 个问题再推荐。
- 评测机保持独立；产品加只读质量回执。
- 术语：没有“政策版本”，只有产品规则与规则快照。

## 7. 待办

- A1 / A2 场景卡。
- `plan` 节点与任务账本的实现顺序。
- 摘要的具体字段与生成方式。
- 评测用例：切换、打断、恢复、遗忘、多订单。
