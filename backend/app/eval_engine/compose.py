"""轮内合成：把一轮里所有评估器的 feedback 按 value 合成一个轮次结论。

对外接口（运行引擎直接调用）：

- ``compose_round(feedbacks: list[dict]) -> dict``
  返回 ``{verdict, critical_hit, checks}``；
  ``verdict ∈ 通过 | 不通过 | 不确定 | 错误``；
  ``checks`` 是该轮全部评估器的逐条判据（规则裁判产出，模型裁判为空），
  每条补上所属 ``feedback_key`` / ``evaluator_id``（看板按反馈键分组用）。

合成顺序（按 feedback.value）：

1. 任一「错误」→ 错误（工程异常优先）
2. 任一「不通过」→ 不通过
3. 任一「不确定」→ 不确定
4. 全部「通过」→ 通过
5. 没有反馈 → 错误

``critical_hit`` = 任一 feedback.critical_hit（规则裁判照旧产 checks 与 critical_hit）。
短路只发生在合成阶段：评估器仍然全部执行、各落一条 feedback（否则看板没数据）。
"""

from __future__ import annotations

from .contracts import VERDICT_ERROR, VERDICT_FAIL, VERDICT_PASS, VERDICT_UNSURE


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
    """按 feedback.value 合成一轮结论；所有 feedback 的 checks 都保留。"""
    feedbacks = [item for item in feedbacks or [] if isinstance(item, dict)]
    checks = _flatten_checks(feedbacks)
    critical_hit = any(bool(item.get("critical_hit")) for item in feedbacks)

    if not feedbacks:
        return {"verdict": VERDICT_ERROR, "critical_hit": False, "checks": checks}

    values = [str(item.get("value") or "") for item in feedbacks]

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
