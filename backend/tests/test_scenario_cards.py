from __future__ import annotations

import pytest

from app.agent.graph import run_chat
from app.agent.nodes.coverage import SAFETY_REPLY, coverage_node
from app.agent.scenarios import questions
from app.agent.scenarios.base import ScenarioCard
from app.agent.scenarios.registry import card_for, scenarios
from app.models import ConversationTask, Ticket

pytestmark = pytest.mark.usefixtures("deterministic_replies")


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)


def test_registry_covers_first_wave_cards():
    assert all(
        card_for(card_id) is not None
        for card_id in ("A1", "A2", "A4", "A5", "A7", "P2", "P3")
    )
    assert isinstance(card_for("A4"), ScenarioCard)
    assert card_for("A4").lookup is not None
    assert card_for("A4").verify is not None
    assert card_for("P3").status == "implemented"
    assert card_for("P3").lookup is not None
    assert card_for("P3").verify is not None
    assert card_for("unknown") is None
    assert {card.id for card in scenarios()} >= {"A4", "P2", "P3"}


def test_pending_question_ask_cap_and_clear(db):
    task = ConversationTask(session_id="S-unit", scenario="P2", slots={})
    db.add(task)
    db.flush()

    first = questions.ask(
        task,
        scenario="P2",
        slots=["people"],
        missing=["people"],
        question="您大概几个人一起去？",
        answer_type="people",
    )
    assert first["ask_count"] == 1
    assert task.pending_question["slots"] == ["people"]

    second = questions.ask(
        task,
        scenario="P2",
        slots=["people"],
        missing=["people"],
        question="您大概几个人一起去？",
        answer_type="people",
    )
    assert second["ask_count"] == 2
    assert questions.asked_twice(task.pending_question, ["people"]) is True
    assert questions.asked_twice(task.pending_question, ["city"]) is False

    questions.clear(task)
    assert task.pending_question == {}


def test_pending_question_survives_while_task_is_queued(db, seeded, no_model):
    first = run_chat(db, None, "明天去不了了，能退吗")
    second = run_chat(db, first["session_id"], "周末带孩子去哪")
    presale = db.get(ConversationTask, second["task_id"])
    assert presale.status == "queued"
    assert presale.pending_question["scenario"] == "P2"


def test_sync_after_turn_clears_pending_on_done_but_not_queued(db):
    from app.services import tasks as task_service

    done_task = ConversationTask(
        session_id="S-sync-done",
        scenario="P2",
        status="active",
        slots={},
        pending_question={"scenario": "P2", "slots": ["people"], "ask_count": 1},
        stage="collecting",
    )
    db.add(done_task)
    db.flush()
    session_state = {"pending_question": {"slots": ["people"]}}
    task_service.sync_after_turn(
        db, done_task, state={"mode": "done"}, session_state=session_state
    )
    assert done_task.pending_question == {}
    assert "pending_question" not in session_state

    queued_task = ConversationTask(
        session_id="S-sync-queued",
        scenario="P2",
        status="queued",
        slots={},
        pending_question={"scenario": "P2", "slots": ["people"], "ask_count": 1},
        stage="collecting",
    )
    db.add(queued_task)
    db.flush()
    task_service.sync_after_turn(
        db, queued_task, state={"mode": "collecting"}, session_state={}
    )
    assert queued_task.pending_question


def test_presale_stops_after_two_unanswered_asks(db, seeded, no_model):
    first = run_chat(db, None, "深圳有什么好玩的")
    second = run_chat(db, first["session_id"], "嗯嗯")
    task = db.get(ConversationTask, second["task_id"])
    assert task.pending_question["ask_count"] == 2

    third = run_chat(db, first["session_id"], "随便吧")
    task = db.get(ConversationTask, third["task_id"])
    assert "供应商/领导" in third["reply"]
    assert not task.pending_question


def test_query_card_returns_order_status(db, seeded, no_model):
    result = run_chat(db, None, "查订单 13800008821，订单 8821")
    assert result["scenario"] == "A1"
    assert "8821" in result["reply"]
    assert "待出行" in result["reply"]


def test_reschedule_card_collects_missing_order(db, seeded, no_model):
    result = run_chat(db, None, "我想改期")
    assert result["scenario"] == "A5"
    assert "手机号" in result["reply"] and "订单号" in result["reply"]


def test_reschedule_checks_rule_and_availability(db, seeded, no_model):
    result = run_chat(db, None, "13800008821，订单 8821，改到明天")
    assert result["scenario"] == "A5"
    assert "改期规则" in result["reply"]
    assert "余位" in result["reply"]
    assert result["ticket_id"] is None
    task = db.get(ConversationTask, result["task_id"])
    assert task is not None and task.slots.get("date") == "明天"


def test_reschedule_asks_for_target_date(db, seeded, no_model):
    result = run_chat(db, None, "13800008821，订单 8821，想改期")
    assert result["scenario"] == "A5"
    assert "哪天" in result["reply"]
    assert result["ticket_id"] is None


def test_reschedule_missing_availability_transfers_to_human(db, seeded, no_model):
    result = run_chat(db, None, "13800008821，订单 8821，改到 12 月 31 日")
    assert result["scenario"] == "A5"
    assert "供应商/领导" in result["reply"]
    assert result["ticket_id"] is not None
    ticket = db.get(Ticket, result["ticket_id"])
    assert ticket.status == "escalated"


def test_reschedule_repeat_handoff_is_idempotent(db, seeded, no_model):
    first = run_chat(db, None, "13800008821，订单 8821，改到 12 月 31 日")
    second = run_chat(db, None, "13800008821，订单 8821，改到 12 月 31 日")
    assert second["ticket_id"] == first["ticket_id"]
    assert db.get(Ticket, second["ticket_id"]).status == "escalated"


def test_query_answer_stays_in_query_task(db, seeded, no_model):
    first = run_chat(db, None, "我想查订单")
    assert first["scenario"] == "A1"
    second = run_chat(db, first["session_id"], "13800008821")
    assert second["scenario"] == "A1"
    assert "订单号" in second["reply"]


def test_reschedule_date_answer_stays_in_reschedule(db, seeded, no_model):
    first = run_chat(db, None, "13800008821，订单 8821，想改期")
    assert first["scenario"] == "A5"
    second = run_chat(db, first["session_id"], "明天")
    assert second["scenario"] == "A5"
    assert "改期规则" in second["reply"]


def test_coverage_retries_once_then_falls_back():
    state = {"task_id": 7}
    coverage_node(state, None)
    assert state["coverage"]["status"] == "retry"

    coverage_node(state, None)
    assert state["coverage"]["status"] == "missing"
    assert state["reply"] == SAFETY_REPLY


def test_coverage_passes_when_task_has_reply():
    state = {"task_id": 7, "reply": "已处理"}
    coverage_node(state, None)
    assert state["coverage"]["status"] == "covered"
