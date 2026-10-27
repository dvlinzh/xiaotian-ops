"""P3 行程卡：确认六项需求，输出候选、产品链接与一天时间轴。"""

from __future__ import annotations

from ...services import products as product_service
from ...services import weather as weather_service
from .. import persona
from . import questions
from .base import ScenarioCard, ScenarioTurn, set_session

SLOT_ORDER = ("city", "people", "duration", "budget", "weather_pref", "preference")
TEAM_HINTS = ("团建", "定制", "包车", "包场", "团队")
REPEAT_HINTS = ("不是说过了", "说过了", "刚说了", "已经说了", "刚才说了")
TEAM_PEOPLE_THRESHOLD = 10


def _travel(turn: ScenarioTurn) -> dict:
    slots = turn.task_slots
    travel = slots.get("travel")
    data = dict(travel) if isinstance(travel, dict) else {}
    if "duration" not in data and data.get("days"):
        data["duration"] = data["days"]
    return data


def _missing(travel: dict) -> list[str]:
    return [slot for slot in SLOT_ORDER if not travel.get(slot)]


def _team_custom(message: str, travel: dict) -> bool:
    if int(travel.get("people") or 0) >= TEAM_PEOPLE_THRESHOLD:
        return True
    text = message or ""
    return any(hint in text for hint in TEAM_HINTS)


def lookup(turn: ScenarioTurn) -> None:
    travel = _travel(turn)
    if not travel.get("city") or not travel.get("people"):
        return
    preference = travel.get("preference")
    preferences = (
        [str(preference)]
        if preference and str(preference) not in ("随便", "都行", "你看着安排")
        else []
    )
    companions = travel.get("companions")
    results = product_service.recommend_products(
        turn.db,
        companions=[str(companions)] if companions else [],
        preferences=preferences,
        budget=travel.get("budget"),
        limit=3,
    )
    turn.state["card_facts"] = {
        "products": [product_service.serialize(product) for product in results],
        "travel": dict(travel),
        "weather": weather_service.lookup_weather(travel.get("date")),
    }


def verify(turn: ScenarioTurn) -> None:
    facts = dict(turn.state.get("card_facts") or {})
    if "products" not in facts:
        return
    facts["products_available"] = all(item.get("id") for item in facts["products"])
    turn.state["card_facts"] = facts


def resolve(turn: ScenarioTurn) -> None:
    state = turn.state
    task = turn.task
    travel = _travel(turn)

    if _team_custom(turn.message, travel):
        state["reply"] = persona.handoff_pending()
        state["mode"] = "done"
        state["route"] = "deterministic"
        state["handoff"] = True
        state["handoff_reason"] = "团队定制需求，转供应商/领导"
        questions.clear(task)
        session = set_session(turn, "done")
        questions.sync_session(session, task)
        return

    missing = _missing(travel)
    if missing:
        pending = questions.pending_for(task)
        if questions.asked_twice(pending, missing):
            state["reply"] = persona.handoff_pending()
            state["mode"] = "done"
            state["route"] = "deterministic"
            state["handoff"] = True
            state["handoff_reason"] = "行程信息两次未补齐"
            questions.clear(task)
            session = set_session(turn, "done")
            questions.sync_session(session, task)
            return
        question = persona.itinerary_question(missing)
        if any(hint in (turn.message or "") for hint in REPEAT_HINTS):
            question = persona.itinerary_ack(travel) + question
        state["reply"] = question
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        if task is not None:
            questions.ask(
                task,
                scenario="P3",
                slots=missing,
                missing=missing,
                question=question,
                answer_type="itinerary",
            )
        session = set_session(turn, "collecting")
        questions.sync_session(session, task)
        return

    products = (state.get("card_facts") or {}).get("products") or []
    if not products:
        state["reply"] = persona.presale_handoff()
        state["mode"] = "done"
        state["route"] = "deterministic"
        state["handoff"] = True
        state["handoff_reason"] = "行程暂无匹配产品，转供应商/领导"
        questions.clear(task)
        session = set_session(turn, "done")
        questions.sync_session(session, task)
        return
    state["reply"] = persona.itinerary_plan(travel, products)
    state["mode"] = "done"
    state["route"] = "deterministic"
    questions.clear(task)
    session = set_session(turn, "done")
    questions.sync_session(session, task)


CARD = ScenarioCard(
    id="P3",
    name="行程",
    triggers=("行程", "路线", "规划", "怎么安排", "几天", "团建", "定制"),
    required_slots=(
        "city",
        "people",
        "duration",
        "budget",
        "weather_pref",
        "preference",
    ),
    optional_slots=("companions", "date"),
    lookup=lookup,
    verify=verify,
    resolve=resolve,
    handoff_rules=("团队定制", "两次未补齐信息"),
    status="implemented",
)
