# Architecture Decision Records

记录这条退款链路里不可逆、容易被后来者质疑的决策。每条 ADR 说明背景、决策、备选方案与后果；日常小改动不写 ADR。

| 编号 | 决策 | 状态 |
|---|---|---|
| [ADR-001](ADR-001-human-decides-money.md) | 退款决定与资金执行归人工，bot 只核验备料 | 已接受 |
| [ADR-002](ADR-002-hybrid-routing.md) | 对话采用混合路由，确定性流程优先 | 已接受 |
| [ADR-003](ADR-003-evidence-binding-gate.md) | 摘要门禁用确定性证据绑定，Jev 判断模型只留接口 | 已接受 |
| [ADR-004](ADR-004-ticket-dedupe-supplement.md) | 同一订单一张未结工单，追加信息作为独立补充 | 已接受 |
| [ADR-005](ADR-005-eval-app.md) | 评测系统做成独立页面，指标分层 | 已接受 |
| [ADR-006](ADR-006-remove-chroma.md) | v1 移除 ChromaDB 与 RAG | 已接受 |
| [ADR-007](ADR-007-evidence-storage.md) | 证明材料本地落盘，MVP 使用降级方案 | 已接受 |
| [ADR-008](ADR-008-six-node-graph.md) | 恢复六节点 LangGraph 编排 | 已接受 |

## 写法

- 文件名：`ADR-NNN-短横线英文标题.md`。
- 状态：提议 / 已接受 / 已废弃 / 被 ADR-NNN 取代。
- 内容：背景、决策、备选方案、后果。决策改变时新增一条 ADR，旧条目标「被取代」，不直接改写历史。
