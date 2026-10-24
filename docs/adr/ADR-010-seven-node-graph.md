# ADR-010: 七节点图，语言重写独立成节点

- 状态：已接受
- 日期：2026-10-23
- 相关：ADR-008（被本 ADR 取代）；`backend/app/agent/graph.py`；`docs/designs/eval-separation-and-agent-capability-gaps.md`

## 背景

ADR-008 恢复了六节点编排：`screen → understand → lookup → verify → resolve → respond`。这次设计要求语言重写成为可观察、可评测的一步，并且改写失败要有四级降级。把改写塞进 `understand` 内部，trace 只能看到最终意图，看不到改写用了哪一级。

## 决策

1. 图改为七节点：`screen → rewrite → understand → lookup → verify → resolve → respond`。
2. `rewrite` 节点执行 L1 主路径、L1b 严格重试、L2 规则改写、L3 原话兜底，输出 `normalized_query`。
3. `understand` 只读 `normalized_query` 做意图与槽位抽取，不再自己改写。
4. 语义筛查与 `rewrite` 共用同一次模型调用，但代码与结果字段分开（`rewrite_result` 与 `semantic_screen_result`）。
5. ADR-008 标为「被 ADR-010 取代」。

## 备选方案

- **保持六节点，改写放在 understand 内部**：少一次模型调用，但改写级别不可观察，失败定位只能看意图结果。
- **八节点，语义筛查再独立成节点**：最清晰，但每轮多一次模型调用，和“最省 token”的目标冲突。

## 后果

- 退款主链路每轮多一次模型调用，约多一秒；闲聊路径再多一次 `respond`。
- trace 能直接看到每轮 `rewrite_level` 与降级原因。
- `graph.py`、`agent/state.py`、评测 trace 与测试都要同步七节点。
- ADR-008 不再描述当前图结构。
