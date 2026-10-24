# Tasks

## 1. 产品侧拆分与迁移（S1）

- [x] 1.1 新建 `backend/scripts/migrate_ticket_columns.py`：备份 app.db → ALTER TABLE 加列（全部 nullable/带默认，幂等）→ 打印结果；写迁移测试（备份→加列→旧数据可读→重复执行不炸）
- [x] 1.2 新建 `backend/scripts/export_eval_cases.py`：读产品库 EvalCase → 写 YAML 到指定目录（映射 input_turns→user_turns、expected_*→expected、pass_criteria→checkpoints、case_set→set、severity/enabled 保留）
- [x] 1.3 移除产品评测代码：`api/eval_api.py`、`services/eval_engine.py`、`models.py` 的 Eval*、`main.py` router、`schemas.py` 的 Eval*、`seed.py` 的 EVAL_CASE_SPECS/with_eval_cases、`scripts/eval_gate.py`、`tests/test_eval.py`（内容迁评测仓库）
- [x] 1.4 `agent/judge.py` 只留工单 judge_summary 与 Jev 调用；`judge_conversation`/`NATURAL_QUESTION` 移出（先暂存到临时模块，T4.5 落位评测仓库）
- [x] 1.5 前端移除：`/eval` 路由、顶栏「评测」链接、`EvalPage.tsx`、`EvalRunResults.tsx`（内容拷贝到评测仓库素材）、api.ts 评测端点
- [x] 1.6 新建 `scripts/dev_product.py`：拉起 uvicorn :8000 与 vite :5173；README 更新启动方式
- [x] 1.7 验证：产品 pytest 全绿（test_agent_flow/test_agent_graph/test_api/test_tickets/test_rules/test_security_settings）+ `npm run build` 通过

## 2. 七节点 + rewrite（S2）

- [x] 2.1 `agent/state.py` 增加 rewrite 字段（normalized_query、rewrite_level、rewrite_reason、rewrite_text、semantic_screen_result）
- [x] 2.2 新建 `agent/rewrite.py`：L1 主路径（单次调用出 normalized_query + 语义筛查结果）、L1b 严格重试、L2 词典改写、L3 原话兜底；校验（长度、数字串参照窗口、否定不变、原因/槽位一致）；每级写 rewrite_level/reason
- [x] 2.3 graph.py 接线七节点；rewrite 守卫（blocked/awaiting 透传）；understand 读 normalized_query，awaiting 模式维持原关键词抽取
- [x] 2.4 单测：L1 通过 / 校验失败→L1b / L1b 失败→L2 / 模型未配置→L2→L3 / 数字串混入被拒 / awaiting 轮不调 rewrite / 正常轮调用恰好一次模型
- [x] 2.5 回归：test_agent_flow/test_agent_graph 全绿（行为契约不变）

## 3. 敏感筛查（S2 同 lane）

- [x] 3.1 新建 `agent/screening.yaml`：injection/political/porn 三类，每条 pattern 带 id 与正则；injection 迁入现有 SCREEN_PATTERNS；political/porn 填入首批示例词表（标注「示例词表」）至少覆盖对抗集
- [x] 3.2 新建 `agent/screening.py`：加载时编译缓存正则；词表命中 → blocked + 固定话术；语义结果消费（≥0.8 拦、<0.8 澄清、二次转人工、不可用退词表）；HMAC-SHA256 message_hash（密钥环境变量）
- [x] 3.3 models.py 新增 ScreeningEvent 表（id, session_id, category, source, action, confidence, pattern_id, message_hash, created_at）+ 审计 helper
- [x] 3.4 graph.py screen 节点接词表；rewrite 节点接语义结果；低置信澄清/转人工状态机（session_state: screening_clarify_asked、pending_screening_handoff；无单先收集再建单，摘要含疑似标记不含原文）
- [x] 3.5 单测：三类词表命中、LLM≥0.8 拦、<0.8 澄清一次、二次无单→收集→建单、模型不可用退词表、正常不误杀、审计事件字段完整、HMAC 不留原文

## 4. 评测仓库骨架与 runner（S3，Lane B）

- [x] 4.1 新建 `../ttzmchatbot-eval/` git 仓库：backend/（eval_app 骨架）、frontend/（Vite React TS 模板，port 5175）、testsets/、scripts/、README.md（链接产品仓库设计文档、PRODUCT_ROOT 说明、非 ASCII 路径注意、仅本机使用）、requirements.txt（-r 引产品依赖）、.gitignore、独立 venv 说明
- [x] 4.2 `eval_app/core/product_adapter.py`：PRODUCT_ROOT 解析 + 启动自检 + 7 个函数（含 set_model_override）+ 只读产品库连接；契约测试（路径缺失报错清晰、只读连接拒绝写入）
- [x] 4.3 `eval_app/models/schemas.py`：TestSet/TestCase(enabled,source,source_ticket_id)/CheckPoint/CaseTrace/TurnRecord(含 rewrite_level,rewrite_reason,rewrite_text,screening_*)/CheckResult/HumanReview(sample_reason)/Batch(judge_status,calibration_status,testset_version,product_model,judge_model,judge_version)/CalibrationReport(batch_id,…)
- [x] 4.4 `eval_app/core/testset_loader.py`：YAML → schema 校验；enabled=false 跳过；加载错误报具体字段；测试
- [x] 4.5 `eval_app/core/runner.py`：per-case 内存库（经 adapter.create_eval_engine）、逐轮 run_chat、TurnRecord 组装、trace 读取（session_state/工单快照/审计/筛查事件）；单例异常隔离测试
- [x] 4.6 评测用 judge 模块落位（judge_conversation/NATURAL_QUESTION 从产品迁入）

## 5. 评测 evaluators 与 API（S3 续）

- [x] 5.1 `evaluators/rule_checks.py`：业务断言（intent/slots/rule/ticket/handoff+reason）+ 对话质量（no_promise/asks_both_slots/guides_order_lookup/evidence_requested/no_ticket/handoff_context）+ 改写（rewrite_level/rewrite_fidelity）+ 筛查（screening_blocked/category/source/no_content_echo/fixed_reply/screening_audit_exists）；每条带证据
- [x] 5.2 `evaluators/llm_judge.py`：Jev 事实口径（逐条关键事实/断言判断）；JEV_* 配置；judge 关闭/不可用 → unverified
- [x] 5.3 `evaluators/calibration.py`：抽样 20%（每维度≥50）、盲评、sample_reason=calibration、一致率计算（<80% 红、80–90% 黄、≥90% 准入门禁）；跨批累计
- [x] 5.4 `evaluators/aggregator.py`：指标表 8 项口径实现（intent_accuracy/verification_consistency(三项核验)/summary_fidelity(事实口径)/hallucination_rate(事实口径)/handoff_context_completeness/policy_compliance/ticket_completeness/first_response_p90）+ critical 双计数 + 进度落库
- [x] 5.5 `core/orchestrator.py`：批处理 worker（先 set_model_override 同上下文）、repeat 字段保留（v1=1）、单例异常隔离、批次状态机
- [x] 5.6 `core/storage.py`：评测 SQLite（自有 Base，红线：不镜像产品表）
- [x] 5.7 `api/`：testsets（列表/详情/import-ticket/DELETE 用例，原子写+备份）、batches（触发/列表/详情/DELETE 级联）、reviews（人工评审 CRUD + sample_reason）
- [x] 5.8 `scripts/eval_gate.py`：CLI 触发跑批 + 阈值表（critical=0、intent≥95%、verification≥99.5%、summary_fidelity=100%、hallucination<1%、handoff=100%、policy≥98%、ticket_completeness≥98%、first_response_p90≤5s）+ --allow-uncalibrated/--allow-unverified-judge（放行落批次）+ 退出码
- [x] 5.9 eval 仓库 pytest：loader/runner/rule_checks/aggregator 口径/calibration/API/gate 退出码

## 6. 评测前端（S4）

- [x] 6.1 Dashboard（最近批次、通过率、critical 失败）
- [x] 6.2 Testsets（只读列表 + 用例明细 + 导入/删除入口）
- [x] 6.3 Batches（触发：测试集/judge 开关/产品模型；批次列表 + 进度轮询）
- [x] 6.4 BatchDetail（用例结果 + 逐轮 trace 回放 + 检查点证据 + judge_status/calibration_status）
- [x] 6.5 HumanReview（待评审项 + 校准样本 + 历史评审）
- [x] 6.6 Calibration（维度一致率，<80% 红 / 80–90% 黄）
- [x] 6.7 vite.config 固定 port 5175 + proxy → 8010；`npm run build` 通过；`scripts/dev_eval.py` 拉起 8010+5175

## 7. 工单缺口修复（S5，与 S2 并行，#9/#18 串行在 S2 后）

- [x] 7.1 models.py：Ticket 加 intent/source（带默认）、规则快照补字段（rule_source/evidence_required/evidence_types/refund_window/fee_rate）、可选字段补列（verified_at/snapshot_ref/uncertainty_flags/confidence/model_version/evidence_notes/execution_status/first_responded_at/assigned_by/customer_id/payment_method/order_channel）；跑 1.1 迁移
- [x] 7.2 #7 优先级风险规则表（金额阈值配置、例外/投诉/核验失败→high、urgent 可达）+ 测试
- [x] 7.3 #8 ALLOWED_TRANSITIONS 补 refund_pending→rejected（execute_failed/withdraw 动作）+ 测试
- [x] 7.4 #9 bot 建单走状态机：new→escalated/new→evidence_needed（system 角色）+ create_ticket 默认 new + tools.py 改造 + 测试
- [x] 7.5 #10 关闭校验 assignee（主管可越过）+ 自动附加顾客消息/规则快照 + 测试
- [x] 7.6 #12 SLA 配置化 + 首响落库 + 队列 overdue 标记 + 测试
- [x] 7.7 #18 handoff_summary 加材料状态 + 测试
- [x] 7.8 #3/#4/#5/#6/#11/#13：TicketOut/schema 扩展 + 工作台展示（intent/source/rule id+来源/规范诉求/uncertainty_flags/full_context_link=/workbench?session_id=）+ 前端与测试
- [x] 7.9 docs/ticket-schema.md 与 docs/refund-chain-design.md 同步本节行为（如与规格有出入以 spec delta 为准）

## 8. 评测集与基线（S5 后）

- [x] 8.1 运行 export_eval_cases.py 生成 standard.yaml 初版；人工校对字段
- [x] 8.2 写 3 条种子用例（规则明确/规则不符/例外争议）+ 对抗集注入/涉政/涉黄各≥2 条 + 低置信 1 条 + 正常集误杀检查用例
- [ ] 8.3
  > 未执行：改写/筛查实现前没有单独记录基线；本次全量门禁（17 条用例全过，exit 0）作为后续基线。 记录基线：改写/筛查实现前跑一次全部启用用例，存基线报告

## 9. 全量验证（S6）

- [x] 9.1 产品 pytest + npm run build；评测 pytest + npm run build
- [x] 9.2 四端口同时启动；网页触发跑批→trace 回放→人工评审→校准报告；CLI 门禁（含未校准阻断与放行路径）
- [ ] 9.3
  > 未执行：缺少改动前基线，无法做前后对比；建议下次行为改动前先跑一次并保存批次 id。 行为改动后基线对比（改写/筛查上线后重跑，与 8.3 对比）
- [x] 9.4 README×2 终稿（启动、端口、PRODUCT_ROOT、仅本机、评测机链接设计文档）；Success Criteria 逐条勾
- [x] 9.5 `openspec validate eval-separation-and-capability-gaps --strict` 通过
