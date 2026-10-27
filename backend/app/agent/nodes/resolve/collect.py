from __future__ import annotations

from ....models import ConversationTask
from ... import persona
from ...scenarios import questions
from .context import ResolveContext


def _record_pending(ctx: ResolveContext, slots: list[str], question: str) -> None:
    task_id = ctx.state.get("task_id")
    task = ctx.db.get(ConversationTask, task_id) if task_id else None
    if task is not None:
        questions.ask(
            task,
            scenario=ctx.state.get("scenario") or "A4",
            slots=slots,
            missing=slots,
            question=question,
            answer_type="refund_slots",
        )
    session = ctx.set_session("collecting")
    questions.sync_session(session, task)


def handle_missing(ctx: ResolveContext):
    state = ctx.state
    question = persona.ask_contact(list(state.get("missing") or []))
    state["reply"] = question
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    _record_pending(ctx, list(state.get("missing") or []), question)
    return state


def handle_not_found(ctx: ResolveContext):
    state = ctx.state
    question = persona.render("invalid_order", ctx.message)
    state["reply"] = question
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    _record_pending(ctx, ["phone", "order_no"], question)
    return state
