# Architecture Decision Records

记录这条退款链路里不可逆、容易被后来者质疑的决策。每条 ADR 说明背景、决策、备选方案与后果；日常小改动不写 ADR。

| 编号 | 决策 | 状态 |
|---|---|---|
| [ADR-001](ADR-001-human-decides-money.md) | 退款决定与资金执行归人工，bot 只核验备料 | 已接受 |
| [ADR-002](ADR-002-hybrid-routing.md) | 对话采用混合路由，确定性流程优先 | 已接受 |
| [ADR-003](ADR-003-evidence-binding-gate.md) | 摘要门禁用确定性证据绑定，Jev 判断模型只留接口 | 已接受 |
| [ADR-004](ADR-004-ticket-dedupe-supplement.md) | 同一订单一张未结工单，追加信息作为独立补充 | 已接受 |
| [ADR-005](ADR-005-eval-app.md) | 评测系统做成独立页面，指标分层 | 被 ADR-009 取代（入口与归属部分） |
| [ADR-006](ADR-006-remove-chroma.md) | v1 移除 ChromaDB 与 RAG | 已接受 |
| [ADR-007](ADR-007-evidence-storage.md) | 证明材料本地落盘，MVP 使用降级方案 | 已接受 |
| [ADR-008](ADR-008-six-node-graph.md) | 恢复六节点 LangGraph 编排 | 被 ADR-010 取代 |
| [ADR-009](ADR-009-eval-system-as-dev-tool.md) | 评测机独立为开发工具，不再作为产品页面 | 已接受 |
| [ADR-010](ADR-010-seven-node-graph.md) | 七节点图，语言重写独立成节点 | 已接受 |
| [ADR-011](ADR-011-customer-facing-human-persona.md) | 对客不主动挑明身份，被问是否真人时如实回答 | 已接受 |
| [ADR-012](ADR-012-plan-node-and-task-ledger.md) | 八节点图、任务账本与审计 trace | 已接受 |
| [ADR-013](ADR-013-model-first-fact-fixed-replies.md) | 回复策略反转为模型优先、事实固定 | 已接受 |
| [ADR-014](ADR-014-multi-task-and-scenario-cards.md) | 多任务同轮处理与场景任务卡 | 已接受 |

## 写法

- 文件名：`ADR-NNN-短横线英文标题.md`。
- 状态：提议 / 已接受 / 已废弃 / 被 ADR-NNN 取代。
- 内容：背景、决策、备选方案、后果。决策改变时新增一条 ADR，旧条目标「被取代」，不直接改写历史。
