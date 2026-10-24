# Design

## Context

设计来源：`docs/designs/eval-separation-and-capability-gaps.md`（已批准，含 Eng Review 修订 T1–T11）。本 change 是该设计的可执行规格；实现细节以设计文档为准，此处只记实现必须遵守的决策。约束：两个仓库、四个进程、不改产品行为契约（变更仅限 §8 向后兼容增补）、本地 demo 无 CI。

## Goals / Non-Goals

- Goals：评测机独立为 `../ttzmchatbot-eval/`；七节点 + rewrite 四级降级；筛查三层动作；17 条缺口关闭；迁移与双 dev 脚本；全部行为有测试。
- Non-Goals：CI/CD 与公网部署；重复采样方差与趋势看板；#17（顾客手动工单/用户管理/报表/告警）；评测库自动清理；外部敏感词库。

## Decisions

### D1 仓库与进程边界（ADR-009）
产品仓库只保留产品；评测机为兄弟 git 仓库，后端 :8010、前端 :5175、独立 venv、独立 SQLite。评测后端 uvicorn 仅绑 127.0.0.1，CORS 白名单限 5175。

### D2 白盒适配红线（Eng Review A5/A6）
`eval_app` 的 SQLAlchemy Base 只建评测自有表；绝不镜像产品表；产品数据一律经 `product_adapter` 的读取函数。badcase 导入用 `sqlite:///file:...?mode=ro&uri=true` 只读连接。适配层暴露：`create_eval_engine`、`run_chat`、`read_session_state`、`read_ticket`、`read_audit_events`、`read_screening_events`、`set_model_override`。

### D3 PRODUCT_ROOT
环境变量指向产品 `backend/`，默认 `../本地宝客服chatbot/backend`；启动自检（目录 + `app/agent/graph.py` + `app/seed.py` + `requirements.txt`），缺失打印明确错误并拒绝启动；自检输出解析后的绝对路径（非 ASCII 路径按原样 Unicode 处理）。

### D4 七节点与 rewrite 守卫（Eng Review A1）
`screen → rewrite → understand → lookup → verify → resolve → respond`。rewrite 节点入口守卫：blocked 或 awaiting_confirmation/awaiting_evidence 直接透传；仅 collecting 模式调用模型。L1 校验参照窗口 = 当前消息 + 会话已有槽位 + 最近 10 条历史。`understand` 读 `normalized_query`；awaiting 模式继续走原关键词抽取。TurnRecord 记 `rewrite_level/rewrite_reason/rewrite_text`；`ChatSession.state` 只存当前模式与槽位，不承担逐轮历史。

### D5 筛查状态机（Eng Review A2）
词表命中/LLM ≥0.8 → 固定话术 + blocked + 审计（HMAC-SHA256 哈希，密钥从环境变量）。LLM <0.8：首次澄清（session_state 记 `screening_clarify_asked`）；同会话第二次 → 转人工：有单直接建 handoff（`screening_flag={category, confidence}`，摘要含疑似标记不含原文）；无单先收集联系方式（`pending_screening_handoff=true`），拿到单再建。语义模型不可用 → 仅词表，审计记 `semantic_unavailable`。

### D6 迁移（Eng Review A3）
`backend/scripts/migrate_ticket_columns.py`：备份 `app.db` → 逐表 ALTER TABLE ADD COLUMN，全部 nullable 或带默认（intent="other"、source="other"）→ 幂等（列已存在则跳过）。`seed --force` 保留作演示重置。

### D7 模型覆盖与上下文（Eng Review A4）
产品 `set_model_override` 是 ContextVar：orchestrator 在批处理 worker 的同一执行上下文内先 set 再跑全部用例；禁止在请求线程 set 后跨上下文使用。并发=1。

### D8 评测数据模型与口径
Pydantic schema 对齐参考实现（TestSet/TestCase/CheckPoint/CaseTrace/TurnRecord/CheckResult/HumanReview/Batch/CalibrationReport），TestCase 带 `enabled/source/source_ticket_id`。severity 双口径：用例级 critical/high/medium/low；检查点级 critical/major/minor；门禁 critical 失败 = 任一 critical 检查点失败或任一 critical 用例失败，分开计数。summary_fidelity/hallucination_rate 用事实口径。校准跨批累计 50–100 条、≥90% 准入门禁；未校准默认阻断 + `--allow-uncalibrated`/`--allow-unverified-judge` 显式放行并落批次记录。

### D9 评测机功能面
Dashboard/Testsets/Batches/BatchDetail/HumanReview/Calibration 六页；YAML 编辑走文件（API/CLI 原子写 + 备份）；trace 全保留 + `DELETE /api/batches/{id}` 级联；`requirements.txt` 用 `-r` 引用产品依赖；产品 `agent/judge.py` 只留工单 judge，`judge_conversation`/`NATURAL_QUESTION` 迁评测仓库。

### D10 启动与验收
`scripts/dev_product.py`（8000+5173）、`../ttzmchatbot-eval/scripts/dev_eval.py`（8010+5175），不做 dev_all。验收 = 设计 §10 + Success Criteria 全绿；现有 test_agent_flow/test_agent_graph/test_tickets 是回归铁律。

## Risks / Trade-offs

- 白盒耦合 → adapter 单点 + 契约测试 + 启动自检。
- 两仓库漂移 → 评测机 README 记录兼容产品 commit。
- 批处理串行 6–10 分钟/批 [estimated] → 进度落库轮询，dev 工具可接受。
- 误杀 → 词表从窄 + 正常集误杀检查 + 低置信只澄清。
