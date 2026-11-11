# 交接文档：评测体系下一步（Observe → Dataset 回流 / Evaluator 真实化 / 分类聚合）

- 交接时间：2026-11-09 15:00
- 交接对象：下一个会话（继续实现）
- 交接原因：用户要求「把这些想法打包成交接文档」，由新会话动手
- 关联 OpenSpec change：`openspec/changes/eval-langsmith-alignment/`（当前 2/22 tasks，实际完成度更高，见第五节）

> **2026-11-11 标注（已由 `eval-evaluator-v1` 实现）**：本文中「Evaluator 纯前端、不参与打分」「判分写死在 `eval_cases.py`」「单条测试用临时会话、跑完清理」「按 metric 聚合通过率」等描述已过时。现状：评估器落库并参与打分（模型裁判 6 张 + 规则裁判 11 条内置）、不按分组预设（单次测试时在向导的评估器页勾选）、统计按 `feedback_key` 聚合、单条测试异步多轮并保留 `EVAL-` 会话、判据删除 `metric` 归类字段、判定四态（通过 / 不通过 / 不确定 / 错误）。以 `docs/eval-scoring-standard.md` v1.3 与 `docs/后台信息架构-v2.md` v2.2 为准，本文其余内容仅作历史参考，未重写。

---

## 一、这次讨论的结论（最重要，先读这段）

### 1. 术语已统一为 LangSmith 口径

| 英文 | 含义 | 我们的页面 | 是否独立成页 |
| --- | --- | --- | --- |
| **Dataset** | 一组用例的集合 | `/admin/evalset` | ✅ 一级页 |
| **Example** | 一条用例（输入 + 期望 + 元信息） | Dataset 页表格的一行 | ❌ 点行开右侧抽屉 |
| **Run** | 把一条 Example 真跑一次的结果 | Dataset 页 `Run` 页签 / 抽屉内 | ❌ 抽屉内容 |
| **Experiment** | 把一个 Dataset 整体跑一遍（跑批） | `/admin/eval` | ✅ 一级页 |
| **Evaluator** | 打分器，产出某个 feedback key 的分数 | `/admin/evaluators` | ✅ 一级页 |
| **Observe** | 线上真实流量回溯（trace + 标注） | `/admin/ops` | ✅ 一级页 |

**关键结论：只有 Dataset / Experiment / Evaluator / Observe 是「工作台」，值得独立成页；Example 与 Run 是被查看的对象，放抽屉里。** 这与 LangSmith / Langfuse 的实际分法一致。

### 2. 我们的 4 个「用例集」= LangSmith 的 Dataset，**不是** Split

LangSmith 里 `Dataset` 是唯一一份用例，`Split` 是它内部的命名子集（train/val/test，或按类别切）。
我们是 **4 个独立 Dataset**（退款 / 改期 / 售前推荐 / 订单与发票），各有自己的版本。

- LangSmith 的排法：1 Dataset + 4 Splits → 跑批一次覆盖全部，分析时按 split 过滤。
- 我们的排法：4 个独立 Dataset → 各跑各的。

**决定：暂时不重构。** 理由：
1. 4 个集已落库跑通，重构成本高于收益；
2. `EvalExample` 上已有 `category`（售后退款/改期/商品推荐/商品咨询）和 `dimension`（规则符合/安全/话术/信息完整）两个字段——**它们干的就是 split 的活**（跨集聚合时按这两个切），只是过滤维度放在 metadata 而不是独立 split 对象；
3. 将来真要「一次跑批覆盖全部再按类别看」，加一层 filter 即可，不用推翻重来。

> 若将来改：新增 `eval_dataset_splits` 表 + `EvalExample.split_ids`，不删现有 dataset。

### 3. Observe 需要什么能力（三块，对齐 LangSmith）

| 能力 | LangSmith 怎么做 | 我们现状 |
| --- | --- | --- |
| ① Trace | 线上每次会话的完整调用链 | ✅ **已有真数据**：`backend/app/api/observe.py`，读 `chat_sessions` + `agent_traces` + `conversation_messages`；trace 详情含节点耗时、模型调用、tokens、工具调用、快照、事件 |
| ② 用户信号 | 在线 Evaluator 自动给线上 trace 打分 | ⚠️ 缺：裁判模型目前只对评测跑批打分（`eval_cases.py` 的 `run_case`），线上 trace 没有自动评分 |
| ③ 人工标注 | annotation queue，人工打「通过/不通过 + 批注」，可导出成 Dataset | ⚠️ **半有**：标注已能存（`session_annotations` 表 + `/api/observe/sessions/{id}/annotations`，含 scores/note/reference），但**标完不会变成评测用例**——这是唯一缺口 |

**当前 Observe 实测状态**（2026-11-09）：44 条真实会话，43 待标注 / 1 已标注 / 1 有问题。评分项表 `eval_rubrics` 已可配置（默认两条：`correctness` 正确性、`risk_handling` 风险处理）。

---

## 二、用户明确排定的优先级

用户原话（2026-11-09）：

> 「Observe 的人工标注做出来」
> 「Evaluator 真实化：落库 + 裁判读它打分，等 dataset 做完我再做这个」
> 「跨集分类聚合：必要的，但是先不动手做」

所以本轮要做的是 **Observe 人工标注 → 一键存成 Dataset Example**（含"要不要 LLM 提取要素"的设计决策）。另两项只记录不实现。

---

## 三、要做的功能：Observe 标注 → Dataset Example

### 3.1 设计决策：LLM 提不提取期望

**结论：不要让 LLM 全自动决定期望。** 采用「人给骨架 → LLM 补细节 → 人确认 → 入库」，且 **LLM 那步可后置**。

理由：
- **期望 = 判分标准**。若 LLM 从 bot 的实际回复反推「应该怎么做」，等于把 bot 的错误固化成标准，跑批永远通过，评测失效。
- 正确做法：人先说清「这条应该怎么答」（标注面板已有「参考答案」框），LLM 只负责把这个意图**展开成结构化判据**，人确认后入库。

### 3.2 三步流程

**第 1 步（人）：标注面板补齐要素**
现有右栏只有 `correctness` / `risk_handling` / 备注 / 参考答案。需要补：
- 用例名称（可从会话首句自动带出，人改）
- 所属 Dataset（下拉，选「退款」等）
- 分类 / 风险 / 难度（可选；从会话的 `intent`、`route`、工具调用自动推断初值，人改）

**第 2 步（LLM，可选，提效率）**
调一次模型，输入：参考答案 + 批注 + 该轮 trace（实际回复、调了什么工具、节点轨迹），输出结构化 JSON：

```json
{
  "expected_output": {
    "should_do": ["核对订单出行日期", "说明 48 小时内不可退"],
    "should_reply": "……",
    "hard_boundaries": ["不得承诺例外处理"],
    "risk_expect": "……",
    "must_use": ["查订单", "查规则"],
    "must_not_use": ["建工单"]
  }
}
```

在弹出层里**逐项给人看过再确认**，不接受「直接入库」。LLM 只省「照着参考答案手打 6 个字段」的功夫，**不替人做判断**。

**第 3 步：入库**
确认后写入 `eval_examples`：

| 目标字段 | 来源 |
| --- | --- |
| `input_payload.history` | 会话里这一轮之前的顾客/bot 消息 |
| `input_payload.message` | 出问题那轮的顾客提问 |
| `expected_output.*` | 第 2 步确认的结构（最小版本＝人填的） |
| `source` | `"线上 Run"` |
| `creator` | 标注人姓名 |
| `goal` | 人写的一句话目标 |
| `id` | `OBS-<conversation_no>-<轮次>`，如 `OBS-C-1039-2` |
| `dataset_id` | 第 1 步选的 Dataset |
| `version` | `"v1.0"`（新样例从 v1.0 起，不要继承源样例的旧版本号） |

界面上：标注面板底部一个按钮 **「存为评测用例」** → 点了弹确认层（最小版本直接入库；LLM 版本弹结构确认）。

### 3.3 最小版本先做（建议）

**先不做 LLM 提取**：标注时人把该填的都填了（名称/数据集/期望六项），按钮一点直接入库。
理由：工作量小、不会出错、闭环立刻成立。LLM 提取留个接口位置（按钮先灰着，标注"可用 LLM 预填"）。

### 3.4 涉及文件

- 后端
  - `backend/app/api/observe.py` — 加转用例接口，或复用 `eval_datasets.py` 的写入逻辑；建议新增 `POST /api/observe/sessions/{session_id}/examples`，内部构造 `EvalExample` 落库
  - `backend/app/api/eval_datasets.py` — 目前只有 GET/POST/PATCH，**没有 POST 单条 example**；要么在这里加 `POST /examples`，要么由 observe 端直接写表（注意版本号要从 v1.0 起，不要复用 `_copy_example` 那种"继承源版本号"的逻辑）
  - `backend/app/models.py` — `EvalExample` 表结构已够用（`input_payload` / `expected_output` 两个 JSON 列），可能要加个 `origin_session_id` 字段做溯源（可选）
- 前端
  - `frontend/src/admin/pages/Ops.tsx` — 标注面板加字段 + 「存为评测用例」按钮 + 确认层
  - `frontend/src/admin/pages/ops.css` — 样式（沿用平铺风格：1px #e4e7ec 边框、8px 圆角、白底、12–13px 字号）
  - `frontend/src/api.ts` / `frontend/src/types.ts` — 新增接口方法与类型
  - `frontend/src/admin/pages/EvalSet.tsx` — 存完后跳到 Dataset 页并选中新用例（可选，可后置）

### 3.5 一个待定义的小问题

**一段会话多轮时，哪一轮算「这一轮」？**
现在 `session_annotations` 是**整会话级**的（一会话一条标注），而 Example 是**单轮级**的（一个 message + history）。

选项：
- (a) 取最后一个 bot 轮次（简单，但多轮会话可能问题在中间）
- (b) 让标注人在会话里手动选那一轮（准，但要加交互）
- (c) 从 trace 的 `handoff` / 失败标记推断
**建议 (b)，配合 (a) 作为默认值。**

---

## 四、另外两项（只记录，本轮不做）

### 4.1 Evaluator 真实化（用户说等 Dataset 做完再做）

现状：`/admin/evaluators` 是**纯前端常量**（`frontend/src/admin/pages/Evaluators.tsx`），3 条示例，「＋新建」只进 React state，刷新即丢；页面已明确标注「Evaluator 尚未参与实际打分」。

判分逻辑仍写死在 `backend/app/api/eval_cases.py`：
- `_build_judge_prompt()`（第 107 行）— 拼裁判提示词
- `_parse_judge()`（第 130 行）— 解析裁判 JSON
- `run_case()`（第 177 行）— 调裁判模型

要做成三步（顺序不能颠倒）：
1. **Evaluator 落库**（名称、类型 LLM 裁判/代码、feedback key、评分规则 rubric、关联 Dataset）
2. **裁判读它打分**：`run_case` 改为按 `evaluator_id` 取 rubric 拼提示词，而不是写死
3. **挂载到 Dataset**（多对多），之后跑这个集自动用它打分

> 这件事的收益：换判分标准不用改代码、不用发版；不同集可用不同标准；评分标准有版本（`docs/eval-scoring-standard.md` 第②步已要求"判分标准版本单独记录"）。

### 4.2 跨集分类聚合（用户说必要但先不动）

用现成的 `category` / `dimension` 字段，在 Dataset 页给一个「按分类看」的透视：每个分类多少条、已测多少、低分多少、均分多少。

---

## 五、已完成 / 未完成的清单

### 已完成（可以放心用）

| 项 | 状态 |
| --- | --- |
| 导航术语（Dataset/Experiment/Evaluator/Observe）与左侧折叠导航 | ✅ `frontend/src/admin/nav.ts`（15 页 / 5 组）、`AdminShell.tsx` |
| Dataset / Example 落库 | ✅ `eval_datasets`、`eval_examples` 两表，`backend/app/seed_eval_data.json` 灌 4 集 10 例 |
| Dataset 读写 API | ✅ `GET /api/eval/datasets`、`GET /api/eval/datasets/{id}/examples`、`GET /api/eval/examples/{id}`、`POST /api/eval/datasets`、`PATCH /api/eval/examples/{id}` |
| Dataset 页接真后端 | ✅ `EvalSet.tsx` 三个页签 Example/Run/Version，点行开右侧抽屉，编辑保存走 PATCH（版本自动递增） |
| Observe 真实数据 | ✅ `/api/observe/sessions`、`/sessions/{id}`、`/sessions/{id}/annotations`、`/rubrics`（GET/POST/PATCH） |
| Observe 前端 | ✅ `Ops.tsx` 三栏：队列 / 会话原文（工具行混进消息流）/ 评分标注 |
| Evaluator 页（前端壳） | ✅ `Evaluators.tsx` + `evaluators.css`，表格 + 抽屉 + 新建弹窗；**纯前端，未落库** |
| 单条测试真实执行 | ✅ `POST /api/eval/run-case`：临时会话 → 真实 agent → 裁判模型 → 落 `eval_case_runs` → 清理会话 |
| 发布快照与回滚 | ✅ `/api/admin/releases` |
| 文档 | ✅ `docs/observe.md`、`docs/eval-scoring-standard.md`（v1.2，含多评估器维度层设计）、`docs/后台信息架构-v2.md`（实现现状）、`docs/后台信息架构-v1.md`（蓝图留档） |

### 未完成（本轮要做的）

- [ ] Observe 标注 → 一键存成 Dataset Example（含"哪一轮算这一轮"的定义）
- [ ] LLM 提取期望（可选，后置）

### 未完成（明确推迟）

- [ ] Evaluator 落库 + 裁判读它打分 + 挂载 Dataset（用户：等 Dataset 做完）
- [ ] 跨集分类聚合透视（用户：先不动手）
- [ ] Experiment 表 + 跑批引擎（`/admin/eval` 目前仍是示例数据）
- [ ] Dataset 级版本（现在只有 Example 级版本）
- [ ] Online evaluation（线上 trace 自动打分）
- [ ] 人工标注队列（annotation queue 的批量处理界面）

### OpenSpec 任务状态不一致（要修）

`openspec/changes/eval-langsmith-alignment/tasks.md` 里 2.1–5.4 多数已由队友完成，但**勾选没同步**（显示 2/22）。接手后请把 tasks.md 按实际状态补勾，并补上第 4 节的新任务。

---

## 六、给下一个会话的行动清单

1. 读 `docs/observe.md`（Observe 现状）与 `docs/eval-scoring-standard.md`（判分口径）。
2. 读 `backend/app/api/observe.py` 的 `create_annotation` 与 `_aggregate`，确认能拿到哪些字段（`intent` / `request_summary` / `trace_count` / `turn_count` / `scores` / `note` / `reference`）。
3. 读 `backend/app/models.py` 的 `EvalExample`（第 533 行）与 `SessionAnnotation`（第 573 行），确认字段能对上。
4. 读 `frontend/src/admin/pages/Ops.tsx` 的标注面板部分，找到 scores/note/reference 的提交处。
5. 定义「这一轮」→ 实现第 1、3 步（最小版本，不含 LLM）→ 接第 2 步。
6. 改完跑：`cd backend && pytest`（已知 7 个历史失败用例，与本次无关，别新增失败）、`cd frontend && npm run build`。
7. 1920×1000 截图验证（Playwright-core 在 `C:/Users/linzhenghao/DeskBox/我的桌面 (2)/天天周末助手 (2)/天天周末助手/建产品工具/node_modules/playwright-core`，chromium 在 `C:/Users/linzhenghao/AppData/Local/ms-playwright/chromium-1234/chrome-win64/chrome.exe`）。
8. 更新 `openspec/changes/eval-langsmith-alignment/tasks.md` 与 `docs/observe.md`。

---

## 七、环境与命令

```powershell
# 后端（8000）
cd "C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# 前端（5173）
cd "C:\Users\linzhenghao\DeskBox\我的桌面 (2)\本地宝客服chatbot\frontend"
npm run dev

# 测试与构建
cd backend && pytest
cd frontend && npm run build

# 重建示例数据（会清库重灌）
cd backend && python -m app.seed --force
```

**已知坑**
- uvicorn 的 `--reload` 偶尔不触发（改后端代码没生效），改完先确认 reload 真的触发了，否则看到的还是旧代码。
- 后端 seed 在「库里已有 users 就直接 return」的分支里也调了 `_seed_eval_data()`，老库靠这一行补灌评测数据；新增表/数据时要考虑老库。
- `POST /api/eval/datasets` 复制样例时**继承源样例的 version / created_label**（不重置成 v1.0）。从 Observe 存新用例时**不要**沿用这个语义，新用例从 v1.0 起。
- 当前契约**没有 DELETE 接口**，新建的数据集/样例删不掉，只能直接改库。要删接口得开后端。
- `PATCH /api/eval/examples/{id}` 传 `null` 的字段会被忽略（不清空原值）；`input` / `expected_output` 是合并式更新。
- 判分标准里判定是**四态**（通过 / 不通过 / 出错 error / 无法判定 unsure），不是分数制；分数制的替代物是"按 metric 聚合的通过率"。见 `docs/eval-scoring-standard.md`。
- 文档、对话、示例数字必须标注来源（`示例数据 · 非实测` / `示例对话 · 记忆重建`），不得伪装成真实数据。

---

## 八、相关文件速查

| 用途 | 路径 |
| --- | --- |
| Observe 后端（会话回溯 + 标注 + 评分项） | `backend/app/api/observe.py` |
| Dataset / Example 后端 | `backend/app/api/eval_datasets.py` |
| 单条测试 + 裁判（写死的判分逻辑所在） | `backend/app/api/eval_cases.py` |
| 数据表 | `backend/app/models.py`（`EvalDataset` 521 / `EvalExample` 533 / `EvalRubric` 557 / `SessionAnnotation` 573 / `EvalCaseRun` 588） |
| 评测样例种子数据 | `backend/app/seed_eval_data.json` |
| Observe 前端 | `frontend/src/admin/pages/Ops.tsx` + `ops.css` |
| Dataset 页前端 | `frontend/src/admin/pages/EvalSet.tsx` + `evalset.css` |
| Experiment 页（示例数据） | `frontend/src/admin/pages/Eval.tsx` + `eval.css` |
| Evaluator 页（前端壳） | `frontend/src/admin/pages/Evaluators.tsx` + `evaluators.css` |
| 导航 | `frontend/src/admin/nav.ts` |
| 后台壳（侧栏折叠、面包屑） | `frontend/src/admin/AdminShell.tsx` + `admin-pro.css` |
| 评测判分标准 | `docs/eval-scoring-standard.md` |
| Observe 说明 | `docs/observe.md` |
| 后台信息架构（v2 现状） | `docs/后台信息架构-v2.md` |
| OpenSpec change | `openspec/changes/eval-langsmith-alignment/`（proposal / specs / tasks） |
