# Proposal

## Why

`backend/app/agent/graph.py` 已经 1076 行，其中 `resolve` 约 460 行，把“办哪件事”和“怎么办”混在一个函数里。接下来要加多任务账本、场景路由和审计 trace，如果继续在这个结构上叠，改动会越来越难 review，也更难证明没有改坏原有退款链路。

同时，评测机的基线任务 8.3 / 9.3 一直标着“缺少改动前基线，未执行”。这次先补一次改造前基线，重构后再跑同一套用例，才能证明“行为不变”不是口头承诺。

## What Changes

- 运行改造前评测基线，保存批次 id、通过率、失败用例与报告。
- 把 `graph.py` 中的节点拆到 `backend/app/agent/nodes/`：`screen`、`rewrite`、`understand`、`lookup`、`verify`、`respond`。
- 把 `resolve` 拆成约 30 行的调度器，加 6 个处理器：`collect`、`confirm`、`evidence`、`handoff`、`quote`、`open`。
- 把 prompt 抽到 `backend/app/agent/prompts.py`。
- 把公共辅助函数抽到 `backend/app/agent/text.py`：JSON 解析、关键词兜底、槽位合并。
- `graph.py` 只保留 `build_graph` 接线与 `run_chat` 入口，目标 150 行以内。
- 不改变 API、数据库 schema、节点顺序、话术、状态机与评测用例。
- 不新增 `plan` 节点、任务账本、`agent_traces`、摘要、模型调用合并；这些留给下一 change `agent-task-memory`。

## Capabilities

### New Capabilities

- 无。这是纯结构重构，不改变 spec-level 行为；变更的 `.openspec.yaml` 已设置 `skip_specs: true`。

### Modified Capabilities

- 无。

## Impact

- 代码：`backend/app/agent/graph.py`；新增 `backend/app/agent/nodes/`、`backend/app/agent/resolve/`、`backend/app/agent/prompts.py`、`backend/app/agent/text.py`。
- 测试：现有 117 个后端测试保持不变；为每个节点/处理器补直接单测；前端 `npm run build` 保持通过。
- API 与数据库：无变化。
- 评测：改造前跑一次基线；重构后跑同一套用例，通过率不得下降。
- 风险：机械拆分会引入细微行为差异。用现有测试、评测基线和逐处理器单测兜底；发现差异先修复，不进入下一 change。
