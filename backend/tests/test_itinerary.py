from __future__ import annotations

import json

import pytest

from app.agent.graph import run_chat
from app.agent.guard import validate_reply
from app.agent.scenarios.registry import card_for
from app.agent.scenarios.slots import extract_travel_slots
from app.agent.text import is_repeat_request
from app.config import settings
from app.services import products as product_service

pytestmark = pytest.mark.usefixtures("deterministic_replies")


def _fake_itinerary():
    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            text = messages[-1]["content"]
            travel: dict = {}
            if "深圳" in text:
                travel["city"] = "深圳"
            if "2个人" in text or "两个人" in text or "10个人" in text:
                travel["people"] = 10 if "10个人" in text else 2
            if "两天" in text:
                travel["duration"] = 2
            if "300" in text:
                travel["budget"] = 300
            if "户外" in text:
                travel["weather_pref"] = "户外"
            if "随便" in text:
                travel["preference"] = "随便"
            return json.dumps(
                {"intent": "other", "slot_updates": {"travel": travel}},
                ensure_ascii=False,
            )
        return "好的，我帮您看看。"

    return fake


def test_itinerary_card_is_implemented():
    card = card_for("P3")

    assert card is not None
    assert card.status == "implemented"
    assert set(card.required_slots) >= {
        "city",
        "people",
        "duration",
        "budget",
        "weather_pref",
        "preference",
    }


def test_itinerary_asks_people_and_budget_first(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_itinerary()
    )

    result = run_chat(db, None, "深圳两天怎么安排")

    assert result["scenario"] == "P3"
    assert "几个人" in result["reply"] or "几位" in result["reply"]
    assert "预算" in result["reply"]
    assert result["handoff"] is False
    assert "行程规划我这边暂时做不了" not in result["reply"]


def test_itinerary_asks_preference_after_budget(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_itinerary()
    )
    first = run_chat(db, None, "深圳两天怎么安排")

    second = run_chat(db, first["session_id"], "2个人，预算300，想户外")

    assert second["scenario"] == "P3"
    assert "想法" in second["reply"] or "想逛" in second["reply"] or "偏好" in second["reply"]
    assert second["handoff"] is False


def test_itinerary_outputs_candidates_with_links(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_itinerary()
    )
    first = run_chat(db, None, "深圳两天怎么安排")
    run_chat(db, first["session_id"], "2个人，预算300，想户外")

    result = run_chat(db, first["session_id"], "随便")

    assert result["scenario"] == "P3"
    assert "/product/" in result["reply"]
    assert result["handoff"] is False
    assert "行程规划我这边暂时做不了" not in result["reply"]


def test_itinerary_team_custom_hands_off(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_itinerary()
    )

    result = run_chat(db, None, "10个人团建怎么安排")

    assert result["scenario"] == "P3"
    assert result["handoff"] is True
    assert result["handoff_reason"]


def test_guard_allows_only_known_product_links():
    facts = {"products": [{"id": 1, "name": "市动物园成人票", "url": "/product/1"}]}

    assert validate_reply("可以看这个 /product/1 的余位。", facts).ok

    fabricated = validate_reply("可以看这个 /product/999 的余位。", facts)
    assert fabricated.ok is False
    assert any(
        reason.startswith("fabricated_product_link") for reason in fabricated.hard
    )

    external = validate_reply("可以看这个 https://example.com/x 的余位。", facts)
    assert external.ok is False
    assert "external_url" in external.hard


def test_product_detail_api(client, seeded):
    response = client.get(f"/api/products/{seeded.zoo.id}")

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["name"] == "市动物园成人票"
    assert data["available_dates"]
    assert data["available_dates"][0]["remaining"] >= 1


def test_product_detail_api_404(client):
    response = client.get("/api/products/99999")

    assert response.status_code == 404


def test_recommend_products_respects_budget(db, seeded):
    results = product_service.recommend_products(db, budget=100, limit=3)

    assert results
    assert all(product.price <= 100 for product in results)


def test_itinerary_repeat_acknowledges_confirmed(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_itinerary()
    )
    first = run_chat(db, None, "深圳两天怎么安排")

    second = run_chat(db, first["session_id"], "不是说过了吗，深圳两天")

    assert second["scenario"] == "P3"
    assert "记着呢" in second["reply"]


def test_extract_travel_slots_uses_duration():
    travel = extract_travel_slots("深圳两天怎么安排")

    assert travel["duration"] == 2
    assert "days" not in travel


def test_itinerary_asks_city_when_missing(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_itinerary()
    )

    result = run_chat(db, None, "两天怎么安排，2个人")

    assert result["scenario"] == "P3"
    assert "哪个城市" in result["reply"]


def test_repeat_request_detection():
    assert is_repeat_request("你刚说多少钱") is True
    assert is_repeat_request("不是说过了吗") is True
    assert is_repeat_request("大概几个人") is False


def test_guard_allows_recap_with_confirmed_budget():
    ledger = {"confirmed_facts": {"budget": 300}}

    recap = validate_reply("按您人均 300 的预算，给您找了几个候选。", {}, ledger=ledger)
    assert recap.ok is True

    asking = validate_reply("您预算大概多少？", {}, ledger=ledger)
    assert asking.ok is False


def test_itinerary_model_failure_asks_missing_before_plan(db, seeded, monkeypatch):
    monkeypatch.setattr(settings, "reply_policy_v2", True)
    base = _fake_itinerary()

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system or "对话理解器" in system:
            return base(db, messages, temperature, response_format)
        return ""

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)

    first = run_chat(db, None, "深圳两天怎么安排")
    second = run_chat(db, first["session_id"], "2个人，预算300，想户外")

    assert second["scenario"] == "P3"
    assert "/product/" not in second["reply"]
    assert "想逛" in second["reply"] or "想法" in second["reply"]


def test_itinerary_model_failure_uses_plan_fallback(db, seeded, monkeypatch):
    monkeypatch.setattr(settings, "reply_policy_v2", True)
    base = _fake_itinerary()

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system or "对话理解器" in system:
            return base(db, messages, temperature, response_format)
        return ""

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)

    first = run_chat(db, None, "深圳两天怎么安排")
    run_chat(db, first["session_id"], "2个人，预算300，想户外")
    result = run_chat(db, first["session_id"], "随便")

    assert result["scenario"] == "P3"
    assert "/product/" in result["reply"]
    assert result["handoff"] is False
