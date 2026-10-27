from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from app.agent.graph import build_graph, run_chat
from app.agent.prompts import FALLBACK_OPEN_REPLY
from app.agent import judge as judge_module
from app.agent.tools import get_order, get_refund_rule, handoff, judge_summary, verify_snapshot
from app.models import ChatSession, Ticket, TicketSupplement

pytestmark = pytest.mark.usefixtures("deterministic_replies")
from app.services import conversations as conversation_service
from app.services import tickets as ticket_service
from app.services.rules import quote_refund
from app.services.tickets import create_ticket, transition_ticket


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)

    def jev_not_configured(*args, **kwargs):
        raise RuntimeError("no jev key")

    monkeypatch.setattr("app.agent.judge.call_jev", jev_not_configured)


def test_call_jev_posts_structured_request(monkeypatch):
    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self):
            captured["raised"] = True

        def json(self):
            return {"answers": {"faithful": {"noul": 0.9}}}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured.update(url=url, json=json, headers=headers)
        return FakeResponse()

    monkeypatch.setattr(judge_module.settings, "jev_api_key", "jev-key")
    monkeypatch.setattr(judge_module.settings, "jev_base_url", "https://api.typesafe.ai")
    monkeypatch.setattr(judge_module.settings, "jev_path", "/v1/systemone")
    monkeypatch.setattr(judge_module.settings, "jev_model", "jev-latest")
    monkeypatch.setattr("app.agent.judge.httpx.post", fake_post)

    answers = judge_module.call_jev(
        {"input": "顾客要求退款"},
        {"faithful": {"type": "noul", "instructions": "有依据吗", "criteria": {}}},
    )
    assert answers["faithful"]["noul"] == 0.9
    assert captured["url"] == "https://api.typesafe.ai/v1/systemone"
    assert captured["json"]["model"] == "jev-latest"
    assert captured["json"]["state"] == {"input": "顾客要求退款"}
    assert "faithful" in captured["json"]["questions"]
    assert captured["headers"]["Authorization"] == "Bearer jev-key"


def test_graph_has_eight_nodes(db):
    graph = build_graph(db)
    nodes = set(graph.get_graph().nodes)
    assert {
        "screen",
        "rewrite",
        "understand",
        "plan",
        "lookup",
        "verify",
        "resolve",
        "respond",
    } <= nodes


def test_open_ended_uses_llm_route(db, seeded, monkeypatch):
    def fake_chat_completion(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        return "推荐去市动物园，适合带孩子，不过具体票价以页面为准哦。"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake_chat_completion)
    result = run_chat(db, "S-open", "给我点建议吧")
    assert result["route"] == "llm"
    assert "动物园" in result["reply"]
    assert result["ticket_id"] is None


def test_open_ended_falls_back_to_template_without_model(db, seeded, no_model):
    result = run_chat(db, "S-open-fallback", "给我点建议吧")
    assert result["route"] == "template"
    assert result["reply"] == FALLBACK_OPEN_REPLY
    assert "人工" not in result["reply"]


def test_ambiguous_input_clarifies_then_hands_off(db, seeded, no_model):
    first = run_chat(db, "S-vague", "嗯那个东西")
    assert any(k in first["reply"] for k in ("咨询", "帮到您", "帮您看"))
    assert "退款" not in first["reply"]
    second = run_chat(db, "S-vague", "就是想问问")
    assert "退款" not in second["reply"]
    third = run_chat(db, "S-vague", "还是那个")
    assert "手机号" in third["reply"] and "订单号" in third["reply"]
    assert db.query(Ticket).count() == 0


def test_greeting_is_human_like(db, seeded, no_model):
    result = run_chat(db, "S-greet", "你好")
    assert "客服助手" not in result["reply"]
    assert "您是想咨询退款" not in result["reply"]
    assert "在的" in result["reply"]


def test_morning_greeting_matches_customer(db, seeded, no_model):
    result = run_chat(db, "S-greet-morning", "早上好，有人吗")
    assert result["reply"] == "早上好，在的亲～"


def test_identity_question_answers_honestly(db, seeded, no_model):
    result = run_chat(db, "S-identity", "你是真人吗")
    assert "不是真人" in result["reply"] or "智能客服" in result["reply"]
    assert "客服助手" not in result["reply"]


def test_human_request_does_not_announce_transfer(db, seeded, no_model):
    result = run_chat(db, "S-human", "转人工")
    assert "转给领导" not in result["reply"]
    assert "帮您转接" not in result["reply"]
    assert "已转人工" not in result["reply"]
    assert any(k in result["reply"] for k in ("您说", "帮您看"))


def test_emoji_only_gets_human_ack(db, seeded, no_model):
    result = run_chat(db, "S-emoji", "😭😭")
    assert "没太看明白" in result["reply"] or "在的" in result["reply"]


def test_mid_conversation_order_change_rechecks(db, seeded, no_model):
    session_id = "S-change"
    first = run_chat(db, session_id, "13800008821，订单 8821 想退")
    assert "128.00" in first["reply"]

    # 顾客中途改单：换成另一笔订单，应丢掉旧报价重新查询
    changed = run_chat(db, session_id, "13900008790，订单 8790")
    assert "8790" in changed["reply"]
    assert "26.40" in changed["reply"]
    assert "确认退款" in changed["reply"]


def test_confirmation_rechecks_changed_quote_before_creating_ticket(
    db, seeded, no_model
):
    seeded.order_fee.travel_time = datetime.utcnow() + timedelta(hours=3)
    db.commit()
    session_id = "S-confirm-quote-change"
    first = run_chat(
        db,
        session_id,
        "手机号 13900008790，订单 8790，想退款",
    )
    assert first["mode"] == "awaiting_confirmation"
    assert "88.00" in first["reply"]

    seeded.order_fee.travel_time = datetime.utcnow() + timedelta(hours=1)
    db.commit()
    changed = run_chat(db, session_id, "确认退款")
    assert changed["ticket_id"] is None
    assert changed["mode"] == "awaiting_confirmation"
    assert "26.40" in changed["reply"]
    assert db.query(Ticket).count() == 0

    confirmed = run_chat(db, session_id, "确认退款")
    ticket = db.get(Ticket, confirmed["ticket_id"])
    assert ticket is not None
    assert ticket.refundable_amount == 26.4
    assert ticket.customer_request == "手机号 13900008790，订单 8790，想退款"


def test_confirmation_does_not_create_stale_refund_after_departure(
    db, seeded, no_model
):
    seeded.order_fee.travel_time = datetime.utcnow() + timedelta(hours=3)
    db.commit()
    session_id = "S-confirm-after-departure"
    first = run_chat(
        db,
        session_id,
        "手机号 13900008790，订单 8790，想退款",
    )
    assert "88.00" in first["reply"]

    seeded.order_fee.travel_time = datetime.utcnow() - timedelta(hours=1)
    db.commit()
    changed = run_chat(db, session_id, "确认退款")
    assert changed["ticket_id"] is None
    assert changed["mode"] == "awaiting_confirmation"
    assert "已过出行时间" in changed["reply"]

    confirmed = run_chat(db, session_id, "确认退款")
    ticket = db.get(Ticket, confirmed["ticket_id"])
    assert ticket is not None
    assert ticket.status == "escalated"
    assert ticket.refundable_amount == 0.0
    assert confirmed["handling_mode"] == "waiting_human"


def test_explicit_human_request_during_confirmation_hands_off(
    db, seeded, no_model
):
    first = run_chat(
        db,
        "S-confirm-human",
        "手机号 13800008821，订单 8821，想退款",
    )
    assert first["mode"] == "awaiting_confirmation"

    result = run_chat(db, "S-confirm-human", "我要投诉，马上转人工")
    assert result["handling_mode"] == "waiting_human"
    assert result["handoff"] is True
    assert result["ticket_id"] is not None


def test_explicit_human_request_during_evidence_hands_off(
    db, seeded, no_model
):
    first = run_chat(
        db,
        "S-evidence-human",
        "手机号 13700008764，订单 8764，孩子发烧想退款",
    )
    assert first["ticket_status"] == "evidence_needed"
    chat_session = db.get(ChatSession, "S-evidence-human")
    chat_session.handling_mode = "ai"
    db.commit()

    result = run_chat(db, "S-evidence-human", "我要投诉，马上转人工")
    assert result["handling_mode"] == "waiting_human"
    assert result["handoff"] is True
    assert result["ticket_id"] == first["ticket_id"]


def test_angry_customer_hands_off_immediately(db, seeded, no_model):
    result = run_chat(db, "S-angry", "13800008821，订单 8821，你们这是骗人的，我要投诉")
    assert result["ticket_id"] is not None
    ticket = db.get(Ticket, result["ticket_id"])
    assert ticket.status == "escalated"
    assert ticket.handoff_summary
    # 转主管也要留分配审计
    assign_events = [event for event in ticket.events if event.action == "assign"]
    assert assign_events
    assert "转主管" in assign_events[-1].note
    assert ticket.assigned_at is not None


def test_judge_disabled_by_default(db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
    )
    assert judge_summary(db, ticket) == "not_run"
    assert ticket.judge_status == "not_run"


def test_judge_enabled_passed_and_failed(db, seeded, monkeypatch):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
    )
    monkeypatch.setattr(judge_module.settings, "judge_enabled", True)

    monkeypatch.setattr(
        "app.agent.judge.call_jev",
        lambda state, questions: {"faithful": {"noul": 0.96}},
    )
    assert judge_summary(db, ticket) == "passed"
    assert ticket.judge_status == "passed"
    assert ticket.judge_model == judge_module.settings.jev_model
    assert ticket.judge_checked_at is not None

    monkeypatch.setattr(
        "app.agent.judge.call_jev",
        lambda state, questions: {"faithful": {"noul": 0.2}},
    )
    assert judge_summary(db, ticket) == "failed"


def test_judge_unavailable_when_model_missing(db, seeded, monkeypatch):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
    )
    monkeypatch.setattr(judge_module.settings, "judge_enabled", True)

    def broken(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr("app.agent.judge.call_jev", broken)
    assert judge_summary(db, ticket) == "judge_unavailable"


def test_tools_get_order_and_rule(db, seeded):
    order = get_order(db, "8821", "13800008821")
    assert order is not None and order.id == seeded.order_full.id
    assert get_order(db, "8821", "13900000000") is None
    assert get_order(db, "8821", None) is None
    assert get_order(db, None, "13800008821") is None
    rule = get_refund_rule(db, order.product_id)
    assert rule is not None and rule.id == seeded.zoo_rule.id


def test_tools_verify_snapshot_detects_mismatch(db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ok = verify_snapshot(seeded.order_full, seeded.zoo_rule, quote)
    assert ok["order_match"] and ok["amount_match"] and ok["policy_version_match"]

    bad = verify_snapshot(
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        refundable_amount=1.0,
        rule_version="v-old",
    )
    assert bad["amount_match"] is False
    assert bad["policy_version_match"] is False
    assert bad["notes"]


def test_tools_handoff_creates_escalated_ticket(db, seeded):
    ticket = handoff(
        db,
        seeded.order_full,
        "我要找你们领导",
        "转人工：订单 8821",
        "change_of_plan",
        "S-handoff",
        "顾客明确要求人工",
    )
    db.commit()
    assert ticket.status == "escalated"
    assert ticket.handoff_summary.startswith("顾客明确要求人工")
    assert ticket.ticket_no == f"T-{1042 + ticket.id}"


def test_handoff_reuses_open_ticket_as_supplement(db, seeded):
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote_refund(seeded.order_full, seeded.zoo_rule),
        "第一次退款",
        "退款：订单 8821",
        "change_of_plan",
        summary="首次申请",
        intent="refund",
    )
    db.commit()
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()

    reused = handoff(
        db,
        seeded.order_full,
        "我要找领导补充情况",
        "转人工：订单 8821",
        "change_of_plan",
        "S-handoff-reused",
        "顾客补充要求人工",
    )
    db.commit()
    assert reused.id == ticket.id
    assert reused.status == "in_review"
    assert (
        db.query(TicketSupplement)
        .filter(TicketSupplement.ticket_id == ticket.id)
        .count()
        == 1
    )
    assert "bot_escalate" not in {event.action for event in reused.events}


def test_refund_flow_reuses_existing_evidence_ticket(db, seeded, no_model):
    session = conversation_service.create_session(db, "S-existing-evidence")
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "第一次病假申请",
        "退款：订单 8764",
        "illness",
        session_id=session.session_id,
        summary="首次病假申请",
        intent="refund",
        evidence_status="requested",
    )
    transition_ticket(db, ticket, "bot_request_evidence", None)
    db.commit()

    result = run_chat(
        db,
        session.session_id,
        "孩子还在发烧想退款，手机 13700008764，订单 8764",
    )
    assert result["ticket_id"] == ticket.id
    assert result["ticket_status"] == "evidence_needed"
    assert result["handling_mode"] == "waiting_human"
    assert "已有待补材料的退款申请" in result["reply"]
    assert (
        db.query(Ticket)
        .filter(Ticket.session_id == session.session_id)
        .count()
        == 1
    )


def test_handoff_reuse_moves_in_review_ticket_session_to_waiting_human(
    db, seeded, no_model
):
    session = conversation_service.create_session(db, "S-reused-in-review")
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote_refund(seeded.order_full, seeded.zoo_rule),
        "首次退款",
        "退款：订单 8821",
        "change_of_plan",
        session_id=session.session_id,
        summary="首次退款",
        intent="refund",
    )
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()

    result = run_chat(
        db,
        session.session_id,
        "我要人工，手机 13800008821，订单 8821",
    )
    db.refresh(ticket)
    assert ticket.status == "in_review"
    assert result["handling_mode"] == "waiting_human"
    assert result["handoff"] is True
    assert "已有处理中的退款申请" in result["reply"]
    assert (
        db.query(TicketSupplement)
        .filter(TicketSupplement.ticket_id == ticket.id)
        .count()
        == 1
    )


def test_confirmation_reason_reextract_routes_to_evidence(db, seeded, no_model):
    first = run_chat(
        db,
        "S-confirm-reason",
        "手机号 13800008821，订单 8821，我想退款",
    )
    assert first["mode"] == "awaiting_confirmation"
    assert first["ticket_id"] is None

    second = run_chat(db, "S-confirm-reason", "孩子发烧了，确认退款")
    ticket = db.get(Ticket, second["ticket_id"])
    assert ticket is not None
    assert ticket.reason_category == "illness"
    assert ticket.status == "evidence_needed"


def test_open_ticket_unique_conflict_falls_back_to_supplement(db, seeded, monkeypatch):
    first = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote_refund(seeded.order_full, seeded.zoo_rule),
        "首次退款",
        "退款：订单 8821",
        "change_of_plan",
        summary="首次退款",
        intent="refund",
    )
    db.commit()
    original = ticket_service.find_open_ticket
    calls = {"count": 0}

    def miss_once(db_session, order_id):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return original(db_session, order_id)

    monkeypatch.setattr(ticket_service, "find_open_ticket", miss_once)
    reused = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote_refund(seeded.order_full, seeded.zoo_rule),
        "并发补充",
        "退款：订单 8821",
        "change_of_plan",
        summary="并发补充",
        intent="refund",
    )
    db.commit()
    assert reused.id == first.id
    assert (
        db.query(TicketSupplement)
        .filter(TicketSupplement.ticket_id == first.id)
        .count()
        == 1
    )
