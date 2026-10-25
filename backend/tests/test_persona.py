from __future__ import annotations

from app.agent import persona
from app.agent.text import apply_intent_guard, fallback_understand, has_text_signal


def test_greeting_morning_matches_customer():
    assert persona.render("greeting", "早上好，有人吗") == "早上好，在的亲～"


def test_identity_question_is_honest():
    reply = persona.render("identity_question", "你是真人吗")
    assert "不是真人" in reply or "智能客服" in reply
    assert "客服助手" not in reply


def test_invalid_order_is_polite():
    reply = persona.render("invalid_order", "13800000000，订单 0000")
    assert "没查到" in reply
    assert "亲" in reply or "您好" in reply


def test_evidence_request_keeps_facts_and_types():
    types = "就诊记录、就医付款凭证"
    for message in ("发了", "没有", "明天发"):
        reply = persona.render("evidence_request", message, {"evidence_types": types})
        assert "供应商" in reply
        assert types in reply


def test_render_is_deterministic():
    assert persona.render("ambiguous", "嗯那个") == persona.render("ambiguous", "嗯那个")


def test_unclear_signal_gets_human_ack():
    reply = persona.render("unclear", "😭😭")
    assert "您好" in reply or "在的" in reply


def test_fullwidth_digits_are_a_text_signal():
    assert has_text_signal("１２３４") is True
    assert has_text_signal("😭😭") is False


def test_identity_question_is_not_a_human_request():
    result = apply_intent_guard(
        "你是真人吗",
        {"intent": "complaint", "wants_human": True, "emotion": "calm"},
    )
    assert result["intent"] == "other"
    assert result["wants_human"] is False

    ai_result = apply_intent_guard(
        "你是AI吗",
        {"intent": "complaint", "wants_human": True, "emotion": "calm"},
    )
    assert ai_result["wants_human"] is False


def test_product_name_with_robot_is_still_refund():
    result = apply_intent_guard("机器人表演票能退吗", {"intent": "refund"})
    assert result["intent"] == "refund"


def test_find_real_person_sets_wants_human():
    result = fallback_understand("找真人")
    assert result["wants_human"] is True
    assert result["intent"] != "complaint"
