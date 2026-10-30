# LLM 节点设置与操作台设计（v0.1）

> **历史文档**：当前 LLM 节点为 `safety / route / think / respond` 四个（见 `docs/runtime-execution-steps.md`）；旧的 planner / output_guard 节点已下线，本文的节点清单与图示仅作设计过程记录。

> 结论先说：**按节点配置已实现（配置表 + 默认值 + 主管 API），操作台 UI 尚未实现。** 全局模型设置仍负责 provider / base URL / 模型名 / API Key；4 个 LLM 节点（safety / route / think / respond）各自可覆盖 temperature / max_tokens / timeout / enabled，变更写审计、下一轮生效。左侧 DAG、右侧配置面板的操作台 UI 另立变更，基于已实现的 API 迭代。

## 1. 现状（基于代码）

| 项 | 现状 |
|---|---|
| 全局配置 | `backend/app/config.py` 与 `AppSetting`（provider / base URL / 模型名 / API Key / temperature）；API Key 加密存储，接口只返回末四位 |
| 节点配置（已实现） | `llm_node_configs` 表只存覆盖值，默认值在 `backend/app/agent/core/llm_config.py: NODE_DEFAULTS`；`llm_node_config_events` 记录 before/after 审计 |
| 调用入口（已实现） | `llm_config.complete_for(db, messages, node_id=...)`：读节点配置 → 调用 `chat_completion`（支持 max_tokens / timeout / model 参数）；节点停用抛 `NodeDisabled`，各节点走确定性回退 |
| 使用节点 | safety / route / think / respond 四个节点通过 `complete_for` 调用模型（旧 planner / output_guard 已下线） |
| 管理 API（已实现） | `GET /api/settings/llm-nodes`、`PUT /api/settings/llm-nodes/{node_id}`，仅 supervisor，不返回 API Key |
| 前端 | 未实现操作台；`frontend/src/pages/Settings.tsx` 仍只有全局模型设置与行为参数 |
| 审计 | 有 trace 与节点配置变更审计；按节点的 token/延迟看板未实现 |

因此：

- 所有 LLM 节点共享同一个全局模型与 API Key，但 **temperature / max_tokens / timeout / enabled 可按节点覆盖**。
- 默认参数与失败回退见 §3；覆盖值经 API 修改后下一轮生效。
- 尚无「这个节点用哪个提示词 / 失败率多少」的可视化操作台；提示词版本目前是代码内版本字符串。

## 2. 哪些节点是 LLM 节点

| 节点 | 类型 | 是否 LLM | 说明 |
|---|---|---|---|
| safety | 安全 | 是（本次新增语义层） | 词表先筛，命中直接处理；未命中再调语义安全分类器 |
| route | 路由 | 是（本次新增） | 纯语义判断快/慢；不使用关键词 |
| planner | 业务语义 | 是 | 唯一业务语义裁决 |
| act / act_kb | 工具/检索 | 否 | 确定性代码 |
| reflect | 结果评估 | 否 | 确定性转移 |
| verify | 三层核对 | 否 | 确定性检查 |
| respond | 回复生成 | 是 | 模型组织语言 |
| output_guard | 发送前筛查 | 部分 | 七项检查是代码；硬失败重写时调用模型 |
| handoff | 移交 | 否 | 打包与状态变更 |
| end | 发送 | 否 | 落库 |

## 3. 建议的按节点模型设置

> 模型名按你当前配置（DeepSeek / OpenAI 兼容端点）填写；“小模型/主模型”是角色，不是具体型号。成本不是当前阶段的约束，但延迟和稳定性是。

| 节点 | 模型角色 | temperature | max_tokens | timeout | 失败回退 |
|---|---|---|---|---|---|
| safety | 小模型/安全分类模型 | 0.0 | 800 | 30s | 词表结果 + 慢路径；记录 `semantic_unavailable` |
| route | 小模型/路由分类器 | 0.0 | 800 | 30s | 慢路径 |
| planner | 主模型 | 0.2 | 3000 | 90s | 移交人工，不猜计划 |
| respond | 主模型 | 0.4 | 2000 | 90s | 最小事实陈述 |
| output_guard（重写） | 主模型 | 0.2 | 2000 | 90s | 最小事实陈述；仍失败则移交 |

补充：

- 用户明确“不怕成本高和慢、可靠性优先”，因此参数按“够用且留余量”设置，不再沿用 800/30s 的全局硬编码。
- `planner` 的 JSON 计划可能很长，单独放宽到 3000；safety/route 输出短，800 足够。
- safety 与 route 分开调用（你的决定），不合并。每轮模型调用上限：safety 1 + route 1 + planner 1 + respond 1 + guard 重写 ≤2 = 最多 6 次。
- 如果某节点不需要模型，把 `enabled=false`，节点走确定性回退；不要让“关了模型”变成静默错误。

## 4. 操作台：左 DAG + 右面板

### 4.1 布局

```text
┌──────────────────────────────────────────────┬─────────────────────────────┐
│  顶部：环境 [草稿/生效] · 保存 · 全节点冒烟 · 回滚 │  节点标题：route · LLM     │
│                                                  │  当前模型 / 提示词版本 / 健康 │
│  ┌────────────── 左：DAG ──────────────┐        ├─────────────────────────────┤
│  │ 入口 → safety → route → planner …    │        │ 模型 ｜ 提示词 ｜ 策略 ｜ 运行 ｜ 审计 │
│  │ 节点徽标：LLM/确定性、模型名、版本、延迟 │        │                             │
│  └──────────────────────────────────────┘        │ 具体字段按 tab 展示          │
│                                                  │                             │
└──────────────────────────────────────────────┴─────────────────────────────┘
```

- 左图不是静态图片，是运行时图的交互版：点节点 → 右侧切换；高亮上下游；LLM 节点带「LLM」徽标和当前模型/版本；确定性节点带「代码」徽标，不可改模型。
- 右面板 tabs：
  1. **模型**：provider（MVP 继承全局）、model、temperature、max_tokens、timeout、enabled。
  2. **提示词**：当前版本、草稿/生效、全文、diff、测试样例、激活/回滚。MVP 先只读，Phase 2 再开放编辑。
  3. **策略**：失败回退、最大调用次数、重试上限、是否允许跳过、超时后的行为。
  4. **运行**：最近 N 次运行的模型、提示词版本、token、延迟、JSON 解析失败、回退率、错误码。
  5. **审计**：谁在什么时候改了什么，改前/改后，测试结果。
- 顶部：环境切换（草稿/生效）、保存、全节点冒烟（用固定样例跑每个 LLM 节点，不写会话）、回滚到上一个生效版本。
- 节点卡片显示：模型名、提示词版本、最近 5 分钟错误率、p95 延迟。点击可一键「只测这个节点」。

### 4.2 权限

- 仅主管（supervisor）可见/可改；客服不可见。
- API Key 仍只在全局设置里维护，操作台只显示“已配置/末四位”，不回显。
- 提示词编辑必须走版本表：草稿 → 测试 → 激活；激活需要二次确认；保留回滚。
- 每次保存、激活、回滚、测试都写审计；不记录顾客原文，只记录样例 ID 与哈希。

## 5. 数据模型（建议）

```text
llm_node_configs
  id, node_id (unique), provider, model, temperature, max_tokens, timeout_s,
  enabled, prompt_version, updated_by_id, updated_at

llm_prompt_versions
  id, node_id, version, content, status (draft/active/archived),
  created_by_id, created_at, activated_at

llm_node_runs
  id, node_id, session_id, model, prompt_version,
  input_tokens, output_tokens, latency_ms, status, error, created_at

llm_node_audit
  id, node_id, actor_id, action (save/activate/rollback/test),
  before, after, created_at
```

- 全局配置仍作为默认值；节点配置只覆盖需要的字段。
- `llm_node_runs` 可以从现有 trace 派生，不必重复造表；如果 trace 没有 node_id/token/latency，就补字段。
- 模型名、temperature、max_tokens、timeout 变更在**下一轮**生效；正在生成的轮次不受影响。

## 6. API

**已实现（本次变更，仅 supervisor，不返回 API Key）**

```text
GET    /api/settings/llm-nodes                 # 5 个节点的当前值、默认值、全局模型名、是否启用
PUT    /api/settings/llm-nodes/{node_id}       # 覆盖 model / temperature / max_tokens / timeout_s / enabled
```

- 非法值返回 400/422；未知节点返回 404；每次保存写 `llm_node_config_events`（before/after/actor/time）。
- 变更在下一轮对话生效；正在生成的轮次不受影响。

**未实现（UI 与后续能力，另立变更）**

```text
GET    /api/settings/llm-nodes/{node_id}/prompts
POST   /api/settings/llm-nodes/{node_id}/prompts
POST   /api/settings/llm-nodes/{node_id}/prompts/{version}/activate
POST   /api/settings/llm-nodes/{node_id}/prompts/{version}/rollback
POST   /api/settings/llm-nodes/{node_id}/test   # 固定样例 dry-run
GET    /api/settings/llm-nodes/{node_id}/runs
```

权限：`supervisor`；提示词编辑需版本/测试/回滚，MVP 只读。

## 7. MVP 与 Phase 2

**MVP（建议先做，符合“简单生产”）**
- 左 DAG + 右面板。
- 按节点改 model / temperature / max_tokens / timeout / enabled。
- 提示词只读；显示版本号和最近测试结果。
- 单节点测试（固定样例，不写会话）。
- 最近运行：延迟、token、错误率、回退率。
- 审计。

**Phase 2**
- 提示词在线编辑、diff、激活、回滚。
- 按节点 provider / API Key（多供应商时）。
- A/B 与灰度；自动回滚（错误率/延迟超阈值）。
- 告警与配额。

## 8. 风险

- **在线改提示词是生产风险**：没有版本、测试、回滚就不要开放编辑；MVP 只读是刻意的。
- **每节点不同模型会增加延迟与排障复杂度**：先只分“小模型/主模型”两档，不要一开始给 5 个节点配 5 个型号。
- **全局 API Key 与多 provider**：MVP 假定一个 provider；多 provider 需要 per-node key 或 provider 级 key，Phase 2 再拆。
- **DAG 会让人误以为连线可改**：操作台只改节点配置，不改图的拓扑；拓扑变更仍走代码/OpenSpec。
- **审计不记录顾客原文**：样例测试用固定样例或脱敏样本，避免把真实对话写进配置表。

## 9. 直接回答你的三个问题

1. **所有 LLM 节点的模型设置是怎么样的？** 共用同一个全局模型与 API Key；5 个节点各自有可覆盖的 temperature / max_tokens / timeout / enabled，默认值见 §3，覆盖值经主管 API 修改并写审计。safety 与 route 现在也是 LLM 节点。
2. **领导后台有没有操作台？** 后端 API 已有（见 §6），前端操作台 UI 还没有；现有「模型设置」仍是全局表单，没有 DAG、提示词版本与按节点运行统计。
3. **需要左图右操作台吗？** 需要，而且方向正确。左 DAG 负责“这是哪个节点、上下游是谁、现在什么状态”，右面板负责“这个节点用什么模型、什么提示词、失败怎么办、最近跑得怎么样”。MVP 先做模型参数 + 只读提示词 + 单节点测试；提示词在线编辑放 Phase 2，并强制版本/回滚/审计。
