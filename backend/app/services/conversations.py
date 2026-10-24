"""会话归属、状态、接管与案卷数据（工作台 v1.1）。

约定：
- `handling_mode` 是会话归属状态（ai/waiting_human/human/closed）；
  `ChatSession.state["mode"]` 是 agent 图的流程状态（collecting/…），两者不混用。
- 案卷的 intent / request_summary / progress_summary 由规则与模板生成，不调用模型。
- 普通未结工单跟随会话 owner；escalated/投诉工单保留主管。
"""

from __future__ import annotations

from datetime import datetime, time

from fastapi import HTTPException
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    ChatSession,
    ConversationEvent,
    ConversationMessage,
    Order,
    Ticket,
    User,
)
from .tickets import OPEN_STATUSES, add_event as add_ticket_event

CONVERSATION_CLOSE_REASONS = {
    "resolved",
    "customer_withdrew",
    "duplicate",
    "unreachable",
    "other",
}

INTENT_LABELS = {
    "refund": "退款",
    "reschedule": "改期",
    "invoice": "开票",
    "complaint": "投诉",
    "order_query": "订单查询",
    "inquiry": "咨询",
    "other": "咨询",
}

STATUS_LABELS = {
    "new": "待处理",
    "in_review": "处理中",
    "evidence_needed": "待补材料",
    "escalated": "已升级",
    "refund_pending": "待退款",
    "refunded": "已退款",
    "rejected": "已拒绝",
    "closed": "已关闭",
}

PROGRESS_LABELS = {
    "new": "已建单，等待客服处理",
    "in_review": "客服正在核对",
    "evidence_needed": "等待顾客补充材料",
    "escalated": "已转主管",
    "refund_pending": "已批准，等待退款",
    "refunded": "已退款",
    "rejected": "已拒绝",
    "closed": "工单已关闭",
}

CONVERSATION_AUDIT_ACTIONS = {
    "assign": "conversation_assign",
    "takeover": "conversation_takeover",
    "handback": "conversation_handback",
    "reassign": "conversation_reassign",
    "close": "conversation_close",
    "reopen": "conversation_reopen",
    "message": "conversation_message",
    "handoff": "conversation_handoff",
}


def _now() -> datetime:
    return datetime.utcnow()


def next_conversation_no(db: Session) -> str:
    rows = (
        db.query(ChatSession.conversation_no)
        .filter(ChatSession.conversation_no.like("C-%"))
        .all()
    )
    numbers = [int(no[2:]) for (no,) in rows if no and no[2:].isdigit()]
    return f"C-{max(numbers or [1000]) + 1}"


def add_event(
    db: Session,
    session: ChatSession,
    actor: User | None,
    action: str,
    before: str,
    after: str,
    note: str = "",
) -> ConversationEvent:
    event = ConversationEvent(
        session_id=session.session_id,
        actor_id=actor.id if actor else None,
        action=action,
        before=before,
        after=after,
        note=note,
    )
    db.add(event)
    tickets = (
        db.query(Ticket)
        .filter(Ticket.session_id == session.session_id)
        .order_by(Ticket.id.asc())
        .all()
    )
    for ticket in tickets:
        detail = []
        if before or after:
            detail.append(f"会话状态 {before or '—'} → {after or '—'}")
        if note:
            detail.append(note)
        add_ticket_event(
            db,
            ticket,
            actor,
            CONVERSATION_AUDIT_ACTIONS.get(action, f"conversation_{action}"),
            "",
            "",
            "；".join(detail),
        )
    return event


def create_session(db: Session, session_id: str) -> ChatSession:
    for attempt in range(5):
        session = ChatSession(
            session_id=session_id,
            state={},
            handling_mode="ai",
            conversation_no=next_conversation_no(db),
            last_message_at=_now(),
        )
        savepoint = db.begin_nested()
        try:
            db.add(session)
            db.flush()
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            if attempt == 4:
                raise
            continue
        break
    else:
        raise RuntimeError("unable to allocate conversation number")
    assign_owner(db, session)
    return session


def pick_conversation_agent(db: Session) -> User | None:
    users = db.query(User).filter(User.role == "agent", User.status == "online").all()
    if not users:
        return None

    def load(user: User) -> tuple[int, datetime, int]:
        open_count = (
            db.query(func.count(ChatSession.session_id))
            .filter(
                ChatSession.owner_id == user.id,
                ChatSession.handling_mode != "closed",
            )
            .scalar()
            or 0
        )
        last_assigned = (
            db.query(func.max(ChatSession.assigned_at))
            .filter(ChatSession.owner_id == user.id)
            .scalar()
            or datetime.min
        )
        return int(open_count), last_assigned, user.id

    return min(users, key=load)


def assign_owner(db: Session, session: ChatSession) -> User | None:
    if session.owner_id:
        return db.get(User, session.owner_id)
    target = pick_conversation_agent(db)
    if target is None:
        return None
    session.owner_id = target.id
    session.assigned_at = _now()
    add_event(db, session, None, "assign", "", "ai", f"自动分配给 {target.name}")
    return target


def latest_ticket(db: Session, session_id: str) -> Ticket | None:
    return (
        db.query(Ticket)
        .filter(Ticket.session_id == session_id)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .first()
    )


def latest_open_ticket(db: Session, session_id: str) -> Ticket | None:
    return (
        db.query(Ticket)
        .filter(Ticket.session_id == session_id, Ticket.status.in_(OPEN_STATUSES))
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .first()
    )


def sync_ticket_assignee(db: Session, session: ChatSession, actor: User | None = None) -> None:
    """普通未结工单跟随会话 owner；投诉/升级工单保留主管。"""
    if session.owner_id is None:
        return
    target = db.get(User, session.owner_id)
    tickets = (
        db.query(Ticket)
        .filter(Ticket.session_id == session.session_id, Ticket.status.in_(OPEN_STATUSES))
        .all()
    )
    for ticket in tickets:
        if ticket.intent == "complaint" or ticket.status == "escalated":
            continue
        if ticket.assignee_id == session.owner_id:
            continue
        before = str(ticket.assignee_id or "")
        ticket.assignee_id = session.owner_id
        ticket.assigned_at = _now()
        add_ticket_event(
            db,
            ticket,
            actor,
            "assign",
            before,
            str(session.owner_id),
            f"同步会话 owner：{target.name if target else session.owner_id}",
        )


def mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    if len(phone) <= 7:
        return phone[:1] + "***"
    return f"{phone[:3]}****{phone[-4:]}"


def classify_intent(message: str, ticket_intent: str | None = None) -> str:
    if ticket_intent and ticket_intent != "other":
        return ticket_intent
    text = message or ""
    if any(key in text for key in ("投诉", "生气", "差评", "曝光", "举报")):
        return "complaint"
    if any(key in text for key in ("发票", "开票", "抬头")):
        return "invoice"
    if any(key in text for key in ("改期", "改时间", "换日期", "延期")):
        return "reschedule"
    if any(key in text for key in ("退", "退款", "退票", "退钱")):
        return "refund"
    if any(key in text for key in ("订单", "查单", "查询")):
        return "order_query"
    return "inquiry"


def request_summary_for(message: str | None, ticket: Ticket | None = None) -> str:
    text = (message or "").strip()
    if text:
        return text[:80]
    if ticket and ticket.customer_request:
        return ticket.customer_request[:80]
    return ""


def missing_evidence(ticket: Ticket | None) -> list[str]:
    if ticket is None or not ticket.rule_evidence_required:
        return []
    if ticket.evidence_status in ("provided", "verified"):
        return []
    return list(ticket.rule_evidence_types or [])


def progress_summary_for(session: ChatSession, ticket: Ticket | None) -> str:
    mode = session.handling_mode
    if mode == "closed":
        return "会话已关闭"
    if mode == "human":
        return "人工接待中"
    if mode == "waiting_human":
        return "等待人工接管"
    if ticket is None:
        return "AI 正在了解情况"
    if ticket.intent == "refund":
        amount = f"¥{ticket.refundable_amount:.2f}"
        missing = missing_evidence(ticket)
        if ticket.refundable_amount <= 0:
            if missing:
                return f"按规则暂不可退，等待{missing[0]}"
            if ticket.status in {"new", "in_review", "evidence_needed"}:
                return "按规则暂不可退，例外待人工核对"
            return f"按规则暂不可退，{PROGRESS_LABELS.get(ticket.status, '处理中')}"
        if ticket.status == "evidence_needed" and missing:
            return f"可退 {amount}，等待{missing[0]}"
        if ticket.status == "new":
            return f"已确认可退 {amount}，等待客服处理"
        return f"可退 {amount}，{PROGRESS_LABELS.get(ticket.status, '处理中')}"
    return PROGRESS_LABELS.get(ticket.status, "AI 正在处理")


def key_facts_for(ticket: Ticket | None) -> list[dict]:
    if ticket is None:
        return []
    order = ticket.order
    if ticket.intent == "refund":
        missing = missing_evidence(ticket)
        if ticket.refundable_amount <= 0:
            facts = [
                {
                    "label": "规则结论",
                    "value": "按规则暂不可退，例外待人工核对",
                    "kind": "warning",
                },
                {"label": "退款规则", "value": ticket.policy_text or "—", "kind": "text"},
            ]
            if missing:
                facts.append(
                    {"label": "缺少材料", "value": "、".join(missing), "kind": "warning"}
                )
            facts.append(
                {"label": "规则版本", "value": ticket.rule_version or "—", "kind": "mono"}
            )
            return facts
        facts = [
            {"label": "可退金额", "value": f"¥{ticket.refundable_amount:.2f}", "kind": "amount"},
            {"label": "退款规则", "value": ticket.policy_text or "—", "kind": "text"},
        ]
        if missing:
            facts.append({"label": "缺少材料", "value": "、".join(missing), "kind": "warning"})
        facts.append({"label": "规则版本", "value": ticket.rule_version or "—", "kind": "mono"})
        return facts
    if ticket.intent == "reschedule":
        return [
            {"label": "原出行日期", "value": order.travel_time.strftime("%Y-%m-%d"), "kind": "mono"},
            {"label": "可改期", "value": "以规则为准", "kind": "text"},
            {"label": "手续费", "value": ticket.policy_text or "—", "kind": "text"},
        ]
    if ticket.intent == "invoice":
        return [
            {"label": "开票金额", "value": f"¥{order.paid_amount:.2f}", "kind": "amount"},
            {"label": "抬头", "value": order.customer_name, "kind": "text"},
            {"label": "邮箱", "value": "待顾客补充", "kind": "warning"},
        ]
    if ticket.intent == "complaint":
        return [
            {"label": "投诉对象", "value": order.product.name, "kind": "text"},
            {"label": "诉求", "value": ticket.customer_request or "—", "kind": "text"},
            {"label": "升级状态", "value": STATUS_LABELS.get(ticket.status, ticket.status), "kind": "warning"},
        ]
    if ticket.intent == "order_query":
        return [
            {"label": "订单状态", "value": order.status, "kind": "text"},
            {"label": "出行日期", "value": order.travel_time.strftime("%Y-%m-%d"), "kind": "mono"},
            {"label": "退款政策", "value": ticket.policy_text or "—", "kind": "text"},
        ]
    return [
        {"label": "咨询主题", "value": ticket.customer_request or "—", "kind": "text"},
        {"label": "当前状态", "value": STATUS_LABELS.get(ticket.status, ticket.status), "kind": "text"},
    ]


def steps_for(session: ChatSession, ticket: Ticket | None) -> list[dict]:
    """模板化 AI 处理步骤；不调用模型，只描述已发生的可核对动作。"""
    mode = session.handling_mode
    if ticket is None:
        steps = [
            {
                "key": "intake",
                "label": "了解诉求",
                "state": "done",
                "detail": "AI 正在了解情况" if mode in ("ai", "waiting_human") else "",
            }
        ]
    else:
        missing = missing_evidence(ticket)
        rule_detail = ticket.rule_version or ""
        if missing:
            rule_detail = f"{rule_detail} · 需补 {'、'.join(missing)}"
        steps = [
            {
                "key": "lookup",
                "label": "查订单",
                "state": "done",
                "detail": ticket.order.order_no if ticket.order else "",
            }
        ]
        if ticket.rule_id is not None:
            steps.append(
                {"key": "rules", "label": "核规则", "state": "done", "detail": rule_detail}
            )
        steps.append(
            {
                "key": "ticket",
                "label": "建单",
                "state": "done",
                "detail": f"{ticket.ticket_no} · {STATUS_LABELS.get(ticket.status, ticket.status)}",
            }
        )
    if mode == "waiting_human":
        steps.append(
            {"key": "handoff", "label": "转人工", "state": "waiting", "detail": "等待接管"}
        )
    elif mode == "human":
        steps.append(
            {"key": "handoff", "label": "转人工", "state": "done", "detail": "已接管"}
        )
    return steps


def order_payload(ticket: Ticket | None) -> dict | None:
    if ticket is None:
        return None
    order = ticket.order
    return {
        "no": order.order_no,
        "product_name": order.product.name,
        "product_url": f"https://example.com/products/{order.product_id}",
        "travel_date": order.travel_time,
        "quantity": 1,
        "paid_amount": order.paid_amount,
        "payment_method": ticket.payment_method or "",
        "ordered_at": order.created_at,
        "status": order.status,
    }


def customer_payload(
    db: Session, ticket: Ticket | None, session_id: str
) -> dict | None:
    if ticket is None:
        return None
    order = ticket.order
    history_count = (
        db.query(func.count(func.distinct(Ticket.session_id)))
        .join(Order, Ticket.order_id == Order.id)
        .filter(
            Order.customer_phone == order.customer_phone,
            Ticket.session_id.isnot(None),
            Ticket.session_id != session_id,
        )
        .scalar()
        or 0
    )
    return {
        "name": order.customer_name,
        "phone_masked": mask_phone(order.customer_phone),
        "history_count": int(history_count),
    }


def history_payload(db: Session, ticket: Ticket | None, session_id: str) -> list[dict]:
    if ticket is None:
        return []
    phone = ticket.order.customer_phone
    latest_ids = (
        db.query(func.max(Ticket.id).label("ticket_id"))
        .join(Order, Ticket.order_id == Order.id)
        .filter(
            Order.customer_phone == phone,
            Ticket.session_id.isnot(None),
            Ticket.session_id != session_id,
        )
        .group_by(Ticket.session_id)
        .subquery()
    )
    rows = (
        db.query(Ticket)
        .join(latest_ids, Ticket.id == latest_ids.c.ticket_id)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(3)
        .all()
    )
    items: list[dict] = []
    for row in rows:
        items.append(
            {
                "date": row.created_at.strftime("%m-%d"),
                "topic": INTENT_LABELS.get(row.intent, "咨询"),
                "outcome": STATUS_LABELS.get(row.status, row.status),
            }
        )
    return items


def ticket_brief(ticket: Ticket) -> dict:
    return {
        "id": ticket.id,
        "ticket_no": ticket.ticket_no,
        "status": ticket.status,
        "intent": ticket.intent,
        "refundable_amount": ticket.refundable_amount,
    }


def refresh_session(db: Session, session: ChatSession, message: str | None = None) -> Ticket | None:
    ticket = latest_open_ticket(db, session.session_id) or latest_ticket(db, session.session_id)
    session.intent = classify_intent(
        message or "",
        ticket.intent if ticket else None,
    )
    if message:
        session.request_summary = request_summary_for(message, ticket)
        session.last_message_at = _now()
    elif not session.request_summary and ticket:
        session.request_summary = request_summary_for(None, ticket)
    session.progress_summary = progress_summary_for(session, ticket)
    return ticket


def takeover(db: Session, session: ChatSession, actor: User) -> None:
    if session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail="会话已关闭，不能接管")
    before = session.handling_mode
    session.handling_mode = "human"
    session.owner_id = actor.id
    session.assigned_at = _now()
    session.waiting_since = None
    session.unread_for_agent = 0
    state = dict(session.state or {})
    state.pop("escalated_handback", None)
    session.state = state
    add_event(db, session, actor, "takeover", before, "human", f"{actor.name} 接管")
    sync_ticket_assignee(db, session, actor)
    refresh_session(db, session)


def handback(db: Session, session: ChatSession, actor: User) -> None:
    if session.handling_mode != "human":
        raise HTTPException(status_code=409, detail="只有人工接待中的会话可以交还 AI")
    ticket = latest_open_ticket(db, session.session_id) or latest_ticket(db, session.session_id)
    if ticket and ticket.status in {"refund_pending", "refunded", "rejected", "closed"}:
        raise HTTPException(status_code=409, detail="工单已进入资金或关闭阶段，不能交还")
    state = dict(session.state or {})
    state["mode"] = "collecting"
    state.pop("pending", None)
    state.pop("handoff", None)
    state.pop("pending_human_request", None)
    state.pop("screening_stop", None)
    state["escalated_handback"] = bool(ticket and ticket.status == "escalated")
    session.state = state
    session.handling_mode = "ai"
    session.waiting_since = None
    add_event(db, session, actor, "handback", "human", "ai", f"{actor.name} 交还 AI")
    refresh_session(db, session)


def reassign(db: Session, session: ChatSession, actor: User, target_id: int) -> None:
    if session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail="会话已关闭，不能改派")
    target = db.get(User, target_id)
    if target is None or target.role != "agent" or target.status != "online":
        raise HTTPException(status_code=400, detail="改派目标必须是在线客服")
    before = str(session.owner_id or "")
    session.owner_id = target.id
    session.assigned_at = _now()
    add_event(db, session, actor, "reassign", before, str(target.id), f"改派给 {target.name}")
    sync_ticket_assignee(db, session, actor)
    refresh_session(db, session)


def close(db: Session, session: ChatSession, actor: User, reason: str) -> None:
    if session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail="会话已关闭")
    if reason not in CONVERSATION_CLOSE_REASONS:
        raise HTTPException(status_code=400, detail="未知的关闭原因")
    before = session.handling_mode
    session.handling_mode = "closed"
    session.closed_at = _now()
    session.close_reason = reason
    session.waiting_since = None
    session.unread_for_agent = 0
    add_event(db, session, actor, "close", before, "closed", reason)
    refresh_session(db, session)


def reopen(db: Session, session: ChatSession, reason: str = "new_customer_message") -> None:
    if session.handling_mode != "closed":
        return
    state = dict(session.state or {})
    state["mode"] = "collecting"
    state.pop("pending", None)
    state.pop("handoff", None)
    state.pop("pending_human_request", None)
    state.pop("escalated_handback", None)
    state.pop("screening_stop", None)
    session.state = state
    session.handling_mode = "ai"
    session.closed_at = None
    session.close_reason = None
    session.waiting_since = None
    # 重开按当前在线负载重新分配，不复用关闭前的 owner。
    session.owner_id = None
    session.assigned_at = None
    add_event(db, session, None, "reopen", "closed", "ai", reason)
    assign_owner(db, session)
    sync_ticket_assignee(db, session)
    refresh_session(db, session)


def send_agent_message(
    db: Session,
    session: ChatSession,
    actor: User,
    content: str,
    client_message_id: str,
) -> ConversationMessage:
    def existing_message() -> ConversationMessage | None:
        return (
            db.query(ConversationMessage)
            .filter(ConversationMessage.client_message_id == client_message_id)
            .first()
        )

    def validate_replay(message: ConversationMessage) -> ConversationMessage:
        if (
            message.session_id != session.session_id
            or message.role != "agent"
            or message.actor_id != actor.id
            or message.content != content
        ):
            raise HTTPException(
                status_code=409,
                detail="该消息 ID 已用于另一条消息，请重新发送",
            )
        return message

    replay = existing_message()
    if replay is not None:
        return validate_replay(replay)

    message = ConversationMessage(
        session_id=session.session_id,
        role="agent",
        content=content,
        actor_id=actor.id,
        client_message_id=client_message_id,
    )
    savepoint = db.begin_nested()
    try:
        db.add(message)
        db.flush()
        savepoint.commit()
    except IntegrityError:
        savepoint.rollback()
        replay = existing_message()
        if replay is None:
            raise
        return validate_replay(replay)

    session.last_message_at = _now()
    session.unread_for_agent = 0
    add_event(db, session, actor, "message", "", "", content[:80])
    refresh_session(db, session)
    return message


def _last_messages(db: Session, session_ids: list[str]) -> dict[str, ConversationMessage]:
    if not session_ids:
        return {}
    sub = (
        db.query(
            ConversationMessage.session_id,
            func.max(ConversationMessage.id).label("max_id"),
        )
        .filter(ConversationMessage.session_id.in_(session_ids))
        .group_by(ConversationMessage.session_id)
        .subquery()
    )
    rows = (
        db.query(ConversationMessage)
        .join(sub, ConversationMessage.id == sub.c.max_id)
        .all()
    )
    return {row.session_id: row for row in rows}


def list_conversations(
    db: Session, user: User, scope: str = "mine", status: str | None = None
) -> list[dict]:
    query = db.query(ChatSession)
    if user.role != "supervisor" or scope == "mine":
        query = query.filter(ChatSession.owner_id == user.id)
    if status:
        query = query.filter(ChatSession.handling_mode == status)
    sessions = (
        query.order_by(
            func.coalesce(ChatSession.last_message_at, ChatSession.created_at).desc()
        )
        .limit(200)
        .all()
    )
    ids = [s.session_id for s in sessions]
    last = _last_messages(db, ids)
    tickets = (
        db.query(Ticket)
        .filter(Ticket.session_id.in_(ids))
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
        .all()
        if ids
        else []
    )
    latest: dict[str, Ticket] = {}
    latest_open: dict[str, Ticket] = {}
    for ticket in tickets:
        if ticket.session_id:
            latest[ticket.session_id] = ticket
            if ticket.status in OPEN_STATUSES:
                latest_open[ticket.session_id] = ticket
    selected = {
        session_id: latest_open.get(session_id, ticket)
        for session_id, ticket in latest.items()
    }
    owner_ids = {s.owner_id for s in sessions if s.owner_id}
    owners = (
        {u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()}
        if owner_ids
        else {}
    )
    now = _now()
    timeout = settings.conversation_wait_timeout_minutes * 60
    items: list[dict] = []
    for session in sessions:
        ticket = selected.get(session.session_id)
        order = ticket.order if ticket else None
        waiting = 0
        if session.handling_mode == "waiting_human" and session.waiting_since:
            waiting = max(0, int((now - session.waiting_since).total_seconds()))
        owner = owners.get(session.owner_id) if session.owner_id else None
        items.append(
            {
                "session_id": session.session_id,
                "conversation_no": session.conversation_no or "",
                "handling_mode": session.handling_mode,
                "owner": {"id": owner.id, "name": owner.name} if owner else None,
                "customer_name": order.customer_name if order else None,
                "product_name": order.product.name if order else None,
                "order_no": order.order_no if order else None,
                "last_message": last[session.session_id].content if session.session_id in last else "",
                "last_message_at": session.last_message_at,
                "waiting_seconds": waiting,
                "wait_timeout_seconds": timeout,
                "overdue": session.handling_mode == "waiting_human" and waiting > timeout,
                "intent": session.intent or (ticket.intent if ticket else "other"),
                "unread": session.unread_for_agent,
                "closed_at": session.closed_at,
                "close_reason": session.close_reason,
            }
        )
    return items


def conversation_detail(db: Session, session: ChatSession) -> dict:
    ticket = latest_open_ticket(db, session.session_id) or latest_ticket(db, session.session_id)
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session.session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    events = (
        db.query(ConversationEvent)
        .filter(ConversationEvent.session_id == session.session_id)
        .order_by(ConversationEvent.created_at.asc(), ConversationEvent.id.asc())
        .all()
    )
    tickets = (
        db.query(Ticket)
        .filter(Ticket.session_id == session.session_id)
        .order_by(
            case((Ticket.status.in_(OPEN_STATUSES), 0), else_=1),
            Ticket.created_at.desc(),
            Ticket.id.desc(),
        )
        .all()
    )
    owner = db.get(User, session.owner_id) if session.owner_id else None
    actor_ids = {
        actor_id
        for actor_id in [
            *(message.actor_id for message in messages),
            *(event.actor_id for event in events),
        ]
        if actor_id
    }
    actors = (
        {user.id: user for user in db.query(User).filter(User.id.in_(actor_ids)).all()}
        if actor_ids
        else {}
    )
    now = _now()
    timeout = settings.conversation_wait_timeout_minutes * 60
    waiting = 0
    if session.handling_mode == "waiting_human" and session.waiting_since:
        waiting = max(0, int((now - session.waiting_since).total_seconds()))
    last = messages[-1].content if messages else ""
    return {
        "session_id": session.session_id,
        "conversation_no": session.conversation_no or "",
        "handling_mode": session.handling_mode,
        "owner": {"id": owner.id, "name": owner.name} if owner else None,
        "customer_name": ticket.order.customer_name if ticket else None,
        "product_name": ticket.order.product.name if ticket else None,
        "order_no": ticket.order.order_no if ticket else None,
        "last_message": last,
        "last_message_at": session.last_message_at,
        "waiting_seconds": waiting,
        "wait_timeout_seconds": timeout,
        "overdue": session.handling_mode == "waiting_human" and waiting > timeout,
        "intent": session.intent or (ticket.intent if ticket else "other"),
        "unread": session.unread_for_agent,
        "closed_at": session.closed_at,
        "close_reason": session.close_reason,
        "request_summary": session.request_summary
        or request_summary_for(None, ticket),
        "progress_summary": progress_summary_for(session, ticket),
        "customer": customer_payload(db, ticket, session.session_id),
        "order": order_payload(ticket),
        "key_facts": key_facts_for(ticket),
        "tickets": [ticket_brief(t) for t in tickets],
        "history": history_payload(db, ticket, session.session_id),
        "events": [
            {
                "id": event.id,
                "actor_id": event.actor_id,
                "actor_name": actors[event.actor_id].name
                if event.actor_id and event.actor_id in actors
                else None,
                "action": event.action,
                "before": event.before,
                "after": event.after,
                "note": event.note,
                "created_at": event.created_at,
            }
            for event in events
        ],
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "actor_id": message.actor_id,
                "actor_name": actors[message.actor_id].name
                if message.actor_id and message.actor_id in actors
                else None,
                "client_message_id": message.client_message_id,
                "created_at": message.created_at,
            }
            for message in messages
        ],
        "steps": steps_for(session, ticket),
    }


def summary(db: Session) -> dict:
    now = _now()
    today = datetime.combine(now.date(), time.min)
    timeout = settings.conversation_wait_timeout_minutes * 60
    counts = {
        mode: (
            db.query(func.count(ChatSession.session_id))
            .filter(ChatSession.handling_mode == mode)
            .scalar()
            or 0
        )
        for mode in ("ai", "waiting_human", "human", "closed")
    }
    waiting = (
        db.query(ChatSession)
        .filter(ChatSession.handling_mode == "waiting_human", ChatSession.waiting_since.isnot(None))
        .all()
    )
    overdue = sum(
        1
        for session in waiting
        if (now - session.waiting_since).total_seconds() > timeout
    )
    today_closed = (
        db.query(func.count(ChatSession.session_id))
        .filter(ChatSession.handling_mode == "closed", ChatSession.closed_at >= today)
        .scalar()
        or 0
    )
    return {
        "ai": counts["ai"],
        "waiting_human": counts["waiting_human"],
        "human": counts["human"],
        "closed": counts["closed"],
        "overdue": overdue,
        "today_closed": int(today_closed),
    }
