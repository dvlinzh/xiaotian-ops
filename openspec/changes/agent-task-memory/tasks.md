# Tasks

## 1. 基线与口径

- [x] 1.1 在 `../ttzmchatbot-eval/backend` 跑改造前评测门禁，记录批次 id、通过率、p90；验证：基线 `B-20261025-080502-6ba235`，17/17，p90 1867ms
- [x] 1.2 修掉人设改动撞到的旧断言（R-003、seed-003、A-003），再跑一次干净基线；验证：同一批次 17/17

## 2. 设计与数据

- [x] 2.1 新增 `docs/adr/ADR-012-plan-node-and-task-ledger.md`，更新 `docs/adr/README.md`；验证：ADR 状态为已接受
- [x] 2.2 新增 `conversation_tasks`、`agent_traces`、`conversation_summaries` 模型与 `tickets.task_id`；验证：`Base.metadata.create_all` 后新表与列存在
- [x] 2.3 新增 `db.ensure_schema()`，启动/seed/内存评测库调用；验证：旧 SQLite 库自动补 `task_id`，重复启动不报错

## 3. 任务与排事

- [x] 3.1 新增 `services/tasks.py`：场景映射、优先级、创建/复用/切换/关闭、槽位合并、工单关联；验证：单测覆盖退款/投诉/排队/确认阶段
- [x] 3.2 新增 `nodes/plan.py`，插到 understand 与 lookup 之间；验证：图节点包含 plan，排序与 active task 正确
- [x] 3.3 `ChatState`、`run_chat` 返回 `scenario/task_id/ticket_ids`；验证：chat 响应与 trace 都能拿到

## 4. Trace 与摘要

- [x] 4.1 新增 `services/traces.py` 与 `run_chat` 写入；验证：每轮 AI 回复一行，human 轮不写
- [x] 4.2 新增 `GET /api/conversations/{session_id}/traces`；验证：按时间返回 trace
- [x] 4.3 新增 `services/summaries.py`：10 条后写、每 5 条更新、任务+会话、消息 id 范围；验证：11/16 条边界测试
- [x] 4.4 `understand` 注入最新会话摘要；验证：长对话提示词含摘要与范围

## 5. A4 多订单

- [x] 5.1 understand/plan 支持 `order_nos` 与 `orders`，重复订单去重；验证：同一手机号与不同手机号两单都能入账本
- [x] 5.2 `quote` 维护 `pending_orders`，两单及以上回复订单号与金额并请一次确认；验证：B13 口径
- [x] 5.3 `confirm` 遍历 `pending_orders` 一次建多张工单、都带 `task_id`、回复工单号；验证：两单两张工单
- [x] 5.4 单订单路径回归；验证：现有报价/确认/建单测试全过
- [x] 5.5 重复确认回「嗯嗯，好的」；未开工单在顾客撤回时关闭并审计；验证：B16/B17 测试通过
- [x] 5.6 订单号单独定位：lookup 有订单号时不强制手机号，quote 回填订单真实手机号；验证：只给订单号的 10 个变体均报价，B-001 评测通过

## 6. 测试与评测

- [x] 6.1 新增任务账本、plan、trace、摘要、多订单测试；验证：`cd backend && ../.venv/Scripts/python.exe -m pytest -q` 全过
- [x] 6.2 跑改造后评测门禁，与基线对比；验证：通过率不低于 17/17，记录批次 id 与 p90
- [x] 6.3 复测 QA 矩阵的 `flow-multi_order`、`boundary-B13/B14/B16/B17`；验证：多订单合并生效，剩余缺口记录
- [x] 6.4 前端 build；验证：`cd frontend && npm run build` 通过

## 7. 收口

- [x] 7.1 `openspec validate agent-task-memory --strict`；验证：通过
- [x] 7.2 记录评测批次 id、pytest 结果、QA 复测结论；验证：写进 Results
- [ ] 7.3 评审通过后按 `/openspec-archive-change` 归档；验证：归档前任务全部勾选

## Results

- 基线：`B-20261025-080502-6ba235`，17/17，pass_rate 1.0，p90 1867ms。
- 改造后：`B-20261025-084138-6f9e17`，17/17，pass_rate 1.0，p90 2138ms；无 critical 失败。
- 测试：后端 `201 passed, 1 skipped`；评测机后端 `9 passed`；前端 build 通过。
- QA 矩阵：`207 pass / 21 scope / 0 gap / 0 warn`。B13/B14 多订单（同/不同手机号）、B16 重复确认、B17 撤回、flow multi_order 10/10 通过；B-001 改为按订单号查准确订单。
- 按用户决定暂不做场景扩张：A1 订单查询、A5 改期、B24 退款+推荐保持 v1 范围外，保留为后续可选项，需要时再开 change；手机号名下订单列表、工作台 trace UI、改写+理解合并调用也不在本轮。
