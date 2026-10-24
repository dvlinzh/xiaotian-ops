# ADR-008: 恢复六节点 LangGraph 编排

- 状态：被 ADR-010 取代
- 日期：2026-10-22
- 相关：`openspec/changes/refund-workbench-v1/design.md` Decision 3；`backend/app/agent/graph.py`；ADR-010

> 2026-10-23 更新：新增 `rewrite` 节点，图改为七节点；本 ADR 的六节点编排被 ADR-010 取代。

## 背景

设计文档写的是 `screen → understand → lookup → verify → resolve → respond` 六个节点，代码里实际是 `screen → understand → decide` 三个节点，其中 `decide` 一个函数约 285 行，把查单、报价、确认、材料、建单、转人工全做完了。图纸和房子对不上，测试也没法按阶段写。

## 决策

1. 按设计恢复六个节点：`screen`、`understand`、`lookup`、`verify`、`resolve`、`respond`。
2. 新增 `agent/state.py`，在节点之间传订单、规则、报价与决定。
3. 每轮顾客消息跑一遍图；会话状态保存当前模式（收集、待确认、待材料）。
4. `respond` 负责混合路由：确定性路径输出模板，开放表达交给 LLM。
5. 文档、OpenSpec 与代码保持同一套节点名。

## 备选方案

- **三节点 + 拆函数**：改动更小，但 LangGraph 的执行轨迹看不出查单、核验、建单阶段，演示时少一个可讲的点。
- **保持 285 行 decide**：能跑，但难以测试和维护，文档也无法自洽。

## 后果

- 需要设计节点之间的状态结构与分支边，改动比拆函数大。
- 执行轨迹可分阶段查看，评测与排障更容易定位。
- 节点拆分后，每个阶段的测试可以独立写，不再依赖整条对话。
