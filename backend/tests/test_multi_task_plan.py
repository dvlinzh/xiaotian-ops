from __future__ import annotations

import pytest

from app.agent.graph import run_chat
from app.services.tasks import scenario_candidates, task_for_scenario

pytestmark = pytest.mark.usefixtures("deterministic_replies")


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)


def test_scenario_candidates_orders_by_priority():
    scenarios, switch = scenario_candidates(
        "refund", "订单 8821 能退吗？深圳有什么好玩的，帮我规划两天"
    )
    assert scenarios == ["A4", "P2", "P3"]
    assert switch is None

    scenarios, switch = scenario_candidates(
        "refund", "先看深圳有什么好玩的，退款等会再说"
    )
    assert switch == "P2"
    assert scenarios[:2] == ["P2", "A4"]


def test_two_tasks_same_turn(db, seeded, no_model):
    result = run_chat(db, None, "13800008821，订单 8821 能退吗？另外深圳有什么好玩的")
    hints = result["priority_hint"]
    assert [item["scenario"] for item in hints] == ["A4", "P2"]
    assert result["primary_task_id"] == result["task_id"]
    assert result["scenario"] == "A4"
    assert "128.00" in result["reply"]
    assert "几个人" in result["reply"]

    presale = task_for_scenario(db, result["session_id"], "P2")
    assert presale is not None
    assert presale.status == "queued"
    assert presale.slots["travel"]["city"] == "深圳"


def test_over_limit_third_task_queues(db, seeded, no_model):
    result = run_chat(
        db, None, "13800008821，订单 8821 能退吗？深圳有什么好玩的，帮我规划两天"
    )
    assert [item["scenario"] for item in result["priority_hint"]] == ["A4", "P2"]
    assert result["primary_task_id"] == result["task_id"]

    trip = task_for_scenario(db, result["session_id"], "P3")
    assert trip is not None
    assert trip.status == "queued"
    assert "行程规划" not in result["reply"]


def test_explicit_switch_changes_primary(db, seeded, no_model):
    result = run_chat(db, None, "先看深圳有什么好玩的，退款等会再说")
    assert result["scenario"] == "P2"
    assert [item["scenario"] for item in result["priority_hint"]] == ["P2"]
    assert result["primary_task_id"] == result["task_id"]

    presale = task_for_scenario(db, result["session_id"], "P2")
    refund = task_for_scenario(db, result["session_id"], "A4")
    assert presale is not None and presale.status == "active"
    assert refund is not None and refund.status == "queued"
    assert "几个人" in result["reply"]
    assert "128.00" not in result["reply"]


def test_single_task_path_stays_single(db, seeded, no_model):
    result = run_chat(db, None, "明天去不了了，能退吗")
    assert [item["scenario"] for item in result["priority_hint"]] == ["A4"]
    assert result["primary_task_id"] == result["task_id"]
    assert result["active_task_id"] == result["task_id"]
    assert "手机号" in result["reply"] and "订单号" in result["reply"]
