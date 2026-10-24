# Proposal: 评测机独立为兄弟仓库 + 七节点能力补齐

## Why

评测机是开发工具却被做成了产品内页面（与 ADR-005 时代的产品假设冲突），且规格里写明的语言重写与敏感内容筛查在代码中缺失（审计确认 18 条缺口）。三件事必须在一次变更里收口：评测机独立、两条能力补齐、缺口关闭——用户已批准设计文档 `docs/designs/eval-separation-and-capability-gaps.md`（含 Eng Review 修订），本 change 是其可执行规格。

## What Changes

- **评测机独立**：产品仓库移除全部评测代码（`/eval` 页、eval_api、eval_engine、Eval* 模型、评测测试）；新建兄弟仓库 `../ttzmchatbot-eval/`（独立 git、独立 venv、独立 SQLite），白盒 import 产品 `run_chat`，`PRODUCT_ROOT` 定位产品 `backend/`，启动自检。
- **七节点图**：`screen → rewrite → understand → lookup → verify → resolve → respond`（ADR-010）；`rewrite` 执行 L1/L1b/L2/L3 四级降级，输出 `normalized_query`，只服务意图识别；blocked 与 awaiting_* 模式直接透传（Eng Review A1）。
- **敏感筛查三层动作**：词表命中直接拦；LLM 语义置信度 ≥0.8 直接拦；<0.8 澄清一次、同会话第二次低置信转人工（无单时先收集再建单，Eng Review A2）；全部动作写 `screening_events` 审计（HMAC 哈希不留原文）。
- **17 条规格缺口修复**（#17 显式延后）：工单字段（intent/source/规则快照/可选字段）、状态机补转换（含 bot 建单走 `new→escalated/new→evidence_needed`）、优先级风险规则、SLA 配置化、工作台展示、转人工摘要含材料状态。
- **数据库迁移**：`migrate_ticket_columns.py` 备份后 ALTER TABLE（新列全部 nullable 或带默认，Eng Review A3）；`seed --force` 保留作演示重置。
- **评测机功能对齐参考实现**：YAML 测试集唯一来源（带 enabled）、白盒跑批 + trace、规则 + LLM 裁判（Jev，事实口径）+ 人工评审 + 校准（50–100 条、≥90% 准入门禁）、CLI 门禁（未校准默认阻断 + 显式逃生开关）、批次 DELETE 手动清理。
- **双 dev 脚本**：产品 `scripts/dev_product.py`、评测机 `scripts/dev_eval.py`；不做 dev_all。

**BREAKING**：产品 `/eval` 路由与评测 API 移除；评测用例存储从产品 SQLite 迁到 YAML（提供导出脚本）。

## Capabilities

### New Capabilities

（无——本次全部落在既有能力域的修订上。）

### Modified Capabilities

- `refund-intake`：新增语言重写节点（四级降级）与敏感内容筛查（词表 + LLM 语义 + 澄清/转人工）的 requirement；「输入筛查」补齐 sensitive content 场景；七节点服务端 Agent 驱动。
- `refund-ticket`：工单新增 intent/source 必填字段、规则快照补全、priority 风险规则、状态机补 `refund_pending→rejected` 与 bot 建单 `new→escalated/new→evidence_needed`（system 角色）、关闭校验 assignee 与自动附加、SLA 配置化。
- `refund-workbench`：工单详情展示 intent/source/规则 ID 与来源/规范诉求/AI 不确定点；队列 overdue 标记；full_context_link 站内链接。
- `refund-eval`：评测系统从产品内页面改为独立仓库开发工具；YAML 测试集唯一来源；白盒跑批 + trace；规则 + Jev 事实口径裁判 + 人工评审 + 校准；CLI 门禁含 High 层指标与未校准阻断。

## Impact

- 产品仓库：`backend/app/`（agent/models/services/api/schemas/seed）、`backend/scripts/`（新增迁移与导出脚本、删除 eval_gate）、`frontend/src/`（删除评测页与导航）、`scripts/dev_product.py`（新）、`TODOS.md`（新）。
- 兄弟仓库 `../ttzmchatbot-eval/`：全新（backend eval_app + frontend + testsets + scripts + README）。
- 数据库：产品 `app.db` 加列（迁移脚本）；产品库删除评测表；评测机独立 SQLite。
- 文档：ADR-009/010 已记录；`context.md` 术语已更新；README×2 更新启动方式。
- 依赖：评测机复用产品 requirements；Jev 凭据经评测机 `.env`；无新第三方包。
