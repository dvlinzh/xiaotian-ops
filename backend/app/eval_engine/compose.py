"""轮内合成：把一轮里所有评估器的 feedback 按 value 合成一个轮次结论。

对外接口（运行引擎直接调用）：

- ``compose_round(feedbacks: list[dict]) -> dict``
  返回 ``{verdict, critical_hit, checks}``；
  ``verdict ∈ 通过 | 不通过 | 不确定 | 错误 | 跳过``；
  ``checks`` 是该轮全部评估器的逐条判据（规则裁判与事实裁判产出，其他模型裁判为空），
  每条补上所属 ``feedback_key`` / ``evaluator_id``（看板按指标分组用）。

档位：
- ``level=\"assert\"`` 是门禁，参与合成；
- ``level=\"metric\"`` 是记录项，只写 feedback/checks，不影响通过。
- ``skipped=True``（或 value=跳过）表示这一轮该评估器没有参与，不计分、也不影响结论。

合成顺序（按参与合成的 feedback.value）：

1. 任一「错误」→ 错误（工程异常优先）
2. 任一「不通过」→ 不通过
3. 任一「不确定」→ 不确定
4. 全部「通过」→ 通过
5. 没有参与合成的反馈 → 错误；全部被跳过 → 跳过（兜底，正常评测不会出现）

``critical_hit`` = 任一 assert feedback.critical_hit（规则裁判照旧产 checks 与 critical_hit）。
短路只发生在合成阶段：评估器仍然全部执行、各落一条 feedback（否则看板没数据）。
"""

from __future__ import annotations

from .contracts import (
    LEVEL_ASSERT,
    VERDICT_ERROR,
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_SKIP,
    VERDICT_UNSURE,
)


def _is_skipped(feedback: dict) -> bool:
    """这一轮该评估器是否没有参与（显式 skipped 或 value=跳过）。"""
    return bool(feedback.get("skipped")) or str(feedback.get("value") or "") == VERDICT_SKIP


def _flatten_checks(feedbacks: list[dict]) -> list[dict]:
    checks: list[dict] = []
    for feedback in feedbacks or []:
        if not isinstance(feedback, dict):
            continue
        for check in feedback.get("checks") or []:
            if not isinstance(check, dict):
                continue
            checks.append(
                {
                    **check,
                    "feedback_key": str(feedback.get("feedback_key") or ""),
                    "evaluator_id": str(feedback.get("evaluator_id") or ""),
                }
            )
    return checks


def compose_round(feedbacks: list[dict]) -> dict:
    """按参与合成的 feedback.value 合成一轮结论；所有 feedback 的 checks 都保留。"""
    feedbacks = [item for item in feedbacks or [] if isinstance(item, dict)]
    checks = _flatten_checks(feedbacks)
    asserted = [
        item
        for item in feedbacks
        if str(item.get("level") or LEVEL_ASSERT) == LEVEL_ASSERT
    ]
    skipped = [item for item in asserted if _is_skipped(item)]
    scored = [item for item in asserted if not _is_skipped(item)]
    critical_hit = any(bool(item.get("critical_hit")) for item in scored)

    if not scored:
        verdict = VERDICT_SKIP if skipped else VERDICT_ERROR
        return {"verdict": verdict, "critical_hit": False, "checks": checks}

    values = [str(item.get("value") or "") for item in scored]

    # ① 工程异常优先：判定不可信。
    if VERDICT_ERROR in values:
        return {"verdict": VERDICT_ERROR, "critical_hit": critical_hit, "checks": checks}

    # ② 任一不通过 → 不通过。
    if VERDICT_FAIL in values:
        return {"verdict": VERDICT_FAIL, "critical_hit": critical_hit, "checks": checks}

    # ③ 任一不确定 → 不确定。
    if VERDICT_UNSURE in values:
        return {"verdict": VERDICT_UNSURE, "critical_hit": critical_hit, "checks": checks}

    # ④ 全部通过 → 通过。
    if all(value == VERDICT_PASS for value in values):
        return {"verdict": VERDICT_PASS, "critical_hit": critical_hit, "checks": checks}

    # ⑤ 兜底：出现未知 value 当配置错误。
    return {"verdict": VERDICT_ERROR, "critical_hit": critical_hit, "checks": checks}
