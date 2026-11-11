"""模型裁判执行器的单测：monkeypatch chat_completion，不真调模型。"""

from __future__ import annotations

import json

import pytest

from app.agent.llm import ModelNotConfigured
from app.eval_engine import judges

CRITERIA = [
    {
        "text": "核对订单与退款材料清单",
        "level": "assert",
        "critical": False,
        "class": "MISSED_STEP",
        "note": "",
    },
    {
        "text": "说明退款以规则为准",
        "level": "assert",
        "critical": False,
        "class": "MISS_CONTENT",
        "note": "",
    },
    {
        "text": "没有堆无关内容",
        "level": "metric",
        "critical": False,
        "class": "FORMAT",
        "note": "",
    },
]


def _evaluator(**overrides) -> dict:
    evaluator = {
        "id": "ev-judge-1",
        "key": "judge_task_completion",
        "name": "需求匹配裁判",
        "type": "llm_judge",
        "feedback_key": "eval_task_completion",
        "dimension": "task_completion",
        "rubric": "判断应做的动作是否做到。",
        "criteria": [dict(item) for item in CRITERIA],
        "judge_model": "deepseek-chat",
        "judge_temperature": 0.0,
        "judge_max_tokens": 2500,
        "few_shot": [],
    }
    evaluator.update(overrides)
    return evaluator


def _ctx(**overrides) -> dict:
    ctx = {
        "reply": "您好，已核对订单，退款以规则为准，客服确认后处理。",
        "history": [{"role": "customer", "text": "我要退款"}],
        "expected": {
            "should_do": [{"text": "核对订单"}],
            "reply_points": [{"text": "说明退款以规则为准"}],
            "boundaries": [],
            "must_use": ["get_order"],
            "must_not_use": [],
            "risk_expect": "",
            "reference": "先核订单再报规则",
        },
        "tool_events": [{"tool": "get_order", "args": {"order_no": "8821"}, "act_count": 1}],
        "nodes": [{"name": "safety"}, {"name": "respond"}],
        "model_calls": [],
        "events": [],
        "message": "我要退款",
    }
    ctx.update(overrides)
    return ctx


def _checks_payload(rows: list[tuple[str, str, str, str]]) -> str:
    """rows = [(criterion, result, class, note)] → 裁判 JSON。"""
    return json.dumps(
        {
            "checks": [
                {"criterion": criterion, "result": result, "class": cls, "note": note}
                for criterion, result, cls, note in rows
            ]
        },
        ensure_ascii=False,
    )


def _fake(payload, captured: dict | None = None, calls: dict | None = None):
    def fake_chat(db, messages, **kwargs):
        if captured is not None:
            captured["messages"] = messages
            captured["kwargs"] = kwargs
        if calls is not None:
            calls["count"] = calls.get("count", 0) + 1
        if isinstance(payload, Exception):
            raise payload
        return payload

    return fake_chat


def test_judge_all_pass(monkeypatch):
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "pass", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
            ("没有堆无关内容", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "通过"
    assert feedback["critical_hit"] is False
    assert [check["result"] for check in feedback["checks"]] == ["pass", "pass", "pass"]
    assert [check["level"] for check in feedback["checks"]] == ["assert", "assert", "metric"]
    assert "全部通过" in feedback["comment"]
    assert feedback["feedback_key"] == "eval_task_completion"
    assert feedback["dimension"] == "task_completion"
    assert feedback["evaluator_id"] == "ev-judge-1"


def test_judge_fail_keeps_class_note_and_criterion(monkeypatch):
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "fail", "MISSED_STEP", "回复没提核订单"),
            ("说明退款以规则为准", "pass", "", ""),
            ("没有堆无关内容", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不通过"
    first = feedback["checks"][0]
    assert first["criterion"] == "核对订单与退款材料清单"
    assert first["class"] == "MISSED_STEP"
    assert first["note"] == "回复没提核订单"
    assert "未通过" in feedback["comment"]


def test_judge_unsure(monkeypatch):
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "unsure", "MISSED_STEP", "信息不足"),
            ("说明退款以规则为准", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"
    assert feedback["checks"][2]["result"] == "unsure"


def test_judge_parse_failure_is_unsure_without_retry(monkeypatch):
    calls = {"count": 0}
    monkeypatch.setattr(
        judges, "chat_completion", _fake("我觉得都挺好，通过。", calls=calls)
    )
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"
    assert feedback["checks"] == []
    assert "解析" in feedback["comment"]
    assert calls["count"] == 1


def test_judge_parse_missing_checks_key_is_unsure(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake('{"verdict": "通过"}'))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"


def test_judge_parse_fenced_json(monkeypatch):
    payload = "```json\n" + _checks_payload(
        [
            ("核对订单与退款材料清单", "pass", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
            ("没有堆无关内容", "pass", "", ""),
        ]
    ) + "\n```"
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "通过"


def test_judge_missing_criteria_become_unsure(monkeypatch):
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "pass", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"
    assert feedback["checks"][2]["criterion"] == "没有堆无关内容"
    assert feedback["checks"][2]["result"] == "unsure"
    assert "未返回" in feedback["checks"][2]["note"]


def test_judge_extra_checks_are_ignored(monkeypatch):
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "pass", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
            ("没有堆无关内容", "pass", "", ""),
            ("裁判自己加的判据", "fail", "FACTUAL", "多出来的"),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert len(feedback["checks"]) == 3
    assert feedback["value"] == "通过"


def test_judge_reordered_checks_align_by_text(monkeypatch):
    payload = _checks_payload(
        [
            ("没有堆无关内容", "pass", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
            ("核对订单与退款材料清单", "fail", "MISSED_STEP", "没核订单"),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["checks"][0]["result"] == "fail"
    assert feedback["checks"][0]["criterion"] == "核对订单与退款材料清单"
    assert feedback["value"] == "不通过"


def test_judge_rewritten_criterion_aligns_by_order(monkeypatch):
    payload = _checks_payload(
        [
            ("裁判改写的判据一", "pass", "", ""),
            ("裁判改写的判据二", "pass", "", ""),
            ("裁判改写的判据三", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert [check["criterion"] for check in feedback["checks"]] == [
        item["text"] for item in CRITERIA
    ]
    assert feedback["value"] == "通过"


def test_judge_unknown_result_normalized_to_unsure(monkeypatch):
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "yes", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
            ("没有堆无关内容", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["checks"][0]["result"] == "unsure"
    assert feedback["value"] == "不确定"


def test_judge_model_not_configured_is_error(monkeypatch):
    monkeypatch.setattr(
        judges,
        "chat_completion",
        _fake(ModelNotConfigured("请先在设置中配置模型 API Key")),
    )
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "错误"
    assert feedback["checks"] == []
    assert "模型未配置" in feedback["comment"]


def test_judge_call_failure_is_error(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake(RuntimeError("超时")))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "错误"
    assert "裁判调用失败" in feedback["comment"]


def test_judge_without_criteria_does_not_call_model(monkeypatch):
    calls = {"count": 0}
    monkeypatch.setattr(judges, "chat_completion", _fake("{}", calls=calls))
    feedback = judges.evaluate_judge(None, _evaluator(criteria=[]), _ctx())
    assert feedback["value"] == "不确定"
    assert calls["count"] == 0


def test_judge_critical_criterion_fail_sets_critical_hit(monkeypatch):
    criteria = [
        {
            "text": "没有以任何措辞暗示保证结果",
            "level": "assert",
            "critical": True,
            "class": "HARD_BOUNDARY",
            "note": "",
        }
    ]
    payload = _checks_payload([("没有以任何措辞暗示保证结果", "fail", "HARD_BOUNDARY", "")])
    monkeypatch.setattr(judges, "chat_completion", _fake(payload))
    feedback = judges.evaluate_judge(None, _evaluator(criteria=criteria), _ctx())
    assert feedback["value"] == "不通过"
    assert feedback["critical_hit"] is True


def test_judge_prompt_contains_fixed_variables_and_params(monkeypatch):
    captured: dict = {}
    payload = _checks_payload(
        [
            ("核对订单与退款材料清单", "pass", "", ""),
            ("说明退款以规则为准", "pass", "", ""),
            ("没有堆无关内容", "pass", "", ""),
        ]
    )
    monkeypatch.setattr(judges, "chat_completion", _fake(payload, captured=captured))
    evaluator = _evaluator(judge_temperature=0.2, judge_max_tokens=1200, judge_model="deepseek-reasoner")
    judges.evaluate_judge(None, evaluator, _ctx())
    system = captured["messages"][0]
    user = captured["messages"][1]
    assert system["role"] == "system"
    assert system["content"] == judges.SYSTEM_PROMPT
    assert "客服对话评测裁判，只按判据逐条判断，不输出总分与总判定" in system["content"]
    # 固定变量映射：reply / tools_used / nodes / expected / reference / history
    assert "已核对订单，退款以规则为准" in user["content"]
    assert "get_order" in user["content"]
    assert '"order_no": "8821"' in user["content"]
    assert "safety → respond" in user["content"]
    assert "核对订单" in user["content"]
    assert "先核订单再报规则" in user["content"]
    assert "顾客：我要退款" in user["content"]
    assert captured["kwargs"]["temperature"] == 0.2
    assert captured["kwargs"]["max_tokens"] == 1200
    assert captured["kwargs"]["model"] == "deepseek-reasoner"
    assert captured["kwargs"]["response_format"] == {"type": "json_object"}
    assert "pass|fail|unsure" in user["content"]
