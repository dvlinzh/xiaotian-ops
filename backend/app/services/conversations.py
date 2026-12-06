"""会话归属、状态、接管与案卷数据（工作台 v1.1）。

约定：
- `handling_mode` 是会话归属状态（ai/waiting_human/human/silent/closed）；
  `ChatSession.state["mode"]` 是 agent 图的流程状态（collecting/…），两者不混用。
- 案卷的 intent / request_summary / progress_summary 由规则与模板生成，不调用模型。
- 普通未结工单跟随会话 owner；escalated/投诉工单保留主管。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..config import settings
from ..models import (
    AgentEvent,
    ChatSession,
    ConversationEvent,
    ConversationMessage,
    ConversationRead,
    ConversationTask,
    Order,
    ReleaseSnapshot,
    Ticket,
    TicketSupplement,
    User,
)
from . import ledger as ledger_service
from . import agent_activity
from . import orders as order_service
from . import traces as trace_service
from .tickets import OPEN_STATUSES, add_event as add_ticket_event, not_eval_session

CONVERSATION_CLOSE_REASONS = {
    "resolved",
    "customer_withdrew",
    "duplicate",
    "unreachable",
    "other",
    # 自动关闭那套原因（静默超时 / 顾客确认完成）同样允许人工手动关闭时使用。
    "customer_silent",
    "customer_done",
}

CONVERSATION_CLOSE_REASON_LABELS = {
    "resolved": "已解决",
    "customer_withdrew": "顾客撤回",
    "duplicate": "重复咨询",
    "unreachable": "联系不上",
    "other": "其他",
    "customer_silent": "顾客沉默超时",
    "customer_done": "顾客确认完成",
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

NON_SUBSTANTIVE_REQUESTS = {
    "好",
    "好的",
    "好的谢谢",
    "谢谢",
    "谢谢你",
    "收到",
    "嗯",
    "嗯嗯",
    "确认",
    "确认退款",
    "确认申请",
    "可以",
    "对",
    "行",
    "没问题",
    "知道了",
    "先不退",
    "不用了",
    "算了",
}


def _now() -> datetime:
    return datetime.utcnow()


def _conditional_session_update(
    db: Session,
    session: ChatSession,
    *,
    expected_mode: str,
    expected_owner_id: int | None,
    values: dict,
    forbid_closed: bool = False,
) -> None:
    statement = update(ChatSession).where(
        ChatSession.session_id == session.session_id,
        ChatSession.handling_mode == expected_mode,
    )
    if expected_owner_id is None:
        statement = statement.where(ChatSession.owner_id.is_(None))
    else:
        statement = statement.where(ChatSession.owner_id == expected_owner_id)
    if forbid_closed:
        statement = statement.where(ChatSession.handling_mode != "closed")
    result = db.execute(
        statement.values(**values).execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise HTTPException(status_code=409, detail="会话状态已变化，请刷新后重试")
    db.refresh(session)


def apply_mode_update(
    db: Session, session: ChatSession, expected_mode: str, values: dict
) -> bool:
    """带 where 条件的 UPDATE：并发扫描时只有一方能改到同一行。"""
    result = db.execute(
        update(ChatSession)
        .where(
            ChatSession.session_id == session.session_id,
            ChatSession.handling_mode == expected_mode,
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        return False
    db.refresh(session)
    return True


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
    tickets = tickets_for_session(db, session.session_id)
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


def create_session(db: Session, session_id: str, channel: str = "web") -> ChatSession:
    # 新会话记下当前发布版本：从开始到结束都按这一版配置跑。
    release_version_id = None
    if not session_id.startswith("EVAL-"):
        active = (
            db.query(ReleaseSnapshot)
            .filter(ReleaseSnapshot.status == "active")
            .order_by(ReleaseSnapshot.created_at.desc(), ReleaseSnapshot.id.desc())
            .first()
        )
        release_version_id = active.id if active is not None else None
    for attempt in range(5):
        session = ChatSession(
            session_id=session_id,
            state={},
            handling_mode="ai",
            conversation_no=next_conversation_no(db),
            channel=channel,
            last_message_at=_now(),
            release_version_id=release_version_id,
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
                not_eval_session(ChatSession.session_id),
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


def ticket_associations(
    db: Session, session_ids: list[str]
) -> dict[str, set[int]]:
    associations = {session_id: set() for session_id in session_ids}
    if not session_ids:
        return associations
    for ticket_id, session_id in (
        db.query(Ticket.id, Ticket.session_id)
        .filter(Ticket.session_id.in_(session_ids))
        .all()
    ):
        if session_id:
            associations[session_id].add(ticket_id)
    for ticket_id, session_id in (
        db.query(TicketSupplement.ticket_id, TicketSupplement.session_id)
        .filter(TicketSupplement.session_id.in_(session_ids))
        .all()
    ):
        if session_id:
            associations[session_id].add(ticket_id)
    return associations


def tickets_for_session(db: Session, session_id: str) -> list[Ticket]:
    ticket_ids = ticket_associations(db, [session_id]).get(session_id, set())
    if not ticket_ids:
        return []
    rows = (
        db.query(Ticket)
        .options(selectinload(Ticket.order).selectinload(Order.product))
        .filter(Ticket.id.in_(ticket_ids))
        .all()
    )
    return sorted(rows, key=lambda ticket: (ticket.created_at, ticket.id))


def latest_ticket(db: Session, session_id: str) -> Ticket | None:
    tickets = tickets_for_session(db, session_id)
    return tickets[-1] if tickets else None


def latest_open_ticket(db: Session, session_id: str) -> Ticket | None:
    tickets = [
        ticket
        for ticket in tickets_for_session(db, session_id)
        if ticket.status in OPEN_STATUSES
    ]
    return tickets[-1] if tickets else None


def sync_ticket_assignee(db: Session, session: ChatSession, actor: User | None = None) -> None:
    """普通未结工单跟随会话 owner；投诉/升级工单保留主管。"""
    if session.owner_id is None:
        return
    target = db.get(User, session.owner_id)
    tickets = [
        ticket
        for ticket in tickets_for_session(db, session.session_id)
        if ticket.status in OPEN_STATUSES
    ]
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


def is_substantive_request(message: str | None) -> bool:
    text = (message or "").strip()
    if not text:
        return False
    compact = re.sub(r"[\s，,。.!！？?]+", "", text)
    if compact in NON_SUBSTANTIVE_REQUESTS:
        return False
    slot_only = re.sub(r"手机号?|电话|订单号?|[\d，,。.!！？?:：\s]", "", text)
    return bool(slot_only)


def request_summary_for(message: str | None, ticket: Ticket | None = None) -> str:
    text = (message or "").strip()
    if text and is_substantive_request(text):
        return text[:80]
    if ticket and ticket.customer_request:
        return ticket.customer_request[:80]
    return text[:80]


def missing_evidence(ticket: Ticket | None) -> list[str]:
    if ticket is None or not ticket.rule_evidence_required:
        return []
    if ticket.evidence_status in ("provided", "verified"):
        return []
    return list(ticket.rule_evidence_types or [])


def zero_refund_conclusion(status: str) -> str:
    if status in {"new", "in_review", "evidence_needed"}:
        return "按规则暂不可退，例外待人工核对"
    if status == "escalated":
        return "按规则暂不可退，已转主管"
    if status == "refund_pending":
        return "按规则暂不可退，已批准待人工处理"
    if status == "refunded":
        return "按规则暂不可退，退款流程已完成"
    if status == "rejected":
        return "按规则暂不可退，申请已拒绝"
    if status == "closed":
        return "按规则暂不可退，工单已关闭"
    return "按规则暂不可退"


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
            if ticket.status in {"new", "in_review", "evidence_needed"}:
                if missing:
                    return f"按规则暂不可退，等待{missing[0]}"
                return zero_refund_conclusion(ticket.status)
            return zero_refund_conclusion(ticket.status)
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
                    "value": zero_refund_conclusion(ticket.status),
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


AGENT_EVENT_LABELS = {
    "route_decision": "分流",
    "think_decision": "决策",
    "tool_call": "调用工具",
    "tool_result": "工具结果",
    "verify": "核对",
    "respond": "生成回复",
    "fact_overwrite": "事实覆盖",
    "screening": "安全筛查",
    "handoff": "转人工",
    "pending_question_set": "追问",
    "pending_question_answered": "顾客回答",
    "pending_question_reasked": "再次追问",
    # 旧图事件保留映射，历史会话仍可读
    "planner_decision": "计划",
    "output_guard": "输出筛查",
    "fact_correction": "事实更正",
    "ticket_invalidated": "工单失效",
    "ticket_needs_review": "工单复核",
}


def steps_for(
    session: ChatSession,
    ticket: Ticket | None,
    agent_events: list[AgentEvent] | None = None,
) -> list[dict]:
    """AI 处理步骤：优先用审计事件，旧会话回退到模板。"""
    events = agent_events or []
    if events:
        steps: list[dict] = []
        for event in events[-20:]:
            payload = event.payload or {}
            state = "done"
            if event.type == "tool_result" and payload.get("ok") is False:
                state = "failed"
            elif event.type == "verify" and (
                payload.get("passed") is False or event.after == "failed"
            ):
                state = "failed"
            elif event.type == "handoff":
                state = "waiting"
            detail = event.summary or event.after or ""
            if event.type in ("tool_call", "tool_result"):
                tool = payload.get("tool")
                if tool:
                    detail = f"{tool}：{detail}" if detail else str(tool)
            steps.append(
                {
                    "key": f"agent-{event.id}",
                    "label": AGENT_EVENT_LABELS.get(event.type, event.type),
                    "state": state,
                    "detail": detail[:160],
                }
            )
        return steps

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


def customer_payload(
    db: Session,
    ticket: Ticket | None,
    session_id: str,
    related_orders: list[Order] | None = None,
) -> dict | None:
    """顾客基本信息：有工单看工单订单，没有工单就用会话里识别出的订单。"""
    order = ticket.order if ticket is not None else (related_orders or [None])[0]
    if order is None:
        return None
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
        if (
            not session.request_summary
            or is_substantive_request(message)
            or (
                ticket
                and not is_substantive_request(session.request_summary)
            )
        ):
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
    state = dict(session.state or {})
    state.pop("escalated_handback", None)
    state.pop("reassure_sent", None)
    state.pop("reassure_at", None)
    _conditional_session_update(
        db,
        session,
        expected_mode=before,
        expected_owner_id=session.owner_id,
        forbid_closed=True,
        values={
            "handling_mode": "human",
            "owner_id": actor.id,
            "assigned_at": _now(),
            "waiting_since": None,
            "unread_for_agent": 0,
            "state": state,
        },
    )
    add_event(db, session, actor, "takeover", before, "human", f"{actor.name} 接管")
    sync_ticket_assignee(db, session, actor)
    refresh_session(db, session)


def handback(
    db: Session,
    session: ChatSession,
    actor: User,
    reason: str = "",
    commitments: list[str] | None = None,
) -> None:
    if session.handling_mode != "human":
        raise HTTPException(status_code=409, detail="只有人工接待中的会话可以交还 AI")
    ticket = latest_open_ticket(db, session.session_id) or latest_ticket(db, session.session_id)
    # 已退款可以交还：钱已落账，后续是出行建议/售后答疑，AI 可以接。
    # 仍禁止待退款、已拒绝、已关闭，避免 AI 碰资金决策。
    if ticket and ticket.status in {"refund_pending", "rejected", "closed"}:
        raise HTTPException(status_code=409, detail="工单已进入资金或关闭阶段，不能交还")
    commitments = [str(item).strip() for item in (commitments or []) if str(item).strip()]
    state = dict(session.state or {})
    state["mode"] = "collecting"
    state.pop("pending", None)
    state.pop("handoff", None)
    state.pop("pending_human_request", None)
    state.pop("screening_stop", None)
    state["escalated_handback"] = bool(ticket and ticket.status == "escalated")
    state["handback_reason"] = reason
    state["human_commitments"] = commitments
    for task in (
        db.query(ConversationTask)
        .filter(
            ConversationTask.session_id == session.session_id,
            ConversationTask.status.in_(("active", "queued", "waiting")),
        )
        .all()
    ):
        ledger_service.record_human_commitments(task, commitments)
        ledger_service.merge(
            task,
            handoff_status="ai",
            handoff_reason=reason or "客服交还 AI",
            next_action="continue",
        )
    _conditional_session_update(
        db,
        session,
        expected_mode="human",
        expected_owner_id=session.owner_id,
        values={
            "handling_mode": "ai",
            "waiting_since": None,
            "state": state,
        },
    )
    note = f"{actor.name} 交还 AI"
    if reason:
        note += f"：{reason}"
    if commitments:
        note += f"；已承诺：{'；'.join(commitments)}"
    add_event(db, session, actor, "handback", "human", "ai", note)
    refresh_session(db, session)


def reassign(db: Session, session: ChatSession, actor: User, target_id: int) -> None:
    if session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail="会话已关闭，不能改派")
    target = db.get(User, target_id)
    if target is None or not target.enabled or target.role not in ("agent", "supervisor"):
        raise HTTPException(status_code=400, detail="改派目标需为客服或主管")
    # 客服要在线才接新会话；主管随时可以接（转主管是升级路径，不等在线状态）。
    if target.role == "agent" and target.status != "online":
        raise HTTPException(status_code=400, detail="该客服当前不在线，改派给在线同事")
    before = str(session.owner_id or "")
    _conditional_session_update(
        db,
        session,
        expected_mode=session.handling_mode,
        expected_owner_id=session.owner_id,
        forbid_closed=True,
        values={"owner_id": target.id, "assigned_at": _now()},
    )
    add_event(db, session, actor, "reassign", before, str(target.id), f"改派给 {target.name}")
    sync_ticket_assignee(db, session, actor)
    refresh_session(db, session)


def close(
    db: Session, session: ChatSession, actor: User, reason: str, conclusion: str = ""
) -> None:
    if session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail="会话已关闭")
    if reason not in CONVERSATION_CLOSE_REASONS:
        raise HTTPException(status_code=400, detail="未知的关闭原因")
    if latest_open_ticket(db, session.session_id) is not None and not conclusion.strip():
        raise HTTPException(status_code=400, detail="有未结申请，关闭前请填写处理结论")
    before = session.handling_mode
    state = dict(session.state or {})
    if conclusion.strip():
        state["close_conclusion"] = conclusion.strip()
    _conditional_session_update(
        db,
        session,
        expected_mode=before,
        expected_owner_id=session.owner_id,
        forbid_closed=True,
        values={
            "handling_mode": "closed",
            "closed_at": _now(),
            "close_reason": reason,
            "waiting_since": None,
            "unread_for_agent": 0,
            "state": state,
        },
    )
    note = CONVERSATION_CLOSE_REASON_LABELS.get(reason, reason)
    if conclusion.strip():
        note += f"；结论：{conclusion.strip()}"
    add_event(db, session, actor, "close", before, "closed", note)
    refresh_session(db, session)


def reopen(db: Session, session: ChatSession, reason: str = "new_customer_message") -> None:
    if session.handling_mode not in ("closed", "silent"):
        return
    before = session.handling_mode
    previous_owner_id = session.owner_id
    # 重置本轮图状态；账本与承诺在任务上，不随 state 清空。
    state = {
        "mode": "collecting",
        "reopened": True,
        "reopened_at": _now().isoformat(),
    }
    if previous_owner_id:
        state["reopened_notice_owner_id"] = previous_owner_id
    session.state = state
    session.handling_mode = "ai"
    session.closed_at = None
    session.close_reason = None
    session.waiting_since = None
    # 重开按当前在线负载重新分配，不复用关闭前的 owner。
    session.owner_id = None
    session.assigned_at = None
    add_event(db, session, None, "reopen", before, "ai", reason)
    assign_owner(db, session)
    sync_ticket_assignee(db, session)
    refresh_session(db, session)


def send_agent_message(
    db: Session,
    session: ChatSession,
    actor: User,
    content: str,
    client_message_id: str,
    attachments: list[str] | None = None,
) -> ConversationMessage:
    attachment_payload = json.dumps(attachments or [], ensure_ascii=False)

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
            or (message.attachments or "[]") != attachment_payload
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
        attachments=attachment_payload if attachments else None,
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
    for ticket in tickets_for_session(db, session.session_id):
        if ticket.status in OPEN_STATUSES and ticket.first_responded_at is None:
            ticket.first_responded_at = _now()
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


def _last_role_at(
    db: Session, session_ids: list[str], roles: tuple[str, ...]
) -> dict[str, datetime]:
    if not session_ids:
        return {}
    rows = (
        db.query(
            ConversationMessage.session_id,
            func.max(ConversationMessage.created_at).label("last_at"),
        )
        .filter(
            ConversationMessage.session_id.in_(session_ids),
            ConversationMessage.role.in_(roles),
        )
        .group_by(ConversationMessage.session_id)
        .all()
    )
    return {row.session_id: row.last_at for row in rows}


def _unread_counts(
    db: Session, session_ids: list[str], user_id: int | None = None
) -> dict[str, int]:
    """某个人在这批会话上的未读条数：顾客发的、他还没看过、也没人回过的那些。

    起算点是两个位置的较大者：最后一条 bot/人工消息、以及他自己读到的位置。
    所以他点开会话看到消息后归零；之后顾客再发，才会重新出现。
    """
    if not session_ids:
        return {}
    last_reply = dict(
        db.query(
            ConversationMessage.session_id,
            func.max(ConversationMessage.id),
        )
        .filter(
            ConversationMessage.session_id.in_(session_ids),
            ConversationMessage.role != "user",
        )
        .group_by(ConversationMessage.session_id)
        .all()
    )
    reads: dict[str, int] = {}
    if user_id is not None:
        reads = dict(
            db.query(
                ConversationRead.session_id,
                ConversationRead.last_read_message_id,
            )
            .filter(
                ConversationRead.session_id.in_(session_ids),
                ConversationRead.user_id == user_id,
            )
            .all()
        )
    clauses = []
    for session_id in session_ids:
        floor = max(last_reply.get(session_id) or 0, reads.get(session_id) or 0)
        clauses.append(
            and_(
                ConversationMessage.session_id == session_id,
                ConversationMessage.id > floor,
            )
        )
    rows = (
        db.query(
            ConversationMessage.session_id,
            func.count(ConversationMessage.id).label("total"),
        )
        .filter(
            or_(*clauses),
            ConversationMessage.role == "user",
        )
        .group_by(ConversationMessage.session_id)
        .all()
    )
    return {row.session_id: int(row.total) for row in rows}


def mark_conversation_read(db: Session, session_id: str, user_id: int) -> None:
    """把这条会话的已读位置推到最新一条消息。

    只在真的往后走的时候写库：详情页每 2 秒轮询一次，绝大多数时候没事可做。
    """
    latest = (
        db.query(func.max(ConversationMessage.id))
        .filter(ConversationMessage.session_id == session_id)
        .scalar()
    )
    if not latest:
        return
    row = (
        db.query(ConversationRead)
        .filter(
            ConversationRead.session_id == session_id,
            ConversationRead.user_id == user_id,
        )
        .one_or_none()
    )
    if row is None:
        db.add(
            ConversationRead(
                session_id=session_id,
                user_id=user_id,
                last_read_message_id=int(latest),
            )
        )
        db.flush()
        return
    if int(row.last_read_message_id or 0) < int(latest):
        row.last_read_message_id = int(latest)
        db.flush()


def attention_counts(db: Session, user: User, scope: str = "mine") -> dict:
    """导航角标的唯一取数口：需要人工看顾的会话数。

    客服 = 待处理 ∪ 自己有未读的会话；主管只看待处理（全组积压全算他头上没人看得过来）。
    口径跟左边队列里的分段数字同源，不另造一套算法。
    """
    items = list_conversations(db, user, scope=scope)
    pending = 0
    unread = 0
    total = 0
    for item in items:
        if item["handling_mode"] == "closed":
            continue
        needs = item["handling_mode"] == "waiting_human" or item["pending"]
        has_unread = item["unread"] > 0
        if needs:
            pending += 1
        if has_unread:
            unread += 1
        if needs or (has_unread and user.role != "supervisor"):
            total += 1
    return {"total": total, "pending": pending, "unread": unread}


def _rule_minutes(db: Session, key: str, fallback: int) -> int:
    """生效阈值：app_settings 覆盖 settings 默认值（延迟导入避免循环依赖）。"""
    from .conversation_rules import thresholds

    try:
        return int(thresholds(db)[key]["minutes"])
    except Exception:  # noqa: BLE001 - 配置异常时用默认值，不阻断会话链路
        return fallback


def mark_silent(
    db: Session,
    sessions: list[ChatSession],
    now: datetime | None = None,
    minutes: int | None = None,
) -> bool:
    """读时把超时未回复的 ai 会话置为 silent；集中处理并写审计。

    `minutes` 为 None 时取生效阈值；传 0 表示关闭这条规则。
    """
    now = now or _now()
    if minutes is None:
        minutes = _rule_minutes(db, "silent", settings.conversation_silent_minutes)
    if minutes <= 0:
        return False
    ids = [session.session_id for session in sessions]
    outbound = _last_role_at(db, ids, ("bot", "agent"))
    last_messages = _last_messages(db, ids)
    changed = False
    for session in sessions:
        if session.handling_mode != "ai":
            continue
        last_at = outbound.get(session.session_id)
        if last_at is None:
            continue
        # 最后一条是顾客消息：球在客服侧，不属于顾客静默。
        # 不能用 last_message_at 比：它是会话级时间戳，落库时比消息本身晚几毫秒，
        # 拿它跟消息 created_at 比会把「客服已回复、顾客没回」的会话全判成顾客刚说过话。
        last_message = last_messages.get(session.session_id)
        if last_message is not None and last_message.role == "user":
            continue
        if now - last_at < timedelta(minutes=minutes):
            continue
        state = dict(session.state or {})
        state["silent_at"] = now.isoformat()
        applied = apply_mode_update(
            db,
            session,
            "ai",
            {
                "handling_mode": "silent",
                "state": state,
                "waiting_since": None,
            },
        )
        if not applied:
            continue
        add_event(
            db,
            session,
            None,
            "silent",
            "ai",
            "silent",
            f"{minutes} 分钟无顾客回复",
        )
        changed = True
    return changed


def apply_human_timeouts(
    db: Session,
    sessions: list[ChatSession],
    now: datetime | None = None,
    reassure_minutes: int | None = None,
    return_minutes: int | None = None,
) -> bool:
    """人工认领后 10 分钟未回复安抚顾客，30 分钟未回复退回待接管。

    分钟数为 None 时取生效阈值；传 0 表示关闭该条规则。
    """
    now = now or _now()
    if reassure_minutes is None:
        reassure_minutes = _rule_minutes(
            db, "human_reassure", settings.conversation_human_reassure_minutes
        )
    if return_minutes is None:
        return_minutes = _rule_minutes(
            db, "human_return", settings.conversation_human_return_minutes
        )
    if reassure_minutes <= 0 and return_minutes <= 0:
        return False
    ids = [session.session_id for session in sessions]
    agent_turns = _last_role_at(db, ids, ("agent",))
    changed = False
    for session in sessions:
        if session.handling_mode != "human" or session.assigned_at is None:
            continue
        last_agent = agent_turns.get(session.session_id)
        if last_agent is not None and last_agent >= session.assigned_at:
            continue
        elapsed = now - session.assigned_at
        if return_minutes > 0 and elapsed >= timedelta(minutes=return_minutes):
            applied = apply_mode_update(
                db,
                session,
                "human",
                {
                    "handling_mode": "waiting_human",
                    "waiting_since": now,
                    "owner_id": None,
                },
            )
            if not applied:
                continue
            add_event(
                db,
                session,
                None,
                "timeout_return",
                "human",
                "waiting_human",
                f"认领后 {return_minutes} 分钟未回复",
            )
            changed = True
            continue
        state = dict(session.state or {})
        if (
            reassure_minutes > 0
            and elapsed >= timedelta(minutes=reassure_minutes)
            and not state.get("reassure_sent")
        ):
            state["reassure_sent"] = True
            state["reassure_at"] = now.isoformat()
            applied = apply_mode_update(db, session, "human", {"state": state})
            if not applied:
                continue
            db.add(
                ConversationMessage(
                    session_id=session.session_id,
                    role="bot",
                    content="还在帮您处理，请稍等",
                )
            )
            add_event(
                db,
                session,
                None,
                "reassure",
                "human",
                "human",
                f"认领后 {reassure_minutes} 分钟未回复，已安抚顾客",
            )
            changed = True
    return changed


def _handoff_pending_label(note: str | None) -> str:
    text = (note or "").strip().lower()
    if not text or text in ("ai 转人工", "转人工"):
        return "转人工"
    if any(key in text for key in ("emotion", "complaint", "情绪", "投诉")):
        return "情绪升级"
    if any(key in text for key in ("timeout", "超时", "长时间未处理")):
        return "服务超时"
    if any(key in text for key in ("manual", "human", "要求人工", "人工请求")):
        return "顾客要求人工"
    if any(key in text for key in ("unsupported", "not_supported", "无法", "不支持", "超出")):
        return "AI 处理不了"
    if any(
        key in text
        for key in (
            "invalid_think",
            "model_unavailable",
            "semantic_unavailable",
            "tool_loop_limit",
            "verify_bounce_limit",
            "internal_verify_error",
            "config_invalid",
            "error",
            "失败",
            "异常",
        )
    ):
        return "AI 处理异常"
    return "转人工"


def pending_reason_for(
    session: ChatSession,
    ticket: Ticket | None,
    task: ConversationTask | None,
    order: Order | None,
    *,
    overdue: bool = False,
    handoff_note: str | None = None,
) -> str:
    """待处理池的入池原因；空串表示不需要人工。

    AI 托管/静默但已有未结工单，或任务已识别为退款且订单还在，
    都算「AI 已做完 80%，等人确认」。人工接待中的会话归「接待中」。
    """
    if session.handling_mode in ("closed", "human"):
        return ""
    if session.handling_mode == "waiting_human":
        if overdue:
            return "超时未接管"
        return _handoff_pending_label(handoff_note)
    state = session.state or {}
    if state.get("pending_human_request"):
        return "顾客要求人工"
    if ticket is not None and ticket.status in OPEN_STATUSES:
        if ticket.status == "evidence_needed":
            return "待补材料"
        if ticket.status == "escalated":
            return "主管处理"
        return "待确认退款" if ticket.intent == "refund" else "工单待处理"
    if task is None or order is None:
        return ""
    remaining = int(order.ticket_count or 1) - int(order.refunded_quantity or 0)
    if remaining <= 0:
        return ""
    intent = classify_intent(
        task.goal or "",
        ticket.intent if ticket is not None else None,
    )
    if task.sop == "refund_apply" or task.kind == "refund" or intent == "refund":
        return "待确认退款"
    return ""


def list_conversations(
    db: Session, user: User, scope: str = "mine", status: str | None = None
) -> list[dict]:
    query = db.query(ChatSession).filter(not_eval_session(ChatSession.session_id))
    if user.role not in ("supervisor", "developer") or scope == "mine":
        query = query.filter(ChatSession.owner_id == user.id)
    sessions = (
        query.order_by(
            func.coalesce(ChatSession.last_message_at, ChatSession.created_at).desc()
        )
        .limit(200)
        .all()
    )
    # 打开工作台时也扫一次会话规则（与定时任务同一套逻辑）。
    from .conversation_rules import sweep, thresholds

    cfg = thresholds(db)
    if sweep(db, session_ids=[s.session_id for s in sessions], cfg=cfg)["processed"]:
        db.commit()
    if status:
        sessions = [session for session in sessions if session.handling_mode == status]
    ids = [s.session_id for s in sessions]
    last = _last_messages(db, ids)
    unread = _unread_counts(db, ids, user.id)
    associations = ticket_associations(db, ids)
    ticket_ids = set().union(*associations.values()) if associations else set()
    tickets = (
        db.query(Ticket)
        .options(selectinload(Ticket.order).selectinload(Order.product))
        .filter(Ticket.id.in_(ticket_ids))
        .all()
        if ticket_ids
        else []
    )
    by_id = {ticket.id: ticket for ticket in tickets}
    selected: dict[str, Ticket] = {}
    for session_id, associated_ids in associations.items():
        linked = sorted(
            [by_id[ticket_id] for ticket_id in associated_ids if ticket_id in by_id],
            key=lambda ticket: (ticket.created_at, ticket.id),
        )
        open_tickets = [
            ticket for ticket in linked if ticket.status in OPEN_STATUSES
        ]
        if open_tickets:
            selected[session_id] = open_tickets[-1]
        elif linked:
            selected[session_id] = linked[-1]
    owner_ids = {s.owner_id for s in sessions if s.owner_id}
    owners = (
        {u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()}
        if owner_ids
        else {}
    )
    # 最近一次转人工原因：state 不存原因，事件 note 里才有。
    handoff_notes: dict[str, str] = {}
    if ids:
        for session_id, note in (
            db.query(ConversationEvent.session_id, ConversationEvent.note)
            .filter(
                ConversationEvent.session_id.in_(ids),
                ConversationEvent.action == "handoff",
            )
            .order_by(ConversationEvent.id.desc())
            .all()
        ):
            handoff_notes.setdefault(session_id, note or "")
    # 没有工单的会话也能在队列里显示已识别订单：读进行中任务收集的 order_no。
    active_tasks = (
        db.query(ConversationTask)
        .filter(
            ConversationTask.session_id.in_(ids),
            ConversationTask.status == "active",
        )
        .order_by(ConversationTask.updated_at.desc(), ConversationTask.id.desc())
        .all()
        if ids
        else []
    )
    task_by_session: dict[str, ConversationTask] = {}
    slot_order_no: dict[str, str] = {}
    task_goal: dict[str, str] = {}
    for task in active_tasks:
        if task.session_id in task_by_session:
            continue
        task_by_session[task.session_id] = task
        slots = task.slots or {}
        if isinstance(slots, str):
            try:
                slots = json.loads(slots)
            except ValueError:
                slots = {}
        order_no = str(slots.get("order_no") or "").strip() if isinstance(slots, dict) else ""
        if order_no:
            slot_order_no[task.session_id] = order_no
        if task.goal:
            task_goal[task.session_id] = task.goal
    slot_orders = (
        {
            order.order_no: order
            for order in db.query(Order)
            .options(selectinload(Order.product))
            .filter(Order.order_no.in_(set(slot_order_no.values())))
            .all()
        }
        if slot_order_no
        else {}
    )
    slot_order_by_session = {
        session_id: slot_orders[order_no]
        for session_id, order_no in slot_order_no.items()
        if order_no in slot_orders
    }
    now = _now()
    timeout = cfg["wait_timeout"]["minutes"] * 60
    items: list[dict] = []
    for session in sessions:
        ticket = selected.get(session.session_id)
        order = ticket.order if ticket else slot_order_by_session.get(session.session_id)
        open_ticket = ticket is not None and ticket.status in OPEN_STATUSES
        if session.handling_mode == "waiting_human":
            bucket = "pending_takeover"
        elif session.handling_mode == "silent":
            bucket = "pending" if open_ticket else "history"
        elif session.handling_mode == "closed":
            bucket = "history"
        elif session.owner_id == user.id:
            bucket = "mine"
        elif open_ticket:
            bucket = "pending"
        else:
            bucket = "history"
        state = session.state or {}
        waiting = 0
        if session.handling_mode == "waiting_human" and session.waiting_since:
            waiting = max(0, int((now - session.waiting_since).total_seconds()))
        overdue = session.handling_mode == "waiting_human" and waiting > timeout
        owner = owners.get(session.owner_id) if session.owner_id else None
        list_intent = session.intent or (ticket.intent if ticket else "other")
        if task_goal.get(session.session_id):
            list_intent = classify_intent(
                task_goal[session.session_id], ticket.intent if ticket else None
            )
        pending_reason = pending_reason_for(
            session,
            ticket,
            task_by_session.get(session.session_id),
            order,
            overdue=overdue,
            handoff_note=handoff_notes.get(session.session_id),
        )
        items.append(
            {
                "session_id": session.session_id,
                "conversation_no": session.conversation_no or "",
                "handling_mode": session.handling_mode,
                "bucket": bucket,
                "owner": {"id": owner.id, "name": owner.name} if owner else None,
                "customer_name": order.customer_name if order else None,
                "product_name": order.product.name if order else None,
                "order_no": order.order_no if order else None,
                "last_message": last[session.session_id].content if session.session_id in last else "",
                "last_message_at": session.last_message_at,
                "waiting_seconds": waiting,
                "wait_timeout_seconds": timeout,
                "overdue": overdue,
                "pending": bool(pending_reason),
                "pending_reason": pending_reason,
                "intent": list_intent,
                "unread": unread.get(session.session_id, 0),
                "closed_at": session.closed_at,
                "close_reason": session.close_reason,
                "silent_at": state.get("silent_at") if session.handling_mode == "silent" else None,
                "reopened": bool(state.get("reopened")),
                "reassure_sent": bool(state.get("reassure_sent")),
            }
        )
    return items


def conversation_detail(db: Session, session: ChatSession) -> dict:
    from .conversation_rules import sweep, thresholds

    cfg = thresholds(db)
    if sweep(db, session_ids=[session.session_id], cfg=cfg)["processed"]:
        db.commit()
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
    agent_events = (
        db.query(AgentEvent)
        .filter(AgentEvent.session_id == session.session_id)
        .order_by(AgentEvent.id.asc())
        .all()
    )
    tickets = sorted(
        tickets_for_session(db, session.session_id),
        key=lambda ticket: (
            0 if ticket.status in OPEN_STATUSES else 1,
            -ticket.created_at.timestamp(),
            -ticket.id,
        ),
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
    timeout = cfg["wait_timeout"]["minutes"] * 60
    waiting = 0
    if session.handling_mode == "waiting_human" and session.waiting_since:
        waiting = max(0, int((now - session.waiting_since).total_seconds()))
    last = messages[-1].content if messages else ""
    order_payloads, related, _ = order_service.order_payloads(db, ticket, messages)
    primary_order = order_payloads[0] if order_payloads else None
    # 会话摘要要记“识别出的诉求”。session.request_summary 会随最后一句话滚掉，
    # 有进行中的任务时用任务目标更稳（例如顾客最后只说“好的”，目标仍是退款）。
    active_task = (
        db.query(ConversationTask)
        .filter(
            ConversationTask.session_id == session.session_id,
            ConversationTask.status == "active",
        )
        .order_by(ConversationTask.updated_at.desc(), ConversationTask.id.desc())
        .first()
    )
    # 观察窗要的是「这一单在办什么」：没有进行中的任务时回退到最近一个任务，
    # 已完成的会话也能说清刚才那一轮的目的。
    latest_task = active_task or (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session.session_id)
        .order_by(ConversationTask.updated_at.desc(), ConversationTask.id.desc())
        .first()
    )
    task_goal = (active_task.goal or "").strip() if active_task else ""
    request_text = task_goal or session.request_summary or request_summary_for(None, ticket)
    intent_value = classify_intent(task_goal, ticket.intent if ticket else None) if task_goal else (
        session.intent or (ticket.intent if ticket else "other")
    )
    overdue = session.handling_mode == "waiting_human" and waiting > timeout
    handoff_note = (
        db.query(ConversationEvent.note)
        .filter(
            ConversationEvent.session_id == session.session_id,
            ConversationEvent.action == "handoff",
        )
        .order_by(ConversationEvent.id.desc())
        .scalar()
        or ""
    )
    pending_reason = pending_reason_for(
        session,
        ticket,
        active_task,
        related[0] if related else None,
        overdue=overdue,
        handoff_note=handoff_note,
    )
    return {
        "session_id": session.session_id,
        "conversation_no": session.conversation_no or "",
        "handling_mode": session.handling_mode,
        "owner": {"id": owner.id, "name": owner.name} if owner else None,
        "customer_name": primary_order["customer_name"] if primary_order else None,
        "product_name": primary_order["product_name"] if primary_order else None,
        "order_no": primary_order["no"] if primary_order else None,
        "last_message": last,
        "last_message_at": session.last_message_at,
        "waiting_seconds": waiting,
        "wait_timeout_seconds": timeout,
        "overdue": overdue,
        "pending": bool(pending_reason),
        "pending_reason": pending_reason,
        "intent": intent_value,
        "unread": session.unread_for_agent,
        "closed_at": session.closed_at,
        "close_reason": session.close_reason,
        "request_summary": request_text,
        "progress_summary": progress_summary_for(session, ticket),
        "customer": customer_payload(db, ticket, session.session_id, related),
        "order": primary_order,
        "orders": order_payloads,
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
                "attachments": json.loads(message.attachments) if message.attachments else [],
                "actor_id": message.actor_id,
                "actor_name": actors[message.actor_id].name
                if message.actor_id and message.actor_id in actors
                else None,
                "client_message_id": message.client_message_id,
                "created_at": message.created_at,
            }
            for message in messages
        ],
        "steps": steps_for(session, ticket, agent_events),
        # 工作台的 Agent 观察窗：进行中看内存进度，其余回放最后一轮轨迹。
        "agent_activity": agent_activity.build_activity(
            session=session,
            messages=messages,
            agent_events=agent_events,
            traces=trace_service.list_traces(db, session.session_id, limit=20),
            active_task=latest_task,
            pending_reason=pending_reason,
            waiting_seconds=waiting,
            read_only=False,
        ),
        "agent_events": [
            {
                "id": event.id,
                "type": event.type,
                "task_id": event.task_id,
                "ticket_id": event.ticket_id,
                "before": event.before,
                "after": event.after,
                "summary": event.summary,
                "payload": event.payload or {},
                "created_at": event.created_at,
            }
            for event in agent_events
        ],
    }


def summary(db: Session) -> dict:
    from .conversation_rules import sweep, thresholds

    now = _now()
    today = datetime.combine(now.date(), time.min)
    cfg = thresholds(db)
    timeout = cfg["wait_timeout"]["minutes"] * 60
    # 概览页同样触发一次规则扫描，保证数字与定时任务一致。
    if sweep(db, now=now, cfg=cfg)["processed"]:
        db.commit()
    counts = {
        mode: (
            db.query(func.count(ChatSession.session_id))
            .filter(
                ChatSession.handling_mode == mode,
                not_eval_session(ChatSession.session_id),
            )
            .scalar()
            or 0
        )
        for mode in ("ai", "waiting_human", "human", "silent", "closed")
    }
    waiting = (
        db.query(ChatSession)
        .filter(
            ChatSession.handling_mode == "waiting_human",
            ChatSession.waiting_since.isnot(None),
            not_eval_session(ChatSession.session_id),
        )
        .all()
    )
    overdue = sum(
        1
        for session in waiting
        if (now - session.waiting_since).total_seconds() > timeout
    )
    today_closed = (
        db.query(func.count(ChatSession.session_id))
        .filter(
            ChatSession.handling_mode == "closed",
            ChatSession.closed_at >= today,
            not_eval_session(ChatSession.session_id),
        )
        .scalar()
        or 0
    )
    return {
        "ai": counts["ai"],
        "waiting_human": counts["waiting_human"],
        "human": counts["human"],
        "silent": counts["silent"],
        "closed": counts["closed"],
        "overdue": overdue,
        "today_closed": int(today_closed),
    }
