"""工具层：订单/售后信息问答（order_query 只读）+ 退款办理（refund_apply 写入）。

每个工具返回 ``ToolResult``：成功带数据与可写入事实本的候选事实，失败带
``ToolError``（code/message/details），节点不解析自由文本。工具不直接写事实本，
由 ``act`` 统一落库并绑定来源。

只读工具（8 个）：``get_order`` / ``list_orders`` / ``get_product`` /
``quote_refund`` / ``quote_reschedule`` / ``get_ticket_status`` / ``search_knowledge`` /
``check_availability``。其中 ``quote_reschedule`` 保留实现但不再作为对客工具
（不存在直接改期，换票引导用 ``check_availability`` 查新票余位）。

写入工具（2 个，仅 refund_apply 可调）：``create_refund_ticket`` 建退款申请单、
``cancel_refund_ticket`` 撤回未决策申请。两者都只读写工单，不执行资金操作；
确认状态只读任务本，不接受模型传入的布尔值。
"""

from __future__ import annotations

import inspect
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import (
    ChatSession,
    ConversationFact,
    ConversationTask,
    Order,
    PlatformRule,
    Product,
    ProductAvailability,
    RefundRule,
    RescheduleRule,
    Ticket,
    ToolDefinition,
)
from ..services import evidence as evidence_service
from ..services.rules import (
    RefundQuote,
    quote_refund as compute_refund_quote,
    quote_reschedule as compute_reschedule_quote,
)
from ..services.tickets import (
    create_ticket,
    find_open_ticket,
    ticket_kind_text,
    ticket_status_text,
    transition_ticket,
)
from .knowledge import get_knowledge_source
from .tools import build_ticket_content

# 退款办理校验（08 §7.2）：报价 30 分钟内有效、订单状态、材料。
QUOTE_TTL_MINUTES = 30
REFUND_SKILL_SOP = "refund_apply"
REFUND_TASK_KIND = "refund"
# 8.1 订单状态：这些状态才允许走规则判断；其余（待支付/已取消/退款中/已退款）不建单。
REFUNDABLE_ORDER_STATUSES = ("已支付未使用", "已支付", "待出行", "已完成")
REFUND_SLOT_SOURCES = ("customer", "candidate", "fact_reuse")
# 对客「已取消」判定的撤回状态与决策字段（08 §7.3）。
WITHDRAWABLE_STATUSES = ("new", "in_review", "evidence_needed")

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


# 工单时间按库里的 UTC 存，对客展示要换成本地时间，否则凌晨会显示成前一天下午。
LOCAL_TZ = timezone(timedelta(hours=8))


def _local_iso(value: datetime | None) -> str:
    if value is None:
        return ""
    aware = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
    return aware.astimezone(LOCAL_TZ).isoformat()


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
        "product_name": product.name or "",
        "category": product.category or "",
        "description": product.description or "",
        "list_price": round(float(product.price or 0), 2),
        "page_url": product.customer_page_url or "",
        "entry_method": product.entry_method or "",
        "needs_reservation": bool(product.needs_reservation),
    }
    facts = [
        _fact("product.product_name", data["product_name"], ref),
        _fact("product.category", data["category"], ref),
        _fact("product.description", data["description"], ref),
        _fact("product.list_price", data["list_price"], ref),
        _fact("product.page_url", data["page_url"], ref),
        _fact("product.entry_method", data["entry_method"], ref),
        _fact("product.needs_reservation", data["needs_reservation"], ref),
    ]
    return _ok("get_product", data, facts)


# --- 新票可售（换票引导） ---


def check_availability(db: Session, product_id: int, date: str) -> ToolResult:
    """查某产品某天的余位；只读、不锁库存。没记录返回 data_missing，不编造余位。

    换票 = 退旧票 + 买新票，新票是否可售只回答「当前后台有没有余位数据」，
    不承诺库存、不锁库存。
    """
    try:
        product_id = int(product_id)
    except (TypeError, ValueError):
        return _fail("check_availability", "invalid_input", "产品编号无效")
    date = (date or "").strip()
    if not DATE_RE.fullmatch(date):
        return _fail(
            "check_availability", "invalid_input", "目标日期必须是 YYYY-MM-DD"
        )
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return _fail(
            "check_availability", "invalid_input", "目标日期不是有效日期", date=date
        )
    product = db.get(Product, product_id)
    if product is None:
        return _fail(
            "check_availability", "not_found", "没有找到该产品", product_id=product_id
        )
    ref = f"availability:{product_id}:{date}"
    row = (
        db.query(ProductAvailability)
        .filter(
            ProductAvailability.product_id == product_id,
            ProductAvailability.slot_date == date,
        )
        .first()
    )
    data = {
        "product_id": product_id,
        "target_date": date,
        "available": None,
        "remaining": None,
        "data_missing": row is None,
    }
    if row is None:
        # 没有余位数据：只说「查不到可售」，不写余位数字；data_missing 供内部区分。
        data["available"] = False
        facts = [
            _fact("product.available", False, ref, source_type="system"),
            _fact("product.data_missing", True, ref, source_type="system"),
            _fact("product.target_date", date, ref),
        ]
    else:
        remaining = int(row.remaining or 0)
        data["available"] = remaining > 0
        data["remaining"] = remaining
        facts = [
            _fact("product.available", data["available"], ref),
            _fact("product.remaining", remaining, ref),
            _fact("product.target_date", date, ref),
        ]
    return _ok("check_availability", data, facts)


# --- 售前产品检索 ---


def _wanted_list(value: object) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item or "").strip()]
    text = str(value or "").strip()
    return [text] if text else []


_SUIT_ALIASES = {
    "两大一小": "亲子",
    "两大两小": "亲子",
    "一大一小": "亲子",
    "带娃": "亲子",
    "孩子": "亲子",
    "小孩": "亲子",
    "儿童": "亲子",
    "宝宝": "亲子",
    "长辈": "老人",
    "父母": "老人",
    "爸妈": "老人",
    "夫妻": "情侣",
    "对象": "情侣",
    "闺蜜": "朋友",
    "同事": "朋友",
    "全家": "家人",
    "家庭": "家人",
}


def _normalize_suit(values: list[str]) -> set[str]:
    """把「两大一小」「带娃」这类同行人描述归一到产品标签。"""
    out: set[str] = set()
    for raw in values:
        text = raw.strip()
        if not text:
            continue
        if text in ("亲子", "老人", "情侣", "朋友", "家人"):
            out.add(text)
            continue
        if text in _SUIT_ALIASES:
            out.add(_SUIT_ALIASES[text])
            continue
        if any(word in text for word in ("娃", "孩子", "小孩", "儿童", "宝宝", "亲子", "小")):
            out.add("亲子")
        elif any(word in text for word in ("老人", "长辈", "父母", "爸妈")):
            out.add("老人")
        elif any(word in text for word in ("情侣", "夫妻", "对象")):
            out.add("情侣")
        elif any(word in text for word in ("朋友", "闺蜜", "同事")):
            out.add("朋友")
        elif any(word in text for word in ("全家", "家庭", "家人")):
            out.add("家人")
        else:
            out.add(text)
    return out


def search_products(
    db: Session,
    city: str = "",
    category: str = "",
    max_price: float | None = None,
    suitable_for: object = "",
    tags: object = "",
    limit: int = 5,
) -> ToolResult:
    """售前候选检索：按城市/分类/预算/适合人群/标签筛选，只读。"""
    query = db.query(Product).filter(Product.city != "")
    city = str(city or "").strip()
    category = str(category or "").strip()
    if city:
        query = query.filter(Product.city.contains(city))
    if category:
        query = query.filter(Product.category == category)
    if max_price is not None:
        try:
            price = float(max_price)
        except (TypeError, ValueError):
            return _fail("search_products", "invalid_input", "预算必须是数字")
        query = query.filter(Product.price <= price)
    wanted_suit = _normalize_suit(_wanted_list(suitable_for))
    wanted_tags = set(_wanted_list(tags))
    try:
        limit = max(1, min(int(limit or 5), 5))
    except (TypeError, ValueError):
        limit = 5

    products = query.all()

    def score_products(ignore_tags: bool) -> list[tuple[int, float, Product]]:
        rows: list[tuple[int, float, Product]] = []
        for product in products:
            suit = set(product.suitable_for or [])
            product_tags = set(product.tags or [])
            if wanted_suit and not (wanted_suit & suit):
                continue
            tag_hits = wanted_tags & product_tags
            if wanted_tags and not ignore_tags and not tag_hits:
                continue
            score = len(wanted_suit & suit) * 2 + len(tag_hits)
            rows.append((-score, float(product.price or 0), product))
        rows.sort(key=lambda item: (item[0], item[1]))
        return rows

    scored = score_products(ignore_tags=False)
    relaxed_tags: list[str] = []
    if not scored and wanted_tags:
        # 标签是可选偏好（模型可能把「周末」等时间词误当标签）：无匹配时放宽标签，
        # 不因一个偏好词把城市/人群都匹配的候选全部滤掉，并在事实里说明已放宽。
        scored = score_products(ignore_tags=True)
        if scored:
            relaxed_tags = sorted(wanted_tags)

    candidates = [
        {
            "name": product.name,
            "city": product.city or "",
            "area": product.area or "",
            "category": product.category or "",
            "description": product.description or "",
            "list_price": round(float(product.price or 0), 2),
            "page_url": product.customer_page_url or "",
            "entry_method": product.entry_method or "",
            "needs_reservation": bool(product.needs_reservation),
            "indoor": product.indoor,
            "suitable_for": list(product.suitable_for or []),
            "tags": list(product.tags or []),
        }
        for _, _, product in scored[:limit]
    ]
    ref = f"search_products:{city or '*'}:{category or '*'}"
    facts = [
        _fact("product.candidates", candidates, ref),
        _fact("product.candidate_count", len(candidates), ref),
        _fact("product.candidate_ids", [product.id for _, _, product in scored[:limit]], ref),
    ]
    if candidates:
        # 兼容模型直接引用首个候选的字段；多候选列表仍以 product.candidates 为准。
        first = candidates[0]
        facts.extend(
            [
                _fact("product.product_name", first["name"], ref),
                _fact("product.category", first["category"], ref),
                _fact("product.description", first["description"], ref),
                _fact("product.list_price", first["list_price"], ref),
                _fact("product.page_url", first["page_url"], ref),
                _fact("product.entry_method", first["entry_method"], ref),
                _fact("product.needs_reservation", first["needs_reservation"], ref),
                _fact("product.city", first["city"], ref),
                _fact("product.area", first["area"], ref),
                _fact("product.indoor", first["indoor"], ref),
                _fact("product.suitable_for", first["suitable_for"], ref),
                _fact("product.tags", first["tags"], ref),
            ]
        )
    if relaxed_tags:
        facts.append(_fact("product.filters_relaxed", ["tags"], ref))
    return _ok(
        "search_products",
        {
            "candidates": candidates,
            "count": len(candidates),
            "filters_relaxed": ["tags"] if relaxed_tags else [],
        },
        facts,
    )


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


def _ticket_for_order(
    db: Session, order_no: str, *, open_only: bool = False
) -> Ticket | None:
    query = (
        db.query(Ticket)
        .join(Order, Ticket.order_id == Order.id)
        .filter(Order.order_no == order_no)
    )
    if open_only:
        from ..services.tickets import OPEN_STATUSES

        query = query.filter(Ticket.status.in_(OPEN_STATUSES))
    return query.order_by(Ticket.created_at.desc(), Ticket.id.desc()).first()


def _ticket_facts(ticket: Ticket) -> list[dict]:
    """工单事实：统一 after_sales_ticket.*；refund_ticket.* 保留旧前缀兼容 07。"""
    ref = f"ticket:{ticket.ticket_no}"
    updated_at = _local_iso(ticket.updated_at or ticket.created_at)
    kind_text = ticket_kind_text(ticket)
    status_text = ticket_status_text(ticket)
    facts = [
        _fact("after_sales_ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact("after_sales_ticket.kind", ticket.intent, ref, source_type="ticket"),
        _fact("after_sales_ticket.kind_text", kind_text, ref, source_type="ticket"),
        _fact("after_sales_ticket.status_text", status_text, ref, source_type="ticket"),
        _fact("after_sales_ticket.updated_at", updated_at, ref, source_type="ticket"),
        _fact("refund_ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact("refund_ticket.status_text", status_text, ref, source_type="ticket"),
        _fact("refund_ticket.updated_at", updated_at, ref, source_type="ticket"),
        _fact("refund_ticket.status", ticket.status, ref, source_type="ticket"),
    ]
    return facts


def get_ticket_status(
    db: Session,
    order_no: str | None = None,
    ticket_no: str | None = None,
) -> ToolResult:
    """查已有售后工单：优先未结，返回单号、类型中文、状态中文与更新时间。"""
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
        ticket = _ticket_for_order(db, order_no, open_only=True) or _ticket_for_order(
            db, order_no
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
    data = {
        "ticket_no": ticket.ticket_no,
        "kind": ticket.intent,
        "kind_text": ticket_kind_text(ticket),
        "status": ticket.status,
        "status_text": ticket_status_text(ticket),
        "updated_at": _local_iso(updated_at),
    }
    return _ok("get_ticket_status", data, _ticket_facts(ticket))


# --- 退款办理：建单 / 撤回（仅 refund_apply） ---


def _fact_value(db: Session, session_id: str | None, key: str):
    if not session_id:
        return None
    row = (
        db.query(ConversationFact)
        .filter(
            ConversationFact.session_id == session_id,
            ConversationFact.key == key,
            ConversationFact.status == "active",
        )
        .first()
    )
    return row.value if row is not None else None


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None)
    except ValueError:
        return None


def _refund_task(db: Session, task: ConversationTask | None) -> str | None:
    """写工具只允许 refund_apply skill 调用（08 §7.2 校验 1）。"""
    if task is None:
        return "缺少退款办理任务"
    if task.sop != REFUND_SKILL_SOP:
        return "该工具只允许 refund_apply 调用"
    if task.kind and task.kind != REFUND_TASK_KIND:
        return "任务类型不是退款办理"
    return None


def _confirmation(task: ConversationTask, field_name: str) -> tuple[dict, str]:
    """读任务本的确认状态（不信任模型传的布尔值）；返回 (确认, 失败原因)。"""
    data = getattr(task, field_name, None) or {}
    if not isinstance(data, dict):
        return {}, "确认状态格式错误"
    if not data.get("confirmed"):
        return {}, "顾客还没有明确确认"
    if not str(data.get("text") or "").strip():
        return {}, "确认缺少顾客原话"
    return data, ""


def _slot_order_no_mismatch(db: Session, task: ConversationTask, order_no: str) -> bool:
    """订单身份：任务槽位、事实本与顾客来源三处必须一致（08 §7.2 校验 3）。"""
    slots = task.slots or {}
    if str(slots.get("order_no") or "").strip() != order_no:
        return True
    evidence = (task.slot_evidence or {}).get("order_no") or {}
    source = evidence.get("source")
    if source not in REFUND_SLOT_SOURCES or not str(evidence.get("quote") or "").strip():
        return True
    if source == "fact_reuse" and str(_fact_value(db, task.session_id, "order.order_no")) != order_no:
        return True
    return str(_fact_value(db, task.session_id, "order.order_no") or "") != order_no


def _quote_is_fresh(
    db: Session, session_id: str | None, quote: RefundQuote, now: datetime
) -> bool:
    """报价 30 分钟内且重新报价的规则版本/金额/手续费与事实本一致（08 §7.2 校验 4）。"""
    quoted_at = _parse_datetime(_fact_value(db, session_id, "refund.calculated_at"))
    if quoted_at is None:
        return False
    age = now - quoted_at
    if age > timedelta(minutes=QUOTE_TTL_MINUTES) or age < -timedelta(minutes=5):
        return False
    amount = _fact_value(db, session_id, "refund.refundable_amount")
    fee = _fact_value(db, session_id, "refund.fee_amount")
    version = str(_fact_value(db, session_id, "refund.rule_version") or "")
    if amount is None or fee is None or version != quote.rule_version:
        return False
    if abs(float(amount) - quote.refundable_amount) > 0.005:
        return False
    if abs(float(fee) - quote.fee_amount) > 0.005:
        return False
    rule_id = _fact_value(db, session_id, "refund.rule_id")
    return rule_id is None or int(rule_id) == quote.rule_id


def _material_context(
    db: Session, session_id: str | None, order: Order, task: ConversationTask
) -> dict:
    """材料：建单前上传的按 session 暂存，其次复用同订单旧工单的文件引用。"""
    session = db.get(ChatSession, session_id) if session_id else None
    staged = evidence_service.staged_items(session)
    text_parts = [str(item.get("evidence_text") or "").strip() for item in staged]
    extracted = "\n".join(part for part in text_parts if part)
    if not staged:
        previous = (
            db.query(Ticket)
            .filter(Ticket.order_id == order.id)
            .order_by(Ticket.created_at.desc(), Ticket.id.desc())
            .first()
        )
        if previous is not None and (previous.evidence_items or previous.evidence_notes):
            staged = [dict(item) for item in (previous.evidence_items or [])]
            extracted = previous.evidence_notes or ""
    return {
        "session": session,
        "items": staged,
        "text": extracted,
        "status": str(task.material_status or "none"),
        "statement": str(task.customer_statement or "").strip(),
    }


def _evidence_notes(
    material: dict, *, evidence_text: str, evidence_notes: str
) -> str:
    """工单 evidence_notes：提取/转写的文字 + 顾客补充；口述只记陈述。"""
    parts: list[str] = []
    text = (evidence_text or "").strip() or material["text"]
    if text:
        # 复用旧工单时 evidence_notes 已带前缀，不重复叠加。
        parts.append(text if text.startswith("材料文字：") else f"材料文字：{text}")
    if (evidence_notes or "").strip():
        parts.append(f"顾客补充：{evidence_notes.strip()}")
    if material["statement"] and not text:
        parts.append(f"顾客陈述（非证据）：{material['statement']}")
    return "\n".join(parts)


def create_refund_ticket(
    db: Session,
    order_no: str = "",
    customer_request: str = "",
    *,
    task: ConversationTask | None = None,
    session_id: str | None = None,
    evidence_notes: str = "",
    evidence_items: list | None = None,
    evidence_text: str = "",
    now: datetime | None = None,
) -> ToolResult:
    """建退款申请单：确认、订单三处一致、30 分钟报价、状态、重复、材料全部校验。

    不传 ``confirmed``：只读任务本 ``confirmation``。不执行退款、不改订单状态。
    ``evidence_items`` / ``evidence_text`` 是模型整理的材料摘要；权威文件与文字
    来自上传接口（按 session 暂存），口述不能替代关键证据。
    """
    now = now or datetime.utcnow()
    denied = _refund_task(db, task)
    if denied:
        return _fail("create_refund_ticket", "rejected", denied)
    order_no = (order_no or str((task.slots or {}).get("order_no") or "")).strip()
    if not order_no:
        return _fail("create_refund_ticket", "invalid_input", "缺少订单号")
    confirmation, reason = _confirmation(task, "confirmation")
    if reason:
        return _fail("create_refund_ticket", "not_confirmed", reason)
    if _slot_order_no_mismatch(db, task, order_no):
        return _fail(
            "create_refund_ticket",
            "order_mismatch",
            "订单号在任务、事实本或顾客来源之间不一致",
            order_no=order_no,
        )
    order = _find_order(db, order_no)
    if order is None:
        return _fail(
            "create_refund_ticket", "not_found", "没有找到该订单", order_no=order_no
        )
    if (order.status or "").strip() not in REFUNDABLE_ORDER_STATUSES:
        return _fail(
            "create_refund_ticket",
            "status_ineligible",
            f"订单状态「{order.status}」不允许申请退款",
            order_no=order_no,
            status=order.status,
        )
    rule = _active_rule(db, RefundRule, order.product_id, now)
    if rule is None:
        return _fail(
            "create_refund_ticket",
            "not_found",
            "没有该产品当前有效的退款规则",
            order_no=order_no,
        )
    quote = compute_refund_quote(order, rule, now=now)
    if not quote.eligible:
        return _fail(
            "create_refund_ticket",
            "status_ineligible",
            quote.reason or "按规则不可退",
            order_no=order_no,
        )
    if not _quote_is_fresh(db, session_id, quote, now):
        return _fail(
            "create_refund_ticket",
            "stale_quote",
            "报价已过期或金额变化，需要重新报价并重新确认",
            order_no=order_no,
        )
    existing = find_open_ticket(db, order.id)
    if existing is not None:
        return _fail(
            "create_refund_ticket",
            "duplicate_ticket",
            "该订单已有未结售后申请，不重复建单",
            ticket_no=existing.ticket_no,
            status_text=ticket_status_text(existing),
        )

    material = _material_context(db, session_id, order, task)
    final_text = (evidence_text or "").strip() or material["text"]
    if quote.evidence_required and (
        material["status"] != "provided" or not final_text or not material["items"]
    ):
        return _fail(
            "create_refund_ticket",
            "material_missing",
            "规则要求材料：需要已上传并确认证据文字，口述不能替代",
            order_no=order_no,
            evidence_types=list(quote.evidence_types),
        )

    customer_request = (customer_request or confirmation["text"] or "").strip()
    if not customer_request:
        return _fail("create_refund_ticket", "invalid_input", "缺少顾客诉求原话")
    normalized = f"退款：订单 {order.order_no}"
    evidence_status = "provided" if material["items"] else "none"
    notes = _evidence_notes(
        material, evidence_text=final_text, evidence_notes=evidence_notes
    )
    summary, key_facts, handoff_summary = build_ticket_content(
        order,
        quote,
        "other",
        customer_request,
        normalized,
        evidence_status,
        evidence_note=notes,
    )
    ticket = create_ticket(
        db,
        order,
        rule,
        quote,
        customer_request,
        normalized,
        "other",
        session_id=session_id,
        created_by="bot",
        summary=summary,
        key_facts=key_facts,
        evidence_status=evidence_status,
        evidence_items=[evidence_service.evidence_ref(item) for item in material["items"]],
        evidence_notes=notes,
        status="new",
        intent="refund",
        source="chat",
        handoff_summary=handoff_summary,
        task_id=task.id,
    )
    if not getattr(ticket, "_created_this_call", True):
        return _fail(
            "create_refund_ticket",
            "duplicate_ticket",
            "该订单已有未结售后申请，不重复建单",
            ticket_no=ticket.ticket_no,
            status_text=ticket_status_text(ticket),
        )
    task.ticket_ids = list(task.ticket_ids or []) + [ticket.id]
    task.stage = "submitted"
    evidence_service.clear_staged(material["session"])

    ref = f"ticket:{ticket.ticket_no}"
    facts = [
        _fact("after_sales_ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact("after_sales_ticket.kind", "refund", ref, source_type="ticket"),
        _fact(
            "after_sales_ticket.kind_text",
            ticket_kind_text(ticket),
            ref,
            source_type="ticket",
        ),
        _fact(
            "after_sales_ticket.status_text",
            ticket_status_text(ticket),
            ref,
            source_type="ticket",
        ),
        _fact(
            "after_sales_ticket.updated_at",
            _local_iso(ticket.updated_at or ticket.created_at),
            ref,
            source_type="ticket",
        ),
    ]
    data = {
        "ticket_no": ticket.ticket_no,
        "kind": ticket.intent,
        "kind_text": ticket_kind_text(ticket),
        "status": ticket.status,
        "status_text": ticket_status_text(ticket),
        "refundable_amount": ticket.refundable_amount,
        "fee_amount": quote.fee_amount,
        "anomaly": None,
    }
    return _ok("create_refund_ticket", data, facts)


def cancel_refund_ticket(
    db: Session,
    order_no: str = "",
    ticket_no: str = "",
    *,
    task: ConversationTask | None = None,
    session_id: str | None = None,
) -> ToolResult:
    """撤回客服还没做决定的退款申请；条件更新防并发，失败转人工。"""
    denied = _refund_task(db, task)
    if denied:
        return _fail("cancel_refund_ticket", "rejected", denied)
    confirmation, reason = _confirmation(task, "cancel_confirmation")
    if reason:
        return _fail("cancel_refund_ticket", "not_confirmed", reason)
    order_no = (
        order_no
        or str((task.slots or {}).get("order_no") or "")
        or str(_fact_value(db, session_id, "order.order_no") or "")
    ).strip()
    order = _find_order(db, order_no)
    if order is None:
        return _fail(
            "cancel_refund_ticket", "not_found", "没有找到该订单", order_no=order_no
        )
    ticket_no = (ticket_no or "").strip()
    if ticket_no:
        ticket = db.query(Ticket).filter(Ticket.ticket_no == ticket_no).first()
        if ticket is None:
            return _fail(
                "cancel_refund_ticket",
                "not_found",
                "没有找到该退款申请",
                ticket_no=ticket_no,
            )
    else:
        ticket = (
            db.query(Ticket)
            .filter(
                Ticket.order_id == order.id,
                Ticket.intent == "refund",
                Ticket.status.in_(WITHDRAWABLE_STATUSES),
            )
            .order_by(Ticket.created_at.desc(), Ticket.id.desc())
            .first()
        )
        if ticket is None:
            # 撤回失败要区分「没有申请」与「已决策/已关闭不能撤」。
            ticket = (
                db.query(Ticket)
                .filter(Ticket.order_id == order.id, Ticket.intent == "refund")
                .order_by(Ticket.created_at.desc(), Ticket.id.desc())
                .first()
            )
        if ticket is None:
            return _fail(
                "cancel_refund_ticket", "not_found", "该订单没有待处理的退款申请"
            )
    if ticket.order_id != order.id:
        return _fail(
            "cancel_refund_ticket",
            "cancel_not_allowed",
            "退款申请不属于该订单，不能自动撤回",
            ticket_no=ticket.ticket_no,
        )
    can_withdraw = (
        ticket.status in WITHDRAWABLE_STATUSES
        and ticket.decision is None
        and ticket.approved_at is None
        and ticket.executed_at is None
    )
    if not can_withdraw:
        return _fail(
            "cancel_refund_ticket",
            "cancel_not_allowed",
            "客服已经处理或正在处理这笔申请，需要转人工",
            ticket_no=ticket.ticket_no,
            status_text=ticket_status_text(ticket),
        )
    try:
        transition_ticket(
            db,
            ticket,
            "bot_withdraw",
            None,
            note=str(confirmation.get("text") or "")[:200],
        )
    except HTTPException:
        return _fail(
            "cancel_refund_ticket",
            "cancel_not_allowed",
            "客服同时处理了这笔申请，需要转人工",
            ticket_no=ticket.ticket_no,
        )
    ref = f"ticket:{ticket.ticket_no}"
    facts = [
        _fact("after_sales_ticket.ticket_no", ticket.ticket_no, ref, source_type="ticket"),
        _fact(
            "after_sales_ticket.kind_text",
            ticket_kind_text(ticket),
            ref,
            source_type="ticket",
        ),
        _fact(
            "after_sales_ticket.status_text",
            ticket_status_text(ticket),
            ref,
            source_type="ticket",
        ),
        _fact(
            "after_sales_ticket.updated_at",
            _local_iso(ticket.updated_at or ticket.created_at),
            ref,
            source_type="ticket",
        ),
    ]
    data = {
        "ticket_no": ticket.ticket_no,
        "kind": ticket.intent,
        "kind_text": ticket_kind_text(ticket),
        "status": ticket.status,
        "status_text": ticket_status_text(ticket),
        "anomaly": None,
    }
    return _ok("cancel_refund_ticket", data, facts)


# --- 知识库 ---


def search_knowledge(db: Session, query: str, limit: int = 5) -> ToolResult:
    """检索后台已发布的制度：供应商细则 > 品类规则 > 平台通用。

    检索走关键词 + 语义混合，只取已发布、在有效期内、切片版本等于当前版本的制度。
    data 带 doc_no / version / section_path / layer，act 节点据此把「引用了哪份制度、
    哪个版本、哪一段」写进 trace；事实本仍只写一条 ``doc.answer``。
    """
    query = (query or "").strip()
    if not query:
        return _fail("search_knowledge", "invalid_input", "缺少检索关键词")
    try:
        source = get_knowledge_source(db)
    except TypeError:
        source = get_knowledge_source()
    chunks = source.search(query, limit=limit)
    if not chunks:
        # 后台库还没灌制度时，回退到仓库里的 Markdown，避免回答完全无依据
        from .knowledge import MarkdownKnowledgeSource

        chunks = MarkdownKnowledgeSource().search(query, limit=limit)
    data = [
        {
            "doc_id": chunk.doc_id,
            "doc_no": getattr(chunk, "doc_no", "") or "",
            "title": chunk.title,
            "version": getattr(chunk, "version", "") or "",
            "path": chunk.path,
            "section_path": getattr(chunk, "section_path", "") or "",
            "layer": getattr(chunk, "layer", "") or "",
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
    kind: str  # read / write（write 只属于 refund_apply）
    handler: object


TOOL_SPECS = {
    spec.name: spec
    for spec in (
        ToolSpec("get_order", "read", get_order),
        ToolSpec("list_orders", "read", list_orders),
        ToolSpec("get_product", "read", get_product),
        ToolSpec("check_availability", "read", check_availability),
        ToolSpec("search_products", "read", search_products),
        ToolSpec("quote_refund", "read", quote_refund),
        ToolSpec("quote_reschedule", "read", quote_reschedule),
        ToolSpec("get_ticket_status", "read", get_ticket_status),
        ToolSpec("search_knowledge", "read", search_knowledge),
        ToolSpec("create_refund_ticket", "write", create_refund_ticket),
        ToolSpec("cancel_refund_ticket", "write", cancel_refund_ticket),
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
    # 后台停用的工具直接拒绝：说明文字可改，行为开关不能绕过。
    row = db.get(ToolDefinition, name)
    if row is not None and not row.enabled:
        return _fail(name, "disabled", f"工具已停用：{name}")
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
