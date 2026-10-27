from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.agent.graph import run_chat
from app.agent.guard import validate_reply
from app.models import (
    ChatSession,
    ConversationEvent,
    ConversationMessage,
    ConversationTask,
    Ticket,
)
from app.services import conversations as svc

pytestmark = pytest.mark.usefixtures("deterministic_replies")


def _session(
    db,
    session_id: str,
    *,
    mode: str = "ai",
    owner=None,
    last_message_at: datetime | None = None,
) -> ChatSession:
    session = ChatSession(
        session_id=session_id,
        handling_mode=mode,
        owner_id=owner.id if owner is not None else None,
        last_message_at=last_message_at or datetime.utcnow(),
    )
    db.add(session)
    db.flush()
    return session


def _message(db, session_id: str, role: str, content: str, created_at: datetime):
    message = ConversationMessage(
        session_id=session_id,
        role=role,
        content=content,
        created_at=created_at,
    )
    db.add(message)
    db.flush()
    return message


def _list_item(db, user, session_id: str) -> dict:
    items = svc.list_conversations(db, user, scope="mine")
    return next(item for item in items if item["session_id"] == session_id)


def test_ai_session_goes_silent_after_30_minutes(db, seeded):
    now = datetime.utcnow()
    _session(
        db,
        "S-silent",
        owner=seeded.agent,
        last_message_at=now - timedelta(minutes=40),
    )
    _message(db, "S-silent", "bot", "您看还有其他订单要一起退吗？", now - timedelta(minutes=40))
    db.commit()

    item = _list_item(db, seeded.agent, "S-silent")

    assert item["handling_mode"] == "silent"
    assert item["bucket"] == "history"
    assert item["silent_at"]
    event = (
        db.query(ConversationEvent)
        .filter(
            ConversationEvent.session_id == "S-silent",
            ConversationEvent.action == "silent",
        )
        .first()
    )
    assert event is not None


def test_silent_with_open_ticket_stays_in_pending(db, seeded):
    now = datetime.utcnow()
    _session(
        db,
        "S-silent-ticket",
        owner=seeded.agent,
        last_message_at=now - timedelta(minutes=45),
    )
    _message(
        db,
        "S-silent-ticket",
        "bot",
        "申请编号 T-9001，这边会尽快帮您处理。",
        now - timedelta(minutes=45),
    )
    db.add(
        Ticket(
            ticket_no="T-9001",
            order_id=seeded.order_full.id,
            session_id="S-silent-ticket",
            status="new",
            intent="refund",
        )
    )
    db.commit()

    item = _list_item(db, seeded.agent, "S-silent-ticket")

    assert item["handling_mode"] == "silent"
    assert item["bucket"] == "pending"


def test_silent_customer_return_reopens_to_ai(db, seeded, monkeypatch):
    now = datetime.utcnow()
    _session(
        db,
        "S-reopen",
        owner=seeded.agent,
        last_message_at=now - timedelta(minutes=50),
    )
    _message(db, "S-reopen", "bot", "您看还有其他订单要一起退吗？", now - timedelta(minutes=50))
    db.commit()

    def fake(db, messages, temperature=0.2, response_format=None):
        return json.dumps({"intent": "other"}, ensure_ascii=False)

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    result = run_chat(db, "S-reopen", "还在吗")

    session = db.get(ChatSession, "S-reopen")
    assert result["handling_mode"] == "ai"
    assert session.handling_mode == "ai"
    assert session.state["reopened"] is True
    event = (
        db.query(ConversationEvent)
        .filter(
            ConversationEvent.session_id == "S-reopen",
            ConversationEvent.action == "reopen",
        )
        .first()
    )
    assert event is not None and event.before == "silent"


def test_human_takeover_reassures_after_10_minutes(db, seeded):
    now = datetime.utcnow()
    session = _session(
        db,
        "S-human-reassure",
        mode="human",
        owner=seeded.agent,
        last_message_at=now - timedelta(minutes=12),
    )
    session.assigned_at = now - timedelta(minutes=12)
    db.commit()

    item = _list_item(db, seeded.agent, "S-human-reassure")

    assert item["handling_mode"] == "human"
    assert item["reassure_sent"] is True
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == "S-human-reassure")
        .all()
    )
    assert any(message.content == "还在帮您处理，请稍等" for message in messages)


def test_human_takeover_returns_to_waiting_after_30_minutes(db, seeded):
    now = datetime.utcnow()
    session = _session(
        db,
        "S-human-return",
        mode="human",
        owner=seeded.agent,
        last_message_at=now - timedelta(minutes=35),
    )
    session.assigned_at = now - timedelta(minutes=35)
    db.commit()

    item = _list_item(db, seeded.agent, "S-human-return")

    assert item["handling_mode"] == "waiting_human"
    assert item["bucket"] == "pending_takeover"
    assert item["owner"] is None


def test_handback_records_commitments_on_task(db, seeded):
    session = _session(db, "S-handback", mode="human", owner=seeded.agent)
    task = ConversationTask(
        session_id="S-handback",
        scenario="A4",
        status="active",
        slots={},
        pending_question={},
        commitment_ledger={},
    )
    db.add(task)
    db.commit()

    svc.handback(
        db,
        session,
        seeded.agent,
        reason="已核对订单",
        commitments=["明天下午给答复"],
    )
    db.commit()
    db.refresh(task)

    assert task.commitment_ledger["human_commitments"] == ["明天下午给答复"]
    assert task.commitment_ledger["handoff_status"] == "ai"
    assert session.handling_mode == "ai"
    assert session.state["handback_reason"] == "已核对订单"


def test_close_with_open_ticket_requires_conclusion(db, seeded):
    session = _session(db, "S-close", mode="human", owner=seeded.agent)
    db.add(
        Ticket(
            ticket_no="T-9002",
            order_id=seeded.order_full.id,
            session_id="S-close",
            status="new",
            intent="refund",
        )
    )
    db.commit()

    with pytest.raises(HTTPException) as exc:
        svc.close(db, session, seeded.agent, "resolved")
    assert exc.value.status_code == 400

    svc.close(db, session, seeded.agent, "resolved", "已和顾客确认退款方案")
    assert session.handling_mode == "closed"
    assert session.state["close_conclusion"] == "已和顾客确认退款方案"


def test_guard_allows_repeat_when_customer_asks():
    ledger = {
        "known_slots": {"order_no": "8821"},
        "pending_question": {"question": "您几位一起去？"},
    }

    blocked = validate_reply("您把订单号发我一下", {}, ledger=ledger)
    assert blocked.ok is False
    assert any(reason.startswith("repetition") for reason in blocked.hard)

    allowed = validate_reply(
        "您把订单号发我一下，我再帮您核对。",
        {},
        ledger=ledger,
        allow_repeat=True,
    )
    assert allowed.ok is True
