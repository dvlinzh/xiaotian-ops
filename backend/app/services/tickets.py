from __future__ import annotations

import math
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    ChatSession,
    ConversationMessage,
    Order,
    RefundRule,
    Ticket,
    TicketEvent,
    TicketSupplement,
    User,
)
from .rules import RefundQuote

OPEN_STATUSES = ("new", "in_review", "evidence_needed", "escalated", "refund_pending")

# 评测会话用 EVAL- 前缀，是评测机内部数据，不进工作台任何列表、计数、派单与扫描。
# 全仓库只在这里定义前缀；各处一律靠 is_eval_session / not_eval_session 过滤，
# 不能靠 handling_mode=closed（评测会话关闭后 counts 仍会算进去）。
EVAL_SESSION_PREFIX = "EVAL-"


def is_eval_session(session_id: str | None) -> bool:
    return bool(session_id) and session_id.startswith(EVAL_SESSION_PREFIX)


def not_eval_session(column):
    """SQL 过滤条件：session_id 为空（非会话工单）或不是评测会话。"""
    return or_(column.is_(None), ~column.startswith(EVAL_SESSION_PREFIX))


# docs/ticket-schema.md：材料状态与关闭原因的统一枚举（任务 2.8）。
EVIDENCE_STATUSES = (
    "none",
    "requested",
    "provided",
    "asked_once_not_provided",
    "suspected_fabrication",
)
CLOSE_REASONS = (
    "refunded",
    "rejected",
    "customer_withdrew",
    "duplicate",
    "unreachable",
    "other",
)

# 对客文案：申请类型与状态中文（08 §6）；closed+customer_withdrew 对客说「已取消」。
INTENT_LABELS = {
    "refund": "退款申请",
    "reschedule": "改期申请",
    "complaint": "投诉",
    "invoice": "发票申请",
    "inquiry": "咨询",
    "other": "其他申请",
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
    "invalidated": "已失效",
    "needs_review": "待复核",
}


def ticket_kind_text(ticket: "Ticket") -> str:
    return INTENT_LABELS.get(ticket.intent or "", "其他申请")


def ticket_status_text(ticket: "Ticket") -> str:
    if ticket.status == "closed" and ticket.close_reason == "customer_withdrew":
        return "已取消"
    return STATUS_LABELS.get(ticket.status or "", ticket.status or "")

ALLOWED_TRANSITIONS = {
    "assign": {"new"},
    "open": {"new"},
    "request_evidence": {"in_review"},
    "evidence_provided": {"evidence_needed"},
    "escalate": {"in_review", "evidence_needed"},
    # bot 建单走状态机（缺口 #9）：system 角色从 new 出发，不直写终态。
    "bot_escalate": {"new"},
    "bot_request_evidence": {"new"},
    # 顾客撤回：客服还没做决定前都可撤（08 §4.1）；是否已决策由条件更新再判一次。
    "bot_withdraw": {"new", "in_review", "evidence_needed"},
    "approve": {"in_review", "escalated"},
    # refund_pending → rejected（缺口 #8）：执行失败或顾客撤回。
    "reject": {"in_review", "escalated", "refund_pending"},
    "execute": {"refund_pending"},
    "close": {"new", "in_review", "evidence_needed", "escalated", "refund_pending", "refunded", "rejected"},
}

# 摘要关键事实的合法来源类型（docs/ticket-schema.md「AI 摘要」）。
FACT_SOURCE_TYPES = ("conversation", "order", "rule", "rules_engine")


def ticket_no_for(ticket_id: int) -> str:
    """工单号来自自增主键，不来自行数（任务 2.7：并发下 count(*) 会撞号）。"""
    return f"T-{1042 + ticket_id}"


def add_event(
    db: Session,
    ticket: Ticket,
    actor: User | None,
    action: str,
    before: str,
    after: str,
    note: str = "",
) -> TicketEvent:
    event = TicketEvent(
        ticket_id=ticket.id,
        actor_id=actor.id if actor else None,
        actor_role=actor.role if actor else "system",
        action=action,
        before=before,
        after=after,
        note=note,
    )
    db.add(event)
    return event


def _open_count(db: Session, agent_id: int) -> int:
    return (
        db.query(func.count(Ticket.id))
        .filter(
            Ticket.assignee_id == agent_id,
            Ticket.status.in_(OPEN_STATUSES),
            not_eval_session(Ticket.session_id),
        )
        .scalar()
        or 0
    )


def _last_assigned_at(db: Session, agent_id: int) -> datetime:
    return (
        db.query(func.max(Ticket.assigned_at))
        .filter(Ticket.assignee_id == agent_id)
        .scalar()
        or datetime.min
    )


def pick_agent(db: Session, role: str = "agent") -> User | None:
    """未结工单最少的在线客服优先；并列时轮转（距上次分配最久的先拿）。"""
    users = db.query(User).filter(User.role == role, User.status == "online").all()
    if not users:
        return None
    return min(users, key=lambda u: (_open_count(db, u.id), _last_assigned_at(db, u.id)))


def assign_ticket(db: Session, ticket: Ticket, actor: User | None = None) -> Ticket:
    """自动分配只设置 assignee，不改变工单状态；客服打开（open）后才进入 in_review。"""
    if ticket.status != "new" or ticket.assignee_id is not None:
        return ticket
    target = pick_agent(db, "agent")
    if target is None:
        return ticket
    ticket.assignee_id = target.id
    ticket.assigned_at = datetime.utcnow()
    add_event(db, ticket, actor, "assign", ticket.status, ticket.status, f"自动分配给 {target.name}")
    return ticket


def assign_unassigned_tickets(db: Session) -> int:
    """有客服上线后，把无人值班期间积压的 new 工单按创建时间从旧到新分配出去。"""
    pending = (
        db.query(Ticket)
        .filter(
            Ticket.status == "new",
            Ticket.assignee_id.is_(None),
            not_eval_session(Ticket.session_id),
        )
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
        .all()
    )
    assigned = 0
    for ticket in pending:
        assign_ticket(db, ticket)
        if ticket.assignee_id is not None:
            assigned += 1
    return assigned


def find_open_ticket(db: Session, order_id: int) -> Ticket | None:
    return (
        db.query(Ticket)
        .filter(
            Ticket.order_id == order_id,
            Ticket.open_order_id == order_id,
            Ticket.status.in_(OPEN_STATUSES),
        )
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .first()
    )


def add_supplement(
    db: Session,
    ticket: Ticket,
    content: str,
    *,
    source: str = "customer",
    session_id: str | None = None,
) -> TicketSupplement:
    """顾客/人工的追加信息写成独立补充条目，不并入原摘要（任务 2.3b）。"""
    supplement = TicketSupplement(
        ticket_id=ticket.id,
        session_id=session_id,
        content=content,
        source=source,
    )
    db.add(supplement)
    db.flush()
    supplement.supplement_no = f"SUP-{supplement.id}"
    add_event(db, ticket, None, "supplement", "", "", f"补充信息（{source}）：{content[:80]}")
    return supplement


def _check_fact(
    fact: dict,
    *,
    customer_request: str,
    order: Order | None,
    rule: RefundRule | None,
    quote: RefundQuote | None,
) -> str | None:
    """校验单条关键事实：来源类型、来源引用、quote 子串、金额与订单号。返回失败原因或 None。"""
    text = str(fact.get("text") or "")
    source_type = fact.get("source_type")
    source_ref = str(fact.get("source_ref") or "")
    quote_text = str(fact.get("quote") or "")
    if not text:
        return "事实内容为空"
    if source_type not in FACT_SOURCE_TYPES:
        return f"未知来源类型：{source_type}"
    if not quote_text:
        return "缺少 quote 原话片段"
    if source_type == "conversation":
        if not customer_request or quote_text not in customer_request:
            return "quote 不在顾客原话中"
        return None
    if source_type == "order":
        if order is None:
            return "工单没有关联订单"
        fields = [f.strip() for f in source_ref.split(",") if f.strip()]
        if not fields:
            return "缺少订单字段引用"
        for field in fields:
            value = getattr(order, field, None)
            if value is None:
                return f"订单字段不存在：{field}"
            rendered = f"{value:.2f}" if isinstance(value, float) else str(value)
            if rendered not in text:
                return f"事实与订单字段 {field} 不一致"
        return None
    if source_type == "rule":
        if rule is None:
            return "工单没有关联退款规则"
        if source_ref != f"refund_rules:{rule.id}":
            return "规则来源引用不一致"
        return None if quote_text in (rule.policy_text or "") else "quote 不在政策原文中"
    # rules_engine
    if quote is None:
        return "工单没有规则引擎报价"
    if source_ref != f"quote:{quote.rule_id}":
        return "报价来源引用不一致"
    return None if f"{quote.refundable_amount:.2f}" in text else "事实金额与规则引擎报价不一致"


def bind_key_facts(
    ticket: Ticket,
    *,
    customer_request: str,
    order: Order | None,
    rule: RefundRule | None,
    quote: RefundQuote | None,
) -> Ticket:
    """程序校验摘要关键事实（supported 由程序写入，不接受模型自报）；失败写 blocked 与 blocked_reasons。"""
    facts = list(ticket.key_facts or [])
    reasons: list[dict] = []
    for index, raw in enumerate(facts):
        fact = dict(raw)
        reason = _check_fact(
            fact,
            customer_request=customer_request,
            order=order,
            rule=rule,
            quote=quote,
        )
        fact["supported"] = reason is None
        facts[index] = fact
        if reason:
            reasons.append(
                {
                    "fact": fact.get("text", ""),
                    "source_ref": fact.get("source_ref", ""),
                    "reason": reason,
                }
            )
    ticket.key_facts = facts
    ticket.blocked = bool(reasons)
    ticket.blocked_reasons = reasons
    return ticket


def verify_snapshot(
    order: Order | None,
    rule: RefundRule | None,
    quote: RefundQuote | None,
    *,
    order_id: int | None = None,
    refundable_amount: float | None = None,
    rule_version: str = "",
) -> dict:
    """三项核验：订单号、金额、政策版本与快照是否一致（由程序计算，不接受模型自报）。"""
    notes: list[str] = []
    order_match = order is not None and (order_id is None or order.id == order_id)
    if not order_match:
        notes.append("订单不存在或与工单不一致")
    expected_amount = quote.refundable_amount if quote is not None else refundable_amount
    if expected_amount is None:
        amount_match = order is None and refundable_amount in (None, 0.0)
    else:
        actual = refundable_amount if refundable_amount is not None else expected_amount
        amount_match = abs(float(actual) - float(expected_amount)) < 0.005
        if not amount_match:
            notes.append("工单可退金额与规则引擎报价不一致")
    if rule is None:
        policy_version_match = not rule_version
    else:
        policy_version_match = rule_version in ("", rule.version)
        if not policy_version_match:
            notes.append("工单政策版本与后台规则不一致")
    return {
        "order_match": order_match,
        "amount_match": amount_match,
        "policy_version_match": policy_version_match,
        "notes": notes,
    }


def derive_priority(
    *,
    blocked: bool = False,
    reason_category: str = "other",
    refundable_amount: float = 0.0,
    intent: str = "other",
) -> str:
    """工单优先级风险规则（缺口 #7）：金额阈值、投诉、核验失败 → high/urgent。"""
    from ..config import settings

    if blocked:
        return "urgent"
    if intent == "complaint" or reason_category == "complaint":
        return "high"
    if refundable_amount and refundable_amount >= settings.priority_high_amount:
        return "high"
    return "normal"


def create_ticket(
    db: Session,
    order: Order,
    rule: RefundRule | None,
    quote: RefundQuote | None,
    customer_request: str,
    normalized_request: str,
    reason_category: str,
    *,
    session_id: str | None = None,
    created_by: str = "bot",
    summary: str = "",
    key_facts: list | None = None,
    evidence_status: str = "none",
    evidence_items: list | None = None,
    evidence_notes: str = "",
    status: str = "new",
    priority: str | None = None,
    intent: str = "other",
    source: str = "other",
    handoff_summary: str = "",
    task_id: int | None = None,
) -> Ticket:
    if evidence_status not in EVIDENCE_STATUSES:
        raise HTTPException(status_code=400, detail=f"未知材料状态：{evidence_status}")
    supplement_source = "human" if created_by == "human" else "customer"
    # ADR-004：同一订单只允许一张未结工单；再次申请或补充写入原工单，不新建。
    existing = find_open_ticket(db, order.id)
    if existing is not None:
        content = customer_request or normalized_request
        if content:
            add_supplement(
                db, existing, content, source=supplement_source, session_id=session_id
            )
        existing._created_this_call = False
        return existing

    refundable = quote.refundable_amount if quote else 0.0
    now = datetime.utcnow()
    ticket = Ticket(
        order_id=order.id,
        open_order_id=order.id if status in OPEN_STATUSES else None,
        session_id=session_id,
        task_id=task_id,
        created_by=created_by,
        status=status,
        # 优先级风险规则（缺口 #7）；显式传入的 priority 仍被尊重（种子/特殊场景）。
        priority=priority or derive_priority(
            blocked=False,
            reason_category=reason_category,
            refundable_amount=refundable,
            intent=intent,
        ),
        intent=intent,
        source=source,
        customer_request=customer_request,
        normalized_request=normalized_request,
        reason_category=reason_category,
        # 顾客没有明确说出希望退多少时留空；不把实付金额伪装成顾客诉求。
        requested_amount=None,
        refundable_amount=refundable,
        rule_id=rule.id if rule else None,
        rule_version=rule.version if rule else "",
        policy_text=rule.policy_text if rule else "",
        # 规则快照补全（缺口 #6）。
        rule_source=rule.source if rule else "",
        rule_refund_window_hours=rule.refund_window_hours if rule else None,
        rule_fee_rate=rule.fee_rate if rule else None,
        rule_evidence_required=bool(rule.evidence_required) if rule else False,
        rule_evidence_types=list(rule.evidence_types or []) if rule else [],
        summary=summary,
        key_facts=key_facts or [],
        evidence_status=evidence_status,
        evidence_items=list(evidence_items or []),
        evidence_notes=evidence_notes,
        handoff_summary=handoff_summary,
        # SLA 可配置（缺口 #12）。
        first_response_due_at=now + timedelta(minutes=settings.sla_first_response_minutes),
        resolve_due_at=now + timedelta(minutes=settings.sla_resolution_minutes),
    )
    savepoint = db.begin_nested()
    try:
        db.add(ticket)
        db.flush()
        savepoint.commit()
    except IntegrityError:
        savepoint.rollback()
        existing = find_open_ticket(db, order.id)
        if existing is None:
            raise
        content = customer_request or normalized_request
        if content:
            add_supplement(
                db, existing, content, source=supplement_source, session_id=session_id
            )
        existing._created_this_call = False
        return existing
    ticket.ticket_no = ticket_no_for(ticket.id)
    # 三项核验以写入时的订单 / 规则 / 报价为准计算，不写死。
    ticket.verification = verify_snapshot(
        order,
        rule,
        quote,
        order_id=ticket.order_id,
        refundable_amount=ticket.refundable_amount,
        rule_version=ticket.rule_version,
    )
    ticket.verified_at = now
    ticket.snapshot_ref = f"order:{ticket.order_id},rule:{ticket.rule_id or ''},version:{ticket.rule_version}"
    bind_key_facts(
        ticket,
        customer_request=customer_request,
        order=order,
        rule=rule,
        quote=quote,
    )
    add_event(db, ticket, None, "create", "", status, f"{created_by} 创建工单")
    if status == "new":
        # 会话 owner 是权威归属；投诉工单仍走轮转/主管，不在这里改写。
        owner = None
        if session_id and intent != "complaint":
            session = db.get(ChatSession, session_id)
            if session is not None and session.owner_id:
                owner = db.get(User, session.owner_id)
        if owner is not None:
            ticket.assignee_id = owner.id
            ticket.assigned_at = now
            add_event(
                db, ticket, None, "assign", status, status, f"分配给会话 owner {owner.name}"
            )
        else:
            assign_ticket(db, ticket)
    ticket._created_this_call = True
    return ticket


def transition_ticket(
    db: Session,
    ticket: Ticket,
    action: str,
    actor: User | None,
    *,
    note: str = "",
    refund_amount: float | None = None,
    close_reason: str | None = None,
    rule_confirmed: bool = False,
) -> Ticket:
    allowed = ALLOWED_TRANSITIONS.get(action)
    if not allowed:
        raise HTTPException(status_code=400, detail=f"未知动作：{action}")
    if ticket.status not in allowed:
        raise HTTPException(
            status_code=409,
            detail=f"工单当前状态 {ticket.status} 不能执行 {action}",
        )

    role = actor.role if actor else "system"
    if (
        action in ("approve", "reject")
        and ticket.status == "escalated"
        and role not in ("supervisor", "developer")
    ):
        raise HTTPException(status_code=403, detail="升级工单只能由主管批准或拒绝")
    if action in ("request_evidence", "evidence_provided", "escalate"):
        if role not in ("agent", "supervisor", "developer", "system"):
            raise HTTPException(status_code=403, detail="没有权限处理工单")
    if action in ("bot_escalate", "bot_request_evidence", "bot_withdraw") and role != "system":
        raise HTTPException(status_code=403, detail="bot 建单转换只允许系统执行")
    if action in ("open", "approve", "reject", "execute", "close"):
        if role not in ("agent", "supervisor", "developer"):
            raise HTTPException(status_code=403, detail="没有权限处理工单")
    # 关闭规则（缺口 #10）：非当前处理人不能关闭，主管可越过。
    if action == "close" and actor and actor.role not in ("supervisor", "developer"):
        if ticket.assignee_id is not None and ticket.assignee_id != actor.id:
            raise HTTPException(status_code=403, detail="只能由工单处理人关闭；如需他人处理请先转主管")
    # 批准门禁（任务 2.6）：blocked 为真时服务端拒绝批准；judge_status 不参与门禁，仅展示。
    if action == "approve" and ticket.blocked:
        raise HTTPException(status_code=409, detail="证据绑定未通过（blocked），不能批准；请先补齐来源或转主管")
    if action == "approve" and not rule_confirmed:
        raise HTTPException(status_code=400, detail="批准前需要客服确认已核对规则与政策版本（rule_confirmed）")
    if action in ("approve", "execute") and refund_amount is not None:
        if (
            not math.isfinite(refund_amount)
            or abs(refund_amount - ticket.refundable_amount) > 0.005
        ):
            raise HTTPException(
                status_code=400,
                detail=f"退款金额必须等于规则可退金额 ¥{ticket.refundable_amount:.2f}",
            )
    if action == "open":
        missing = [
            label
            for label, value in (
                ("订单", ticket.order_id),
                ("顾客诉求", ticket.customer_request),
                ("情况摘要", ticket.summary),
                ("规则快照", ticket.rule_version),
                ("三项核验", ticket.verification or None),
            )
            if not value
        ]
        if missing:
            raise HTTPException(
                status_code=409,
                detail=f"工单必备字段不完整（缺少：{'、'.join(missing)}），不能进入处理中",
            )
    if action == "close" and close_reason not in CLOSE_REASONS:
        raise HTTPException(
            status_code=400,
            detail=f"必须提供关闭原因，取值：{'、'.join(CLOSE_REASONS)}",
        )
    if (
        action == "close"
        and close_reason == "refunded"
        and ticket.status != "refunded"
    ):
        raise HTTPException(status_code=400, detail="只有已退款工单可以使用已退款关闭原因")

    before = ticket.status
    if action == "bot_withdraw":
        # 顾客撤回（08 §4.1）：条件更新保证并发安全——客服恰好已做决定时 rowcount=0，
        # 以先落库的一方为准，撤回失败由工具转 cancel_not_allowed。
        now = datetime.utcnow()
        updated = (
            db.query(Ticket)
            .filter(
                Ticket.id == ticket.id,
                Ticket.status.in_(tuple(allowed)),
                Ticket.decision.is_(None),
                Ticket.approved_at.is_(None),
                Ticket.executed_at.is_(None),
            )
            .update(
                {
                    Ticket.status: "closed",
                    Ticket.close_reason: "customer_withdrew",
                    Ticket.open_order_id: None,
                    Ticket.closed_at: now,
                    Ticket.updated_at: now,
                },
                synchronize_session=False,
            )
        )
        if not updated:
            db.expire(ticket)
            raise HTTPException(
                status_code=409, detail="工单已被客服处理，不能撤回，需要转人工"
            )
        db.refresh(ticket)
        add_event(
            db,
            ticket,
            actor,
            action,
            before,
            ticket.status,
            note or "顾客在对话中撤回退款申请",
        )
        return ticket
    if action == "open":
        ticket.status = "in_review"
        if ticket.assignee_id is None:
            ticket.assignee_id = actor.id
            ticket.assigned_at = datetime.utcnow()
        # 首响落库（缺口 #12）：首次打开即视为首响。
        if ticket.first_responded_at is None:
            ticket.first_responded_at = datetime.utcnow()
    elif action == "bot_escalate":
        # bot 建单转主管（缺口 #9）：system 角色专用，效果同 escalate；
        # handoff_summary 采用追加式，保留 build_ticket_content 组装好的内容。
        ticket.status = "escalated"
        ticket.priority = "high"
        supervisor = pick_agent(db, "supervisor")
        if supervisor:
            ticket.assignee_id = supervisor.id
            add_event(db, ticket, actor, "assign", before, ticket.status, f"转主管：{supervisor.name}")
        if note:
            ticket.handoff_summary = (
                f"{note}\n{ticket.handoff_summary}" if ticket.handoff_summary else note
            )
    elif action == "bot_request_evidence":
        # bot 建单转待补材料（缺口 #9）：system 角色专用。
        ticket.status = "evidence_needed"
        ticket.evidence_status = "requested"
    elif action == "assign":
        if ticket.assignee_id is None:
            ticket.assignee_id = actor.id
            ticket.assigned_at = datetime.utcnow()
    elif action == "request_evidence":
        ticket.status = "evidence_needed"
        ticket.evidence_status = "requested"
    elif action == "evidence_provided":
        ticket.status = "in_review"
        ticket.evidence_status = "provided"
    elif action == "escalate":
        ticket.status = "escalated"
        ticket.priority = "high"
        supervisor = pick_agent(db, "supervisor")
        if supervisor:
            ticket.assignee_id = supervisor.id
        if note:
            ticket.handoff_summary = note
    elif action == "approve":
        ticket.status = "refund_pending"
        ticket.execution_status = "pending"
        ticket.decision = "refund"
        ticket.decision_reason = note
        ticket.approved_by_id = actor.id if actor else None
        ticket.approved_at = datetime.utcnow()
        ticket.refund_amount = refund_amount if refund_amount is not None else ticket.refundable_amount
    elif action == "reject":
        ticket.status = "rejected"
        ticket.open_order_id = None
        ticket.decision = "reject"
        ticket.decision_reason = note
    elif action == "execute":
        ticket.status = "refunded"
        ticket.open_order_id = None
        ticket.execution_status = "executed"
        ticket.execution_ref = f"SIM-{ticket.ticket_no}"
        ticket.executed_by_id = actor.id if actor else None
        ticket.executed_at = datetime.utcnow()
        ticket.refund_amount = refund_amount if refund_amount is not None else ticket.refundable_amount
    elif action == "close":
        ticket.status = "closed"
        ticket.open_order_id = None
        ticket.closed_by_id = actor.id if actor else None
        ticket.closed_at = datetime.utcnow()
        ticket.close_reason = close_reason
        # 关闭时自动附上已有证据（缺口 #10）：退款单号、顾客消息、规则快照。
        notes = [note] if note else []
        if close_reason == "refunded" and ticket.execution_ref:
            notes.append(f"退款单号：{ticket.execution_ref}")
        if close_reason == "duplicate":
            related = (
                db.query(Ticket)
                .filter(Ticket.order_id == ticket.order_id, Ticket.id != ticket.id)
                .order_by(Ticket.created_at.desc(), Ticket.id.desc())
                .first()
            )
            if related:
                notes.append(f"关联原工单：{related.ticket_no}")
        if ticket.session_id:
            messages = (
                db.query(ConversationMessage)
                .filter(
                    ConversationMessage.session_id == ticket.session_id,
                    ConversationMessage.role == "user",
                )
                .order_by(ConversationMessage.created_at.asc())
                .limit(2)
                .all()
            )
            for message in messages:
                notes.append(f"顾客消息：{message.content[:120]}")
        if ticket.rule_version:
            notes.append(f"规则快照：{ticket.rule_version} {ticket.policy_text[:80]}")
        ticket.close_note = "\n".join(notes)

    add_event(db, ticket, actor, action, before, ticket.status, note)
    ticket.updated_at = datetime.utcnow()
    # 工单状态变更后重算观察信号（如工单被驳回）；失败不阻断工单流转。
    if ticket.session_id:
        try:
            from .signals import reevaluate_session

            reevaluate_session(db, ticket.session_id)
        except Exception:  # noqa: BLE001 - 信号评估失败不影响工单流转
            pass
    return ticket


def list_tickets(db: Session, status: str | None = None) -> list[Ticket]:
    query = db.query(Ticket).filter(not_eval_session(Ticket.session_id))
    if status:
        query = query.filter(Ticket.status == status)
    return query.order_by(Ticket.created_at.asc()).all()
