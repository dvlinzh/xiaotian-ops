from __future__ import annotations

import pytest

from app.agent.graph import run_chat
from app.models import ConversationTask

pytestmark = pytest.mark.usefixtures("deterministic_replies")


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)


def _task(db, result) -> ConversationTask:
    task = db.get(ConversationTask, result.get("task_id"))
    assert task is not None
    return task


def test_presale_asks_all_missing_in_one_turn(db, seeded, no_model):
    result = run_chat(db, None, "深圳有什么好玩的")

    for keyword in ("几个人", "哪天", "一天还是两天", "预算", "想逛"):
        assert keyword in result["reply"]


def test_presale_remembers_city_and_people_without_reasking(db, seeded, no_model):
    first = run_chat(db, None, "深圳有什么好玩的")
    assert first["scenario"] == "P2"
    assert first["reply"]
    assert "您在哪个城市" not in first["reply"]
    task = _task(db, first)
    assert task.pending_question
    assert task.pending_question["scenario"] == "P2"

    second = run_chat(db, first["session_id"], "深圳，两个人，情侣约会")
    assert second["scenario"] == "P2"
    assert second["reply"] != first["reply"]
    assert "您在哪个城市" not in second["reply"]
    assert "大概几个人" not in second["reply"]
    assert "哪天" in second["reply"] or "一天还是两天" in second["reply"]
    task = _task(db, second)
    travel = (task.slots or {}).get("travel") or {}
    assert travel.get("city") == "深圳"
    assert travel.get("people") == 2
    assert travel.get("companions") == "情侣"


def test_presale_repeated_answer_is_acknowledged_not_ambiguous(db, seeded, no_model):
    first = run_chat(db, None, "深圳有什么好玩的")
    second = run_chat(db, first["session_id"], "深圳，两个人，情侣约会")
    third = run_chat(db, first["session_id"], "不是说过了吗？深圳，两个人，情侣约会")
    assert third["scenario"] == "P2"
    assert "有什么可以帮到您" not in third["reply"]
    assert "请问需要咨询什么" not in third["reply"]
    assert third["reply"] != second["reply"] or "深圳" in third["reply"]


def test_itinerary_is_its_own_task(db, seeded, no_model):
    result = run_chat(db, None, "深圳两天怎么安排")
    assert result["scenario"] == "P3"
    assert "几个人" in result["reply"] or "预算" in result["reply"]
    assert "行程规划我这边暂时做不了" not in result["reply"]
    task = _task(db, result)
    assert task.scenario == "P3"


def test_pending_question_is_stored_on_the_task(db, seeded, no_model):
    result = run_chat(db, None, "深圳有什么好玩的")
    task = _task(db, result)
    pending = task.pending_question
    assert pending
    assert pending.get("scenario") == "P2"
    assert pending.get("question")
    assert pending.get("ask_count", 0) >= 1
