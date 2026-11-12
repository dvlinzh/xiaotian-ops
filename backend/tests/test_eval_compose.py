"""轮内合成的单测：按 feedback.value 合成——错误 > 不通过 > 不确定 > 全通过。"""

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
    value: str = "通过",
    *,
    checks: list[dict] | None = None,
    critical_hit: bool = False,
    feedback_key: str = "eval_x",
    evaluator_id: str = "ev-1",
) -> dict:
    return {
        "value": value,
        "comment": "",
        "checks": checks or [],
        "critical_hit": critical_hit,
        "dimension": "",
        "feedback_key": feedback_key,
        "evaluator_id": evaluator_id,
    }


# --- ① 错误优先 ---


def test_error_feedback_wins():
    result = compose_round(
        [
            _feedback("通过", checks=[_check("pass")]),
            _feedback("错误", feedback_key="eval_judge"),
        ]
    )
    assert result["verdict"] == "错误"
    # 评估器全部执行，checks 一条不丢
    assert any(check["result"] == "pass" for check in result["checks"])


def test_error_beats_critical_fail():
    result = compose_round(
        [
            _feedback("不通过", checks=[_check("fail", critical=True)], critical_hit=True),
            _feedback("错误", feedback_key="eval_judge"),
        ]
    )
    assert result["verdict"] == "错误"


# --- ② 任一不通过 → 不通过 ---


def test_fail_feedback_is_fail():
    result = compose_round([_feedback("不通过", checks=[_check("fail", cls="MISSED_STEP")])])
    assert result["verdict"] == "不通过"


def test_fail_beats_unsure_and_pass():
    result = compose_round(
        [
            _feedback("通过"),
            _feedback("不确定", feedback_key="eval_y"),
            _feedback("不通过", feedback_key="eval_judge"),
        ]
    )
    assert result["verdict"] == "不通过"


def test_rule_critical_hit_is_carried():
    result = compose_round(
        [_feedback("不通过", checks=[_check("fail", critical=True, cls="PROMISE")], critical_hit=True)]
    )
    assert result["verdict"] == "不通过"
    assert result["critical_hit"] is True


# --- ③ 任一不确定 → 不确定 ---


def test_unsure_feedback_is_unsure():
    result = compose_round([_feedback("不确定"), _feedback("通过")])
    assert result["verdict"] == "不确定"


def test_unsure_losses_to_fail_when_both_present():
    result = compose_round(
        [
            _feedback("不确定"),
            _feedback("不通过", feedback_key="eval_y"),
        ]
    )
    assert result["verdict"] == "不通过"


# --- ④ 全部通过 → 通过 ---


def test_all_pass_is_pass():
    result = compose_round(
        [
            _feedback("通过", checks=[_check("pass")]),
            _feedback("通过", feedback_key="eval_judge"),
        ]
    )
    assert result["verdict"] == "通过"
    assert result["critical_hit"] is False


# --- ⑤ 没有反馈 → 错误 ---


def test_no_feedbacks_is_error():
    result = compose_round([])
    assert result == {"verdict": "错误", "critical_hit": False, "checks": []}


def test_unknown_value_is_error():
    result = compose_round([_feedback("怪值")])
    assert result["verdict"] == "错误"


# --- 模型裁判 feedback：checks 空，不参与红线 ---


def test_judge_feedback_with_empty_checks_passes():
    result = compose_round([_feedback("通过"), _feedback("通过", feedback_key="eval_judge")])
    assert result["verdict"] == "通过"
    assert result["checks"] == []


# --- checks 带上归属，全保留 ---


def test_checks_carry_feedback_key_and_evaluator_id():
    result = compose_round(
        [
            _feedback("通过", checks=[_check("pass")], feedback_key="eval_rule_not_empty", evaluator_id="ev-a"),
            _feedback("不通过", checks=[_check("fail")], feedback_key="eval_judge", evaluator_id="ev-b"),
        ]
    )
    assert result["verdict"] == "不通过"
    assert [(check["feedback_key"], check["evaluator_id"]) for check in result["checks"]] == [
        ("eval_rule_not_empty", "ev-a"),
        ("eval_judge", "ev-b"),
    ]


def test_all_checks_are_kept_even_after_short_circuit():
    checks = [_check("fail", critical=True), _check("pass"), _check("fail", level="metric")]
    result = compose_round([_feedback("不通过", checks=checks, critical_hit=True)])
    assert len(result["checks"]) == 3
    assert result["critical_hit"] is True
