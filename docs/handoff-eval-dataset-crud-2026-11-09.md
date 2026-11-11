# 交接文档：评测集（Dataset）页补齐增删改 + Observe 存为 Example

- 交接时间：2026-11-09 22:30
- 交接对象：下一个会话（继续实现）
- 关联产物：本次改动尚未写代码，以下是**已确认的实现方案**，照此落地即可
- 上游文档：`docs/eval-scoring-standard.md`（判分口径）、`docs/observe.md`（Observe 现状）、`openspec/changes/eval-langsmith-alignment/`（术语对齐规格）

---

## 零、动手前必须知道的两件事（最容易踩坑）

### 0.1 线上跑的不是主目录，是 worktree

当前 dev server（:5173）和后端（:8000）跑的是 **git worktree**：

```
C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot\.claude\worktrees\eval-dataset-handoff-69b333
分支：DvLin/eval-dataset-handoff-69b333
```

主目录 `本地宝客服chatbot`（分支 main）**落后很多**（它还在旧的「用例集 + Example/Run/Version」结构，没有 Split、没有 ExampleCard）。worktree 才是当前实现，已经包含：

- 表 `eval_datasets` / `eval_dataset_splits` / `eval_examples` / `eval_example_versions` / `eval_rubrics` / `session_annotations`
- 后端 `backend/app/api/eval_datasets.py`：13 个接口（含 dataset/split/example 的增删改、版本与回滚、tools 元数据）
- 前端 `frontend/src/admin/pages/EvalSet.tsx`（Dataset 页）+ `EvalSplits.tsx`（分组页）+ `ExampleCard.tsx`（用例详情，1151 行）
- 术语已对齐 LangSmith：Dataset（一份用例集）→ Split（内部命名子集）→ Example（一条用例）→ Run（跑一次）→ Evaluator（评分器）

**所以：所有改动都写在 worktree 里，不要改主目录。** 主目录那份 `docs/handoff-eval-system-next.md` 是上一轮的交接，已被本文取代。

### 0.2 当前数据形状（别照旧文档写）

- 只有 **1 个 Dataset**：`G-MAIN`（"客服评测集"），7 个 Split：退款 / 改期 / 售前推荐 / 订单与发票 / 不承诺不编造 / 拦截提示词注入 / 不误拦正常咨询；20 条 Example。
- Example 的归属是 **split_ids（多对多）**，不是「一个 case 属于一个子集」。
- 后端 `EvalExampleCreate` 目前只接受 `name/goal/split_ids/message/history/difficulty/risk/source/tags/creator`，**不接受 expected_output**——新建时后端写死空的期望结构（`eval_datasets.py:643-651`）。要支持「带期望新建」必须先扩展这个模型。
- `POST /api/eval/examples` 会把 dataset 硬取成**最早那一个**（`eval_datasets.py:615`），新建的用例实际都落在 G-MAIN。

---

## 一、用户明确提的四件事（本轮任务清单）

按用户原话拆：

| # | 原话 | 落点 |
| --- | --- | --- |
| 1 | 「Examples 列表项的**圆点去掉**」 | `EvalSet.tsx:223` 的 `<span className="evc-dot" …>` 整行删掉，同时改 `.evs-rail__item` 的 grid 列宽（现在是 `10px 52px 173px`，删掉首列后改为 `52px 173px`） |
| 2 | 「**Splits 页和 Examples 页都缺少删除、新增的功能**」 | 见 §2.1 / §2.2 |
| 3 | 「都缺少把 examples、splits **加入新 dataset** 的按钮，你觉得需要吗」 | 见 §3（我的结论：**暂时不需要**，理由在 §3） |
| 4 | 「补一个**从 observe 直接新增 example** 的按钮，要先展示每个字段填了什么，可以编辑，然后可以直接保存到 examples 里面」 | 见 §4（核心任务） |

另外用户在本轮之后又提了一条（同一批改动里）：

> 「metric 下拉里的**禁用工具 / 必用工具**和**能力约束**重复了」

见 §5。

---

## 二、补齐增删改

### 2.1 Examples 页（`EvalSet.tsx` 的 Examples tab）

现状：左栏只读列表 + 右侧 `ExampleCard` 详情。**没有新建、没有删除**。
后端已就绪：`POST /api/eval/examples`、`DELETE /api/eval/examples/{id}`、`GET/POST/PATCH/DELETE /api/eval/splits/*` 都有。

要做的：

1. **新建 Example**：左栏顶部工具区加「＋ 新建」按钮 → 弹层填：名称、目标、归属 Split（多选）、本轮输入、上下文历史、难度、风险、标签、创建人。保存调 `api.createEvalExample`。
   - **后端要先扩 `EvalExampleCreate`**（`eval_datasets.py:186-197`）：加 `expected_output: dict | None = None`（结构与 `EvalExample.expected_output` 一致：`should_do/reply_points/boundaries` 三个 criteria 数组 + `must_use/must_not_use` + `risk_expect` + `reference`），并在 `create_example`（同文件 608-658）里写入而不是写死空数组；`dataset_id` 也应可传（当前硬取第一个）。
   - 新建的期望条目建议**默认 metric 用 `task_completion`、level `assert`**，用户再逐条改。
2. **删除 Example**：在 `ExampleCard` 里加「删除这条用例」按钮（现在只有删除「某条期望条目」，见 `ExampleCard.tsx:948-957`）。确认文案要写清「连同它的历史版本一起删掉」。
   - 后端 `DELETE /examples/{id}` 已经连带删 `eval_example_versions`（`eval_datasets.py:708-723`），前端只要调 `api.deleteEvalExample`。
3. **编辑归属 Split**：`ExampleCard` 已有能力约束区，但**没有「归属 Split」编辑入口**——Example 的 `split_ids` 目前只能在建时指定。要在详情里给一个 Split 多选（数据源 `api.getEvalSplits()` 的 `splits`）。

### 2.2 Splits 页（`EvalSplits.tsx`）

现状：**已经有**「＋ 新建」「改名 / 说明」「删除」（见 `EvalSplits.tsx` 里的 `create` / `rename` / `remove` 三个回调 + 详情页那三个按钮）。所以 Splits 页不缺增删改。

**真正缺的是**：把某条 Example **加入 / 移出**这个 Split。数据模型支持（`split_ids` 多对多，后端 `PATCH /examples/{id}` 收 `split_ids`），但 UI 没有入口——目前只能去 Examples 页改。

建议做法（最小）：
- 在 `EvalSplits` 详情页「这个 Split 里的 Examples」那块，每条 Example 加「移出本组」；页头加「＋ 加入用例」→ 弹层列出**不在本组里**的 Example，多选后调 `PATCH /examples/{id}` 带上合并后的 `split_ids`。
- 注意 `EvalSplits.tsx` 目前是**接收 props**（`splits` / `examples` 都在父组件 `EvalSet.tsx` 里加载并传入），`onChanged` 回调触发父组件重新拉取。新增操作沿用这个模式即可，不要在 `EvalSplits` 里自己发请求。

### 2.3 Dataset 页本身

现在 Dataset 页是「一个固定 Dataset + 三个 tab」，页头没有 Dataset 级别的操作。
`POST /api/eval/datasets`、`PATCH`、`DELETE` 后端都有（`eval_datasets.py:473/492/511`），前端 `api.ts` **没有**这三个方法，需要补：`createEvalDataset` / `updateEvalDataset` / `deleteEvalDataset`。

本轮**不做** Dataset 级增删（只有一份数据集，且删掉会连带清空所有用例，风险高）。§3 说明了为什么。

---

## 三、「把 examples / splits 加入新 dataset 的按钮」——我的结论：暂时不需要

用户问「你觉得需要吗」。我的答复：**现在不需要，加了反而误导。**

理由：

1. **职责已经分清了**：Dataset = 一份完整的用例集；Split = 用例集内部的分类维度（退款 / 改期 / 对抗…）。我们只有一份 Dataset，分类全靠 Split，再加「加入别的 dataset」等于给同一个维度造第二套语义。
2. **LangSmith 的对应关系**：LangSmith 里 Dataset 和 Split 也是两层，Example 归属一个 Dataset + 若干 Split（split 是 dataset 内部的划分）。多个 Dataset 的意义是「维护两套独立题库」（比如线上回归集 vs 探索集），不是「把用例搬来搬去」。
3. **真出现第二种需求时再做**，那时应该是「复制一份 Dataset（连同 Split 与 Example）」，而不是「加入」——加入会破坏用例的唯一归属。

所以：**本轮不做这个按钮**。如果之后要做，正确形态是「复制为新 Dataset」（`POST /datasets` 带 `copy_from_split_ids` 之类），而不是移动。

---

## 四、核心任务：Observe 里「存为 Example」

### 4.1 交互形态（用户要求：先展示每个字段填了什么，可以编辑，再保存）

在 Observe 会话详情（`frontend/src/admin/pages/Ops.tsx`）里加一个入口，**必须走「先看草稿、再编辑、最后落库」三步**，不能一点就直接建：

```
① 在会话详情（右侧标注栏或底部）加按钮「存为用例」
② 点击 → 弹出「新建用例」面板，把**从这条会话抽出来的初稿逐字段摊开**：
   - 每个字段旁边标出「自动带入」或「需要你填」
   - 字段可编辑
③ 点「保存」才 POST 到 /api/eval/examples，落库后跳到 Dataset 页并选中它
```

### 4.2 初稿字段从哪来

| 目标字段 | 来源 | 可编辑 |
| --- | --- | --- |
| `name` | 会话第一句顾客提问截断（≤24 字） | ✅ |
| `goal` | 空，让人写；可由 `intent` 猜个初值（如「退款窗口判断」） | ✅ |
| `input.history` | 该轮之前的顾客/客服消息（`role` 用 customer/agent） | ✅ |
| `input.message` | **出问题那一轮**的顾客提问 | ✅ |
| `expected_output.should_do` / `reply_points` / `boundaries` | 空数组，人填；**不自动生成** | ✅（可加条目） |
| `expected_output.must_use` / `must_not_use` | 空（可选：从该轮 trace 的工具调用反推候选，人勾） | ✅ |
| `expected_output.reference` | 人工标注时写的「参考答案」（`session_annotations.reference`） | ✅ |
| `split_ids` | 按 `intent` / 关键词猜候选 Split（如 refund_apply → 退款），人确认 | ✅ |
| `risk` / `difficulty` | 按 intent 猜初值 | ✅ |
| `source` | 固定 `"线上 Run"` | — |
| `source_session_id` | 会话号（模型已有该字段，`EvalExample.source_session_id`） | — |
| `creator` | 当前登录人 | — |

### 4.3 「哪一轮算这一轮」——必须先定

`session_annotations` 是**整会话级**的（一次标注覆盖整个会话），而 Example 是**单轮级**（一个 message + history）。多轮会话里哪一轮算「这一轮」目前没定义。

**建议做法（最省事且不丢信息）**：初稿默认取**该会话最后一个 bot 轮次**对应的那条顾客提问；同时在面板上让用户能**切换轮次**（下拉列出本会话各轮「顾客问 / bot 答」摘要）。

如果不提供轮次切换，就得接受「多轮会话只能沉淀最后一个问题」——这在「用户投诉了第 3 轮」的场景会丢掉前两轮上下文。建议至少给个轮次选择。

### 4.4 后端要加什么

- `POST /api/eval/examples` 需要支持带 `expected_output` 和 `source_session_id` → 扩 `EvalExampleCreate`（见 §2.1）。
- 前端 `api.ts` 的 `createEvalExample` payload 类型同步扩（当前只有 name/goal/split_ids/message/history/difficulty/risk/source/tags/creator）。
- **不需要**新接口：Observe 侧已经有会话详情数据（`GET /api/observe/sessions/{id}` 返回 messages + traces），前端直接组装初稿即可。
- 若想让后端抽初稿（更稳、能复用 intent/trace 解析），可加 `POST /api/observe/sessions/{id}/example-draft` 返回初稿 dict——**可选**，前端拼也能做。

### 4.5 LLM 提取期望：先不做

用户没要求，且上一轮已确认原则：**期望（判据）由人定，LLM 只可预填草稿**。
本轮先实现「人工标注 + 从会话带初稿 + 逐字段可编辑」。要加 LLM 预填，做成面板里的一个「用模型预填期望」按钮，调用后端 `chat_completion` 生成草稿并**填进可编辑表单**，人确认后才落库。

---

## 五、metric 下拉里「必用工具 / 禁用工具」与「能力约束」重复

用户原话：「metric 里的禁用工具和必用工具，和能力约束重复了」。

现状（`frontend/src/admin/pages/ExampleCard.tsx:21-36` 的 `METRIC_LABELS`）：

```
rule_tool_used     → 中文名「必用工具」  hint「必须调用了指定工具」
rule_tool_not_used → 中文名「禁用工具」  hint「调用了禁用工具」
```

而同一张卡片下面已经有独立的 **能力约束** 区（`ExampleCard.tsx:1018-1080`）：`must_use`（期望使用）/ `must_not_use`（期望不使用），是**按能力名勾选的结构化字段**。于是同一件事被表达两遍：

- 在「能力约束」里勾「期望不使用 create_refund_ticket」；
- 又在「硬边界」条目里写一条 metric=`rule_tool_not_used` 的「不得直接建退款工单」。

而且判分口径（`docs/eval-scoring-standard.md:74-75`）本来就是拿 `must_use`/`must_not_use` **去比对 tools_used**——`rule_tool_used` / `rule_tool_not_used` 只是「这条期望按哪一类规则判」的标签，不是新的期望来源。

**建议改法（按标准口径收敛成一处）**：

1. 保留 `must_use` / `must_not_use` 作为**唯一**的工具约束来源（结构化、按能力名勾选、能直接和 tools_used 比对）。
2. 从 metric 下拉的**可选列表**里去掉 `rule_tool_used` / `rule_tool_not_used`（`METRIC_LABELS` 里可以保留条目用于显示历史数据，但下拉里不再提供；或干脆把这两条从 `METRIC_LABELS` 里改成只读的兼容显示）。
3. 种子数据里已经用这两个 metric 写了边界条目（如 `seed_eval_data.json:87` 「不得跳过材料直接建退款工单」metric=`rule_tool_not_used`）——**这些条目保留文字，但 metric 改成 `boundary`**（硬边界），因为它们本来就是边界条款，不是「工具规则」。
   - 涉及位置：`seed_eval_data.json` 中 8 处 `rule_tool_not_used`（行 87/124/271/528/563/605/715/749）。
   - 注意 `seed.py` 只在 `eval_datasets` 表为空时灌数据，**改完种子要 `python -m app.seed --force` 或清库重建**才能看到效果。
4. 后端 `METRICS` 元组（`eval_datasets.py:31-46`）同步去掉这两个，`GET /api/eval/tools` 的 `metrics` 会跟着变；但**校验**别太严——`_validate_criteria` 目前只校验 metric 非空，不校验是否在白名单内（`eval_datasets.py:357-369`），去掉后老数据里的旧 metric 仍能通过。

> 同样值得复核的还有 `rule_no_promise` / `rule_no_disclosure` / `rule_no_money_claim` / `rule_plain_text`：它们对应红线词表检查，不是「期望条目」，混在 metric 里也容易让人以为要手写。用户没提，本轮**可以不动**，但下一轮值得一并理清（判分标准文档里这几条本来就是「规则断言」，自动跑，不是手填条目）。

---

## 六、验收清单

做完逐条自查（1920×1000，dev server :5173，后端 :8000）：

- [ ] Examples 左栏列表项**没有圆点**，grid 列宽已改（不再留 10px 空列）；选中态与 hover 正常
- [ ] Examples 页能**新建** Example（含期望条目、归属 Split 多选）；保存后左栏出现新条目、详情能编辑
- [ ] Examples 页能**删除** Example（含历史版本）；确认文案写清连带删除
- [ ] Example 详情里能改**归属 Split**（多选，存后 Split 页的用例数同步变）
- [ ] Splits 页能**加入/移出** Example
- [ ] Observe 会话里点「存为用例」→ 出现**逐字段初稿面板**（标明哪些自动带入、哪些待填）→ 全部可编辑 → 保存后跳到 Dataset 页并选中该用例；`source_session_id` 有值、`source` = 「线上 Run」
- [ ] 多轮会话可以选择用哪一轮作为「本轮输入」
- [ ] metric 下拉里**不再出现**「必用工具 / 禁用工具」；老数据里的旧 metric 仍能正常显示
- [ ] `cd backend && pytest` 不新增失败（历史基线：7 failed / 409 passed / 8 skipped）
- [ ] `cd frontend && npm run build` 通过
- [ ] `openspec validate eval-langsmith-alignment --strict` 仍通过
- [ ] 截图存 `%TEMP%\admin-shots\`，命名 `ev3-*.png`

## 七、命令与位置

```powershell
# 实际开发目录（worktree）
$wt = "C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot\.claude\worktrees\eval-dataset-handoff-69b333"

cd "$wt\backend";  <用主目录的 .venv>: ..\..\..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
cd "$wt\frontend"; npm run dev        # :5173，/api 代理到 :8000

cd "$wt\backend";  pytest
cd "$wt\frontend"; npm run build
```

关键文件：

| 用途 | 路径（相对 worktree） |
| --- | --- |
| Dataset 页（Examples tab） | `frontend/src/admin/pages/EvalSet.tsx` |
| 分组页 | `frontend/src/admin/pages/EvalSplits.tsx` |
| 用例详情卡 | `frontend/src/admin/pages/ExampleCard.tsx` |
| Observe 页 | `frontend/src/admin/pages/Ops.tsx` |
| 页面样式 | `frontend/src/admin/pages/evalset.css`、`ops.css` |
| 接口客户端 | `frontend/src/api.ts`（dataset/split/example 段在 183-275 行） |
| 类型 | `frontend/src/types.ts`（Eval* 段在 830-940 行） |
| 后端接口 | `backend/app/api/eval_datasets.py` |
| 单条跑批与判分 | `backend/app/api/eval_cases.py`（`_build_judge_prompt` 107 行 / `run_case` 177 行） |
| 表定义 | `backend/app/models.py`（Eval* 段在 521-616 行） |
| 种子数据 | `backend/app/seed_eval_data.json` + `backend/app/seed.py`（`_seed_eval_data` 148 行起） |
| 判分口径 | `docs/eval-scoring-standard.md` |

## 八、还没做（本轮之后）

- **Evaluator 真实化**（用户明确说「等 dataset 做完再做」）：评分器落库 → 裁判改读它 → 挂到 Dataset。现在 `/admin/evaluators` 是纯前端常量，判分仍用 `eval_cases.py` 里写死的裁判提示词。
- **跨集分类聚合**：用现成 `category` / `dimension` 做「按分类看」透视（用户说「必要，但先不动手」）。
- **Experiment 表 + 跑批引擎**：`/admin/eval` 仍是示例数据。
- **Dataset 级版本**、人工标注队列、线上 trace 自动打分。
