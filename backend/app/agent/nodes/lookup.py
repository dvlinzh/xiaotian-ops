from __future__ import annotations

from sqlalchemy.orm import Session

from ...models import ConversationTask
from ..scenarios.base import ScenarioTurn
from ..scenarios.registry import card_for
from ..state import ChatState


def _scenario_for_state(state: ChatState) -> str | None:
    scenario = state.get("scenario")
    if scenario:
        return scenario
    # 直接调用节点（测试/工具）时没有 plan 的场景，退款按 A4 处理，保持旧行为。
    if state.get("intent") == "refund":
        return "A4"
    return None


def _overlay_state(state: ChatState, context: dict) -> dict:
    slots = dict(context.get("slots") or {})
    return {
        "session_id": state["session_id"],
        "message": state.get("message", ""),
        "history": state.get("history") or [],
        "session_state": {
            "slots": slots,
            "pending_question": context.get("pending_question") or {},
        },
        "scenario": context.get("scenario"),
        "task_id": context.get("task_id"),
        "phone": slots.get("phone"),
        "previous_travel": dict(context.get("previous_travel") or {}),
        "slot_updates": state.get("slot_updates") or {},
    }


def _run_lookup(state: ChatState, db: Session, card, task) -> ChatState:
    session_state = state.get("session_state") or {}
    turn = ScenarioTurn(
        db=db,
        state=state,
        task=task,
        session_state=session_state,
        slots=dict(session_state.get("slots") or {}),
        message=state.get("message", ""),
    )
    card.lookup(turn)
    return state


def lookup_node(state: ChatState, db: Session) -> ChatState:
    if state.get("blocked") or state.get("screening_stop"):
        return state
    if state.get("mode") == "awaiting_evidence":
        return state

    contexts = state.get("task_contexts") or []
    if not contexts:
        card = card_for(_scenario_for_state(state))
        if card is None or card.lookup is None:
            return state
        task_id = state.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        return _run_lookup(state, db, card, task)

    for index, context in enumerate(contexts):
        card = card_for(context.get("scenario"))
        if card is None or card.lookup is None:
            continue
        task_id = context.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        target = state if index == 0 else _overlay_state(state, context)
        _run_lookup(target, db, card, task)
        context["missing"] = list(target.get("missing") or [])
        context["lookup_error"] = target.get("lookup_error")
        context["facts"] = {
            key: target.get(key)
            for key in ("order_id", "rule_id", "quote", "card_facts")
            if target.get(key) is not None
        }
    return state
