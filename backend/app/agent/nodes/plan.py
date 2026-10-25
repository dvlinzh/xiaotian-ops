from __future__ import annotations

from sqlalchemy.orm import Session

from ...services import tasks as task_service
from ..scenarios import questions
from ..state import ChatState


def plan_node(state: ChatState, db: Session) -> ChatState:
    """规则排事：读任务账本，选本轮任务；不调模型。"""
    if state.get("blocked") or state.get("screening_stop"):
        return state

    task, active, ordered, selected, priority_hint, previous_travels = (
        task_service.plan_for_turn(db, state["session_id"], state)
    )
    state["ordered_tasks"] = ordered
    state["priority_hint"] = priority_hint
    if active is not None:
        state["active_task_id"] = active.id
    state["task_contexts"] = [
        {
            "task_id": item.id,
            "scenario": item.scenario,
            "slots": dict(item.slots or {}),
            "pending_question": dict(item.pending_question or {}),
            "previous_travel": previous_travels.get(item.id, {}),
            "reply": "",
            "ticket_ids": [],
            "mode": None,
            "missing": [],
            "lookup_error": None,
            "facts": {},
            "blocked": False,
        }
        for item in selected
    ]
    if task is None:
        return state

    state["task_id"] = task.id
    state["primary_task_id"] = task.id
    state["scenario"] = task.scenario
    session_state = dict(state.get("session_state") or {})
    session_state["task_id"] = task.id
    # 合并而不是覆盖：任务槽位优先，会话里已有的槽位保留。
    merged = dict(session_state.get("slots") or {})
    for key, value in (task.slots or {}).items():
        if value in (None, "", [], {}):
            continue
        merged[key] = value
    session_state["slots"] = merged
    questions.sync_session(session_state, task)
    state["session_state"] = session_state
    return state
