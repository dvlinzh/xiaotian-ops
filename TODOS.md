# TODOS

由 /plan-eng-review 于 2026-10-23 提出（自动决策 R15：全部写入）。

## TODO-1: 评测仓库远程托管与 license
- **What**: 给 `../ttzmchatbot-eval/` 选远程 git 托管（GitHub 私有仓）与 license。
- **Why**: 目前仅本地 git；换机器或重装会丢评测机历史。
- **Pros**: 可备份、可回溯；多人可复核评测集。
- **Cons**: 多一个远程仓要维护；license 需要选择。
- **Context**: 设计文档 §1（两仓库结构）；Open Questions 第 3 条。3 个月后从 `git remote add` 开始。
- **Depends on**: 评测仓库骨架已建（本 wave）。

## TODO-2: 评测库自动清理
- **Why**: trace 全保留（已批准），批次多了 SQLite 会变大。
- **What**: 批次数超过阈值（如 50）时自动删最老批次或提示清理。
- **Pros**: 免手动维护；**Cons**: 引入定时/触发逻辑，v1 不必要。
- **Context**: 设计 §4「trace 保留」；已有手动 `DELETE /api/batches/{id}`。3 个月后看库体积决定。
- **Depends on**: 评测机上线并实际跑过若干批。

## TODO-3: 外部敏感词库评估
- **What**: 评估引入开源敏感词库（替换 v1 示例词表）的覆盖与误杀率。
- **Why**: v1 示例词表只覆盖对抗集用例，真实覆盖有限。
- **Pros**: 覆盖更广；**Cons**: 词库质量参差、可能引入误杀与维护负担。
- **Context**: 设计 §7「词表筛查」；3 个月后用评测机误杀率数据决定。
- **Depends on**: 对抗集与正常集跑出真实误杀数据。

## TODO-4: 工作台后续项
- **What**: 全局搜索、多工单切换、未读角标、移动端工作台。
- **Why**: 2026-10-23 设计评审为收口 v1 刻意延后；搜索与多工单是下一轮最可能补的体验缺口。
- **Pros**: v1 更瘦、实现更快；**Cons**: 会话多时只能靠分段与本地筛选，跨会话查单要逐条翻。
- **Context**: 搜索只保留顶栏槽位；多工单只显示最新未结；未读字段保留但界面不显示。
- **Depends on**: 工作台 v1 实现并通过双窗口联调。

## TODO-5: 工作台设计审计后续（2026-10-24）
- **What**: AI 处理步骤条（T12）、发送失败逐条重试（T13）与种子工单材料/金额矛盾（F9）已完成 2026-10-24；左栏分段与底部拥挤已修；剩余：材料图片消息 chip（F10）、主管顶栏密度（F11）、主管批量/排版/历史日期/客户 360（F12）。
- **Why**: 实现后设计审计已修第一眼、空态、抽屉 token 与可访问名称；这些仍影响 AI 解释性、发送恢复、材料一致性与主管操作。
- **Pros**: 交接时能看到 AI 进度、发送失败可只重发该条、材料状态不再自相矛盾。
- **Cons**: 涉及前后端契约与主管交互，工作量大于纯 CSS 修复。
- **Context**: 报告在 `~/.gstack/projects/dvlinzh-ttzmchatbot/designs/design-audit-20261024/design-audit-workbench.md`；计划任务 T12/T13；种子数据在 `backend/app/seed.py`。
- **Depends on**: 当前工作台 v1.1；无阻塞。

## TODO-6: 工作台低优先级可访问性（QA 2026-10-24）
- **What**: AI 步骤条折叠时 `aria-controls` 指向不存在的 `#wb-steps-body`；发送失败重试图标 22px，低于 44px 触控目标建议。
- **Why**: 读屏关联在默认折叠态无效；桌面触控目标偏小。
- **Pros**: 两处小改即可补齐语义与触控；**Cons**: 加大会改变失败气泡/输入条的紧凑布局。
- **Context**: QA 报告在 `~/.gstack/projects/dvlinzh-ttzmchatbot/qa-reports/run-20261024T055511Z/qa-report-localhost-2026-10-24.md`；ISSUE-002/003。
- **Depends on**: 无。
