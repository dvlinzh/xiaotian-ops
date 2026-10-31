"""订单查询与售后信息问答的工具层（order_query SOP，只读）。

每个工具返回 ``ToolResult``：成功带数据与可写入事实本的候选事实，失败带
``ToolError``（code/message/details），节点不解析自由文本。工具不直接写事实本，
由 ``act`` 统一落库并绑定来源。

注册工具（7 个，全部只读）：
``get_order`` / ``list_orders`` / ``get_product`` / ``quote_refund`` /
``quote_reschedule`` / ``get_ticket_status`` / ``search_knowledge``。
办理类（申请退款/改期/开票/改联系人/投诉）不提供工具，由 ``think`` 转人工。
"""

from __future__ import annotations

import inspect
import re
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import (
    ConversationTask,
    Order,
    PlatformRule,
    Product,
    ProductAvailability,
    RefundRule,
    RescheduleRule,
    Ticket,
)
from ..services.rules import (
    RefundQuote,
    quote_refund as compute_refund_quote,
    quote_reschedule as compute_reschedule_quote,
)
from .knowledge import get_knowledge_source

# 退款工单状态 → 对客中文；只用于展示，不改变状态机。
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

# 异常码：工具失败只有这四种，不由自由文本表达。
ORDER_ANOMALY_CODES = frozenset(
    {"not_found", "data_inconsistent", "payment_anomaly", "tool_error"}
)
PAID_UNUSED_STATUSES = ("已支付未使用", "已支付", "待出行")
# 状态入口事实（设计 07 §6.2）：确认订单后按状态追加入口字段。
STATUS_ENTRY_FACTS = {
    "待支付": {
        "order.pay_entry": "订单详情页可继续支付",
    },
    "已完成": {
        "order.after_sale_entry": "可通过订单详情发起售后",
    },
    "退款中": {
        "order.refund_status": "退款处理中",
    },
    "已退款": {
        "order.refund_status": "已退款",
    },
}
# 平台规则键：退款到账时长与退回方式。
PLATFORM_REFUND_KEYS = ("refund_arrival_text", "refund_destination_text")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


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


def _fail(tool: str, code: str, message: str, **details) -> ToolResult:
    return ToolResult(
        tool=tool, ok=False, error=ToolError(code=code, message=message, details=details)
    )


def _fact(
    key: str,
    value: object,
    source_ref: str,
    quote: str = "",
    source_type: str = "tool",
) -> dict:
    return {
        "key": key,
        "value": value,
        "source_type": source_type,
        "source_ref": source_ref,
        "quote": quote,
    }


# --- 订单 ---


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""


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


def _order_display(order: Order) -> dict:
    """订单基础事实（候选摘要与回复都只取这里）；产品详情由 get_product 提供。"""
    product = order.product
    return {
        "order_no": order.order_no,
        "status": order.status,
        "booked_at": _iso(order.created_at),
        "travel_time": _iso(order.travel_time),
        "product_name": product.name if product is not None else "",
        "paid_amount": round(float(order.paid_amount or 0), 2),
        "ticket_count": int(order.ticket_count or 1),
        "customer_name": order.customer_name,
    }


def _order_facts(order: Order) -> list[dict]:
    """订单基础事实 + 内部 product_id；再按状态追加入口事实。"""
    ref = f"order:{order.order_no}"
    display = _order_display(order)
    facts = [
        _fact(f"order.{key}", value, ref) for key, value in display.items()
    ]
    facts.append(_fact("order.product_id", order.product_id, ref))
    for key, value in STATUS_ENTRY_FACTS.get(order.status, {}).items():
        facts.append(_fact(key, value, ref))
    return facts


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
        return _fail("get_order", anomaly, "该订单当前无法展示详情", order_no=order_no)
    data = {
        **_order_display(order),
        "product_id": order.product_id,
        "entry": dict(STATUS_ENTRY_FACTS.get(order.status, {})),
    }
    return _ok("get_order", data, _order_facts(order))


def list_orders(db: Session, phone: str) -> ToolResult:
    """按手机号列候选；候选按固定格式展示，不做身份校验、不构成确认。"""
    phone = (phone or "").strip()
    if not phone:
        return _fail("list_orders", "invalid_input", "缺少手机号")
    orders = (
        db.query(Order)
        .filter(Order.customer_phone == phone)
        .order_by(Order.travel_time.asc(), Order.id.asc())
        .all()
    )
    candidates = [
        {
            "order_no": order.order_no,
            "product_name": order.product.name if order.product is not None else "",
            "status": order.status,
        }
        for order in orders
    ]
    return _ok("list_orders", candidates)


# --- 产品 ---


def get_product(db: Session, product_id: int) -> ToolResult:
    """按产品编号查使用信息：类型、说明、票面价、页面链接、入园方式、是否需预约。"""
    try:
        product = db.get(Product, int(product_id))
    except (TypeError, ValueError):
        return _fail("get_product", "invalid_input", "产品编号无效")
    if product is None:
        return _fail(
            "get_product", "not_found", "没有找到该产品", product_id=product_id
        )
    ref = f"product:{product.id}"
    data = {
        "product_id": product.id,
        "category": product.category or "",
        "description": product.description or "",
        "list_price": round(float(product.price or 0), 2),
        "page_url": product.customer_page_url or "",
        "entry_method": product.entry_method or "",
        "needs_reservation": bool(product.needs_reservation),
    }
    facts = [
        _fact("product.category", data["category"], ref),
        _fact("product.description", data["description"], ref),
        _fact("product.list_price", data["list_price"], ref),
        _fact("product.page_url", data["page_url"], ref),
        _fact("product.entry_method", data["entry_method"], ref),
        _fact("product.needs_reservation", data["needs_reservation"], ref),
    ]
    return _ok("get_product", data, facts)


# --- 规则有效期 ---


def _is_effective(row, now: datetime) -> bool:
    """生效期过滤：未生效或已过期不参与报价；未配置生效期的历史行按长期有效处理。"""
    if getattr(row, "active", True) is False:
        return False
    effective_from = getattr(row, "effective_from", None)
    effective_to = getattr(row, "effective_to", None)
    if effective_from is not None and effective_from > now:
        return False
    if effective_to is not None and effective_to < now:
        return False
    return True


def _active_rule(db: Session, model, product_id: int, now: datetime):
    rows = (
        db.query(model)
        .filter(model.product_id == product_id)
        .order_by(model.created_at.desc(), model.id.desc())
        .all()
    )
    for row in rows:
        if _is_effective(row, now):
            return row
    return None


def _platform_rule(db: Session, key: str, now: datetime) -> str:
    rows = (
        db.query(PlatformRule)
        .filter(PlatformRule.topic == "refund", PlatformRule.key == key)
        .order_by(PlatformRule.id.desc())
        .all()
    )
    for row in rows:
        if _is_effective(row, now):
            return (row.value or "").strip()
    return ""


# --- 退款规则与金额 ---


def quote_refund(db: Session, order_no: str, now: datetime | None = None) -> ToolResult:
    """退款规则 + 计算 + 平台到账/退回；只读，不建单。"""
    now = now or datetime.utcnow()
    order = _find_order(db, order_no)
    if order is None:
        return _fail("quote_refund", "not_found", "没有找到该订单", order_no=order_no)
    if order.product is None:
        return _fail(
            "quote_refund", "data_inconsistent", "订单与产品表不一致", order_no=order_no
        )
    rule = _active_rule(db, RefundRule, order.product_id, now)
    if rule is None:
        return _fail(
            "quote_refund",
            "not_found",
            "没有该产品当前有效的退款规则",
            order_no=order_no,
        )
    quote: RefundQuote = compute_refund_quote(order, rule, now=now)
    ref = f"refund:{order.order_no}"
    arrival_text = _platform_rule(db, "refund_arrival_text", now)
    destination_text = _platform_rule(db, "refund_destination_text", now)
    data = {
        "order_no": order.order_no,
        "rule_text": quote.policy_text,
        "window_hours": quote.window_hours,
        "fee_rate": quote.fee_rate,
        "needs_evidence": quote.evidence_required,
        "evidence_types": list(quote.evidence_types),
        "can_refund": quote.eligible,
        "refundable_amount": quote.refundable_amount,
        "fee_amount": quote.fee_amount,
        "deadline_at": _iso(quote.deadline_at),
        "arrival_text": arrival_text,
        "destination_text": destination_text,
    }
    facts = [
        _fact("refund.rule_text", quote.policy_text, ref, source_type="rule"),
        _fact("refund.window_hours", quote.window_hours, ref, source_type="rule"),
        _fact("refund.fee_rate", quote.fee_rate, ref, source_type="rule"),
        _fact(
            "refund.needs_evidence", quote.evidence_required, ref, source_type="rule"
        ),
        _fact(
            "refund.evidence_types",
            list(quote.evidence_types),
            ref,
            source_type="rule",
        ),
        _fact("refund.can_refund", quote.eligible, ref, source_type="system"),
        _fact(
            "refund.refundable_amount",
            quote.refundable_amount,
            ref,
            source_type="system",
        ),
        _fact("refund.fee_amount", quote.fee_amount, ref, source_type="system"),
        _fact("refund.deadline_at", _iso(quote.deadline_at), ref, source_type="system"),
        _fact("refund.rule_id", quote.rule_id, ref, source_type="rule"),
        _fact("refund.rule_version", quote.rule_version, ref, source_type="rule"),
        _fact("refund.reason_text", quote.reason, ref, source_type="system"),
        _fact("refund.calculated_at", _iso(now), ref, source_type="system"),
    ]
    if arrival_text:
        facts.append(
            _fact(
                "refund.arrival_text",
                arrival_text,
                f"platform:refund_arrival_text",
                source_type="platform",
            )
        )
    if destination_text:
        facts.append(
            _fact(
                "refund.destination_text",
                destination_text,
                "platform:refund_destination_text",
                source_type="platform",
            )
        )
    return _ok("quote_refund", data, facts)


# --- 改期规则与费用 ---


def quote_reschedule(
    db: Session,
    order_no: str,
    target_date: str | None = None,
    now: datetime | None = None,
) -> ToolResult:
    """改期规则 + 计算 + 目标日期余位；只读，不办理改期。"""
    now = now or datetime.utcnow()
    order = _find_order(db, order_no)
    if order is None:
        return _fail(
            "quote_reschedule", "not_found", "没有找到该订单", order_no=order_no
        )
    if order.product is None:
        return _fail(
            "quote_reschedule",
            "data_inconsistent",
            "订单与产品表不一致",
            order_no=order_no,
        )
    rule = _active_rule(db, RescheduleRule, order.product_id, now)
    if rule is None:
        return _fail(
            "quote_reschedule",
            "not_found",
            "没有该产品当前有效的改期规则",
            order_no=order_no,
        )
    quote = compute_reschedule_quote(order, rule, now=now)
    ref = f"reschedule:{order.order_no}"
    data = {
        "order_no": order.order_no,
        "rule_text": quote.rule_text,
        "window_hours": quote.window_hours,
        "fee_rate": quote.fee_rate,
        "can_reschedule": quote.can_reschedule,
        "fee_amount": quote.fee_amount,
        "target_date": "",
        "target_available": None,
        "remaining": None,
    }
    facts = [
        _fact("reschedule.rule_text", quote.rule_text, ref, source_type="rule"),
        _fact("reschedule.window_hours", quote.window_hours, ref, source_type="rule"),
        _fact("reschedule.fee_rate", quote.fee_rate, ref, source_type="rule"),
        _fact("reschedule.can_reschedule", quote.can_reschedule, ref, source_type="system"),
        _fact("reschedule.fee_amount", quote.fee_amount, ref, source_type="system"),
        _fact("reschedule.rule_id", quote.rule_id, ref, source_type="rule"),
        _fact("reschedule.reason_text", quote.reason, ref, source_type="system"),
    ]
    target_date = (target_date or "").strip()
    if target_date:
        if not DATE_RE.fullmatch(target_date):
            return _fail(
                "quote_reschedule", "invalid_input", "目标日期必须是 YYYY-MM-DD"
            )
        row = (
            db.query(ProductAvailability)
            .filter(
                ProductAvailability.product_id == order.product_id,
                ProductAvailability.slot_date == target_date,
            )
            .first()
        )
        data["target_date"] = target_date
        if row is not None:
            data["target_available"] = int(row.remaining or 0) > 0
            data["remaining"] = int(row.remaining or 0)
            facts.extend(
                [
                    _fact(
                        "reschedule.target_available",
                        data["target_available"],
                        f"availability:{order.product_id}:{target_date}",
                    ),
                    _fact(
                        "reschedule.remaining",
                        data["remaining"],
                        f"availability:{order.product_id}:{target_date}",
                    ),
                ]
            )
    return _ok("quote_reschedule", data, facts)


# --- 退款进度 ---


def get_ticket_status(
    db: Session,
    order_no: str | None = None,
    ticket_no: str | None = None,
) -> ToolResult:
    """查已有退款工单：单号、状态中文、更新时间；不新建退款单。"""
    order_no = (order_no or "").strip()
    ticket_no = (ticket_no or "").strip()
    if not order_no and not ticket_no:
        return _fail(
            "get_ticket_status", "invalid_input", "需要订单号或退款单号"
        )
    ticket: Ticket | None = None
    if ticket_no:
        ticket = db.query(Ticket).filter(Ticket.ticket_no == ticket_no).first()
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
            "该订单还没有退款申请",
            order_no=order_no,
            ticket_no=ticket_no,
        )
    updated_at = ticket.updated_at or ticket.created_at
    ref = f"ticket:{ticket.ticket_no}"
    data = {
        "ticket_no": ticket.ticket_no,
        "status": ticket.status,
        "status_text": STATUS_LABELS.get(ticket.status, ticket.status),
        "updated_at": _iso(updated_at),
    }
    facts = [
        _fact("refund_ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact(
            "refund_ticket.status_text",
            data["status_text"],
            ref,
            source_type="ticket",
        ),
        _fact(
            "refund_ticket.updated_at",
            data["updated_at"],
            ref,
            source_type="ticket",
        ),
        _fact("refund_ticket.status", ticket.status, ref, source_type="ticket"),
    ]
    return _ok("get_ticket_status", data, facts)


# --- 知识库 ---


def search_knowledge(db: Session, query: str, limit: int = 5) -> ToolResult:
    """全文检索仓库 Markdown；返回路径、标题与片段，不编造文档内容。

    事实本只写一条固定键 ``doc.answer``（命中片段标题 + 文本拼接），供 verify/respond
    引用叙述性回答；data 仍保留原片段列表供审计与调试。
    """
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
    facts: list[dict] = []
    if chunks:
        answer = "\n".join(f"{chunk.title}：{chunk.text}" for chunk in chunks)
        facts.append(
            _fact(
                "doc.answer",
                answer,
                chunks[0].doc_id,
                quote=chunks[0].text[:200],
                source_type="document",
            )
        )
    return _ok("search_knowledge", data, facts)


def _find_order(db: Session, order_no: str | None) -> Order | None:
    text = (order_no or "").strip()
    if not text:
        return None
    return db.query(Order).filter(Order.order_no == text).first()


# --- 工具注册与统一出口 ---


@dataclass(frozen=True)
class ToolSpec:
    name: str
    kind: str  # read / write（本阶段全部只读）
    handler: object


TOOL_SPECS = {
    spec.name: spec
    for spec in (
        ToolSpec("get_order", "read", get_order),
        ToolSpec("list_orders", "read", list_orders),
        ToolSpec("get_product", "read", get_product),
        ToolSpec("quote_refund", "read", quote_refund),
        ToolSpec("quote_reschedule", "read", quote_reschedule),
        ToolSpec("get_ticket_status", "read", get_ticket_status),
        ToolSpec("search_knowledge", "read", search_knowledge),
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
        return _fail(name, "rejected", str(exc.detail), status_code=exc.status_code)
    except (TypeError, ValueError) as exc:
        return _fail(name, "invalid_input", str(exc))
