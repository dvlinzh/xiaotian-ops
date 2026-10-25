from __future__ import annotations

from sqlalchemy.orm import Session

from ...models import ConversationTask
from ..scenarios.base import ScenarioTurn
from ..scenarios.registry import card_for
from ..state import ChatState


def _overlay_state(state: ChatState, context: dict) -> dict:
    slots = dict(context.get("slots") or {})
    overlay = {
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
    for key, value in (context.get("facts") or {}).items():
        if value is not None:
            overlay[key] = value
    return overlay


def _run_verify(state: ChatState, db: Session, card, task) -> ChatState:
    session_state = state.get("session_state") or {}
    turn = ScenarioTurn(
        db=db,
        state=state,
        task=task,
        session_state=session_state,
        slots=dict(session_state.get("slots") or {}),
        message=state.get("message", ""),
    )
    card.verify(turn)
    return state


def verify_node(state: ChatState, db: Session) -> ChatState:
    if state.get("blocked") or state.get("screening_stop"):
        return state

    contexts = state.get("task_contexts") or []
    if not contexts:
        scenario = state.get("scenario")
        if not scenario:
            # 直接调用节点（测试/工具）时没有 plan 的场景；有报价即按 A4 三项核验。
            scenario = "A4" if state.get("quote") else None
        card = card_for(scenario)
        if card is None or card.verify is None:
            return state
        task_id = state.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        return _run_verify(state, db, card, task)

    for index, context in enumerate(contexts):
        card = card_for(context.get("scenario"))
        if card is None or card.verify is None:
            continue
        task_id = context.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        target = state if index == 0 else _overlay_state(state, context)
        _run_verify(target, db, card, task)
        context["facts"] = {
            **(context.get("facts") or {}),
            **{
                key: target.get(key)
                for key in ("verification", "card_facts")
                if target.get(key) is not None
            },
        }
        context["blocked"] = bool(target.get("blocked"))
    return state
