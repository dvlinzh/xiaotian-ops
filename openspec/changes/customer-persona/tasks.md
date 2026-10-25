# Tasks

## 1. 基线与口径

- [x] 1.1 在 `../ttzmchatbot-eval/backend` 跑一次改造前评测，记录批次 id、通过率、失败用例；验证：批次可查，作为本 change 的对照（基线为改造前快照 `QA-20261025`）
- [x] 1.2 导出 `QA-20261025` 中与人设/口吻相关的 11 条意见，按用例整理成验收清单；验证：见 `review-map.md`

## 2. 文档与决策

- [x] 2.1 新增 `docs/adr/ADR-011-customer-facing-human-persona.md`，更新 `docs/adr/README.md`；验证：ADR 通过评审，状态为已接受
- [x] 2.2 更新 `docs/refund-chain-design.md` 的对话原则；验证：不再出现自相矛盾的「客服助手」对客表述
- [x] 2.3 更新 `context.md` 的「对客身份」「措辞层」术语；验证：术语表与设计文档一致

## 3. 话术层

- [x] 3.1 新增 `backend/app/agent/persona.py`，实现 `render(kind, facts, context)` 与每类 2–4 个模板；验证：单测覆盖模板选择与事实逐字保持
- [x] 3.2 修改 `backend/app/agent/prompts.py` 的 `RESPOND_SYSTEM_PREFIX`：真人化口吻、不主动挑明身份、被问是否真人时如实回答、不主动提退款、关键事实只读；验证：prompt 快照/单测更新
- [x] 3.3 改 `resolve/open.py`：招呼、含糊、闲聊/超范围、无效订单、身份追问按评审意见；验证：对应测试与 QA 用例通过
- [x] 3.4 改 `resolve/evidence.py` 与 `quote.py` 的材料/规则说明为供应商口径；验证：B06 相关测试与 QA 用例通过
- [x] 3.5 拆 `resolve/__init__.py` 的 `wants_human` 分支：新增 `persona_human` 处理器，对客不宣布转接；验证：要人场景不出现「转给领导/转人工/帮您转接」，内部仍建 handoff 与审计
- [x] 3.6 更新断言旧文案的 pytest；验证：`cd backend && ../.venv/Scripts/python.exe -m pytest -q` 全过

## 4. 评测口径

- [x] 4.1 生成 `qa-matrix-2026-10-26.json`（或等价更新脚本），把 greeting/ambiguous/offtopic/human/invalid_order/B06 的 `expected` 改为评审意见口径；验证：不删除 `qa_comments` / `qa_tasks` / `qa_case_status`
- [x] 4.2 用 v2 快照跑同一套评测，记录批次 id 与前后对比；验证：人设相关用例按新口径通过，其他用例不回归
- [x] 4.3 浏览器复测招呼、含糊、闲聊、无效订单、要人、材料；验证：顾客侧回复符合 spec，无 chatbot 自述

## 5. 收口

- [x] 5.1 `openspec validate customer-persona --strict`；验证：通过
- [x] 5.2 记录评测批次 id、pytest 结果、浏览器复测结论；验证：写进本文件的 Results
- [ ] 5.3 评审通过后按 `/openspec-archive-change` 归档；验证：归档前任务全部勾选

## Results

- 已实现：`persona.py`、prompt 身份与口吻、招呼/含糊/闲聊/无效订单/身份追问、要人分支、材料口径、前端欢迎语。
- 测试：后端 `193 passed, 1 skipped`（改造后；改造前基线为 `QA-20261025`）；评测机后端 `9 passed`。
- 评测：改造后 QA 矩阵 `193 pass / 2 warn / 21 scope / 12 gap / 0 fail`。新快照 `qa-matrix-2026-10-26.json`；批次 `QA-20261025` 已原地更新，23 条意见、23 条任务、12 条审阅状态保留。
- 浏览器复测：招呼、身份追问、要人、售前问询符合 spec；前端欢迎语不再自称客服助手、不主动提退款。
- 未完成（后续 change）：B16 重复确认、B17 撤单、B13/B14 多订单合并、B24 退款+推荐、订单查询与改期受理。
