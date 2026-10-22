# 旧版退款链路设计评审记录（归档）

> 归档日期：2026-10-22。以下评审针对旧的「金额分档 + 直退」模型，已被当前设计取代，仅作历史记录。

<!-- 以下评审针对上一版「金额分档 + 直退」模型；本版已改为「核验 + 工单 + 人工执行」，评审结论仅作历史记录。 -->
<!-- gstack:office-hours:concerns:start -->
## Reviewer Concerns

Disposition: COMPLETED

Stop: PASS

No blocking findings remain. The 11 open minor finding(s) below are recorded for the user, not fixed.

### R3-1 — consistency (minor)

**Problem**

> The Constraints still require every 数字、对话、拒绝理由与细节 to carry the single label 「示例对话 · 记忆重建」, but the 来源标识 table assigns numbers the different label 「示例数字 · 非实测」 and reserves 「示例对话 · 记忆重建」 for dialogue and details; an implementer cannot tell which label numbers must carry.

**Remedy**

> Reword the constraint to require labels per the 来源标识 table (numbers → 示例数字 · 非实测; dialogue/details → 示例对话 · 记忆重建) instead of naming one label for all content.

### R3-2 — completeness (minor)

**Problem**

> The Success Criteria still test number provenance only ('所有数字都有来源性质标注；没有把示例数字伪装成实测'), while the constraint and 来源标识 table also require visible provenance on dialogue, refusal reasons, and details; a deliverable could satisfy the listed criteria while omitting the dialogue/detail labels.

**Remedy**

> Extend the Success Criteria to require visible provenance for all artifact content per the 来源标识 table, not just for numbers.

### R3-3 — clarity (minor)

**Problem**

> Persisting R2-4: whether the example amount tiers appear in the portfolio is still undecided. The matrix and its note present the tiers and require labeling '作品集中出现时同样标注', but Open Question 1 still asks '作品集里给不给示例档位？'; internal design scaffolding versus public portfolio content remains ambiguous.

**Remedy**

> Decide whether the example tiers are internal scaffolding only or shown in the prototype/deep card, and answer or remove Open Question 1 so it no longer contradicts the committed content.

### R3-4 — completeness (minor)

**Problem**

> Persisting R2-5: the escalation context package still has no required field checklist, and 上下文完整率 still has no denominator. What Makes This Cool promises '转人时带什么上下文' and metrics-refund.md must cover 上下文完整率, but no deliverable specifies the fields or the completeness denominator.

**Remedy**

> Define the escalation-context field checklist, require it in the handoff branch and the deep card, and use it as the denominator for 上下文完整率.

### R3-5 — clarity (minor)

**Problem**

> Persisting R2-6: the frequency-column rule remains undecided. Recommended Approach item 4 commits to 频次状态（记忆重建 / 待验证）, the legend says 待验证 is used in the index frequency column, and Open Question 2 still asks which label applies; no row-level rule is stated.

**Remedy**

> State the row-level rule for the frequency column and align Recommended Approach item 4, the legend, and Open Question 2 with it.

### R3-6 — clarity (minor)

**Problem**

> Persisting R2-7: AI 解决率 = 正确结果 + 用户认可 is still not operationalized. The design does not say whether both conditions are required, how 正确结果 is adjudicated, or what the numerator and denominator are; metrics-refund.md is only generically required to carry 口径.

**Remedy**

> State the numerator, denominator, and adjudication method, or explicitly require metrics-refund.md to define those components.

### R3-7 — clarity (minor)

**Problem**

> Persisting R2-8: 风险等级 (index column) and 风险排序 (Success Criteria) are still undefined and unmapped to L0–L3; it remains unclear whether risk level is the permission level, a separate rating, or derived from the 25 scenarios.

**Remedy**

> Define the risk scale and its mapping to L0–L3 (or state that it reuses them), and use the same term in Recommended Approach item 4 and the Success Criteria.

### R3-8 — feasibility (minor)

**Problem**

> Persisting R2-9: the Distribution Plan still claims the static HTML + Markdown portfolio opens locally by double-click, but on Windows the Markdown deliverables open as raw text; no HTML landing/index page or 'read on GitHub/Pages' note was added.

**Remedy**

> Provide an HTML landing page linking the rendered docs, or state that Markdown is read on GitHub/Pages and adjust the double-click claim.

### R3-9 — feasibility (minor)

**Problem**

> Persisting R2-10: the main interactive artifact remains prototype/refund-chat.html at the repo root while the other deliverables live under docs/portfolio/, and the optional Pages deployment still has no stated source root, so a docs-based deployment omits the prototype and a root deployment mixes portfolio and repository files.

**Remedy**

> Move the prototype under docs/portfolio/ or name the deployment source root and link the prototype from the portfolio index.

### R3-10 — completeness (minor)

**Problem**

> Persisting R2-11: the index still commits to marking 10 MVP scenarios with no provisional-provenance note or selection criteria, while the Cross-Model Perspective states the MVP ranking has no evidence; an interviewer may read the 10 as evidence-based.

**Remedy**

> Add a provisional provenance note or selection criteria for the 10 MVP and align the Success Criteria with that caveat.

### R3-11 — clarity (minor)

**Problem**

> The new boundary paragraph says 't ≤ 2h 一律走 L3 行' without qualifying 可逆性, while the matrix still assigns 只读查询 L0 and 可回滚写 L1 for 任意 时效; read literally the note contradicts those rows at t ≤ 2h. The table itself is unambiguous, but the explanatory sentence is not.

**Remedy**

> Qualify the sentence to 规则明确、不可逆 refunds, e.g. '规则明确、不可逆时 t ≤ 2h 一律走 L3 行'.

### Prior finding evidence

**R2-2 → R3-1 (persisting)**

> Constraints still reads '所有数字、对话、拒绝理由与细节都必须在成品中带可见的「示例对话 · 记忆重建」标识' while the 来源标识 table assigns 示例数字 · 非实测 to 指标表每行/样机中的指标注释; the round-3 changes did not touch this conflict.

**R2-3 → R3-2 (persisting)**

> Success Criteria still reads '所有数字都有来源性质标注；没有把示例数字伪装成实测', with no dialogue/detail provenance criterion.

**R2-4 → R3-3 (persisting)**

> Open Question 1 still asks '作品集里给不给示例档位？' while the matrix note only says the tiers are labeled '作品集中出现时同样标注', without deciding whether they appear.

**R2-5 → R3-4 (persisting)**

> No field checklist for the escalation context package and no denominator for 上下文完整率 were added; What Makes This Cool still promises '转人时带什么上下文'.

**R2-6 → R3-5 (persisting)**

> Recommended Approach item 4 still says 频次状态（记忆重建 / 待验证）, the legend maps 待验证 to 索引的频次列, and Open Question 2 still asks which label applies; no row-level rule is stated.

**R2-7 → R3-6 (persisting)**

> Item 3 still only requires '每项带口径、来源性质、证伪条件'; numerator, denominator, and adjudication for AI 解决率 remain unspecified.

**R2-8 → R3-7 (persisting)**

> Item 4's 风险等级 and the Success Criteria's 风险排序 remain undefined and unmapped to L0–L3.

**R2-9 → R3-8 (persisting)**

> The Distribution Plan still says '静态 HTML + Markdown 放在仓库，本地双击即可打开'; no landing page or read-on-GitHub statement was added.

**R2-10 → R3-9 (persisting)**

> Deliverable 1 is still 'prototype/refund-chat.html' outside docs/portfolio/, and the Distribution Plan names no deployment source root or index link.

**R2-11 → R3-10 (persisting)**

> Item 4 still commits to 标出 10 条 MVP with no provisional-provenance note or selection criteria, while the Cross-Model Perspective says the MVP ranking has no evidence.
<!-- gstack:office-hours:concerns:end -->
