from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import Order, RefundRule, Ticket, User
from ..services.tickets import (
    add_event,
    create_ticket,
    find_open_ticket,
    transition_ticket,
)
from .tools import build_ticket_content, handoff


def get_supervisor(db: Session) -> User | None:
    return db.query(User).filter(User.role == "supervisor").first()


def maybe_judge(db: Session, ticket: Ticket) -> None:
    """Jev 判断模型默认关闭；启用时只写 judge_status，不影响 blocked 与批准门禁。"""
    try:
        from .judge import judge_enabled, judge_summary

        if judge_enabled():
            judge_summary(db, ticket)
    except Exception:  # noqa: BLE001 - judge 故障不阻断工单
        ticket.judge_status = "judge_unavailable"


def create_handoff_ticket(
    db: Session,
    order: Order,
    request: str,
    normalized: str,
    reason: str,
    session_id: str,
    note: str,
    *,
    intent: str = "complaint",
    task_id: int | None = None,
) -> Ticket:
    ticket = handoff(
        db, order, request, normalized, reason, session_id, note, intent=intent, task_id=task_id
    )
    supervisor = get_supervisor(db)
    if ticket.assignee_id is None and supervisor is not None:
        ticket.assignee_id = supervisor.id
        ticket.assigned_at = datetime.utcnow()
        add_event(
            db, ticket, None, "assign", ticket.status, ticket.status, f"转主管：{supervisor.name}"
        )
    maybe_judge(db, ticket)
    return ticket


def create_refund_ticket(
    db: Session,
    order: Order,
    rule: RefundRule,
    quote,
    request: str,
    normalized: str,
    reason: str,
    session_id: str,
    status: str,
    evidence_status: str,
    note: str = "",
    task_id: int | None = None,
) -> Ticket:
    summary, facts, handoff_summary = build_ticket_content(
        order, quote, reason, request, normalized, evidence_status, note
    )
    existing = find_open_ticket(db, order.id)
    # bot 建单统一 new 起步，再经状态机到目标状态（缺口 #9）。
    ticket = create_ticket(
        db,
        order,
        rule,
        quote,
        request,
        normalized,
        reason,
        session_id=session_id,
        summary=summary,
        key_facts=facts,
        evidence_status=evidence_status,
        status="new",
        intent="refund",
        handoff_summary=handoff_summary,
        task_id=task_id,
    )
    if existing is not None:
        # 同一订单已有未结工单：create_ticket 已写入补充条目，不再执行只允许从 new 出发的 bot 转换。
        return ticket
    if status == "evidence_needed":
        transition_ticket(db, ticket, "bot_request_evidence", None)
    elif status == "escalated":
        transition_ticket(db, ticket, "bot_escalate", None)
    maybe_judge(db, ticket)
    return ticket
