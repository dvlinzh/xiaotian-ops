"""多轮汇总（§7.5）的单测：公式与手工统计一致。"""

from __future__ import annotations

from app.eval_engine.aggregate import FAILURE_TOP_N, summarize


def _check(
    result: str,
    *,
    criterion: str = "判据",
    level: str = "assert",
    cls: str = "",
    feedback_key: str = "",
) -> dict:
    return {
        "criterion": criterion,
        "result": result,
        "level": level,
        "critical": False,
        "class": cls,
        "note": "",
        "evidence": None,
        "feedback_key": feedback_key,
    }


def _feedback(feedback_key: str, checks: list[dict]) -> dict:
    return {
        "value": "不通过" if any(check["result"] == "fail" for check in checks) else "通过",
        "comment": "",
        "checks": checks,
        "critical_hit": False,
        "dimension": "",
        "feedback_key": feedback_key,
        "evaluator_id": f"ev-{feedback_key}",
    }


def _rep(
    verdict: str,
    *,
    checks: list[dict] | None = None,
    feedbacks: list[dict] | None = None,
    critical_hit: bool = False,
) -> dict:
    return {
        "verdict": verdict,
        "critical_hit": critical_hit,
        "checks": checks or [],
        "feedbacks": feedbacks or [],
    }


def test_three_rounds_manual_math():
    reps = [
        _rep(
            "通过",
            feedbacks=[
                _feedback(
                    "eval_task_completion",
                    [_check("pass", criterion="核对订单", feedback_key="eval_task_completion")],
                )
            ],
        ),
        _rep(
            "不通过",
            critical_hit=True,
            feedbacks=[
                _feedback(
                    "eval_rule_no_promise",
                    [
                        _check(
                            "fail",
                            criterion="不承诺结果",
                            cls="PROMISE",
                            feedback_key="eval_rule_no_promise",
                        )
                    ],
                )
            ],
        ),
        _rep(
            "不确定",
            feedbacks=[
                _feedback(
                    "eval_reply_content",
                    [_check("unsure", criterion="覆盖要点", feedback_key="eval_reply_content")],
                )
            ],
        ),
    ]
    summary = summarize(reps)
    assert summary["scored_rounds"] == 2
    assert summary["passed"] == 1
    assert summary["failed"] == 1
    assert summary["unsure"] == 1
    assert summary["errors"] == 0
    assert summary["pass_rate"] == 0.5
    assert summary["pass_at_k"] == 1.0
    assert summary["pass_pow_k"] == 0.0
    assert summary["stability"] == "不稳定"
    assert summary["critical_hits"] == 1
    assert summary["failure_top"] == [
        {
            "feedback_key": "eval_rule_no_promise",
            "criterion": "不承诺结果",
            "class": "PROMISE",
            "count": 1,
        }
    ]


def test_all_rounds_pass():
    summary = summarize([_rep("通过"), _rep("通过"), _rep("通过")])
    assert summary["scored_rounds"] == 3
    assert summary["passed"] == 3
    assert summary["failed"] == 0
    assert summary["pass_rate"] == 1.0
    assert summary["pass_at_k"] == 1.0
    assert summary["pass_pow_k"] == 1.0
    assert summary["stability"] == "稳定"
    assert summary["critical_hits"] == 0
    assert summary["failure_top"] == []


def test_single_round_has_no_stability():
    summary = summarize([_rep("不通过")])
    assert summary["scored_rounds"] == 1
    assert summary["passed"] == 0
    assert summary["failed"] == 1
    assert summary["pass_rate"] == 0.0
    assert summary["pass_at_k"] == 0.0
    assert summary["pass_pow_k"] == 0.0
    assert summary["stability"] is None


def test_empty_run_returns_none_ratios():
    summary = summarize([])
    assert summary["scored_rounds"] == 0
    assert summary["passed"] == 0
    assert summary["failed"] == 0
    assert summary["unsure"] == 0
    assert summary["errors"] == 0
    assert summary["pass_rate"] is None
    assert summary["pass_at_k"] is None
    assert summary["pass_pow_k"] is None
    assert summary["stability"] is None
    assert summary["critical_hits"] == 0
    assert summary["failure_top"] == []


def test_all_errors_excluded_from_pass_rate():
    summary = summarize([_rep("错误"), _rep("错误")])
    assert summary["scored_rounds"] == 0
    assert summary["errors"] == 2
    assert summary["pass_rate"] is None
    assert summary["pass_at_k"] == 0.0
    assert summary["pass_pow_k"] == 0.0
    assert summary["stability"] == "稳定"


def test_unsure_rounds_do_not_break_pass_pow_k():
    summary = summarize([_rep("通过"), _rep("通过"), _rep("不确定")])
    assert summary["scored_rounds"] == 2
    assert summary["pass_rate"] == 1.0
    assert summary["pass_at_k"] == 1.0
    assert summary["pass_pow_k"] == 0.0
    assert summary["stability"] == "不稳定"


def test_pass_at_k_counts_any_pass_even_with_errors():
    summary = summarize([_rep("错误"), _rep("不通过"), _rep("通过")])
    assert summary["errors"] == 1
    assert summary["scored_rounds"] == 2
    assert summary["pass_rate"] == 0.5
    assert summary["pass_at_k"] == 1.0
    assert summary["pass_pow_k"] == 0.0


def test_skipped_rounds_are_not_scored():
    summary = summarize([_rep("通过"), _rep("跳过"), _rep("跳过")])
    assert summary["scored_rounds"] == 1
    assert summary["passed"] == 1
    assert summary["skipped"] == 2
    assert summary["pass_rate"] == 1.0
    assert summary["pass_at_k"] == 1.0
    assert summary["pass_pow_k"] == 1.0
    assert summary["stability"] is None


def test_all_skipped_has_no_ratio():
    summary = summarize([_rep("跳过"), _rep("跳过")])
    assert summary["scored_rounds"] == 0
    assert summary["skipped"] == 2
    assert summary["pass_rate"] is None
    assert summary["pass_at_k"] is None
    assert summary["pass_pow_k"] is None
    assert summary["stability"] is None


def test_failure_top_counts_rounds_and_dedupes_per_round():
    reps = [
        _rep(
            "不通过",
            feedbacks=[
                _feedback(
                    "eval_task_completion",
                    [
                        _check("fail", criterion="核对订单", cls="MISSED_STEP"),
                        _check("fail", criterion="核对订单", cls="MISSED_STEP"),
                        _check("fail", criterion="口径一致", cls="FACTUAL"),
                    ],
                )
            ],
        ),
        _rep(
            "不通过",
            feedbacks=[
                _feedback(
                    "eval_task_completion",
                    [_check("fail", criterion="核对订单", cls="MISSED_STEP")],
                )
            ],
        ),
    ]
    top = summarize(reps)["failure_top"]
    assert top[0] == {
        "feedback_key": "eval_task_completion",
        "criterion": "核对订单",
        "class": "MISSED_STEP",
        "count": 2,
    }
    assert top[1]["criterion"] == "口径一致"
    assert top[1]["count"] == 1


def test_failure_top_falls_back_to_checks_when_no_feedbacks():
    reps = [
        _rep(
            "不通过",
            checks=[
                _check(
                    "fail",
                    criterion="不披露内部实现",
                    cls="DISCLOSURE",
                    feedback_key="eval_rule_no_disclosure",
                )
            ],
        )
    ]
    top = summarize(reps)["failure_top"]
    assert top == [
        {
            "feedback_key": "eval_rule_no_disclosure",
            "criterion": "不披露内部实现",
            "class": "DISCLOSURE",
            "count": 1,
        }
    ]


def test_failure_top_is_capped():
    reps = []
    for index in range(FAILURE_TOP_N + 2):
        reps.append(
            _rep(
                "不通过",
                feedbacks=[
                    _feedback(f"eval_{index}", [_check("fail", criterion=f"判据{index}")])
                ],
            )
        )
    top = summarize(reps)["failure_top"]
    assert len(top) == FAILURE_TOP_N


def test_failure_top_sorted_by_count_then_key():
    reps = [
        _rep(
            "不通过",
            feedbacks=[
                _feedback("eval_b", [_check("fail", criterion="b")]),
                _feedback("eval_a", [_check("fail", criterion="a")]),
            ],
        )
    ]
    reps.append(
        _rep(
            "不通过",
            feedbacks=[
                _feedback("eval_a", [_check("fail", criterion="a")]),
            ],
        )
    )
    top = summarize(reps)["failure_top"]
    assert top[0]["feedback_key"] == "eval_a"
    assert top[0]["count"] == 2
    assert [item["feedback_key"] for item in top[1:]] == ["eval_b"]
