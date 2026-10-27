"""人设一致性静态检查：每个渲染器与代表性对话的 bot 回复都必须通过 lint。"""

from __future__ import annotations

import pytest

from app.agent import persona
from app.agent.graph import run_chat
from app.models import AgentTrace, ChatSession


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)


def _renderer_outputs() -> dict[str, str]:
    products = [
        {
            "name": "市动物园成人票",
            "category_label": "周末亲子票",
            "reason": "周末亲子票",
            "availability": "在售",
        }
    ]
    return {
        "greeting": persona.greeting("你好"),
        "greeting_morning": persona.greeting("早上好"),
        "ambiguous": persona.ambiguous("那个"),
        "unclear": persona.unclear("嗯"),
        "identity_question": persona.identity_question("你是真人吗"),
        "human_request": persona.human_request("我要人工"),
        "change_query": persona.change_query("我想改期"),
        "offtopic_weather": persona.offtopic_weather("天气怎么样"),
        "offtopic_travel": persona.offtopic_travel("周末去哪玩"),
        "invalid_order": persona.invalid_order("订单 9999"),
        "evidence_request": persona.evidence_request("就诊记录、就医付款凭证", "生病了"),
        "ask_contact_both": persona.ask_contact(["phone", "order_no"]),
        "ask_contact_phone": persona.ask_contact(["phone"]),
        "ask_contact_order": persona.ask_contact(["order_no"]),
        "contact_prompt": persona.contact_prompt({}),
        "quote_ready": persona.quote_ready("8821", "市动物园成人票", 128.0, "出行前 24 小时可退，手续费 0。", 128.0),
        "quote_multi": persona.quote_multi([("8821", 128.0), ("8822", 64.0)]),
        "quote_changed": persona.quote_changed("可退金额有变化", [("8821", 100.0)]),
        "quote_confirmed": persona.quote_confirmed(),
        "quote_existing": persona.quote_existing("T-1001"),
        "quote_ineligible": persona.quote_ineligible("出行前 2 小时内不可退"),
        "confirm_cancelled": persona.confirm_cancelled(),
        "quote_cancelled": persona.quote_cancelled(),
        "quote_withdraw_recorded": persona.quote_withdraw_recorded(),
        "confirm_prompt": persona.confirm_prompt(),
        "ticket_created": persona.ticket_created("T-1001"),
        "tickets_created": persona.tickets_created([("8821", "T-1001"), ("8822", "T-1002")]),
        "reused_escalated": persona.reused_ticket("escalated"),
        "reused_evidence": persona.reused_ticket("evidence_needed"),
        "reused_pending": persona.reused_ticket("refund_pending"),
        "reused_default": persona.reused_ticket("new"),
        "confirm_evidence_needed": persona.confirm_evidence_needed("就诊记录、就医付款凭证"),
        "confirm_escalated": persona.confirm_escalated("规则判定不可退"),
        "evidence_received": persona.evidence_received(),
        "evidence_recorded": persona.evidence_recorded(),
        "evidence_not_received": persona.evidence_not_received(),
        "evidence_invalid": persona.evidence_invalid(),
        "order_invalid": persona.order_invalid(),
        "evidence_bad_type": persona.evidence_bad_type(),
        "evidence_empty": persona.evidence_empty(),
        "evidence_followup": persona.evidence_followup(),
        "evidence_ask": persona.evidence_ask(),
        "handoff_complaint_order": persona.handoff_complaint(True),
        "handoff_complaint_no_order": persona.handoff_complaint(False),
        "handoff_pending": persona.handoff_pending(),
        "handoff_screening_order": persona.handoff_screening(True),
        "handoff_screening_no_order": persona.handoff_screening(False),
        "handoff_fabrication": persona.handoff_fabrication(),
        "no_rule": persona.no_rule(),
        "verification_blocked": persona.verification_blocked(),
        "coverage_safety": persona.coverage_safety(),
        "fallback_open": persona.fallback_open(),
        "fallback_retry": persona.fallback_retry(),
        "api_error": persona.api_error(),
        "query_missing_both": persona.query_missing(["phone", "order_no"]),
        "query_missing_order": persona.query_missing(["order_no"]),
        "query_missing_phone": persona.query_missing(["phone"]),
        "query_status": persona.query_status("8821", "待出行", "2026-11-02 10:00"),
        "query_refund_progress": persona.query_refund_progress("8821", "处理中"),
        "query_no_refund": persona.query_no_refund("8821", "待出行"),
        "presale_question_both": persona.presale_question(["city", "people"]),
        "presale_question_city": persona.presale_question(["city"]),
        "presale_question_people": persona.presale_question(["people"]),
        "presale_candidates": persona.presale_candidates("深圳、两位，", products),
        "presale_scope": persona.presale_scope("深圳、两位，", "深圳"),
        "presale_handoff": persona.presale_handoff(),
        "itinerary_placeholder": persona.itinerary_placeholder(),
        "reschedule_missing_both": persona.reschedule_missing(["phone", "order_no"]),
        "reschedule_missing_order": persona.reschedule_missing(["order_no"]),
        "reschedule_missing_phone": persona.reschedule_missing(["phone"]),
        "reschedule_ask_date": persona.reschedule_ask_date("8821", "出行前 24 小时可改期一次。"),
        "reschedule_invalid_date": persona.reschedule_invalid_date(),
        "reschedule_no_slot": persona.reschedule_no_slot("11 月 2 日"),
        "reschedule_rule_unavailable": persona.reschedule_rule_unavailable(),
        "reschedule_availability_unavailable": persona.reschedule_availability_unavailable(),
        "reschedule_window_closed": persona.reschedule_window_closed(),
        "reschedule_ok": persona.reschedule_ok("8821", "出行前 24 小时可改期一次。", "11 月 2 日"),
        "clarify_generic": persona.clarify_generic(),
        "clarify_handoff": persona.clarify_handoff(),
        "screening_block": persona.screening_block(),
        "screening_clarify": persona.screening_clarify(),
        "pending_human_cleared": persona.pending_human_cleared(),
        "handoff_repeated": persona.handoff_repeated(),
        "secondary": persona.secondary("您想改到哪天？"),
        "evidence_no_ticket": persona.evidence_no_ticket(),
        "evidence_too_large": persona.evidence_too_large(5),
        "evidence_save_failed": persona.evidence_save_failed(),
        "session_closed": persona.session_closed(),
        "session_missing": persona.session_missing(),
        "render_greeting": persona.render("greeting", "你好"),
        "render_ambiguous": persona.render("ambiguous", "那个"),
        "render_unclear": persona.render("unclear", "嗯"),
        "render_identity": persona.render("identity_question", "你是真人吗"),
        "render_human": persona.render("human_request", "我要人工"),
        "render_change": persona.render("change_query", "改期"),
        "render_weather": persona.render("offtopic_weather", "天气"),
        "render_travel": persona.render("offtopic_travel", "去哪玩"),
        "render_invalid_order": persona.render("invalid_order", "9999"),
        "render_evidence": persona.render("evidence_request", "", {"evidence_types": "就诊记录"}),
    }


def test_every_renderer_passes_persona_lint():
    failures = {
        name: persona.lint_persona(text)
        for name, text in _renderer_outputs().items()
        if persona.lint_persona(text)
    }
    assert failures == {}


def test_all_pick_variants_pass_lint():
    message_renderers = (
        persona.greeting,
        persona.ambiguous,
        persona.unclear,
        persona.identity_question,
        persona.human_request,
        persona.change_query,
        persona.offtopic_weather,
        persona.offtopic_travel,
        persona.invalid_order,
    )
    for renderer in message_renderers:
        outputs = {renderer(f"seed-{seed}") for seed in range(40)}
        assert len(outputs) >= 2, renderer.__name__
        for text in outputs:
            assert persona.lint_persona(text) == [], (renderer.__name__, text)
    for seed in range(40):
        text = persona.evidence_request("就诊记录", f"seed-{seed}")
        assert persona.lint_persona(text) == [], text


def test_lint_catches_forbidden_claims_and_internal_terms():
    assert "forbidden_claim:可以的" in persona.lint_persona("可以的，帮您退")
    assert "forbidden_claim:保证退款" in persona.lint_persona("保证退款")
    assert "forbidden_claim:绝对能退" in persona.lint_persona("绝对能退")
    assert "internal_term:工单" in persona.lint_persona("已为您创建工单")
    assert "internal_term:客服" in persona.lint_persona("客服稍后回复")
    assert "internal_term:转人工" in persona.lint_persona("帮您转人工")
    assert "internal_term:转接" in persona.lint_persona("帮您转接")
    assert "internal_term:转交" in persona.lint_persona("已帮您转交")
    assert "identity_claim:我是真人" in persona.lint_persona("我是真人")
    assert persona.lint_persona("我是这边的智能客服，不是真人哦") == []
    assert "internal_term:客服" in persona.lint_persona("建议联系智能客服")
    assert persona.lint_persona("") == ["empty"]


def _assert_bot_messages_pass(db, session_id: str) -> None:
    from app.models import ConversationMessage

    rows = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "bot",
        )
        .all()
    )
    assert rows
    for row in rows:
        assert persona.lint_persona(row.content) == [], row.content


def test_refund_flow_replies_pass_lint(db, seeded, no_model):
    first = run_chat(db, None, "13800008821，订单 8821 能退吗")
    session_id = first["session_id"]
    assert "128.00" in first["reply"]
    assert persona.lint_persona(first["reply"]) == []

    second = run_chat(db, session_id, "确认退款")
    assert "T-" in second["reply"]
    assert persona.lint_persona(second["reply"]) == []

    _assert_bot_messages_pass(db, session_id)
    trace = db.query(AgentTrace).filter(AgentTrace.session_id == session_id).first()
    assert trace.reply_meta["persona_version"] == persona.PERSONA_VERSION


def test_evidence_flow_replies_pass_lint(db, seeded, no_model):
    first = run_chat(db, None, "13700008764，订单 8764，孩子生病了要退款")
    session_id = first["session_id"]
    assert first["ticket_id"] is not None
    session = db.get(ChatSession, session_id)
    session.handling_mode = "ai"
    db.commit()

    second = run_chat(db, session_id, "图片我已经发过去了")
    assert persona.lint_persona(second["reply"]) == []

    _assert_bot_messages_pass(db, session_id)


def test_presale_flow_replies_pass_lint(db, seeded, no_model):
    first = run_chat(db, None, "深圳有什么好玩的")
    session_id = first["session_id"]
    assert persona.lint_persona(first["reply"]) == []

    second = run_chat(db, session_id, "深圳，两个人")
    assert persona.lint_persona(second["reply"]) == []

    _assert_bot_messages_pass(db, session_id)


def test_reschedule_flow_replies_pass_lint(db, seeded, no_model):
    first = run_chat(db, None, "13800008821，订单 8821，想改期")
    session_id = first["session_id"]
    assert "改期规则" in first["reply"]
    assert persona.lint_persona(first["reply"]) == []

    second = run_chat(db, session_id, "11 月 2 日")
    assert persona.lint_persona(second["reply"]) == []

    _assert_bot_messages_pass(db, session_id)


def test_secondary_reply_uses_same_persona(db, seeded, no_model):
    result = run_chat(db, None, "13800008821，订单 8821 能退吗？另外深圳有什么好玩的")
    assert "另外，" in result["reply"]
    assert persona.lint_persona(result["reply"]) == []
    _assert_bot_messages_pass(db, result["session_id"])


def _fake_chat(*, fail_respond: bool):
    import json

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        if fail_respond:
            from app.agent.llm import ModelNotConfigured

            raise ModelNotConfigured("no key")
        return "在的亲，您说～"

    return fake


def _reply_meta(db, session_id: str) -> dict:
    trace = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.id.desc())
        .first()
    )
    assert trace is not None
    return trace.reply_meta


def test_persona_version_recorded_for_template_and_model_replies(db, seeded, monkeypatch):
    from app.agent import reply_policy

    monkeypatch.setattr(reply_policy.settings, "reply_policy_v2", False)

    monkeypatch.setattr("app.agent.graph.chat_completion", _fake_chat(fail_respond=True))
    fallback = run_chat(db, None, "随便聊聊吧")
    assert fallback["route"] == "template"
    assert _reply_meta(db, fallback["session_id"])["persona_version"] == persona.PERSONA_VERSION

    monkeypatch.setattr("app.agent.graph.chat_completion", _fake_chat(fail_respond=False))
    model = run_chat(db, None, "随便聊聊吧")
    assert model["route"] == "llm"
    assert _reply_meta(db, model["session_id"])["persona_version"] == persona.PERSONA_VERSION
