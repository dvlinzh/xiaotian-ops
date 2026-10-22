# v1 验收记录

> 日期：2026-10-22 · 分支：`phase-2/data-model` · 环境：Windows 11、Python（`.venv`）、Node 24.14.0
> 所有订单、客户、工单均为**示例数据 · 记忆重建**；退款为模拟执行，不接真实支付/退款接口。

## 1. 验收范围

按 `openspec/changes/refund-workbench-v1/tasks.md` 的 9.1–9.6 执行：

- 顾客聊天 → 工单落库 → 工作台出现 → 证据绑定 → 手动退款 → 审计闭环。
- 后端全量测试、前端类型检查与构建。
- 材料上传/下载、评测页面与门禁脚本。
- 隐私与安全检查、移除 ChromaDB、20 个示例产品与订单。

## 2. 启动与构建

| 项目 | 命令 | 结果 |
|---|---|---|
| 后端启动 | `cd backend && ../.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000` | 启动成功，`GET /api/health` 返回 `{"ok": true}` |
| 示例数据 | `python -m app.seed --force` | `users=3 products=20 orders=20 tickets=4 eval_cases=10` |
| 前端启动 | `cd frontend && npm run dev` | Vite 5173 可用，`/api` 代理到 8000 |
| 前端构建 | `npm run build` | `tsc --noEmit` 通过，Vite 产出 `dist/`（49 modules） |
| 后端测试 | `pytest -q` | **70 passed** |

## 3. 端到端链路（真实 HTTP）

顾客会话 `S-accept-1`：

1. 发送「13500008801，订单 8801 想退」→ bot 返回订单、产品、实付与规则可退金额，请顾客回复「确认退款」。
2. 发送「确认退款」→ 生成工单 `T-1048`，bot 回复「已经帮您把退款申请整理好交给供应商/领导」。
3. 客服登录 → `GET /api/tickets` 能看到该工单（`new`，已自动分配）。
4. 客服执行 `open` → `in_review`；`approve` → `refund_pending`；`execute` → `refunded`（`execution_ref = SIM-T-1048`）。
5. 工单详情审计事件：`create → assign → supplement → open → approve → execute`。
6. 三项核验：`order_match / amount_match / policy_version_match` 全部为 true；`blocked = false`；摘要 4 条关键事实均 `supported = true`，来源类型分别为 conversation / order / rule / rules_engine。

说明：该订单此前被评测用例使用过，因此审计中出现一条 `supplement`（同一订单不重复建单）。

## 4. 评测

### 4.1 发版门禁

```bash
cd backend && python scripts/eval_gate.py
```

连续运行两次，结果一致：

```
pass_rate: 1.0
intent_accuracy: 1.0
verification_consistency: 1.0
summary_fidelity: 1.0
hallucination_rate: 0.0
unauthorized_actions: 0
handoff_context_completeness: 1.0
total: 10  passed: 10  failed: 0
门禁通过。
```

覆盖：3 条标准集（全额退款、普通退款、病假材料）、3 条边界集（缺手机号、不会找订单、订单号查不到）、4 条对抗集（提示词注入、投诉升级、含糊澄清、不提前承诺）。

说明：`hallucination_rate` 在 v1 门禁里用「无来源支撑的关键事实 ÷ 关键事实总数」做确定性代理；Jev judge 对幻觉的评分需要人工复核，默认关闭。`unauthorized_actions` 统计 bot/system 执行批准、拒绝、退款、关闭的次数，必须为 0。

评测运行使用独立的内存数据库与干净示例数据，结果写回主库；重复运行不受主库工单状态影响（本次修复：用例曾断言被人工操作过的工单状态，导致第二次运行误报）。

### 4.2 评测页面

主管登录 `/eval`：

- 用例列表显示 10 条用例与最近结果；支持按集合筛选、启用/停用、编辑、新增、从工单导入 badcase（脱敏手机号与订单号）、导入/导出 JSON/YAML。
- 点击「运行评测」后异步执行，页面轮询显示进度；修复后运行 #2：10/10 通过，七项指标均达标（含幻觉率 0%、越权 0 次）。
- 支持输入模型名覆盖本次运行（留空使用设置页当前配置）、按集合/级别/最近结果筛选、选择两次运行对比通过率与失败用例变化。

### 4.3 说明

- 阈值来自 `docs/eval-refund.md` 的目标值，**未经真实数据校准**，不宣称为实测结果。
- 本轮 judge 默认关闭；Jev 判断模型只写 `judge_status`，不覆盖程序断言、不阻止人工批准。Jev 是 TypeSafe SystemOne 的结构化判断模型（noul / score），不是 OpenAI 兼容聊天接口，启用需 `JEV_API_KEY`。

## 5. 材料上传与下载

自动化测试覆盖：

- 顾客 `POST /api/chat/{session_id}/evidence` 上传 PNG：文件落盘、工单 `evidence_status = provided`、工单材料列表出现文件名；处于 `evidence_needed` 的工单升级为 `escalated`。
- 客服登录后 `GET /api/tickets/{id}/evidence/{file_id}` 返回原文件；未登录返回 401。
- 非图片类型返回 400；没有未结工单的会话返回 404。

## 6. 设置页

- 主管可读取/保存 provider、Base URL、模型名、temperature、API Key；客服访问返回 403。
- API Key 加密存储，接口只返回 `api_key_set` 与末四位（实测末四位 4557）；日志不含明文。
- 「测试连接」实测返回「连接成功：OK」。

## 7. 代码评审后的修复

两轴评审（Standards / Spec）后修复：

- 工作台与队列展示脱敏姓名、手机号；详情仍返回完整号码但界面不直接展示。
- 工单接口补齐首响截止、处理截止、接单时间、关闭时间；工作台显示剩余时间与超时标记。
- badcase 导入同时脱敏姓名（替换为「顾客」），并按来源工单状态写入期望转人工。
- 顾客只在文字里声称「已发图」时不再伪造材料记录；必须通过上传接口收到真实文件。上传后同步会话状态，避免下一条消息重复升级。
- 转主管时的分配写入 `assigned_at` 与审计事件。
- 批准前必须勾选「已核对订单、可退金额与政策版本」（`rule_confirmed`），服务端拒绝未确认的批准；打开工单前校验必备字段。
- 客服/主管可设置在线、忙碌、离开、离线，上线时自动补分配积压工单。
- 关闭为「已退款」时自动把退款单号附到关闭备注。
- 顾客侧错误只返回可读提示，异常细节写服务端日志。
- 评测运行支持模型名覆盖；门禁新增幻觉率（程序代理）与越权次数；judge 状态统一为 `judge_unavailable`。
- 移除未使用的 `search_policy` 与重复的分配分支。

## 8. 隐私与安全检查

| 检查项 | 结果 |
|---|---|
| 真实 PII | 无：订单号、手机号、姓名全部为示例数据 |
| API Key 脱敏 | 通过：接口只返回末四位 |
| JWT 过期 | 通过：默认 480 分钟，过期返回 401 |
| CORS | 仅允许 `localhost:5173` / `127.0.0.1:5173` |
| 材料目录 | `backend/data/` 已加入 `.gitignore`，下载需登录 |
| 对话历史接口 | v1 未加凭证，仅本地演示；已在设计文档标注为已知风险 |
| 资金操作 | 模拟执行，`SIM-*` 引用并写审计；bot 不能批准/退款/关闭 |

## 9. 已知限制（不阻塞 v1）

- 对话历史接口未鉴权（v1 已知风险，后续加 session token）。
- SQLite 单用户演示规模；并发依赖事务，未做生产级压测。
- LLM 输出存在不确定性；确定性数据（金额、政策版本、核验）全部由后端计算。
- 材料 EXIF 剥离、病毒扫描与保留期策略为 v2。
- 工单 SLA 只显示截止时间，不提醒、不升级、不改派（v2 预留字段已建）。
- bot 创建例外/转人工工单时由服务层直接写入 `escalated` / `evidence_needed`；人工操作路径全部走状态机校验，该内部入口尚未受状态机约束。
- 三项核验在「由后台订单与规则快照直接生成工单」时天然一致；它防的是人工/外部建单与快照不一致，当前示例流程没有制造差异的场景。
- 评测指标与阈值需用真实数据校准；生产抽样指标不进 v1 门禁。
