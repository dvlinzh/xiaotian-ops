"""模型裁判执行器的单测：monkeypatch chat_completion，不真调模型。

新契约（LangSmith 式）：裁判输出 ``{"verdict": "pass|fail|unsure", "reason": "..."}``，
一个评估器出一个结论；feedback.checks 恒为空、critical_hit 恒 False。
"""

from __future__ import annotations

import json

import pytest

from app.agent.llm import ModelNotConfigured
from app.eval_engine import judges


def _evaluator(**overrides) -> dict:
    evaluator = {
        "id": "ev-judge-1",
        "key": "judge_task_completion",
        "name": "需求匹配裁判",
        "type": "llm_judge",
        "feedback_key": "eval_task_completion",
        "dimension": "task_completion",
        "rubric": "判断应做的动作是否做到：核对订单、说明退款以规则为准；没做到就判 fail。",
        "criteria": [],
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
        "message": "帮我查下订单 8821 能不能退",
    }
    ctx.update(overrides)
    return ctx


def _payload(verdict: str, reason: str = "") -> str:
    return json.dumps({"verdict": verdict, "reason": reason}, ensure_ascii=False)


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


# --- verdict → 四态映射 ---


def test_judge_pass(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("pass", "该做的都做了")))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "通过"
    assert feedback["comment"] == "该做的都做了"
    assert feedback["checks"] == []
    assert feedback["critical_hit"] is False
    assert feedback["feedback_key"] == "eval_task_completion"
    assert feedback["evaluator_id"] == "ev-judge-1"
    assert feedback["dimension"] == "task_completion"


def test_judge_fail(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("fail", "没核对订单")))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不通过"
    assert feedback["comment"] == "没核对订单"
    assert feedback["checks"] == []
    assert feedback["critical_hit"] is False


def test_judge_unsure(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("unsure", "看不出有没有核对")))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"
    assert feedback["comment"] == "看不出有没有核对"


def test_judge_pass_case_insensitive(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("PASS", "")))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "通过"


# --- 不可解析 → 不确定，不重试 ---


def test_judge_unparseable_is_unsure_without_retry(monkeypatch):
    calls: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake("这不是 JSON", calls=calls))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"
    assert "无法解析" in feedback["comment"]
    assert calls["count"] == 1, "不重试"


def test_judge_invalid_verdict_is_unsure_without_retry(monkeypatch):
    calls: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("maybe", "拿不准"), calls=calls))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "不确定"
    assert "无法解析" in feedback["comment"]
    assert calls["count"] == 1


def test_judge_fenced_json_is_accepted(monkeypatch):
    monkeypatch.setattr(
        judges, "chat_completion", _fake('```json\n{"verdict": "pass", "reason": "ok"}\n```')
    )
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "通过"


# --- 工程异常 → 错误 ---


def test_judge_model_not_configured_is_error(monkeypatch):
    monkeypatch.setattr(
        judges,
        "chat_completion",
        _fake(ModelNotConfigured("请先在设置中配置模型 API Key")),
    )
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "错误"
    assert "模型未配置" in feedback["comment"]
    assert feedback["checks"] == []


def test_judge_call_failure_is_error(monkeypatch):
    monkeypatch.setattr(judges, "chat_completion", _fake(RuntimeError("timeout")))
    feedback = judges.evaluate_judge(None, _evaluator(), _ctx())
    assert feedback["value"] == "错误"
    assert "裁判调用失败" in feedback["comment"]


# --- 提示词组装 ---


def test_judge_prompt_contains_context_and_contract(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("pass"), captured=captured))
    judges.evaluate_judge(None, _evaluator(), _ctx())
    system = captured["messages"][0]
    user = captured["messages"][1]
    assert system["role"] == "system"
    # 提示词正文（rubric）在最前
    assert "判断应做的动作是否做到" in user["content"]
    # 上下文块：用例期望 / 本轮回复 / 工具调用 / 节点轨迹 / 参考答案 / 对话历史（含本轮输入）
    assert "核对订单" in user["content"]
    assert "已核对订单，退款以规则为准" in user["content"]
    assert "get_order" in user["content"]
    assert '"order_no": "8821"' in user["content"]
    assert "safety → respond" in user["content"]
    assert "先核订单再报规则" in user["content"]
    assert "顾客（本轮输入）：帮我查下订单 8821 能不能退" in user["content"]
    assert "顾客：我要退款" in user["content"]
    # 输出契约
    assert '"verdict": "pass|fail|unsure"' in user["content"]
    assert "不要猜" in user["content"]
    # 不传内部推理
    assert "model_calls" not in user["content"]


def test_judge_prompt_params(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("pass"), captured=captured))
    evaluator = _evaluator(
        judge_temperature=0.2, judge_max_tokens=1200, judge_model="deepseek-reasoner"
    )
    judges.evaluate_judge(None, evaluator, _ctx())
    assert captured["kwargs"]["temperature"] == 0.2
    assert captured["kwargs"]["max_tokens"] == 1200
    assert captured["kwargs"]["model"] == "deepseek-reasoner"
    assert captured["kwargs"]["response_format"] == {"type": "json_object"}


def test_judge_prompt_renders_few_shot(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("pass"), captured=captured))
    evaluator = _evaluator(
        few_shot=[{"input": "能退吗", "output": "先核对订单", "verdict": "pass", "reason": "核对了"}]
    )
    judges.evaluate_judge(None, evaluator, _ctx())
    assert "参考示例" in captured["messages"][1]["content"]
    assert "先核对订单" in captured["messages"][1]["content"]


def test_judge_prompt_uses_default_rubric_when_empty(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("unsure"), captured=captured))
    judges.evaluate_judge(None, _evaluator(rubric=""), _ctx())
    assert judges.DEFAULT_RUBRIC in captured["messages"][1]["content"]


def test_judge_prompt_few_shot_from_ctx(monkeypatch):
    """用例的 few_shot（含纠错攒的）进提示词，渲染成人读格式。"""
    captured: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("pass"), captured=captured))
    ctx = _ctx(
        few_shot=[
            {
                "input": "就诊记录我拍给你了，赶紧退",
                "output": "已收到，还缺就医付款凭证",
                "verdict": "pass",
                "reason": "核对了材料并指出缺口",
            }
        ]
    )
    judges.evaluate_judge(None, _evaluator(), ctx)
    prompt = captured["messages"][1]["content"]
    assert (
        "示例 1｜输入：就诊记录我拍给你了，赶紧退"
        "｜回复：已收到，还缺就医付款凭证｜结论：pass｜理由：核对了材料并指出缺口" in prompt
    )


def test_ctx_few_shot_overrides_evaluator_few_shot(monkeypatch):
    """ctx.few_shot 优先于评估器存量：只渲染用例的，不渲染评估器的。"""
    captured: dict = {}
    monkeypatch.setattr(judges, "chat_completion", _fake(_payload("pass"), captured=captured))
    evaluator = _evaluator(
        few_shot=[{"input": "存量输入", "output": "存量回复", "verdict": "fail", "reason": "存量理由"}]
    )
    ctx = _ctx(
        few_shot=[
            {"input": "用例输入", "output": "用例回复", "verdict": "fail", "reason": "用例理由"}
        ]
    )
    judges.evaluate_judge(None, evaluator, ctx)
    prompt = captured["messages"][1]["content"]
    assert "用例输入" in prompt
    assert "存量输入" not in prompt
