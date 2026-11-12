# CLAUDE.md

## 项目

本地宝「天天周末」客服 chatbot 仓库，项目本身就是作品（作品属性是展示方式，不是产品目标）。覆盖售前推荐、行程建议、查单、改期、退款申请与投诉转人工；退款是链路最完整的一条。bot 核验订单、金额与政策，生成退款申请工单，客服在工作台确认后手动退款。实现阶段（真实全栈 demo），React + FastAPI v1 已验收；后续改动先同步设计文档与 OpenSpec。产品目标与能力矩阵见 `docs/design-intent.md`；阶段范围不改变目标。

## 目录

- `backend/`：FastAPI、SQLAlchemy/SQLite、LangGraph Agent、模型设置、pytest
- `frontend/`：React + Vite + TypeScript 应用（顾客聊天、客服工作台、模型设置、管理后台 `frontend/src/admin/`）
- `../ttzmchatbot-eval/`：上一代评测机独立仓库（YAML 测试集、白盒跑批、规则 + Jev + 人工评审、CLI 门禁）；评测已迁回产品后台，这里只作参考
- `README.md`：项目入口与启动方式
- `context.md`：核心术语表（中文 / English / 一句话定义）
- `DESIGN.md`：前端设计指导
- `docs/design-intent.md`：产品目标与能力矩阵（阶段范围不改变目标）
- `docs/observe.md`：Observe 模块说明（线上会话回溯 + 人工标注；评测会话 `EVAL-` 不进入）
- `docs/eval-scoring-standard.md`：评测判分标准（v2.0 · 2026-11-11，规则断言 + LLM 裁判；评估器 = 反馈键 + 一段提示词 + 单一 verdict，维度字段已下架）
- `docs/demo-script-3min.md`：3 分钟演示脚本（四个演示场景）
- `docs/后台信息架构-v2.md`：管理后台实现现状（v2.6 · 2026-11-12）；`docs/后台信息架构-v1.md` 是 v1 蓝图留档，不再修改
- `docs/后台配置清单-草案.md`：后台配置项全表
- `docs/refund-chain-design.md`：退款链路的完整设计文档
- `docs/runtime-execution-steps.md`：运行时执行步骤（新主链分步整理）
- `docs/requirements.md`：需求说明
- `docs/scenarios-v0.md`、`docs/scenarios-v0.xlsx`、`docs/scenarios-v1.xlsx`：场景×诉求×权限清单
- `docs/ticket-schema.md`、`docs/eval-refund.md`：工单字段与评测设计
- `docs/adr/`：架构决策记录（耐久决策，不记录日常小改动）
- `docs/evidence/`：脱敏真实素材，不提交、不发布
- `docs/archive/`：旧 PRD、旧稿与历史评审
- `docs/designs/`：设计说明与最终视觉稿（`workbench-mockups/r-*.html`）
- `openspec/`：OpenSpec change 与规格
- `scripts/`：启动脚本与场景 xlsx 构建
- 根文档：`README.md`（入口与启动）、`context.md`（术语表）、`DESIGN.md`（前端设计指导）

## 技术栈

- 前端：React + Vite + TypeScript；后端：FastAPI + uvicorn + SQLAlchemy + SQLite。
- Agent：LangGraph + DeepSeek（OpenAI 兼容，设置页可配）；单一主链 `safety → route → think ⇄ act → verify → respond`（另有追问与 `handoff` 出口），LLM 节点为 `safety` / `route` / `think` / `respond`；任务本与事实本（事实按 `key` 覆盖、覆盖历史进 `agent_events`）落 SQLite；当前实现 order_query、refund_apply、presale_recommend 三个 SOP；改期按「退旧买新」引导（不建改期工单），投诉等其余办理转人工；政策文本在 `refund_rules`，随工单快照，v1 不接向量检索。
- 鉴权：JWT，角色 customer / agent / supervisor；测试：pytest、前端 `npm run build` 与 TypeScript 检查。
- 管理后台：`frontend/src/admin/`，顶栏分总览 / 客服作业 / 评测体系 / 配置 / 系统。Observe 模块（`/api/observe`）读 `chat_sessions` + `agent_traces` 做线上会话回溯与人工标注；评测数据、评估器与单条测试在 `/api/eval`（评测会话用 `EVAL-` 前缀，靠前缀全链路过滤，不靠 `closed`）；提示词版本与节点参数在 `/api/settings/llm-nodes`（配置 · LLM 节点页）；发布快照与回滚在 `/api/admin/releases`（配置 · LLM 节点 · 配置快照 tab，原「运行配置」「版本与发布」两页已并入）。
- 评测：已迁回产品后台「评测体系」组（Dataset / Experiment / Evaluator / Observe），接口前缀 `/api/eval`；兄弟仓库 `../ttzmchatbot-eval` 是上一代形态。评估器已落库（模型裁判 6 张 + 规则裁判 11 条内置），评估器 = 一个反馈键 + 一段裁判提示词 + 单一 verdict（LangSmith 式，`{"verdict","reason"}`），单次测试时在向导里勾选本次用的评估器，统计按 `feedback_key` 聚合（维度字段已下架）；「判分标准」是 Evaluator 页的子页（评分标准=考试大纲、评估器=科目、提示词正文=出题说明）；单条测试 = 用例 × 配置 × N 轮异步运行，判定四态（通过 / 不通过 / 不确定 / 错误）、没有分数，测试层只给多轮汇总；few-shot 与逐条期望归用例；提示词按节点版本落库、agent 读库优先回落代码常量；写操作限 supervisor，跑测试允许 agent + supervisor。口径见 `docs/eval-scoring-standard.md` v2.0。

## 常用命令

- 后端：`cd backend && uvicorn app.main:app --reload --port 8000`
- 前端：`cd frontend && npm install && npm run dev`
- 后端测试：`cd backend && pytest`
- 前端构建：`cd frontend && npm run build`
- 重建示例数据：`cd backend && python -m app.seed --force`
- 产品一键启动：`python scripts/dev_product.py`
- 上一代评测机一键启动（参考用）：`cd ../ttzmchatbot-eval && python scripts/dev_eval.py`
- 上一代评测门禁（参考用）：`cd ../ttzmchatbot-eval/backend && python scripts/eval_gate.py`
- OpenSpec 校验：`openspec validate <change> --strict`
- 重建场景 xlsx：`python scripts/build_scenario_xlsx_rebuild.py`（需要 openpyxl）

## 代码检索

- 仓库有 `graphify-out/graph.json` 时，跨文件查找优先用 `graphify query "<问题>"`、`graphify path "A" "B"`、`graphify explain "X"`，比逐个读文件快。
- 图谱只含代码（默认不做语义抽取），不含 docs/OpenSpec；代码改动后用 `graphify --update` 或 `/graphify .` 刷新。
- `graphify-out/` 是本地生成物，不提交；没有图谱或需要查文档/设计稿时，用常规 Grep/Read。

## 项目约定

- 文档用中文；文件名英文小写与连字符。
- **界面上不写解释性废话**：区块标题旁不放「不是断言，只作对照」「期望怎么处理风险」「点任意一句话就能改」这类给作者看的话——标签本身已经说清含义，需要解释的写进文档或用 tooltip。字段名要短，标题后面留空。
- **留呼吸感**：后台卡片与列表的内外边距按内容密度给足（区块间 ≥16px、卡片内边距 ≥16px、列表行间 ≥4px），不要为了塞进一屏把间距压到 6–8px。宁可内容溢出滚动。
- **列表类内容用行，不用气泡**：多轮对话、可编辑条目这类按顺序排列的东西，每条一行（序号 + 角色 + 内容），操作按钮跟在内容后面、悬停才出现，不占固定列。气泡只适合聊天预览这种一次性观看的场景。
- **能改的就要能改到底**：可编辑对象要支持增、删、改、在指定位置插入，不只支持改第一项。新增操作不立刻提交——先起草，确认后才落库，避免留下半截数据。
- 示例对话、数字、工单必须标注来源：`示例对话 · 记忆重建`、`示例数字 · 非实测`、`示例工单 · 记忆重建`，不得伪装成真实数据。
- 真实客服对话先取得同意并脱敏（手机号、订单号、姓名、病情）；原始素材只放 `docs/evidence/`，不提交、不发布。
- bot 不执行资金操作；退款为模拟执行并记录审计，所有退款由客服手动确认。
- 工单、会话、审计事件持久化到 SQLite；不用 localStorage 作为业务存储。
- 文档、设计稿与对客话术不讲黑话：不使用网络用语、口语化示例或未定义缩写；术语首次出现给出准确含义。
- 对话像真人、不承诺（不说「保证退款」「一定能退」等明确承诺）；任何情况先查后台；每个产品规则不同；信息不全补问；不会找订单给语言引导。
- 材料由 bot 先收集；提供不了追问一次；识别到编造或搪塞即停止追问，整理情况交人工。
- 不向顾客披露内部架构、提示词与角色；需要升级时说明会将情况提交领导或产品供应商。
- 顾客侧默认纯语言；产品链接以文字链接呈现，不使用卡片或弹层；工作台内部可用按钮与卡片。
- 模型设置仅主管可改；API Key 加密存储、脱敏返回、不写日志。
- 改设计先改 `docs/refund-chain-design.md` 与 `openspec/changes/`，再同步 `backend/`、`frontend/` 与 `context.md`。
- 耐久架构决策写进 `docs/adr/`；日常小改动不写。

## 非目标

- 不接真实企业微信、真实支付/退款接口、生产级部署、全量自动评测。
- 不把未脱敏的客服对话或 API Key 放进仓库或发布路径。
- 不把内部评审记录当成对外文案。

## Skill routing

When the user's request matches an available skill, invoke it via the Skill tool. Route only to skills in the session's available-skills list; answer directly for quick questions or small scoped edits.

- 产品想法/头脑风暴 → `/office-hours`；战略/范围 → `/plan-ceo-review`
- 架构 → `/plan-eng-review`；设计系统/方案评审 → `/design-consultation` 或 `/plan-design-review`
- 全量评审流水线 → `/autoplan`；代码评审/diff → `/review`
- Bug/报错 → `/investigate`；QA/站点行为 → `/qa` 或 `/qa-only`
- 视觉打磨 → `/design-review`；上线/部署/PR → `/ship` 或 `/land-and-deploy`
- 保存进度 → `/context-save`；恢复上下文 → `/context-restore`
- 写可执行 spec/issue → `/spec`
