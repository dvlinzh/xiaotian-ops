from __future__ import annotations

from sqlalchemy.orm import Session

from ...models import ConversationTask
from .. import persona
from ..scenarios.base import ScenarioTurn
from ..scenarios.registry import card_for
from ..state import ChatState


def _primary_context(state: ChatState) -> None:
    contexts = state.get("task_contexts") or []
    if not contexts:
        return
    primary = contexts[0]
    primary["reply"] = state.get("reply") or ""
    primary["mode"] = state.get("mode")
    ticket_ids: list[int] = []
    if state.get("ticket_ids"):
        ticket_ids = list(state["ticket_ids"])
    elif state.get("ticket_id"):
        ticket_ids = [state["ticket_id"]]
    primary["ticket_ids"] = ticket_ids
    primary["blocked"] = bool(state.get("blocked"))


def _overlay(state: ChatState, context: dict) -> dict:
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
        "primary_task_id": state.get("primary_task_id"),
        "phone": slots.get("phone"),
        "reason": state.get("reason"),
        "previous_travel": dict(context.get("previous_travel") or {}),
        "slot_updates": state.get("slot_updates") or {},
        "missing": list(context.get("missing") or []),
        "lookup_error": context.get("lookup_error"),
    }
    for key, value in (context.get("facts") or {}).items():
        if value is not None:
            overlay[key] = value
    return overlay


def secondary_node(state: ChatState, db: Session) -> ChatState:
    """处理本轮选中的次任务：独立查询结果与回复，不覆盖主任务状态。"""
    if state.get("blocked") or state.get("screening_stop"):
        return state

    contexts = state.get("task_contexts") or []
    _primary_context(state)
    if state.get("handoff"):
        # 主任务已转人工：会话级停发，次任务留给后续恢复。
        return state

    replies: list[str] = []
    for context in contexts[1:]:
        if context.get("reply") or context.get("ticket_ids"):
            # 覆盖核对回任务循环时，已处理的次任务不重复执行。
            if context.get("reply"):
                replies.append(context["reply"])
            continue
        card = card_for(context.get("scenario"))
        if card is None or card.resolve is None:
            continue
        task_id = context.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        overlay = _overlay(state, context)
        card.resolve(
            ScenarioTurn(
                db=db,
                state=overlay,
                task=task,
                session_state=overlay["session_state"],
                slots=dict(context.get("slots") or {}),
                message=overlay["message"],
            )
        )
        context["reply"] = overlay.get("reply") or ""
        context["mode"] = overlay.get("mode")
        ticket_ids = []
        if overlay.get("ticket_ids"):
            ticket_ids = list(overlay["ticket_ids"])
        elif overlay.get("ticket_id"):
            ticket_ids = [overlay["ticket_id"]]
        context["ticket_ids"] = ticket_ids
        if overlay.get("handoff"):
            state["handoff"] = True
            state["handoff_reason"] = overlay.get("handoff_reason") or state.get(
                "handoff_reason"
            )
        if context["reply"]:
            replies.append(context["reply"])
    if replies:
        state["secondary_replies"] = [persona.secondary(reply) for reply in replies]
    return state
