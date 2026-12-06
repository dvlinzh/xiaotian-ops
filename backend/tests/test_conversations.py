from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from app.agent.graph import run_chat
from app.models import (
    ChatSession,
    ConversationEvent,
    ConversationMessage,
    Order,
    Ticket,
    User,
)

pytestmark = pytest.mark.usefixtures("deterministic_replies")
from app.security import hash_password
from app.permissions import defaults_for
from app.services import conversations as svc
from app.services.rules import quote_refund
from app.services.tickets import create_ticket, transition_ticket


def _auth(client, employee_no, password="demo1234"):
    response = client.post(
        "/api/auth/login", json={"employee_no": employee_no, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _session_with_ticket(db, seeded, session_id="S-conv-1"):
    session = svc.create_session(db, session_id)
    db.add(
        ConversationMessage(
            session_id=session_id, role="user", content="想退票"
        )
    )
    db.commit()
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
        session_id=session_id,
        summary="顾客想退票",
        intent="refund",
    )
    db.commit()
    return session, ticket


def test_conversation_list_and_detail(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    headers = _auth(client, "1000000")

    listing = client.get("/api/conversations?scope=mine", headers=headers)
    assert listing.status_code == 200, listing.text
    items = listing.json()
    assert len(items) == 1
    assert items[0]["conversation_no"] == "C-1001"
    assert items[0]["owner"]["name"] == "小周"
    assert items[0]["customer_name"] == "张女士"

    detail = client.get(f"/api/conversations/{session.session_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["progress_summary"].startswith("已确认可退 ¥128.00")
    assert body["order"]["no"] == "8821"
    assert {fact["label"] for fact in body["key_facts"]} >= {"可退金额", "退款规则"}
    assert body["messages"]
    assert body["events"]
    assert body["customer"]["history_count"] == 0
    assert body["history"] == []


def test_conversation_permissions(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    other = User(
        email="agent2@test.local",
        employee_no="1000002",
        password_hash=hash_password("demo1234"),
        name="小陈",
        role="agent",
        status="online",
        permissions=json.dumps(defaults_for("agent"), ensure_ascii=False),
    )
    db.add(other)
    db.commit()

    assert client.get(f"/api/conversations/{session.session_id}").status_code == 401
    other_headers = _auth(client, "1000002")
    assert (
        client.get(f"/api/conversations/{session.session_id}", headers=other_headers).status_code
        == 403
    )
    assert client.get("/api/conversations?scope=mine", headers=other_headers).json() == []
    assert (
        client.post(
            f"/api/conversations/{session.session_id}/takeover", headers=other_headers
        ).status_code
        == 403
    )

    customer = User(
        email="customer@test.local",
        employee_no="1000003",
        password_hash=hash_password("demo1234"),
        name="顾客",
        role="customer",
        status="online",
    )
    db.add(customer)
    db.commit()
    customer_headers = _auth(client, "1000003")
    assert (
        client.get("/api/conversations?scope=all", headers=customer_headers).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/conversations/{session.session_id}", headers=customer_headers
        ).status_code
        == 403
    )


def test_takeover_handback_and_message(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    headers = _auth(client, "1000000")

    takeover = client.post(
        f"/api/conversations/{session.session_id}/takeover", headers=headers
    )
    assert takeover.status_code == 200, takeover.text
    assert takeover.json()["handling_mode"] == "human"
    assert takeover.json()["owner"]["name"] == "小周"

    sent = client.post(
        f"/api/conversations/{session.session_id}/messages",
        headers=headers,
        json={
            "content": "我在，您把就诊记录发我。",
            "client_message_id": "msg-takeover-1",
        },
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["role"] == "agent"
    db.expire_all()
    assert db.get(Ticket, ticket.id).first_responded_at is not None

    poll = client.get(f"/api/chat/{session.session_id}", headers=headers)
    assert poll.status_code == 200
    assert poll.json()["handling_mode"] == "human"
    assert poll.json()["messages"][-1]["content"] == "我在，您把就诊记录发我。"

    handback = client.post(
        f"/api/conversations/{session.session_id}/handback", headers=headers
    )
    assert handback.status_code == 200, handback.text
    assert handback.json()["handling_mode"] == "ai"


def test_message_requires_human_and_owner(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    headers = _auth(client, "1000000")
    response = client.post(
        f"/api/conversations/{session.session_id}/messages",
        headers=headers,
        json={"content": "你好", "client_message_id": "msg-before-takeover"},
    )
    assert response.status_code == 409


def test_reassign_syncs_ordinary_ticket_but_keeps_escalated(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    other = User(
        email="agent2@test.local",
        employee_no="1000002",
        password_hash=hash_password("demo1234"),
        name="小陈",
        role="agent",
        status="online",
        permissions=json.dumps(defaults_for("agent"), ensure_ascii=False),
    )
    db.add(other)
    db.commit()
    supervisor_headers = _auth(client, "1000001")

    other.status = "away"
    db.commit()
    offline_response = client.post(
        f"/api/conversations/{session.session_id}/reassign",
        headers=supervisor_headers,
        json={"owner_id": other.id},
    )
    assert offline_response.status_code == 400

    other.status = "online"
    db.commit()
    response = client.post(
        f"/api/conversations/{session.session_id}/reassign",
        headers=supervisor_headers,
        json={"owner_id": other.id},
    )
    assert response.status_code == 200, response.text
    assert response.json()["owner"]["name"] == "小陈"
    db.expire_all()
    refreshed = db.get(Ticket, ticket.id)
    assert refreshed.assignee_id == other.id

    escalated = create_ticket(
        db,
        seeded.order_fee,
        seeded.museum_rule,
        quote_refund(seeded.order_fee, seeded.museum_rule),
        "我要投诉",
        "投诉",
        "complaint",
        session_id=session.session_id,
        status="escalated",
        intent="complaint",
    )
    escalated.assignee_id = seeded.supervisor.id
    db.commit()
    response = client.post(
        f"/api/conversations/{session.session_id}/reassign",
        headers=supervisor_headers,
        json={"owner_id": seeded.agent.id},
    )
    assert response.status_code == 200
    db.expire_all()
    assert db.get(Ticket, escalated.id).assignee_id == seeded.supervisor.id


def test_close_and_reopen(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    headers = _auth(client, "1000000")
    closed = client.post(
        f"/api/conversations/{session.session_id}/close",
        headers=headers,
        json={"reason": "resolved", "conclusion": "已处理完毕"},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["handling_mode"] == "closed"
    assert closed.json()["close_reason"] == "resolved"

    svc.reopen(db, session)
    db.commit()
    assert session.handling_mode == "ai"
    assert session.closed_at is None


def test_close_accepts_silent_timeout_reason(client, db, seeded):
    """手动关闭与静默超时自动关闭同口径：customer_silent 也能关，审计写中文。"""
    session = svc.create_session(db, "S-close-silent")
    db.commit()
    headers = _auth(client, "1000000")
    closed = client.post(
        f"/api/conversations/{session.session_id}/close",
        headers=headers,
        json={"reason": "customer_silent", "conclusion": ""},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["close_reason"] == "customer_silent"
    db.expire_all()
    event = (
        db.query(ConversationEvent)
        .filter(ConversationEvent.session_id == session.session_id)
        .filter(ConversationEvent.action == "close")
        .one()
    )
    assert event.note == "顾客沉默超时"


def test_reopen_resets_all_persisted_graph_state(db, seeded):
    session = svc.create_session(db, "S-reopen-clean-state")
    session.handling_mode = "closed"
    session.state = {
        "mode": "awaiting_evidence",
        "slots": {"phone": "13800008821", "order_no": "8821"},
        "flow": "refund",
        "pending": {"order_id": 1},
        "pending_screening_handoff": True,
        "screening_flag": {"category": "porn", "confidence": 0.5},
        "handoff_reason": "old reason",
        "evidence_asked_once": True,
        "clarify_count": 2,
        "screening_clarify_asked": True,
        "ticket_id": 1,
    }
    db.commit()

    svc.reopen(db, session)
    db.commit()
    assert session.state["mode"] == "collecting"
    assert session.state["reopened"] is True
    for key in (
        "slots",
        "flow",
        "pending",
        "pending_screening_handoff",
        "screening_flag",
        "handoff_reason",
        "evidence_asked_once",
        "clarify_count",
        "screening_clarify_asked",
        "ticket_id",
    ):
        assert key not in session.state


def test_conversation_transitions_reject_stale_snapshots(db, seeded):
    other = User(
        email="agent-stale@test.local",
        password_hash=hash_password("demo1234"),
        name="小赵",
        role="agent",
        status="online",
    )
    db.add(other)
    db.commit()
    OtherSession = sessionmaker(bind=db.get_bind(), expire_on_commit=False)

    unowned = svc.create_session(db, "S-stale-takeover")
    unowned.owner_id = None
    db.commit()
    with OtherSession() as competitor:
        winner = competitor.get(ChatSession, unowned.session_id)
        winner.owner_id = other.id
        competitor.commit()
    with pytest.raises(HTTPException) as takeover_error:
        svc.takeover(db, unowned, seeded.agent)
    assert takeover_error.value.status_code == 409
    db.rollback()

    reassigned = svc.create_session(db, "S-stale-reassign")
    db.commit()
    with OtherSession() as competitor:
        winner = competitor.get(ChatSession, reassigned.session_id)
        winner.owner_id = other.id
        competitor.commit()
    with pytest.raises(HTTPException) as reassign_error:
        svc.reassign(db, reassigned, seeded.supervisor, seeded.agent.id)
    assert reassign_error.value.status_code == 409
    db.rollback()

    handed_back = svc.create_session(db, "S-stale-handback")
    handed_back.handling_mode = "human"
    db.commit()
    with OtherSession() as competitor:
        winner = competitor.get(ChatSession, handed_back.session_id)
        winner.handling_mode = "ai"
        competitor.commit()
    with pytest.raises(HTTPException) as handback_error:
        svc.handback(db, handed_back, seeded.agent)
    assert handback_error.value.status_code == 409
    db.rollback()

    closing = svc.create_session(db, "S-stale-close")
    db.commit()
    with OtherSession() as competitor:
        winner = competitor.get(ChatSession, closing.session_id)
        winner.handling_mode = "human"
        competitor.commit()
    with pytest.raises(HTTPException) as close_error:
        svc.close(db, closing, seeded.agent, "resolved")
    assert close_error.value.status_code == 409
    db.rollback()


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_handback_allows_escalated_ticket(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    session.handling_mode = "human"
    ticket.status = "escalated"
    db.commit()
    headers = _auth(client, "1000000")

    response = client.post(
        f"/api/conversations/{session.session_id}/handback", headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["handling_mode"] == "ai"
    db.expire_all()
    assert db.get(Ticket, ticket.id).status == "escalated"
    session = db.get(ChatSession, "S-conv-1")
    assert session.state["escalated_handback"] is True

    later = run_chat(db, session.session_id, "我要人工")
    assert later["handling_mode"] == "ai"
    assert later["handoff"] is False
    assert "记下" in later["reply"]
    db.expire_all()
    assert (
        db.query(Ticket)
        .filter(Ticket.session_id == session.session_id)
        .count()
        == 1
    )


def test_waiting_overdue_is_reported_in_list_and_summary(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    session.handling_mode = "waiting_human"
    session.waiting_since = datetime.utcnow() - timedelta(minutes=11)
    db.commit()

    agent_headers = _auth(client, "1000000")
    listing = client.get("/api/conversations?scope=mine", headers=agent_headers)
    assert listing.status_code == 200, listing.text
    item = listing.json()[0]
    assert item["overdue"] is True
    assert item["waiting_seconds"] >= 11 * 60

    supervisor_headers = _auth(client, "1000001")
    summary = client.get("/api/conversations/summary", headers=supervisor_headers)
    assert summary.status_code == 200, summary.text
    assert summary.json()["overdue"] >= 1


def test_handback_allows_refunded_ticket(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    session.handling_mode = "human"
    ticket.status = "refunded"
    db.commit()
    headers = _auth(client, "1000000")

    # 已退款可以交还：钱已落账，后续是出行建议与售后答疑。
    response = client.post(
        f"/api/conversations/{session.session_id}/handback", headers=headers
    )
    assert response.status_code == 200, response.text


def test_handback_rejects_fund_or_closed_ticket(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    session.handling_mode = "human"
    ticket.status = "refund_pending"
    db.commit()
    headers = _auth(client, "1000000")

    response = client.post(
        f"/api/conversations/{session.session_id}/handback", headers=headers
    )
    assert response.status_code == 409
    assert "资金或关闭阶段" in response.json()["detail"]


def test_closed_conversation_is_read_only(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    agent_headers = _auth(client, "1000000")
    supervisor_headers = _auth(client, "1000001")
    assert (
        client.post(
            f"/api/conversations/{session.session_id}/close",
            headers=agent_headers,
            json={"reason": "resolved", "conclusion": "已处理完毕"},
        ).status_code
        == 200
    )

    again = client.post(
        f"/api/conversations/{session.session_id}/close",
        headers=agent_headers,
        json={"reason": "other"},
    )
    assert again.status_code == 409

    reassign = client.post(
        f"/api/conversations/{session.session_id}/reassign",
        headers=supervisor_headers,
        json={"owner_id": seeded.agent.id},
    )
    assert reassign.status_code == 409


def test_reopen_reassigns_to_an_online_agent(db, seeded):
    session = svc.create_session(db, "S-reopen")
    old_owner = db.get(User, seeded.agent.id)
    old_owner.status = "offline"
    other = User(
        email="agent-reopen@test.local",
        password_hash=hash_password("demo1234"),
        name="小陈",
        role="agent",
        status="online",
    )
    db.add(other)
    session.handling_mode = "closed"
    db.commit()

    svc.reopen(db, session)
    db.commit()
    assert session.handling_mode == "ai"
    assert session.owner_id == other.id


def test_new_conversations_are_load_balanced_by_open_sessions(db, seeded):
    other = User(
        email="agent-balance@test.local",
        password_hash=hash_password("demo1234"),
        name="小李",
        role="agent",
        status="online",
    )
    db.add(other)
    db.commit()

    first = svc.create_session(db, "S-balance-1")
    second = svc.create_session(db, "S-balance-2")
    db.commit()
    assert first.owner_id == seeded.agent.id
    assert second.owner_id == other.id


def test_agent_can_claim_unassigned_conversation(client, db, seeded):
    other = User(
        email="agent-claim@test.local",
        employee_no="1000004",
        password_hash=hash_password("demo1234"),
        name="小王",
        role="agent",
        status="online",
        permissions=json.dumps(defaults_for("agent"), ensure_ascii=False),
    )
    db.add(other)
    db.flush()
    session = ChatSession(
        session_id="S-unassigned-claim",
        state={},
        conversation_no="C-2000",
        handling_mode="ai",
    )
    db.add(session)
    db.commit()
    headers = _auth(client, "1000004")

    response = client.post(
        f"/api/conversations/{session.session_id}/takeover",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["owner"]["id"] == other.id


def test_agent_message_and_events_include_actor_name(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    headers = _auth(client, "1000000")
    assert (
        client.post(
            f"/api/conversations/{session.session_id}/takeover", headers=headers
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/conversations/{session.session_id}/messages",
            headers=headers,
            json={
                "content": "我在，您把材料发我。",
                "client_message_id": "msg-events-1",
            },
        ).status_code
        == 200
    )

    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    agent_messages = [row for row in detail["messages"] if row["role"] == "agent"]
    assert agent_messages[-1]["actor_name"] == "小周"
    takeover_events = [row for row in detail["events"] if row["action"] == "takeover"]
    assert takeover_events[-1]["actor_name"] == "小周"


def test_takeover_after_supervisor_returns_409(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    agent_headers = _auth(client, "1000000")
    supervisor_headers = _auth(client, "1000001")
    assert (
        client.post(
            f"/api/conversations/{session.session_id}/takeover",
            headers=supervisor_headers,
        ).status_code
        == 200
    )

    response = client.post(
        f"/api/conversations/{session.session_id}/takeover", headers=agent_headers
    )
    assert response.status_code == 409
    assert "林主管" in response.json()["detail"]


def test_chat_human_mode_stores_message_without_bot_reply(db, seeded):
    session = svc.create_session(db, "S-human")
    session.handling_mode = "human"
    session.owner_id = seeded.agent.id
    db.commit()

    result = run_chat(db, "S-human", "你好")
    assert result["reply"] == ""
    assert result["handling_mode"] == "human"
    db.expire_all()
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == "S-human")
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    assert [row.role for row in rows] == ["user"]


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_handoff_sets_waiting_human(db, seeded, monkeypatch):
    def fake_chat_completion(db, messages, temperature=0.2, response_format=None):
        return json.dumps(
            {
                "intent": "complaint",
                "phone": "13800008821",
                "order_no": "8821",
                "reason": "service",
                "wants_human": True,
                "emotion": "angry",
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr("app.agent.graph.chat_completion", fake_chat_completion)
    result = run_chat(db, "S-handoff", "我要投诉")
    assert result["handoff"] is True
    assert result["handling_mode"] == "waiting_human"
    db.expire_all()
    session = db.get(ChatSession, "S-handoff")
    assert session.handling_mode == "waiting_human"
    assert session.waiting_since is not None


def test_summary_supervisor_only(client, db, seeded):
    _session_with_ticket(db, seeded)
    agent_headers = _auth(client, "1000000")
    assert client.get("/api/conversations/summary", headers=agent_headers).status_code == 403
    supervisor_headers = _auth(client, "1000001")
    response = client.get("/api/conversations/summary", headers=supervisor_headers)
    assert response.status_code == 200
    assert response.json()["ai"] == 1


def test_conversation_steps_are_template_generated(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded)
    headers = _auth(client, "1000000")

    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    steps = detail["steps"]
    assert [step["key"] for step in steps] == ["lookup", "rules", "ticket"]
    assert steps[0]["label"] == "查订单" and steps[0]["detail"] == "8821"
    assert steps[2]["label"] == "建单"
    assert steps[2]["detail"].startswith(ticket.ticket_no)


def test_conversation_steps_without_ticket_start_with_intake(client, db, seeded):
    session = svc.create_session(db, "S-steps-intake")
    db.commit()
    headers = _auth(client, "1000000")

    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    assert [step["key"] for step in detail["steps"]] == ["intake"]
    assert detail["steps"][0]["label"] == "了解诉求"


def test_conversation_steps_omit_rule_check_without_rule_lookup(
    client, db, seeded
):
    session = svc.create_session(db, "S-steps-complaint")
    create_ticket(
        db,
        seeded.order_full,
        None,
        None,
        "我要投诉",
        "投诉：服务问题",
        "complaint",
        session_id=session.session_id,
        summary="投诉服务问题",
        status="escalated",
        intent="complaint",
    )
    db.commit()
    headers = _auth(client, "1000000")

    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    keys = [step["key"] for step in detail["steps"]]
    assert "lookup" in keys
    assert "rules" not in keys
    assert "ticket" in keys


def test_conversation_steps_mark_waiting_handoff(client, db, seeded):
    session, _ = _session_with_ticket(db, seeded)
    session.handling_mode = "waiting_human"
    session.waiting_since = datetime.utcnow()
    db.commit()
    headers = _auth(client, "1000000")

    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    handoff = [step for step in detail["steps"] if step["key"] == "handoff"]
    assert handoff and handoff[0]["state"] == "waiting"


def test_zero_refund_with_evidence_uses_exception_copy(client, db, seeded):
    session = svc.create_session(db, "S-hot-zero")
    quote = quote_refund(seeded.order_no_refund, seeded.hot_rule)
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote,
        "孩子发烧了",
        "退款：订单 8764，原因 illness",
        "illness",
        session_id="S-hot-zero",
        status="evidence_needed",
        intent="refund",
        evidence_status="requested",
    )
    db.commit()
    headers = _auth(client, "1000000")

    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    assert ticket.rule_evidence_required is True
    assert detail["progress_summary"].startswith("按规则暂不可退")
    labels = {fact["label"]: fact["value"] for fact in detail["key_facts"]}
    assert labels["规则结论"].startswith("按规则暂不可退")
    assert "就诊记录" in labels["缺少材料"]

    transition_ticket(db, ticket, "evidence_provided", None)
    db.commit()
    after_upload = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    assert after_upload["progress_summary"].startswith("按规则暂不可退")
    after_facts = {fact["label"]: fact["value"] for fact in after_upload["key_facts"]}
    assert after_facts["规则结论"].startswith("按规则暂不可退")
    assert "缺少材料" not in after_facts


def test_zero_refund_conclusion_tracks_terminal_status(db, seeded):
    session = svc.create_session(db, "S-zero-status-labels")
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "孩子发烧了",
        "退款：订单 8764，原因 illness",
        "illness",
        session_id=session.session_id,
        status="escalated",
        intent="refund",
        evidence_status="asked_once_not_provided",
    )
    expected = {
        "escalated": "已转主管",
        "refund_pending": "已批准待人工处理",
        "refunded": "退款流程已完成",
        "rejected": "申请已拒绝",
        "closed": "工单已关闭",
    }
    for status, conclusion in expected.items():
        ticket.status = status
        facts = {
            fact["label"]: fact["value"]
            for fact in svc.key_facts_for(ticket)
        }
        assert facts["规则结论"] == f"按规则暂不可退，{conclusion}"
        assert svc.progress_summary_for(session, ticket) == (
            f"按规则暂不可退，{conclusion}"
        )


def test_substantive_request_summary_survives_acknowledgements(db, seeded):
    session, ticket = _session_with_ticket(db, seeded, "S-summary-preserve")
    session.request_summary = "孩子发烧想退订单 8821"
    db.commit()

    for message in ("好的，谢谢", "确认退款", "13800008821，订单 8821"):
        svc.refresh_session(db, session, message)
        db.commit()
        assert session.request_summary == "孩子发烧想退订单 8821"

    session.request_summary = "确认退款"
    svc.refresh_session(db, session, "好的")
    assert session.request_summary == ticket.customer_request[:80]


def test_wait_timeout_is_returned_from_config(client, db, seeded, monkeypatch):
    from app.config import settings

    session, _ = _session_with_ticket(db, seeded)
    session.handling_mode = "waiting_human"
    session.waiting_since = datetime.utcnow() - timedelta(minutes=4)
    db.commit()
    monkeypatch.setattr(settings, "conversation_wait_timeout_minutes", 5)
    headers = _auth(client, "1000000")

    item = client.get(
        "/api/conversations?scope=mine", headers=headers
    ).json()[0]
    assert item["wait_timeout_seconds"] == 300
    assert item["overdue"] is False
    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    assert detail["wait_timeout_seconds"] == 300


def test_detail_and_ticket_list_select_latest_open_ticket(db, seeded):
    session = svc.create_session(db, "S-multiple-tickets")
    open_ticket = create_ticket(
        db,
        seeded.order_fee,
        seeded.museum_rule,
        quote_refund(seeded.order_fee, seeded.museum_rule),
        "改期不了就退款",
        "退款：订单 8790",
        "change_of_plan",
        session_id=session.session_id,
        summary="较早的未结工单",
        intent="refund",
    )
    db.commit()
    closed_ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote_refund(seeded.order_full, seeded.zoo_rule),
        "已关闭的补充咨询",
        "退款：订单 8821",
        "change_of_plan",
        session_id=session.session_id,
        summary="较新的已结工单",
        intent="refund",
    )
    transition_ticket(
        db,
        closed_ticket,
        "close",
        seeded.agent,
        close_reason="other",
        note="结束",
    )
    db.commit()

    detail = svc.conversation_detail(db, session)
    assert detail["tickets"][0]["id"] == open_ticket.id
    assert detail["tickets"][1]["id"] == closed_ticket.id
    assert detail["order"]["no"] == seeded.order_fee.order_no


def test_conversation_actions_are_mirrored_to_ticket_audit(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded, "S-audit-mirror")
    other = User(
        email="agent-audit@test.local",
        password_hash=hash_password("demo1234"),
        name="小陈",
        role="agent",
        status="online",
    )
    db.add(other)
    db.commit()
    agent_headers = _auth(client, "1000000")
    supervisor_headers = _auth(client, "1000001")

    assert client.post(
        f"/api/conversations/{session.session_id}/takeover",
        headers=agent_headers,
    ).status_code == 200
    assert client.post(
        f"/api/conversations/{session.session_id}/messages",
        headers=agent_headers,
        json={"content": "正在核对", "client_message_id": "msg-audit-1"},
    ).status_code == 200
    assert client.post(
        f"/api/conversations/{session.session_id}/handback",
        headers=agent_headers,
    ).status_code == 200
    assert client.post(
        f"/api/conversations/{session.session_id}/reassign",
        headers=supervisor_headers,
        json={"owner_id": other.id},
    ).status_code == 200
    assert client.post(
        f"/api/conversations/{session.session_id}/close",
        headers=supervisor_headers,
        json={"reason": "resolved", "conclusion": "已处理完毕"},
    ).status_code == 200

    svc.reopen(db, session)
    db.commit()
    db.expire_all()
    actions = {
        event.action
        for event in db.query(Ticket).filter(Ticket.id == ticket.id).one().events
    }
    assert {
        "conversation_takeover",
        "conversation_message",
        "conversation_handback",
        "conversation_reassign",
        "conversation_close",
        "conversation_reopen",
    } <= actions
    close_event = next(
        event
        for event in ticket.events
        if event.action == "conversation_close"
    )
    assert close_event.before == ""
    assert close_event.after == ""
    assert "会话状态" in close_event.note
    assert ticket.status == "new"


def test_supplemental_session_resolves_linked_ticket_everywhere(
    client, db, seeded, tmp_path, monkeypatch
):
    from app.config import settings
    from app.models import TicketSupplement

    monkeypatch.setattr(settings, "evidence_dir", tmp_path / "evidence")
    first_session = svc.create_session(db, "S-linked-first")
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "第一次病假申请",
        "退款：订单 8764，原因 illness",
        "illness",
        session_id=first_session.session_id,
        summary="第一次病假申请",
        status="evidence_needed",
        intent="refund",
        evidence_status="requested",
    )
    db.commit()
    second_session = svc.create_session(db, "S-linked-second")
    reused = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "第二次补充材料",
        "补充：订单 8764",
        "illness",
        session_id=second_session.session_id,
        summary="第二次补充",
        status="new",
        intent="refund",
        evidence_status="requested",
    )
    db.commit()
    assert reused.id == ticket.id
    assert (
        db.query(TicketSupplement)
        .filter(
            TicketSupplement.ticket_id == ticket.id,
            TicketSupplement.session_id == second_session.session_id,
        )
        .count()
        == 1
    )

    detail = svc.conversation_detail(db, second_session)
    assert detail["order"]["no"] == seeded.order_no_refund.order_no
    assert detail["tickets"][0]["id"] == ticket.id
    listing = svc.list_conversations(db, seeded.supervisor, "all")
    linked_list_item = next(
        item for item in listing if item["session_id"] == second_session.session_id
    )
    assert linked_list_item["order_no"] == seeded.order_no_refund.order_no

    headers = _auth(client, "1000000")
    linked_ticket = client.get(
        f"/api/tickets/{ticket.id}",
        params={"session_id": second_session.session_id},
        headers=headers,
    )
    assert linked_ticket.status_code == 200, linked_ticket.text
    assert linked_ticket.json()["conversation_id"] == second_session.session_id
    assert linked_ticket.json()["full_context_link"] == (
        f"/workbench?session_id={second_session.session_id}"
    )
    wrong_context = client.get(
        f"/api/tickets/{ticket.id}",
        params={"session_id": "S-not-associated"},
        headers=headers,
    )
    assert wrong_context.status_code == 404

    svc.takeover(db, second_session, seeded.agent)
    db.commit()
    db.expire_all()
    assert "conversation_takeover" in {
        event.action for event in db.get(Ticket, ticket.id).events
    }

    upload = client.post(
        f"/api/chat/{second_session.session_id}/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("record.png", b"\x89PNG\r\n", "image/png")},
    )
    assert upload.status_code == 200, upload.text
    db.expire_all()
    assert db.get(Ticket, ticket.id).evidence_status == "provided"


def test_conversation_list_relation_queries_do_not_scale_with_rows(db, seeded):
    def add_sessions(prefix: str, count: int) -> None:
        for index in range(count):
            order = Order(
                order_no=f"Q-{prefix}-{index}",
                product_id=seeded.zoo.id,
                customer_name=f"客户{index}",
                customer_phone=f"1350000{prefix[-1]}{index:03d}",
                travel_time=datetime.utcnow() + timedelta(days=3),
                paid_amount=100.0,
            )
            db.add(order)
            db.flush()
            session = svc.create_session(db, f"S-query-{prefix}-{index}")
            create_ticket(
                db,
                order,
                seeded.zoo_rule,
                quote_refund(order, seeded.zoo_rule),
                "想退款",
                f"退款：订单 {order.order_no}",
                "change_of_plan",
                session_id=session.session_id,
                intent="refund",
            )
        db.commit()

    def select_count() -> int:
        db.expire_all()
        statements: list[str] = []
        bind = db.get_bind()

        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        event.listen(bind, "before_cursor_execute", record)
        try:
            items = svc.list_conversations(db, seeded.supervisor, "all")
            assert len(items) >= 2
        finally:
            event.remove(bind, "before_cursor_execute", record)
        return len(statements)

    add_sessions("a", 2)
    few_rows = select_count()
    add_sessions("b", 4)
    many_rows = select_count()
    assert many_rows == few_rows


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_pending_human_request_survives_contact_details(db, seeded):
    first = run_chat(db, None, "我要人工")
    session_id = first["session_id"]
    assert first["handling_mode"] == "ai"
    db.expire_all()
    session = db.get(ChatSession, session_id)
    assert session.state["pending_human_request"]

    partial = run_chat(db, session_id, "13800008821")
    assert partial["handling_mode"] == "ai"
    assert partial["ticket_id"] is None
    db.expire_all()
    assert db.get(ChatSession, session_id).state["pending_human_request"]

    second = run_chat(db, session_id, "13800008821，订单 8821")
    assert second["handling_mode"] == "waiting_human"
    assert second["handoff"] is True
    db.expire_all()
    ticket = (
        db.query(Ticket)
        .filter(Ticket.session_id == session_id)
        .order_by(Ticket.id.desc())
        .first()
    )
    assert ticket.status == "escalated"
    assert "conversation_handoff" in {event.action for event in ticket.events}


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_pending_human_request_can_be_withdrawn(db, seeded):
    first = run_chat(db, None, "我要人工")
    session_id = first["session_id"]
    second = run_chat(db, session_id, "算了，不用人工了")
    assert second["ticket_id"] is None
    assert second["handling_mode"] == "ai"
    db.expire_all()
    assert "pending_human_request" not in db.get(ChatSession, session_id).state
    assert db.query(Ticket).filter(Ticket.session_id == session_id).count() == 0


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_pending_human_request_releases_unrelated_turn(db, seeded):
    first = run_chat(db, None, "我要人工")
    session_id = first["session_id"]
    second = run_chat(db, session_id, "我还想问退款")
    assert second["ticket_id"] is None
    assert second["handoff"] is False
    db.expire_all()
    assert "pending_human_request" not in db.get(ChatSession, session_id).state
    assert db.query(Ticket).filter(Ticket.session_id == session_id).count() == 0


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_repeated_ambiguity_keeps_pending_human_request(db, seeded, monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def no_model(*args, **kwargs):
        raise ModelNotConfigured("test")

    monkeypatch.setattr("app.agent.graph.chat_completion", no_model)
    first = run_chat(db, None, "你好")
    session_id = first["session_id"]
    run_chat(db, session_id, "我想问问")
    third = run_chat(db, session_id, "就是那个")
    assert third["handling_mode"] == "ai"
    db.expire_all()
    assert db.get(ChatSession, session_id).state["pending_human_request"]

    handoff = run_chat(db, session_id, "13900008790，订单 8790")
    assert handoff["handling_mode"] == "waiting_human"
    assert handoff["handoff"] is True


@pytest.mark.skip(reason="旧图/旧工具契约已下线；订单查询由 test_core_nodes 与 test_order_query_flow 覆盖")
def test_evidence_ticket_hands_off_before_upload(
    client, db, seeded, tmp_path, monkeypatch
):
    from app.config import settings
    from app.models import ConversationMessage

    monkeypatch.setattr(settings, "evidence_dir", tmp_path / "evidence")
    result = run_chat(db, None, "孩子发烧了，手机 13700008764，订单 8764")
    session_id = result["session_id"]
    assert result["ticket_status"] == "evidence_needed"
    assert result["handling_mode"] == "waiting_human"
    before = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "bot",
        )
        .count()
    )

    upload = client.post(
        f"/api/chat/{session_id}/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("record.png", b"\x89PNG\r\n", "image/png")},
    )
    assert upload.status_code == 200, upload.text
    assert upload.json()["reply"] == ""
    after = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "bot",
        )
        .count()
    )
    assert after == before


def test_conversation_number_retries_unique_conflict(db, seeded, monkeypatch):
    db.add(
        ChatSession(
            session_id="S-existing-number",
            state={},
            handling_mode="ai",
            conversation_no="C-1001",
        )
    )
    db.commit()
    numbers = iter(("C-1001", "C-1002"))
    monkeypatch.setattr(svc, "next_conversation_no", lambda db: next(numbers))

    session = svc.create_session(db, "S-new-number")
    db.commit()
    assert session.conversation_no == "C-1002"


def test_seed_populates_workbench_sessions(db):
    from app.seed import populate

    counts = populate(db)
    db.commit()
    sessions = db.query(ChatSession).all()
    assert counts["sessions"] == 4
    assert len(sessions) == 4
    assert {session.handling_mode for session in sessions} == {
        "ai",
        "human",
        "waiting_human",
    }
    assert {session.conversation_no for session in sessions} == {
        "C-1001",
        "C-1002",
        "C-1003",
        "C-1004",
    }
    assert all(session.owner_id is not None for session in sessions)
    assert all(session.last_message_at is not None for session in sessions)
    for session in sessions:
        ticket = (
            db.query(Ticket)
            .filter(Ticket.session_id == session.session_id)
            .order_by(Ticket.id.desc())
            .first()
        )
        if ticket.status != "escalated" and ticket.intent != "complaint":
            assert ticket.assignee_id == session.owner_id


def test_history_excludes_current_session_before_limit(db, seeded):
    current, _ = _session_with_ticket(db, seeded, "S-history-current")
    historical_session = svc.create_session(db, "S-history-old")
    historical_order = Order(
        order_no="9900",
        product_id=seeded.zoo.id,
        customer_name=seeded.order_full.customer_name,
        customer_phone=seeded.order_full.customer_phone,
        travel_time=datetime.utcnow() + timedelta(days=5),
        paid_amount=50,
    )
    db.add(historical_order)
    db.flush()
    create_ticket(
        db,
        historical_order,
        seeded.zoo_rule,
        quote_refund(historical_order, seeded.zoo_rule),
        "历史咨询",
        "退款：历史订单",
        "change_of_plan",
        session_id=historical_session.session_id,
        summary="历史咨询",
        intent="refund",
    )
    db.commit()

    for index in range(8):
        order = Order(
            order_no=f"99{index + 1:02d}",
            product_id=seeded.zoo.id,
            customer_name=seeded.order_full.customer_name,
            customer_phone=seeded.order_full.customer_phone,
            travel_time=datetime.utcnow() + timedelta(days=6),
            paid_amount=60 + index,
        )
        db.add(order)
        db.flush()
        extra = create_ticket(
            db,
            order,
            seeded.zoo_rule,
            quote_refund(order, seeded.zoo_rule),
            f"当前咨询 {index + 1}",
            f"退款：当前订单 {index + 1}",
            "change_of_plan",
            session_id=current.session_id,
            summary=f"当前咨询 {index + 1}",
            intent="refund",
        )
        transition_ticket(
            db,
            extra,
            "close",
            seeded.agent,
            close_reason="other",
            note="结束",
        )
        db.commit()

    detail = svc.conversation_detail(db, current)
    assert detail["customer"]["history_count"] == 1
    assert len(detail["history"]) == 1


def test_agent_message_retry_is_idempotent(client, db, seeded):
    session, ticket = _session_with_ticket(db, seeded, "S-idempotent-message")
    headers = _auth(client, "1000000")
    assert client.post(
        f"/api/conversations/{session.session_id}/takeover",
        headers=headers,
    ).status_code == 200
    payload = {
        "content": "这是同一条客服消息",
        "client_message_id": "client-message-1",
    }

    first = client.post(
        f"/api/conversations/{session.session_id}/messages",
        headers=headers,
        json=payload,
    )
    second = client.post(
        f"/api/conversations/{session.session_id}/messages",
        headers=headers,
        json=payload,
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["client_message_id"] == "client-message-1"
    detail = client.get(
        f"/api/conversations/{session.session_id}", headers=headers
    ).json()
    assert [
        message["client_message_id"]
        for message in detail["messages"]
        if message["role"] == "agent"
    ] == ["client-message-1"]
    assert (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session.session_id,
            ConversationMessage.role == "agent",
        )
        .count()
        == 1
    )
    db.expire_all()
    mirrored = [
        event
        for event in db.get(Ticket, ticket.id).events
        if event.action == "conversation_message"
    ]
    assert len(mirrored) == 1

    conflict = client.post(
        f"/api/conversations/{session.session_id}/messages",
        headers=headers,
        json={
            "content": "不同的内容",
            "client_message_id": "client-message-1",
        },
    )
    assert conflict.status_code == 409


def test_conversation_detail_exposes_agent_events_and_steps(db, seeded):
    from app.models import AgentEvent

    session = svc.create_session(db, "S-agent-events")
    db.add_all(
        [
            AgentEvent(
                session_id="S-agent-events",
                type="planner_decision",
                task_id=None,
                after="new_request",
                summary="计划退款",
                payload={"sop": "refund_apply"},
            ),
            AgentEvent(
                session_id="S-agent-events",
                type="tool_call",
                after="get_order",
                summary="调用工具",
                payload={"tool": "get_order"},
            ),
            AgentEvent(
                session_id="S-agent-events",
                type="fact_correction",
                after="8712",
                summary="顾客更正订单号",
                payload={"old_value": "8821", "new_value": "8712"},
            ),
        ]
    )
    db.commit()

    detail = svc.conversation_detail(db, session)
    assert [event["type"] for event in detail["agent_events"]] == [
        "planner_decision",
        "tool_call",
        "fact_correction",
    ]
    labels = [step["label"] for step in detail["steps"]]
    assert labels[:3] == ["计划", "调用工具", "事实更正"]
    assert "get_order" in detail["steps"][1]["detail"]


def _outbound_session(db, session_id, mode="ai", last_role="bot"):
    """构造一个「bot/客服已外发、顾客 31 分钟没回」的会话。"""
    session = svc.create_session(db, session_id)
    session.handling_mode = mode
    stale = datetime.utcnow() - timedelta(minutes=31)
    db.add(
        ConversationMessage(
            session_id=session_id,
            role=last_role,
            content="已为您登记",
            created_at=stale,
        )
    )
    session.last_message_at = stale
    db.commit()
    return session


def test_silent_close_closes_ai_session_after_outbound_timeout(db, seeded):
    """R5：bot 外发后顾客 30 分钟未回复，sweep 自动暂时关闭会话。"""
    from app.services.conversation_rules import sweep

    session = _outbound_session(db, "S-r5-ai")
    sweep(db)
    db.commit()
    db.refresh(session)
    assert session.handling_mode == "closed"
    assert session.close_reason == "customer_silent"


def test_silent_close_ignores_session_timestamp_drift(db, seeded):
    """R5 回归：真实链路里 last_message_at 会比最后一条消息晚几毫秒，不能因此漏关。"""
    from app.services.conversation_rules import sweep

    session = _outbound_session(db, "S-r5-drift")
    # 模拟真实写入顺序：消息先落库，会话时间戳随后刷新，于是比消息本身晚一点点。
    session.last_message_at = datetime.utcnow()
    db.commit()
    sweep(db)
    db.commit()
    db.refresh(session)
    assert session.handling_mode == "closed"
    assert session.close_reason == "customer_silent"


def test_silent_close_covers_human_session(db, seeded):
    """R5：客服外发后顾客超时未回复，人工接待中的会话同样暂时关闭。"""
    from app.services.conversation_rules import sweep

    session = _outbound_session(db, "S-r5-human", mode="human", last_role="agent")
    sweep(db)
    db.commit()
    db.refresh(session)
    assert session.handling_mode == "closed"
    assert session.close_reason == "customer_silent"


def test_silent_close_skips_when_customer_sent_last_message(db, seeded):
    """R5：最后一条是顾客消息（客服还没回）不算顾客静默，不关闭。"""
    from app.services.conversation_rules import sweep

    session = _outbound_session(db, "S-r5-skip")
    replied = datetime.utcnow() - timedelta(minutes=1)
    db.add(
        ConversationMessage(
            session_id=session.session_id,
            role="user",
            content="订单 8821",
            created_at=replied,
        )
    )
    session.last_message_at = replied
    db.commit()
    sweep(db)
    db.commit()
    db.refresh(session)
    assert session.handling_mode != "closed"


def test_silent_close_keeps_sessions_with_open_ticket(db, seeded):
    """R5：会话里有未完成工单时不自动关闭，工单不丢。"""
    from app.services.conversation_rules import sweep

    session = _outbound_session(db, "S-r5-ticket")
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
        session_id=session.session_id,
        summary="顾客想退票",
        intent="refund",
    )
    db.commit()
    sweep(db)
    db.commit()
    db.refresh(session)
    assert session.handling_mode != "closed"
