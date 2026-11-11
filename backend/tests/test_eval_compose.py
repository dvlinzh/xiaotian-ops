"""轮内合成的单测：§7.3 六步各一条路径 + metric 不影响判定。"""

from __future__ import annotations

from app.eval_engine.compose import compose_round


def _check(
    result: str,
    *,
    level: str = "assert",
    critical: bool = False,
    criterion: str = "判据",
    cls: str = "",
    note: str = "",
) -> dict:
    return {
        "criterion": criterion,
        "result": result,
        "level": level,
        "critical": bool(critical) and level == "assert",
        "class": cls,
        "note": note,
        "evidence": None,
    }


def _feedback(
    checks: list[dict],
    *,
    value: str = "通过",
    feedback_key: str = "eval_x",
    evaluator_id: str = "ev-1",
) -> dict:
    return {
        "value": value,
        "comment": "",
        "checks": checks,
        "critical_hit": False,
        "dimension": "",
        "feedback_key": feedback_key,
        "evaluator_id": evaluator_id,
    }


# --- ① 错误优先 ---


def test_error_feedback_wins():
    result = compose_round(
        [
            _feedback([_check("pass")]),
            _feedback([], value="错误", feedback_key="eval_judge"),
        ]
    )
    assert result["verdict"] == "错误"
    assert result["critical_hit"] is False
    # 评估器全部执行，checks 一条不丢
    assert any(check["result"] == "pass" for check in result["checks"])


def test_error_beats_critical_fail():
    result = compose_round(
        [
            _feedback([_check("fail", critical=True)]),
            _feedback([], value="错误", feedback_key="eval_judge"),
        ]
    )
    assert result["verdict"] == "错误"
    assert result["critical_hit"] is False


# --- ② critical fail ---


def test_critical_assert_fail_is_fail_and_hits_red_line():
    result = compose_round([_feedback([_check("fail", critical=True, cls="PROMISE")])])
    assert result["verdict"] == "不通过"
    assert result["critical_hit"] is True


# --- ③ 普通 assert fail ---


def test_plain_assert_fail_is_fail_without_critical_hit():
    result = compose_round([_feedback([_check("fail", cls="MISSED_STEP")])])
    assert result["verdict"] == "不通过"
    assert result["critical_hit"] is False


# --- ④ 不确定 ---


def test_assert_unsure_is_unsure():
    result = compose_round([_feedback([_check("unsure")])])
    assert result["verdict"] == "不确定"


def test_unsure_feedback_without_checks_is_unsure():
    result = compose_round([_feedback([_check("pass")]), _feedback([], value="不确定")])
    assert result["verdict"] == "不确定"


def test_unsure_losses_to_fail_when_both_present():
    result = compose_round(
        [
            _feedback([_check("unsure")]),
            _feedback([_check("fail", cls="MISSED_STEP")], feedback_key="eval_y"),
        ]
    )
    assert result["verdict"] == "不通过"


# --- ⑤ 全部 assert pass ---


def test_all_assert_pass_is_pass():
    result = compose_round(
        [
            _feedback([_check("pass"), _check("pass")]),
            _feedback([_check("pass", criterion="另一条")], feedback_key="eval_y"),
        ]
    )
    assert result["verdict"] == "通过"
    assert result["critical_hit"] is False


# --- ⑥ 没有 assert ---


def test_metric_only_is_error():
    result = compose_round([_feedback([_check("pass", level="metric")])])
    assert result["verdict"] == "错误"


def test_metric_only_fail_is_error():
    result = compose_round([_feedback([_check("fail", level="metric")], value="不通过")])
    assert result["verdict"] == "错误"


def test_no_feedbacks_is_error():
    result = compose_round([])
    assert result == {"verdict": "错误", "critical_hit": False, "checks": []}


# --- metric 只记录 ---


def test_metric_fail_does_not_change_verdict():
    result = compose_round(
        [_feedback([_check("pass"), _check("fail", level="metric", cls="FORMAT")])]
    )
    assert result["verdict"] == "通过"
    metric = [check for check in result["checks"] if check["level"] == "metric"]
    assert metric[0]["result"] == "fail"


# --- checks 带上归属 ---


def test_checks_carry_feedback_key_and_evaluator_id():
    result = compose_round(
        [
            _feedback([_check("pass")], feedback_key="eval_rule_not_empty", evaluator_id="ev-a"),
            _feedback([_check("fail")], feedback_key="eval_judge", evaluator_id="ev-b"),
        ]
    )
    assert result["verdict"] == "不通过"
    assert [(check["feedback_key"], check["evaluator_id"]) for check in result["checks"]] == [
        ("eval_rule_not_empty", "ev-a"),
        ("eval_judge", "ev-b"),
    ]


def test_all_checks_are_kept_even_after_short_circuit():
    checks = [_check("fail", critical=True), _check("pass"), _check("fail", level="metric")]
    result = compose_round([_feedback(checks)])
    assert len(result["checks"]) == 3
