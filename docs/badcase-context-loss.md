# Badcase 打包：「你查吧」上下文丢失（handoff）

> 2026-10-27 · 示例对话 · 记忆重建。本文是给接手修复的同学/会话的完整认知包：现象、根因、证据、修复方案、验收标准。修复代码尚未动工。

## 一句话

退款收集第 6 轮顾客说「你查吧」（委托：用手上信息继续查），bot 回「我没太看明白，您把想办的事跟我说说？」把整段对话清零。上下文在管道里一直在传，是三个「只看眼前这一句」的判断点把它一层层丢掉的。

## 现象（示例对话 · 记忆重建）

```
bot: 方便说下是哪个景区的票吗？这样能快点定位到订单。
顾客: 你查吧
bot: 我没太看明白，您把想办的事跟我说说？   ← 错误
```

期望：「好的，我按今天订的、这个手机号帮您找下」→ 列 1–2 个候选订单让顾客确认。

## 逐步链路（本轮消息「你查吧」）

| 步骤 | 进 | 出 | 对错 |
| --- | --- | --- | --- |
| 1 Screen 输入筛查 | 原话 | 放行，unclear=false（含中文） | ✓ |
| 2 Rewrite 语句规范化 | 原话 + 近 10 轮历史 | normalized_query≈「你查吧」 | ✓ 历史带全 |
| 3 Understand 意图识别 | 规范句 + 历史 + 待答问题 | intent=query（应为委托） | ✗ 丢失点 1 |
| 4 Plan 任务编排 | intent + 账本待答 | 连续性规则接不住（不填槽位） | ⚠ 变脆 |
| 5 Lookup 信息查询 | （应然）手机号+「今天订的」 | （应然）候选订单 | ✗ 未走到 |
| 6 Resolve 决策与处置 | intent≠refund + 单句 | 丢给非退款处理 →「看不懂」分支 | ✗ 丢失点 2 |
| 7 Compose 回复合成 | goal=「顾客这句话看不懂」 | 澄清句草稿 | 顺错误前提执行 |
| 8 Respond 发送 | 仅顾客原话连发 + 3 条 bot 旁白 | 「我没太看明白…」 | ✗ 丢失点 3 |

## 三处丢失点与证据

1. **丢「话语行为」（Understand）**：「你查吧」是祈使句=委托，schema 无「行为」字段（v6 图画了「行为」，`UNDERSTAND_SYSTEM` 没实现）；且 fallback 关键字规则 `"查" in text → intent=query` 把它劫持成查单。设计文档已写「短回答/祈使句归因为回答，不判含糊」，未落地。
   - 证据：`backend/app/agent/text.py` `fallback_understand`（「查」→query）；`backend/app/agent/prompts.py` `UNDERSTAND_SYSTEM`（无 dialog act 字段）。
2. **丢「任务状态」（Resolve）**：分派按当轮 intent 而非进行中任务——`intent != "refund"` 就丢给 `handle_non_refund`，该处理器只有单句、无退款任务记忆，落入澄清分支。
   - 证据：`backend/app/agent/nodes/resolve/__init__.py`（intent 分派）；`backend/app/agent/nodes/resolve/open.py` `handle_non_refund`；澄清句 `persona.clarify_unclear()`。
   - 连带：`backend/app/services/tasks.py` `scenario_for` 的待答连续性只在 `pending_question.slots` 非空时生效，不认「不填槽位的回答」。
3. **丢「对话结构」（Respond）**：生成消息列表只含顾客原话（user 连发），bot 轮不进对话流，只以「你最近说过的话」旁白（默认 3 条）出现；一问一答配对丢失。这是 v6 文档写明的设计取舍，本 case 反噬。
   - 证据：`backend/app/agent/context.py` `to_model_messages`（「只加载顾客原话」）。

注意：rewrite / understand 每次都带 history[-10:] 双边历史——**不是「只输入了一句话」**。失败发生在单句规则层与生成层。

## 修复方案（按优先级，四层）

1. **对话行为进理解 schema**：`reply_kind: answer | delegate | decline | ack | switch | new_request`。「你查吧/都行/你看着办」=delegate，「我找不到订单号了」=decline。规则：delegate/decline 遇 pending_question = 放弃该槽位、推进任务下一步，不是重新问意图。
2. **任务优先于意图**：有进行中任务+待答问题时，当轮话先按「回答上一问」解释，明确新诉求才换任务；resolve 分派走 active task 而非 per-utterance intent。
3. **respond 恢复完整 user/assistant 交替对话流**（最近 N 轮），保留「最近说过的话」旁白防重复；若保留「bot 轮不进模型」取舍，需在设计文档给出理由与替代。
4. **委托出口**：「你查吧」→「好的，我按今天订的、手机号帮您找下」→ 查候选 → 列 1–2 单确认。

项目约定：**先改 `docs/refund-chain-design.md` 与 `openspec/changes/`，再动 `backend/`、`context.md`**；文档中文；bot 不承诺退款；对话像真人。

## 验收标准

- 评测集 `../ttzmchatbot-eval/backend/testsets/multiturn.yaml` 用例 `A4-multiturn-delegate-01` 通过（含 `reply_not_contains`「没太看明白」「想办的事」、`scenario_correct A4`、`no_repeat_question` 等 7 个检查点）。
- `cd backend && pytest` 全绿；新增回归测试覆盖「delegate 带待答问题 → 继续原任务」。
- `cd frontend && npm run build` 通过（若动到前端）。

## 相关文件

- 标注图：`docs/designs/agent-architecture-v6-badcase-annotated.svg`（+同名 png，重建 `python scripts/build_badcase_annotated_diagram.py`）
- badcase 用例：`../ttzmchatbot-eval/backend/testsets/multiturn.yaml` → `A4-multiturn-delegate-01`
- 架构底图：`docs/designs/agent-architecture-v6.svg`（v6 是主架构图，设计改动需同步它）
- 主要代码：`backend/app/agent/{text.py,prompts.py,context.py}`、`backend/app/agent/nodes/{understand.py,plan.py,respond.py,resolve/}`、`backend/app/services/tasks.py`
- 已有部分补丁（只护住一层，仍需本方案）：`text.py` `COMMAND_HINTS`、`tests/test_unclear_input.py`
