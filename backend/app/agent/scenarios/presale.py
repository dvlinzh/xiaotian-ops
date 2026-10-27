"""P2-lite 售前场景卡：收集城市、人数、日期、同行人，查在售产品并给候选或说明范围。"""

from __future__ import annotations

from ...services import products as product_service
from .. import persona
from . import questions
from .base import ScenarioCard, ScenarioTurn, set_session

REPEAT_HINTS = ("不是说过了", "说过了", "刚说了", "已经说了", "刚才说了")
REQUIRED_ORDER = ("city", "people", "date", "duration", "budget", "preference")
TEAM_HINTS = ("团建", "定制", "包车", "包场", "团队")
TEAM_PEOPLE_THRESHOLD = 10


def _travel(turn: ScenarioTurn) -> dict:
    slots = turn.task_slots
    travel = slots.get("travel")
    return dict(travel) if isinstance(travel, dict) else {}


def _as_list(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if item]
    return [str(value)]


def lookup(turn: ScenarioTurn) -> None:
    travel = _travel(turn)
    if not travel.get("city") or not travel.get("people"):
        return
    results = product_service.recommend_products(
        turn.db,
        companions=_as_list(travel.get("companions")),
        preferences=_as_list(travel.get("preference")),
        budget=travel.get("budget"),
        limit=3,
    )
    turn.state["card_facts"] = {
        "products": [product_service.serialize(product) for product in results],
        "travel": dict(travel),
    }


def verify(turn: ScenarioTurn) -> None:
    facts = dict(turn.state.get("card_facts") or {})
    if "products" not in facts:
        return
    # 只把产品库里确实存在的产品当作在售，不编造价格、评分或余位。
    facts["products_available"] = all(item.get("id") for item in facts["products"])
    turn.state["card_facts"] = facts


def _describe(travel: dict) -> str:
    parts: list[str] = []
    city = travel.get("city")
    if city:
        parts.append(str(city))
    people = travel.get("people")
    if people:
        parts.append("两位" if int(people) == 2 else f"{people}位")
    companions = travel.get("companions")
    if companions:
        parts.append(f"{companions}约会" if companions == "情侣" else str(companions))
    date = travel.get("date")
    if date:
        parts.append(str(date))
    duration = travel.get("duration")
    if duration:
        parts.append(f"玩{duration}天")
    budget = travel.get("budget")
    if budget:
        parts.append(f"人均预算 {budget}")
    return "、".join(parts)


def _ack(travel: dict, repeated: bool) -> str:
    described = _describe(travel)
    if repeated and described:
        return f"您说过了，我记着呢：{described}。"
    if described:
        return f"{described}，"
    return ""


def _missing(travel: dict) -> list[str]:
    return [slot for slot in REQUIRED_ORDER if not travel.get(slot)]


def _question_for(missing: list[str]) -> tuple[str, str]:
    return persona.presale_question(missing), "+".join(missing) or "travel"


def resolve(turn: ScenarioTurn) -> None:
    state = turn.state
    task = turn.task
    travel = _travel(turn)
    if int(travel.get("people") or 0) >= TEAM_PEOPLE_THRESHOLD or any(
        hint in (turn.message or "") for hint in TEAM_HINTS
    ):
        state["reply"] = persona.presale_handoff()
        state["mode"] = "done"
        state["route"] = "deterministic"
        state["handoff"] = True
        state["handoff_reason"] = "团队定制需求，转供应商/领导"
        questions.clear(task)
        session = set_session(turn, "done")
        questions.sync_session(session, task)
        return
    updates = (state.get("slot_updates") or {}).get("travel") or {}
    previous = state.get("previous_travel") or {}
    repeated = any(hint in (turn.message or "") for hint in REPEAT_HINTS) or (
        bool(updates)
        and bool(previous)
        and all(previous.get(key) == value for key, value in updates.items())
    )

    missing = _missing(travel)
    if missing:
        pending = questions.pending_for(task)
        if questions.asked_twice(pending, missing):
            # 同一槽位已经问过两次：停止追问，先登记再交人工。
            state["reply"] = persona.presale_handoff()
            state["mode"] = "done"
            state["route"] = "deterministic"
            state["handoff_reason"] = "售前信息两次未补齐"
            state["handoff"] = True
            questions.clear(task)
            session = set_session(turn, "done")
            questions.sync_session(session, task)
            return
        question, answer_type = _question_for(missing)
        if repeated:
            question = _ack(travel, repeated) + question
        state["reply"] = question
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        if task is not None:
            questions.ask(
                task,
                scenario="P2",
                slots=missing,
                missing=missing,
                question=question,
                answer_type=answer_type,
            )
        session = set_session(turn, "collecting")
        questions.sync_session(session, task)
        return

    products = (state.get("card_facts") or {}).get("products") or []
    acknowledgement = _ack(travel, repeated)
    if products:
        reply = persona.presale_candidates(acknowledgement, products)
    else:
        city = travel.get("city") or "本地"
        reply = persona.presale_scope(acknowledgement, city)
    state["reply"] = reply
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    questions.clear(task)
    session = set_session(turn, "collecting")
    questions.sync_session(session, task)


CARD = ScenarioCard(
    id="P2",
    name="售前",
    triggers=("去哪", "好玩", "推荐", "酒店", "活动", "天气", "周末"),
    required_slots=("city", "people", "date", "duration", "budget", "preference"),
    optional_slots=("companions",),
    lookup=lookup,
    verify=verify,
    resolve=resolve,
    handoff_rules=("团队定制", "顾客明确要人", "两次未补齐信息"),
)
