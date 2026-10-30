"""新主链（agent/core）的工具层。

每个工具返回 ``ToolResult``：成功带数据与可写入事实本的候选事实，失败带
``ToolError``（code/message/details），节点不解析自由文本。工具不直接写事实本，
由 ``act`` 统一落库并绑定来源。
"""

from __future__ import annotations

import inspect
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    ConversationTask,
    Order,
    Product,
    ProductAvailability,
    RefundRule,
    RescheduleRule,
    Ticket,
)
from ..services import conversation_state
from ..services.rules import RefundQuote, quote_refund as compute_refund_quote
from ..services.tickets import (
    OPEN_STATUSES,
    add_event,
    create_ticket,
)
from .knowledge import get_knowledge_source
from .tools import build_ticket_content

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

PRIORITIES = ("low", "normal", "high", "urgent")


@dataclass
class ToolError:
    code: str
    message: str
    details: dict = field(default_factory=dict)


@dataclass
class ToolResult:
    tool: str
    ok: bool
    data: object = None
    error: ToolError | None = None
    facts: list[dict] = field(default_factory=list)


def _ok(tool: str, data: object = None, facts: list[dict] | None = None) -> ToolResult:
    return ToolResult(tool=tool, ok=True, data=data, facts=list(facts or []))


def _fail(
    tool: str, code: str, message: str, **details
) -> ToolResult:
    return ToolResult(
        tool=tool, ok=False, error=ToolError(code=code, message=message, details=details)
    )


def _fact(
    key: str, value: object, source_ref: str, quote: str = "", source_type: str = "tool"
) -> dict:
    return {
        "key": key,
        "value": value,
        "source_type": source_type,
        "source_ref": source_ref,
        "quote": quote,
    }


def _product_data(product: Product | None) -> dict:
    if product is None:
        return {}
    return {
        "id": product.id,
        "name": product.name,
        "category": product.category or "",
        "description": product.description or "",
        "price": round(float(product.price or 0), 2),
        "scenic_area_id": product.scenic_area_id or "",
        "customer_page_url": product.customer_page_url or "",
    }


# --- 4.1 订单查询（order_query SOP 唯一能力） ---

# 异常码：工具失败只有这四种，不由自由文本表达。
ORDER_ANOMALY_CODES = frozenset(
    {"not_found", "data_inconsistent", "payment_anomaly", "tool_error"}
)
PAID_UNUSED_STATUSES = ("已支付未使用", "已支付", "待出行")
# 状态事实（设计 07 §2.4）：每种状态只返回对应可读事实，异常状态只返回异常码。
STATUS_FACT_FIELDS = {
    "待支付": ("pay_entry",),
    "已完成": ("after_sale_entry",),
    "已取消": (),
    "退款中": ("refund_status",),
    "已退款": ("refund_status",),
}
STATUS_ENTRY_TEXT = {
    "pay_entry": "订单详情页可继续支付",
    "after_sale_entry": "可通过订单详情发起售后",
}


def _booking_date(order: Order) -> str:
    moment = order.created_at or order.travel_time
    return moment.date().isoformat() if moment else ""


def _order_display(order: Order) -> dict:
    """候选与订单数据：只放展示白名单字段（数量缺失时省略，不编造）。"""
    product = order.product
    return {
        "order_no": order.order_no,
        "product_name": product.name if product is not None else "",
        "booking_date": _booking_date(order),
        "status": order.status,
        "customer_name": order.customer_name,
        "amount": round(float(order.paid_amount or 0), 2),
    }


def _order_data(order: Order) -> dict:
    return {
        **_order_display(order),
        "travel_time": order.travel_time.isoformat() if order.travel_time else "",
        "refund_status": (
            "退款处理中" if order.status == "退款中"
            else "已退款" if order.status == "已退款"
            else ""
        ),
        "product": _product_data(order.product),
    }


def _status_fields(order: Order) -> tuple[str, ...]:
    if order.status in PAID_UNUSED_STATUSES:
        return ("travel_time", "product_name")
    return STATUS_FACT_FIELDS.get(order.status, ())


def _order_facts(order: Order) -> list[dict]:
    """写事实本：恒写标识 + 白名单内的基础字段，再追加该状态的可读事实。

    ``quantity`` 在订单表没有字段，无法给出真实值时从事实里省略（不固定假 1）。
    """
    ref = f"order:{order.order_no}"
    product = order.product
    facts = [
        _fact("order.order_no", order.order_no, ref, order.order_no),
        _fact("order.status", order.status, ref),
        _fact("order.amount", round(float(order.paid_amount or 0), 2), ref),
        _fact("order.booking_date", _booking_date(order), ref),
        _fact("order.customer_name", order.customer_name, ref),
    ]
    for field in _status_fields(order):
        if field == "travel_time":
            facts.append(
                _fact("order.travel_time", order.travel_time.isoformat(), ref)
            )
        elif field == "product_name":
            name = product.name if product is not None else ""
            facts.append(_fact("order.product_name", name, ref))
        elif field in STATUS_ENTRY_TEXT:
            facts.append(_fact(f"order.{field}", STATUS_ENTRY_TEXT[field], ref))
        elif field == "refund_status":
            value = "退款处理中" if order.status == "退款中" else "已退款"
            facts.append(_fact("order.refund_status", value, ref))
    return facts


def _order_anomaly(order: Order) -> str | None:
    """异常状态只返回异常码：产品表不一致、支付状态缺失 / 金额矛盾。"""
    product = order.product
    if product is None or product.id != order.product_id:
        return "data_inconsistent"
    status = (order.status or "").strip()
    paid = float(order.paid_amount or 0)
    if not status:
        return "payment_anomaly"
    if status == "待支付" and paid > 0:
        return "payment_anomaly"
    if status in PAID_UNUSED_STATUSES and paid <= 0:
        return "payment_anomaly"
    return None


def list_orders(db: Session, phone: str) -> ToolResult:
    """按手机号列候选订单；只返回展示白名单字段与标识，不做身份校验。"""
    phone = (phone or "").strip()
    if not phone:
        return _fail("list_orders", "invalid_input", "缺少手机号")
    orders = (
        db.query(Order)
        .filter(Order.customer_phone == phone)
        .order_by(Order.travel_time.asc(), Order.id.asc())
        .all()
    )
    return _ok("list_orders", [_order_display(order) for order in orders])


def get_order(db: Session, order_no: str, phone: str = "") -> ToolResult:
    """按订单号定位订单；订单号视为持有凭证，手机号可选但提供则必须匹配。"""
    order_no = (order_no or "").strip()
    phone = (phone or "").strip()
    if not order_no:
        return _fail("get_order", "invalid_input", "需要提供订单号")
    query = db.query(Order).filter(Order.order_no == order_no)
    if phone:
        query = query.filter(Order.customer_phone == phone)
    orders = query.all()
    if not orders:
        message = (
            "没有找到同时匹配该订单号与手机号的订单"
            if phone
            else "没有找到该订单号"
        )
        return _fail("get_order", "not_found", message, order_no=order_no)
    if len(orders) > 1:
        return _fail(
            "get_order", "data_inconsistent", "同一订单号存在多条记录", order_no=order_no
        )
    order = orders[0]
    anomaly = _order_anomaly(order)
    if anomaly is not None:
        return _fail(
            "get_order", anomaly, "该订单当前无法展示详情", order_no=order_no
        )
    return _ok("get_order", _order_data(order), _order_facts(order))


# --- 4.2 产品、知识库与余位 ---


def get_product(
    db: Session,
    product_id: int | None = None,
    name: str | None = None,
) -> ToolResult:
    """按产品 id 或名称查产品；返回产品 id、景区 id、对客页链接等事实。"""
    product: Product | None = None
    if product_id is not None:
        try:
            product = db.get(Product, int(product_id))
        except (TypeError, ValueError):
            return _fail("get_product", "invalid_input", "产品 id 无效")
    elif name:
        text = name.strip()
        product = (
            db.query(Product)
            .filter(Product.name == text)
            .order_by(Product.id.asc())
            .first()
        )
        if product is None:
            product = (
                db.query(Product)
                .filter(Product.name.contains(text))
                .order_by(Product.id.asc())
                .first()
            )
    else:
        return _fail("get_product", "invalid_input", "需要产品 id 或产品名称")
    if product is None:
        return _fail(
            "get_product", "not_found", "没有找到该产品", product_id=product_id, name=name
        )
    ref = f"product:{product.id}"
    facts = [
        _fact("product.id", product.id, ref),
        _fact("product.name", product.name, ref),
        _fact("product.scenic_area_id", product.scenic_area_id or "", ref),
        _fact("product.customer_page_url", product.customer_page_url or "", ref),
        _fact("product.price", round(float(product.price or 0), 2), ref),
    ]
    return _ok("get_product", _product_data(product), facts)


def search_knowledge(db: Session, query: str, limit: int = 5) -> ToolResult:
    """全文检索仓库 Markdown；返回路径、标题与片段，不编造文档内容。"""
    del db  # 知识源与数据库无关；保留参数让工具调用签名一致
    query = (query or "").strip()
    if not query:
        return _fail("search_knowledge", "invalid_input", "缺少检索关键词")
    source = get_knowledge_source()
    chunks = source.search(query, limit=limit)
    data = [
        {
            "doc_id": chunk.doc_id,
            "title": chunk.title,
            "path": chunk.path,
            "text": chunk.text,
            "score": chunk.score,
        }
        for chunk in chunks
    ]
    facts = [
        {
            "key": f"doc:{chunk.doc_id}",
            "value": chunk.text,
            "source_type": "document",
            "source_ref": chunk.doc_id,
            "quote": chunk.text[:200],
        }
        for chunk in chunks
    ]
    return _ok("search_knowledge", data, facts)


def check_availability(db: Session, product_id: int, date: str) -> ToolResult:
    """查询某产品某日期的余位；没有记录时返回缺数据，不编造余位。"""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", (date or "").strip()):
        return _fail("check_availability", "invalid_input", "日期必须是 YYYY-MM-DD")
    date = date.strip()
    try:
        product = db.get(Product, int(product_id))
    except (TypeError, ValueError):
        return _fail("check_availability", "invalid_input", "产品 id 无效")
    if product is None:
        return _fail("check_availability", "not_found", "没有找到该产品")
    row = (
        db.query(ProductAvailability)
        .filter(
            ProductAvailability.product_id == product.id,
            ProductAvailability.slot_date == date,
        )
        .first()
    )
    if row is None:
        return _ok(
            "check_availability",
            {
                "product_id": product.id,
                "date": date,
                "known": False,
                "remaining": None,
                "note": "没有该日期的余位数据",
            },
        )
    ref = f"product:{product.id}:availability:{date}"
    facts = [
        _fact("availability.date", date, ref),
        _fact("availability.remaining", row.remaining, ref),
    ]
    return _ok(
        "check_availability",
        {
            "product_id": product.id,
            "date": date,
            "known": True,
            "remaining": row.remaining,
        },
        facts,
    )


# --- 4.3 报价与政策 ---


def _active_rule(db: Session, model, product_id: int):
    return (
        db.query(model)
        .filter(model.product_id == product_id, model.active.is_(True))
        .order_by(model.created_at.desc())
        .first()
    )


def quote_refund(db: Session, order: Order, now: datetime | None = None) -> ToolResult:
    """按订单、出行时间与后台规则计算可退金额与手续费；模型不参与计算。"""
    if order is None:
        return _fail("quote_refund", "invalid_input", "需要先定位订单")
    rule = _active_rule(db, RefundRule, order.product_id)
    if rule is None:
        return _fail(
            "quote_refund",
            "not_found",
            "没有该产品的退款规则，不能报价",
            product_id=order.product_id,
        )
    quote = compute_refund_quote(order, rule, now=now)
    ref = f"quote:{order.order_no}"
    data = {
        "order_no": order.order_no,
        "eligible": quote.eligible,
        "refundable_amount": quote.refundable_amount,
        "fee_amount": quote.fee_amount,
        "rule_version": quote.rule_version,
        "policy_text": quote.policy_text,
        "evidence_required": quote.evidence_required,
        "evidence_types": list(quote.evidence_types),
        "reason": quote.reason,
    }
    facts = [
        _fact("refund.eligible", quote.eligible, ref),
        _fact("refund.refundable_amount", quote.refundable_amount, ref),
        _fact("refund.fee_amount", quote.fee_amount, ref),
        _fact("refund.policy_text", quote.policy_text, ref, quote.policy_text),
        _fact("refund.rule_version", quote.rule_version, ref),
        _fact("refund.evidence_required", quote.evidence_required, ref),
    ]
    if quote.reason:
        facts.append(_fact("refund.reason", quote.reason, ref))
    return _ok("quote_refund", data, facts)


def get_policy(db: Session, product_id: int, kind: str = "refund") -> ToolResult:
    """读取退款或改期政策原文与版本；政策只来自 refund_rules / reschedule_rules。"""
    if kind not in ("refund", "reschedule"):
        return _fail("get_policy", "invalid_input", "政策类型只有 refund 或 reschedule")
    try:
        product = db.get(Product, int(product_id))
    except (TypeError, ValueError):
        return _fail("get_policy", "invalid_input", "产品 id 无效")
    if product is None:
        return _fail("get_policy", "not_found", "没有找到该产品", product_id=product_id)
    model = RefundRule if kind == "refund" else RescheduleRule
    rule = _active_rule(db, model, product.id)
    if rule is None:
        return _fail(
            "get_policy",
            "not_found",
            f"没有该产品的{'退款' if kind == 'refund' else '改期'}政策",
            product_id=product.id,
        )
    ref = f"policy:{kind}:{product.id}"
    if kind == "refund":
        data = {
            "kind": kind,
            "product_id": product.id,
            "version": rule.version,
            "policy_text": rule.policy_text,
            "source": rule.source,
            "refund_window_hours": rule.refund_window_hours,
            "fee_rate": rule.fee_rate,
            "evidence_required": bool(rule.evidence_required),
            "evidence_types": list(rule.evidence_types or []),
        }
        facts = [
            _fact("refund.policy_text", rule.policy_text, ref, rule.policy_text),
            _fact("refund.rule_version", rule.version, ref),
        ]
    else:
        data = {
            "kind": kind,
            "product_id": product.id,
            "version": rule.version,
            "policy_text": rule.policy_text,
            "window_hours": rule.window_hours,
            "fee_rate": rule.fee_rate,
        }
        facts = [
            _fact("reschedule.policy_text", rule.policy_text, ref, rule.policy_text),
            _fact("reschedule.rule_version", rule.version, ref),
        ]
    return _ok("get_policy", data, facts)


# --- 4.4 建单：前置条件、幂等与失效工单检查 ---


def _quote_object(rule: RefundRule, quote: object) -> RefundQuote:
    if isinstance(quote, RefundQuote):
        return quote
    payload = dict(quote or {})
    return RefundQuote(
        eligible=bool(payload.get("eligible", True)),
        refundable_amount=round(float(payload.get("refundable_amount") or 0.0), 2),
        fee_amount=round(float(payload.get("fee_amount") or 0.0), 2),
        rule_id=rule.id,
        rule_version=str(payload.get("rule_version") or rule.version),
        policy_text=str(payload.get("policy_text") or rule.policy_text),
        evidence_required=bool(
            payload.get("evidence_required", rule.evidence_required)
        ),
        evidence_types=list(payload.get("evidence_types") or rule.evidence_types or []),
        reason=str(payload.get("reason") or ""),
    )


def create_refund_ticket(
    db: Session,
    *,
    order: Order | None,
    quote: object,
    task: ConversationTask | None,
    session_id: str,
    customer_request: str,
    reason_category: str = "other",
    normalized_request: str = "",
    evidence_status: str = "none",
    confirmed: bool = False,
) -> ToolResult:
    """建退款申请工单：必须已核验、已报价且顾客确认；同一订单幂等。"""
    if not confirmed:
        return _fail(
            "create_refund_ticket", "not_confirmed", "顾客尚未确认，不能建单"
        )
    if not (customer_request or "").strip():
        return _fail("create_refund_ticket", "invalid_input", "缺少顾客诉求")
    if order is None:
        return _fail(
            "create_refund_ticket", "missing_precondition", "未核验订单，不能建单"
        )
    if quote is None:
        return _fail(
            "create_refund_ticket", "missing_precondition", "未取得报价，不能建单"
        )
    rule = _active_rule(db, RefundRule, order.product_id)
    if rule is None:
        return _fail(
            "create_refund_ticket", "not_found", "没有该产品的退款规则，不能建单"
        )
    quote_obj = _quote_object(rule, quote)

    snapshot = (
        dict((task.commitment_ledger or {}).get("quote_snapshot") or {})
        if task is not None
        else {}
    )
    if snapshot:
        same_order = str(snapshot.get("order_no") or "") == str(order.order_no)
        same_amount = (
            abs(
                float(snapshot.get("refundable_amount") or 0.0)
                - quote_obj.refundable_amount
            )
            <= 0.005
        )
        if not (same_order and same_amount):
            return _fail(
                "create_refund_ticket",
                "stale_quote",
                "报价基于旧订单或旧金额，已失效，请重新核验后再建单",
            )

    summary, key_facts, handoff_summary = build_ticket_content(
        order,
        quote_obj,
        reason_category,
        customer_request,
        normalized_request or customer_request,
        evidence_status,
    )
    ticket = create_ticket(
        db,
        order,
        rule,
        quote_obj,
        customer_request,
        normalized_request or customer_request,
        reason_category,
        session_id=session_id,
        created_by="bot",
        summary=summary,
        key_facts=key_facts,
        evidence_status=evidence_status,
        status="new",
        intent="refund",
        source="bot",
        handoff_summary=handoff_summary,
        task_id=task.id if task is not None else None,
    )
    reused = not getattr(ticket, "_created_this_call", True)
    if task is not None:
        ticket_ids = [int(ticket_id) for ticket_id in (task.ticket_ids or [])]
        if ticket.id not in ticket_ids:
            ticket_ids.append(ticket.id)
        task.ticket_ids = ticket_ids

    ref = f"ticket:{ticket.ticket_no}"
    facts = [
        _fact("ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact("ticket.status", ticket.status, ref, source_type="ticket"),
    ]
    return _ok(
        "create_refund_ticket",
        {
            "ticket_id": ticket.id,
            "ticket_no": ticket.ticket_no,
            "status": ticket.status,
            "priority": ticket.priority,
            "refundable_amount": quote_obj.refundable_amount,
            "reused": reused,
            "task_id": ticket.task_id,
        },
        facts,
    )


# --- 4.5 工单进度、优先级与转人工摘要卡 ---


def _ticket_eta(ticket: Ticket) -> str:
    moment = ticket.resolve_due_at
    if moment is None and ticket.created_at is not None:
        moment = ticket.created_at + timedelta(
            minutes=settings.sla_resolution_minutes
        )
    return moment.isoformat() if moment is not None else ""


def _ticket_status_data(ticket: Ticket) -> dict:
    return {
        "ticket_id": ticket.id,
        "ticket_no": ticket.ticket_no,
        "status": ticket.status,
        "status_label": STATUS_LABELS.get(ticket.status, ticket.status),
        "priority": ticket.priority,
        "execution_status": ticket.execution_status,
        "refundable_amount": round(float(ticket.refundable_amount or 0), 2),
        "refund_amount": (
            round(float(ticket.refund_amount), 2)
            if ticket.refund_amount is not None
            else None
        ),
        "eta": _ticket_eta(ticket),
        "task_id": ticket.task_id,
    }


def get_ticket_status(
    db: Session,
    ticket_no: str | None = None,
    order_no: str | None = None,
) -> ToolResult:
    """按工单号或订单号查询工单进度与预计完成时间。"""
    ticket_no = (ticket_no or "").strip()
    order_no = (order_no or "").strip()
    if not ticket_no and not order_no:
        return _fail(
            "get_ticket_status", "invalid_input", "需要工单号或订单号"
        )
    ticket: Ticket | None = None
    if ticket_no:
        ticket = (
            db.query(Ticket).filter(Ticket.ticket_no == ticket_no).first()
        )
    else:
        ticket = (
            db.query(Ticket)
            .join(Order, Ticket.order_id == Order.id)
            .filter(Order.order_no == order_no)
            .order_by(Ticket.created_at.desc(), Ticket.id.desc())
            .first()
        )
    if ticket is None:
        return _fail(
            "get_ticket_status",
            "not_found",
            "没有找到对应工单",
            ticket_no=ticket_no,
            order_no=order_no,
        )
    ref = f"ticket:{ticket.ticket_no}"
    facts = [
        _fact("ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact("ticket.status", ticket.status, ref, source_type="ticket"),
        _fact("ticket.priority", ticket.priority, ref, source_type="ticket"),
        _fact("ticket.eta", _ticket_eta(ticket), ref, source_type="ticket"),
    ]
    return _ok("get_ticket_status", _ticket_status_data(ticket), facts)


def bump_priority(
    db: Session,
    ticket: Ticket | None,
    priority: str = "high",
    reason: str = "",
) -> ToolResult:
    """超时或异常时提高处理优先级；只对未结工单生效。"""
    if priority not in PRIORITIES:
        return _fail(
            "bump_priority",
            "invalid_input",
            f"优先级取值：{'、'.join(PRIORITIES)}",
        )
    if ticket is None:
        return _fail("bump_priority", "missing_precondition", "需要先定位工单")
    if ticket.status not in OPEN_STATUSES:
        return _fail(
            "bump_priority",
            "not_allowed",
            f"工单当前状态 {ticket.status} 不能调整优先级",
        )
    before = ticket.priority
    ticket.priority = priority
    add_event(
        db,
        ticket,
        None,
        "bump_priority",
        before,
        priority,
        reason or "调整优先级",
    )
    db.flush()
    return _ok(
        "bump_priority",
        {
            "ticket_no": ticket.ticket_no,
            "status": ticket.status,
            "priority": ticket.priority,
            "before": before,
        },
    )


def handoff(
    db: Session,
    task: ConversationTask | None,
    reason: str,
    summary: str | None = None,
) -> ToolResult:
    """打包任务、事实、进度与卡点，交给人工接管。"""
    if task is None:
        return _fail("handoff", "missing_precondition", "没有可交接的任务")
    state = conversation_state.load_state(db, task.session_id)
    facts = [
        {
            "key": fact.key,
            "value": fact.value,
            "source_type": fact.source_type,
            "source_ref": fact.source_ref,
        }
        for fact in state.facts
    ]
    tickets = (
        db.query(Ticket)
        .filter(Ticket.task_id == task.id)
        .order_by(Ticket.created_at.asc(), Ticket.id.asc())
        .all()
    )
    header = summary or f"{task.sop or task.scenario}：{task.goal or '待处理任务'}"
    card = {
        "task_id": task.id,
        "session_id": task.session_id,
        "sop": task.sop,
        "goal": task.goal,
        "status": task.status,
        "stage": task.stage,
        "next_step": task.next_step,
        "eta": task.eta,
        "facts": facts,
        "tickets": [
            {
                "ticket_no": ticket.ticket_no,
                "status": ticket.status,
                "priority": ticket.priority,
            }
            for ticket in tickets
        ],
        "blocker": reason,
        "summary": (
            f"{header}；阶段 {task.stage}；"
            f"下一步 {task.next_step or '无'}；卡点：{reason}"
        ),
    }
    return _ok("handoff", card)


# --- 4.6 读写分离与结构化错误 ---


@dataclass(frozen=True)
class ToolSpec:
    name: str
    kind: str  # read / write
    handler: object


TOOL_SPECS = {
    spec.name: spec
    for spec in (
        ToolSpec("list_orders", "read", list_orders),
        ToolSpec("get_order", "read", get_order),
        ToolSpec("get_product", "read", get_product),
        ToolSpec("search_knowledge", "read", search_knowledge),
        ToolSpec("check_availability", "read", check_availability),
        ToolSpec("quote_refund", "read", quote_refund),
        ToolSpec("get_policy", "read", get_policy),
        ToolSpec("get_ticket_status", "read", get_ticket_status),
        ToolSpec("create_refund_ticket", "write", create_refund_ticket),
        ToolSpec("bump_priority", "write", bump_priority),
        ToolSpec("handoff", "write", handoff),
    )
}
READ_TOOLS = frozenset(
    name for name, spec in TOOL_SPECS.items() if spec.kind == "read"
)
WRITE_TOOLS = frozenset(
    name for name, spec in TOOL_SPECS.items() if spec.kind == "write"
)


def is_read_tool(name: str) -> bool:
    return name in READ_TOOLS


def is_write_tool(name: str) -> bool:
    return name in WRITE_TOOLS


def call_tool(
    db: Session,
    name: str,
    *,
    task: ConversationTask | None = None,
    session_id: str | None = None,
    **kwargs,
) -> ToolResult:
    """统一工具出口：未知工具、服务端拒绝与参数错误都转成结构化错误。"""
    spec = TOOL_SPECS.get(name)
    if spec is None:
        return _fail(name, "unsupported", f"未知工具：{name}")
    params = inspect.signature(spec.handler).parameters
    call_kwargs = dict(kwargs)
    if "task" in params:
        call_kwargs["task"] = task
    if "session_id" in params and session_id is not None:
        call_kwargs["session_id"] = session_id
    try:
        return spec.handler(db, **call_kwargs)
    except HTTPException as exc:
        return _fail(
            name, "rejected", str(exc.detail), status_code=exc.status_code
        )
    except (TypeError, ValueError) as exc:
        return _fail(name, "invalid_input", str(exc))
