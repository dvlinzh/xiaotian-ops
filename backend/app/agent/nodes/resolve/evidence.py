from __future__ import annotations

from ....models import Ticket
from ....services.tickets import transition_ticket
from ... import persona
from ...text import mentions_fabrication
from .context import ResolveContext


def handle_evidence(ctx: ResolveContext):
    state = ctx.state
    ticket = ctx.db.get(Ticket, ctx.session_state.get("ticket_id"))
    if not ticket:
        return _missing_ticket(ctx)
    if ticket.evidence_status != "provided" and mentions_fabrication(ctx.message):
        return _escalate_fabrication(ctx, ticket)
    if _has_refusal(ctx.message):
        return _handle_refusal(ctx, ticket)
    if _has_evidence_signal(ctx.message):
        return _handle_evidence_signal(ctx, ticket)
    return _ask_for_evidence(ctx, ticket)


def _has_evidence_signal(message: str) -> bool:
    return any(k in message for k in ("图", "已发", "上传", "就诊", "病历", "凭证", "照片"))


def _has_refusal(message: str) -> bool:
    return any(k in message for k in ("没有", "提供不了", "开不出", "找不到", "算了"))


def _missing_ticket(ctx: ResolveContext):
    state = ctx.state
    state["reply"] = persona.evidence_invalid()
    state["mode"] = "collecting"
    ctx.set_session("collecting")
    return state


def _handle_evidence_signal(ctx: ResolveContext, ticket: Ticket):
    state = ctx.state
    files = [item for item in (ticket.evidence_items or []) if item.get("file_id")]
    if not files:
        # 顾客只在文字里说「发了」但没有真实文件：不伪造材料记录，继续请对方发图。
        state["reply"] = persona.evidence_not_received()
        state["mode"] = "awaiting_evidence"
        state["route"] = "deterministic"
        ctx.set_session(
            "awaiting_evidence",
            ticket_id=ticket.id,
            evidence_asked_once=ctx.session_state.get("evidence_asked_once", False),
        )
        return state
    ticket.evidence_status = "provided"
    if ticket.status == "evidence_needed":
        # 状态机：evidence_needed → in_review（材料补齐），人工后续判断是否升级。
        transition_ticket(ctx.db, ticket, "evidence_provided", None, note="顾客已上传证明材料")
    state["reply"] = persona.evidence_received()
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state


def _handle_refusal(ctx: ResolveContext, ticket: Ticket):
    state = ctx.state
    if not ctx.session_state.get("evidence_asked_once"):
        state["reply"] = persona.evidence_followup()
        state["mode"] = "awaiting_evidence"
        state["route"] = "deterministic"
        ctx.set_session("awaiting_evidence", ticket_id=ticket.id, evidence_asked_once=True)
        return state
    fabrication = mentions_fabrication(ctx.message)
    return _escalate_after_refusal(ctx, ticket, fabrication)


def _escalate_fabrication(ctx: ResolveContext, ticket: Ticket):
    return _escalate_after_refusal(ctx, ticket, True)


def _escalate_after_refusal(ctx: ResolveContext, ticket: Ticket, fabrication: bool):
    state = ctx.state
    ticket.evidence_status = (
        "suspected_fabrication" if fabrication else "asked_once_not_provided"
    )
    transition_ticket(
        ctx.db,
        ticket,
        "escalate",
        None,
        note="疑似编造材料，停止追问，转主管判断"
        if fabrication
        else "追问一次仍未提供材料，停止追问，转主管判断",
    )
    state["reply"] = persona.handoff_fabrication()
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state


def _ask_for_evidence(ctx: ResolveContext, ticket: Ticket):
    state = ctx.state
    state["reply"] = persona.evidence_ask()
    state["mode"] = "awaiting_evidence"
    state["route"] = "deterministic"
    ctx.set_session(
        "awaiting_evidence",
        ticket_id=ticket.id,
        evidence_asked_once=ctx.session_state.get("evidence_asked_once", False),
    )
    return state
