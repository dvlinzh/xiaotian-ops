from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..agent.tools import build_ticket_content, get_order, get_refund_rule
from ..db import get_db
from ..models import Ticket, User
from ..schemas import (
    EventOut,
    ManualTicketRequest,
    SupplementOut,
    TicketActionRequest,
    TicketOut,
)
from ..security import require_roles
from ..services import conversations as conversation_service
from ..services.evidence import EvidenceError, find_evidence, resolve_evidence_path
from ..services.rules import quote_refund
from ..services.tickets import OPEN_STATUSES, create_ticket, list_tickets, transition_ticket

router = APIRouter(prefix="/api/tickets", tags=["tickets"])
logger = logging.getLogger(__name__)


def ticket_to_out(ticket: Ticket, conversation_id: str | None = None) -> TicketOut:
    order = ticket.order
    conversation_id = conversation_id or ticket.session_id
    now = datetime.utcnow()
    overdue = False
    if ticket.status in OPEN_STATUSES:
        if ticket.first_response_due_at and ticket.first_responded_at is None:
            overdue = overdue or now > ticket.first_response_due_at
        if ticket.resolve_due_at:
            overdue = overdue or now > ticket.resolve_due_at
    return TicketOut(
        id=ticket.id,
        ticket_no=ticket.ticket_no,
        status=ticket.status,
        priority=ticket.priority,
        session_id=ticket.session_id,
        intent=ticket.intent,
        source=ticket.source,
        order_no=order.order_no,
        product_name=order.product.name,
        customer_name=order.customer_name,
        customer_phone=order.customer_phone,
        travel_time=order.travel_time,
        paid_amount=order.paid_amount,
        refundable_amount=ticket.refundable_amount,
        rule_id=ticket.rule_id,
        rule_version=ticket.rule_version,
        rule_source=ticket.rule_source,
        rule_evidence_required=ticket.rule_evidence_required,
        rule_evidence_types=ticket.rule_evidence_types or [],
        rule_refund_window_hours=ticket.rule_refund_window_hours,
        rule_fee_rate=ticket.rule_fee_rate,
        policy_text=ticket.policy_text,
        verification=ticket.verification or {},
        verified_at=ticket.verified_at,
        snapshot_ref=ticket.snapshot_ref,
        blocked=ticket.blocked,
        blocked_reasons=ticket.blocked_reasons or [],
        judge_status=ticket.judge_status,
        uncertainty_flags=ticket.uncertainty_flags or [],
        confidence=ticket.confidence,
        model_version=ticket.model_version,
        customer_request=ticket.customer_request,
        normalized_request=ticket.normalized_request,
        reason_category=ticket.reason_category,
        summary=ticket.summary,
        key_facts=ticket.key_facts or [],
        evidence_status=ticket.evidence_status,
        evidence_items=ticket.evidence_items or [],
        evidence_notes=ticket.evidence_notes,
        handoff_summary=ticket.handoff_summary,
        decision=ticket.decision,
        decision_reason=ticket.decision_reason,
        refund_amount=ticket.refund_amount,
        execution_status=ticket.execution_status,
        execution_ref=ticket.execution_ref,
        assignee_name=ticket.assignee.name if ticket.assignee else None,
        assigned_at=ticket.assigned_at,
        first_response_due_at=ticket.first_response_due_at,
        resolve_due_at=ticket.resolve_due_at,
        first_responded_at=ticket.first_responded_at,
        overdue=overdue,
        conversation_id=conversation_id,
        full_context_link=f"/workbench?session_id={conversation_id}" if conversation_id else None,
        closed_at=ticket.closed_at,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        events=[EventOut.model_validate(event) for event in ticket.events],
        supplements=[SupplementOut.model_validate(item) for item in ticket.supplements],
    )


def _ticket_conversation_id(
    db: Session, ticket: Ticket, session_id: str | None
) -> str | None:
    if session_id is None:
        return ticket.session_id
    linked = conversation_service.tickets_for_session(db, session_id)
    if not any(item.id == ticket.id for item in linked):
        raise HTTPException(status_code=404, detail="工单不属于当前会话")
    return session_id


@router.get("", response_model=list[TicketOut])
def get_tickets(
    status: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    return [ticket_to_out(ticket) for ticket in list_tickets(db, status)]


@router.post("/manual", response_model=TicketOut)
def create_manual_ticket(
    payload: ManualTicketRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """bot 故障或电话咨询时，人工手动建单（创建者为 human，session 可为空）。"""
    order = get_order(db, payload.order_no.strip(), payload.phone.strip())
    if order is None:
        raise HTTPException(status_code=404, detail="没查到该手机号与订单号对应的订单")
    rule = get_refund_rule(db, order.product_id)
    quote = quote_refund(order, rule) if rule else None
    normalized = f"人工建单：订单 {order.order_no}"
    summary, facts, handoff_summary = build_ticket_content(
        order, quote, payload.reason_category, payload.request, normalized, "none"
    )
    ticket = create_ticket(
        db,
        order,
        rule,
        quote,
        payload.request,
        normalized,
        payload.reason_category,
        session_id=None,
        created_by="human",
        summary=summary,
        key_facts=facts,
        status="new",
        intent="refund",
        handoff_summary=handoff_summary,
    )
    db.commit()
    db.refresh(ticket)
    return ticket_to_out(ticket)


@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(
    ticket_id: int,
    session_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    conversation_id = _ticket_conversation_id(db, ticket, session_id)
    return ticket_to_out(ticket, conversation_id)


@router.get("/{ticket_id}/evidence/{file_id}")
def download_evidence(
    ticket_id: int,
    file_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """材料下载需要客服/主管登录；不暴露公开静态目录（ADR-007）。"""
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    item = find_evidence(ticket, file_id)
    if item is None:
        raise HTTPException(status_code=404, detail="材料不存在")
    try:
        path = resolve_evidence_path(item["storage_ref"])
    except EvidenceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not path.exists():
        raise HTTPException(status_code=404, detail="材料文件已丢失")
    return FileResponse(
        path,
        media_type=item.get("mime", "application/octet-stream"),
        filename=item.get("file_name", file_id),
    )


@router.post("/{ticket_id}/actions", response_model=TicketOut)
def act_on_ticket(
    ticket_id: int,
    payload: TicketActionRequest,
    session_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    conversation_id = _ticket_conversation_id(db, ticket, session_id)
    try:
        transition_ticket(
            db,
            ticket,
            payload.action,
            user,
            note=payload.note,
            refund_amount=payload.refund_amount,
            close_reason=payload.close_reason,
            rule_confirmed=payload.rule_confirmed,
        )
        db.commit()
        db.refresh(ticket)
        return ticket_to_out(ticket, conversation_id)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("ticket action failed for ticket %s", ticket_id)
        raise HTTPException(status_code=500, detail="工单操作失败，请稍后再试") from exc
