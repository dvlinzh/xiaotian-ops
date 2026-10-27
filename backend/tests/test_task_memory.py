from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.agent.graph import run_chat
from app.models import (
    AgentTrace,
    ConversationMessage,
    ConversationSummary,
    ConversationTask,
    Order,
    Ticket,
)
from app.services import summaries

pytestmark = pytest.mark.usefixtures("deterministic_replies")


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)


def _add_order(db, seeded, order_no: str, phone: str) -> Order:
    order = Order(
        order_no=order_no,
        product_id=seeded.zoo.id,
        customer_name="张女士",
        customer_phone=phone,
        travel_time=datetime.utcnow().replace(microsecond=0) + timedelta(days=3),
        paid_amount=100.0,
    )
    db.add(order)
    db.commit()
    return order


def test_plan_creates_and_reuses_refund_task(db, seeded, no_model):
    first = run_chat(db, None, "明天去不了了，能退吗")
    assert first["scenario"] == "A4"
    task = db.get(ConversationTask, first["task_id"])
    assert task is not None and task.scenario == "A4"

    second = run_chat(db, first["session_id"], "13800008821，订单 8821")
    assert second["task_id"] == first["task_id"]
    db.refresh(task)
    assert "8821" in task.slots["order_nos"]


def test_multi_order_same_phone_creates_two_tickets(db, seeded, no_model):
    _add_order(db, seeded, "9914", seeded.order_full.customer_phone)
    first = run_chat(db, None, "明天去不了了，能退吗")
    sid = first["session_id"]

    second = run_chat(db, sid, "13800008821，订单 8821")
    assert "还有其他订单" in second["reply"]

    third = run_chat(db, sid, "还有 9914 也要退")
    assert "一共 2 单" in third["reply"]
    assert "9914" in third["reply"]

    fourth = run_chat(db, sid, "确认退款")
    assert len(fourth["ticket_ids"]) == 2
    tickets = db.query(Ticket).filter(Ticket.session_id == sid).all()
    assert len(tickets) == 2
    task = db.get(ConversationTask, fourth["task_id"])
    assert task is not None
    assert all(ticket.task_id == task.id for ticket in tickets)
    assert {ticket.order.order_no for ticket in tickets} == {"8821", "9914"}
    assert task.status == "waiting"


def test_multi_order_different_phone_keeps_each_phone(db, seeded, no_model):
    _add_order(db, seeded, "9914", "13900009914")
    first = run_chat(db, None, "明天去不了了，能退吗")
    sid = first["session_id"]
    run_chat(db, sid, "13800008821，订单 8821")
    third = run_chat(db, sid, "还有 9914，手机 13900009914")
    assert "一共 2 单" in third["reply"]

    task = db.get(ConversationTask, third["task_id"])
    assert task is not None
    phones = {item["order_no"]: item["phone"] for item in task.slots["orders"]}
    assert phones["8821"] == "13800008821"
    assert phones["9914"] == "13900009914"

    fourth = run_chat(db, sid, "确认退款")
    assert len(fourth["ticket_ids"]) == 2


def test_trace_written_per_ai_turn(db, seeded, no_model):
    result = run_chat(db, None, "你好")
    traces = db.query(AgentTrace).filter(AgentTrace.session_id == result["session_id"]).all()
    assert len(traces) == 1
    assert traces[0].message_id == result["message_id"]
    assert traces[0].reply == result["reply"]
    assert traces[0].prompt_version


def test_summaries_write_after_eleven_and_update_every_five(db, seeded):
    sid = "S-summary"
    for index in range(10):
        db.add(
            ConversationMessage(
                session_id=sid,
                role="user" if index % 2 == 0 else "bot",
                content=f"消息 {index}",
            )
        )
    db.commit()
    summaries.maybe_update_summaries(db, sid)
    assert db.query(ConversationSummary).filter(ConversationSummary.session_id == sid).count() == 0

    db.add(ConversationMessage(session_id=sid, role="user", content="第 11 条"))
    db.commit()
    summaries.maybe_update_summaries(db, sid)
    summary = (
        db.query(ConversationSummary)
        .filter(ConversationSummary.session_id == sid, ConversationSummary.scope == "session")
        .one()
    )
    first_end = summary.message_id_end
    assert summary.message_id_start < first_end

    for index in range(5):
        db.add(ConversationMessage(session_id=sid, role="user", content=f"追加 {index}"))
    db.commit()
    summaries.maybe_update_summaries(db, sid)
    db.refresh(summary)
    assert summary.message_id_end > first_end


def test_plan_queues_presale_behind_active_refund(db, seeded, no_model):
    first = run_chat(db, None, "明天去不了了，能退吗")
    refund_task = db.get(ConversationTask, first["task_id"])
    assert refund_task is not None

    second = run_chat(db, first["session_id"], "周末带孩子去哪")
    presale = db.get(ConversationTask, second["task_id"])
    assert presale is not None and presale.scenario == "P2"
    assert second["active_task_id"] == refund_task.id
    db.refresh(refund_task)
    db.refresh(presale)
    assert refund_task.status == "active"
    assert presale.status == "queued"
