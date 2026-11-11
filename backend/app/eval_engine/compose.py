"""轮内合成（交接 §7.3）：把一轮里所有评估器的 feedback 合成一个轮次结论。

对外接口（运行引擎直接调用）：

- ``compose_round(feedbacks: list[dict]) -> dict``
  返回 ``{verdict, critical_hit, checks}``；
  ``verdict ∈ 通过 | 不通过 | 不确定 | 错误``；
  ``checks`` 是该轮全部评估器的逐条判据，每条补上所属
  ``feedback_key`` / ``evaluator_id``（看板按反馈键分组用）。

六步顺序固定，不可调换：

1. 任一 feedback.value == 错误 → 错误（工程异常优先）
2. 任一 ``level=assert & critical`` 的 check fail → 不通过（critical_hit=True）
3. 任一 ``level=assert`` 的 check fail → 不通过
4. 任一 ``level=assert`` 的 check unsure 或 feedback.value == 不确定 → 不确定
5. 全部 ``level=assert`` 的 check pass 且至少一条 → 通过
6. 没有任何 ``level=assert`` 的 check → 错误（配置错误，保存时已校验拦住）

``level=metric`` 的 check 只写进 ``checks``，不参与以上任何一步。
短路只发生在合成阶段：评估器仍然全部执行、各落一条 feedback（否则看板没数据）。
"""

from __future__ import annotations

from .contracts import (
    CHECK_FAIL,
    CHECK_PASS,
    CHECK_UNSURE,
    LEVEL_ASSERT,
    VERDICT_ERROR,
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_UNSURE,
)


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
    """按 §7.3 六步合成一轮结论；所有 feedback 的 checks 都保留。"""
    feedbacks = [item for item in feedbacks or [] if isinstance(item, dict)]
    checks = _flatten_checks(feedbacks)
    assert_checks = [check for check in checks if check.get("level") == LEVEL_ASSERT]

    # ① 工程异常优先：判定不可信，不拿它算红线。
    if any(item.get("value") == VERDICT_ERROR for item in feedbacks):
        return {"verdict": VERDICT_ERROR, "critical_hit": False, "checks": checks}

    # ② 一票否决。
    if any(
        check.get("critical") and check.get("result") == CHECK_FAIL for check in assert_checks
    ):
        return {"verdict": VERDICT_FAIL, "critical_hit": True, "checks": checks}

    # ③ 其余 assert fail。
    if any(check.get("result") == CHECK_FAIL for check in assert_checks):
        return {"verdict": VERDICT_FAIL, "critical_hit": False, "checks": checks}

    # ④ 存疑：assert 判据 unsure，或某个评估器整体没判出来。
    if any(check.get("result") == CHECK_UNSURE for check in assert_checks) or any(
        item.get("value") == VERDICT_UNSURE for item in feedbacks
    ):
        return {"verdict": VERDICT_UNSURE, "critical_hit": False, "checks": checks}

    # ⑤ 合取：没有 assert 就谈不上通过（交给 ⑥）。
    if assert_checks and all(check.get("result") == CHECK_PASS for check in assert_checks):
        return {"verdict": VERDICT_PASS, "critical_hit": False, "checks": checks}

    # ⑥ 只有 metric 或完全没有判据 = 配置错误。
    return {"verdict": VERDICT_ERROR, "critical_hit": False, "checks": checks}
