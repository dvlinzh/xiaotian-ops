# Tasks

## 1. 改造前基线

- [x] 1.1 在 `../ttzmchatbot-eval/backend` 跑一次全量评测门禁，保存批次 id、通过率、失败用例与报告路径；验证：批次 id 与报告可查，作为本次重构的对照基线
- [x] 1.2 在 `backend/` 跑一次 `pytest` 并记录结果，作为重构前的测试基线；验证：记录通过数量与失败数量

## 2. 公共辅助与 prompt 搬家（不改行为）

- [x] 2.1 新建 `backend/app/agent/text.py`，移入 `parse_json`、`fallback_understand`、`is_open_ended`、`merge_slots`，更新 `graph.py` 与测试的导入；验证：`pytest backend/tests` 全过，函数行为与原来一致
- [x] 2.2 新建 `backend/app/agent/prompts.py`，移入 `L1_SYSTEM`、`L1B_SYSTEM`、`UNDERSTAND_SYSTEM`、`RESPOND_SYSTEM_PREFIX` 与 `RESPOND_FACT_LINES`；验证：文本与原来逐字一致，`pytest` 全过
- [x] 2.3 更新 `agent/rewrite.py` 与 `graph.py` 引用新的 prompt 模块；验证：`pytest backend/tests/test_rewrite.py backend/tests/test_agent_flow.py` 全过

## 3. 节点拆到 `agent/nodes/`

- [x] 3.1 拆出 `nodes/screen.py`、`nodes/rewrite.py`、`nodes/understand.py`，节点签名为 `(state, db)`；验证：对应节点测试与 `test_screening.py` / `test_rewrite.py` 全过
- [x] 3.2 拆出 `nodes/lookup.py`、`nodes/verify.py`、`nodes/respond.py`；验证：`test_agent_graph.py` / `test_agent_flow.py` 全过
- [x] 3.3 把 `graph.py` 改成只做 `partial` 绑定、`add_node`、`add_edge` 与 `run_chat`；验证：`wc -l backend/app/agent/graph.py` < 200（实际 166），`pytest` 全过
- [x] 3.4 为 `understand` 的关键词兜底、`lookup` 的缺槽位/查不到、`verify` 的不一致分支补直接单测；验证：`test_nodes_direct.py` 4 条测试通过，且不依赖整张图

## 4. `resolve` 拆成调度器 + 处理器

- [x] 4.1 新建 `backend/app/agent/actions.py`，移入 `create_handoff_ticket`、`create_refund_ticket`、`get_supervisor`、`maybe_judge`，显式接收 `db`；验证：现有工单/转人工测试全过
- [x] 4.2 新建 `agent/resolve/__init__.py` 调度器，按设计中的 12 条顺序路由；验证：`test_resolve_routing.py` 13 条路由测试全部通过
- [x] 4.3 拆出 `resolve/collect.py`、`resolve/confirm.py`、`resolve/open.py`，每个处理器函数 < 80 行；验证：缺槽位、确认、取消、改单、低置信澄清、改期/查询、开放表达的测试全过
- [x] 4.4 拆出 `resolve/evidence.py`、`resolve/handoff.py`、`resolve/quote.py`，每个处理器函数 < 80 行；验证：材料已发/拒绝/编造、投诉/要人/核验失败、可退/不可退/需材料的测试全过
- [x] 4.5 检查 `resolve/__init__.py` < 80 行（实际 70）、单个处理器函数 < 80 行（实际最大 60）、`graph.py` < 200 行（实际 166）；验证：`wc -l` 与函数行数统计符合目标

## 5. 集成验证与基线对比

- [x] 5.1 跑 `pytest backend/tests` 与 `cd frontend && npm run build`；验证：后端 139 passed / 1 skipped，前端构建通过
- [x] 5.2 在评测机跑同一套全量用例，与 1.1 基线对比；验证：17/17 通过，通过率 1.0，不低于基线
- [ ] 5.3 手动走一遍顾客退款主链 + 工作台批准/退款/审计；验证：话术、状态、工单与重构前一致
- [x] 5.4 记录重构后测试数量、评测批次 id 与通过率；验证：见下方 Results

## Results

- 改造前基线：评测 `B-20261024-132926-7baa9e`，17/17，pass_rate 1.0，p90 1917ms；pytest 116 passed, 1 skipped。
- 改造后：评测 `B-20261024-135126-496934`，17/17，pass_rate 1.0，p90 1627ms；pytest 139 passed, 1 skipped；前端 build 通过。
- 文件规模：`graph.py` 163 行；`resolve/__init__.py` 70 行；最大处理器函数 60 行。
- 测试补充：`test_resolve_routing.py` 13 条路由测试；`test_resolve_handlers.py` 6 条处理器行为测试；`test_nodes_direct.py` 4 条节点直测。
- 未执行：手动 UI 冒烟。顾客退款与工作台路径由 `test_agent_flow.py` / `test_api.py` 集成测试与评测用例覆盖；UI 冒烟留待下一次人工演示。

## Workflow follow-up

- 本 change 评审通过后再 archive；archive 前确认 5.2 的基线对比已记录。
- 另开一个文档清理任务：更新 `openspec/config.yaml` 中过期的“原型、无后端”上下文；不混进本次重构。
