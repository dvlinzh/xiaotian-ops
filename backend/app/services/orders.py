"""工作台订单案卷：会话里识别出的订单、退款预填与出行人资料修改。

bot 不执行资金操作；这里记录的是客服在工作台手动确认的模拟退款，
金额先由退款规则引擎报价，客服可下调，供应商退款金额同样可改。
"""

from __future__ import annotations

import re
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import ChatSession, ConversationMessage, Order, OrderRefund, RefundRule, Ticket, User
from .rules import quote_refund

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
NUMBER_RE = re.compile(r"(?<!\d)(\d{4,20})(?!\d)")
ID_NO_RE = re.compile(r"^(\d{15}|\d{17}[\dXx])$")

MAX_RELATED_ORDERS = 8


def mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    if len(phone) <= 7:
        return phone[:1] + "***"
    return f"{phone[:3]}****{phone[-4:]}"


def mask_id_no(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return value[:1] + "***" + value[-1:]
    return f"{value[:4]}{'*' * (len(value) - 8)}{value[-4:]}"


def _active_refund_rule(db: Session, product_id: int) -> RefundRule | None:
    now = datetime.utcnow()
    rows = (
        db.query(RefundRule)
        .filter(RefundRule.product_id == product_id)
        .order_by(RefundRule.created_at.desc(), RefundRule.id.desc())
        .all()
    )
    for rule in rows:
        if not rule.active:
            continue
        if rule.effective_from is not None and rule.effective_from > now:
            continue
        if rule.effective_to is not None and rule.effective_to < now:
            continue
        return rule
    return None


def refund_quote_for(db: Session, order: Order) -> dict:
    """按退款规则算每份可退与本次最多可退；没有规则时明确标不可退。"""
    total = max(1, int(order.ticket_count or 1))
    remaining = max(0, total - int(order.refunded_quantity or 0))
    rule = _active_refund_rule(db, order.product_id)
    if rule is None:
        return {
            "eligible": False,
            "manual_allowed": False,
            "remaining_quantity": remaining,
            "unit_paid": round(float(order.paid_amount or 0) / total, 2),
            "max_amount": round(float(order.paid_amount or 0) / total * remaining, 2),
            "reason": "未配置退款规则，请转主管确认",
        }
    quote = quote_refund(order, rule)
    unit = round(float(quote.refundable_amount) / total, 2)
    unit_paid = round(float(order.paid_amount or 0) / total, 2)
    suggested = round(unit * remaining, 2) if remaining else 0.0
    # 只有“已过出行时间”这类时间性不可退，才允许客服人工登记；
    # 已消费/已取消/无规则等情况必须走主管或工单，不能借 override 绕过。
    manual_allowed = bool(
        remaining > 0 and not quote.eligible and quote.reason.startswith("已过出行时间")
    )
    reason = quote.reason
    if order.refunded_quantity:
        reason = f"剩余 {remaining} 份 · {reason}"
    return {
        "eligible": bool(quote.eligible and remaining > 0),
        "manual_allowed": manual_allowed,
        "remaining_quantity": remaining,
        "unit_refundable": unit,
        "unit_paid": unit_paid,
        "suggested_amount": suggested,
        "supplier_suggested_amount": suggested,
        "max_amount": round(unit_paid * remaining, 2),
        "rule_id": rule.id,
        "rule_version": rule.version,
        "policy_text": rule.policy_text,
        "reason": reason,
        "fee_rate": float(rule.fee_rate or 0),
        "window_hours": int(rule.refund_window_hours or 0),
    }


def _mentions(messages: list[ConversationMessage]) -> tuple[set[str], set[str], set[str]]:
    """从对话里抽手机号与订单号：顾客自己说的优先，其次是客服复述过的。"""
    user_text = "\n".join(m.content or "" for m in messages if m.role == "user")
    all_text = "\n".join(m.content or "" for m in messages)
    user_phones = set(PHONE_RE.findall(user_text))
    all_phones = user_phones | set(PHONE_RE.findall(all_text))
    user_numbers = set(NUMBER_RE.findall(user_text))
    all_numbers = user_numbers | set(NUMBER_RE.findall(all_text))
    return all_phones, user_numbers, all_numbers


def related_orders(
    db: Session,
    ticket: Ticket | None,
    messages: list[ConversationMessage],
) -> tuple[list[Order], set[str]]:
    """会话关联的订单：顾客提到/客服复述过的订单号 + 同手机号订单。

    返回 (订单列表, 顾客自己提到的订单号集合)；工单订单永远排在最前。
    """
    phones, user_numbers, all_numbers = _mentions(messages)
    conditions = []
    if all_numbers:
        conditions.append(Order.order_no.in_(all_numbers))
    if phones:
        conditions.append(Order.customer_phone.in_(phones))

    found: dict[int, Order] = {}
    if conditions:
        for order in db.query(Order).filter(or_(*conditions)).all():
            found[order.id] = order
    if ticket is not None and ticket.order is not None:
        found.setdefault(ticket.order_id, ticket.order)

    def rank(order: Order) -> tuple:
        return (
            0 if ticket is not None and order.id == ticket.order_id else 1,
            0 if order.order_no in user_numbers else 1,
            0 if order.order_no in all_numbers else 1,
            -order.created_at.timestamp(),
        )

    orders = sorted(found.values(), key=rank)[:MAX_RELATED_ORDERS]
    return orders, user_numbers


def _refund_payloads(db: Session, order_ids: list[int]) -> dict[int, list[dict]]:
    if not order_ids:
        return {}
    refunds = (
        db.query(OrderRefund)
        .filter(OrderRefund.order_id.in_(order_ids))
        .order_by(OrderRefund.created_at.asc(), OrderRefund.id.asc())
        .all()
    )
    actor_ids = {refund.actor_id for refund in refunds if refund.actor_id}
    actors = (
        {user.id: user.name for user in db.query(User).filter(User.id.in_(actor_ids)).all()}
        if actor_ids
        else {}
    )
    grouped: dict[int, list[dict]] = {}
    for refund in refunds:
        grouped.setdefault(refund.order_id, []).append(
            {
                "id": refund.id,
                "quantity": refund.quantity,
                "refund_amount": refund.refund_amount,
                "supplier_amount": refund.supplier_amount,
                "note": refund.note,
                "manual": bool(refund.manual),
                "actor_name": actors.get(refund.actor_id) if refund.actor_id else None,
                "created_at": refund.created_at,
            }
        )
    return grouped


def order_payload(
    db: Session,
    order: Order,
    *,
    mentioned: bool = False,
    ticket: Ticket | None = None,
    refunds: list[dict] | None = None,
) -> dict:
    product = order.product
    return {
        "id": order.id,
        "no": order.order_no,
        "product_id": order.product_id,
        "product_name": product.name if product else "",
        "product_url": product.customer_page_url if product and product.customer_page_url else "",
        "travel_date": order.travel_time,
        "quantity": int(order.ticket_count or 1),
        "paid_amount": float(order.paid_amount or 0),
        "payment_method": (ticket.payment_method or "")
        if ticket is not None and ticket.order_id == order.id
        else "",
        "ordered_at": order.created_at,
        "status": order.status,
        "customer_name": order.customer_name,
        "phone_masked": mask_phone(order.customer_phone),
        "id_no_masked": mask_id_no(order.customer_id_no),
        "refunded_quantity": int(order.refunded_quantity or 0),
        "refunded_amount": round(
            sum(float(item["refund_amount"]) for item in (refunds or [])), 2
        ),
        "mentioned": mentioned,
        "quote": refund_quote_for(db, order),
        "refunds": refunds or [],
    }


def order_payloads(
    db: Session,
    ticket: Ticket | None,
    messages: list[ConversationMessage],
) -> tuple[list[dict], list[Order], set[str]]:
    orders, user_numbers = related_orders(db, ticket, messages)
    refund_map = _refund_payloads(db, [order.id for order in orders])
    payloads = [
        order_payload(
            db,
            order,
            mentioned=order.order_no in user_numbers
            or (ticket is not None and order.id == ticket.order_id),
            ticket=ticket,
            refunds=refund_map.get(order.id, []),
        )
        for order in orders
    ]
    return payloads, orders, user_numbers


def apply_refund(
    db: Session,
    session: ChatSession | None,
    order: Order,
    actor: User,
    *,
    quantity: int,
    refund_amount: float,
    supplier_amount: float,
    note: str = "",
    override: bool = False,
) -> None:
    quote = refund_quote_for(db, order)
    manual = False
    if not quote["eligible"]:
        if not quote.get("manual_allowed"):
            raise HTTPException(
                status_code=400,
                detail=quote["reason"] or "当前订单不可退，请转主管处理",
            )
        if not override:
            raise HTTPException(status_code=400, detail=quote["reason"] or "当前订单不可退")
        if not note.strip():
            raise HTTPException(status_code=400, detail="规则判定不可退，人工退款需填写原因")
        manual = True
    remaining = int(quote["remaining_quantity"])
    if quantity > remaining:
        raise HTTPException(status_code=400, detail=f"最多可退 {remaining} 份")
    unit_ceiling = (
        float(quote["unit_refundable"]) if quote["eligible"] else float(quote["unit_paid"])
    )
    ceiling = round(unit_ceiling * quantity, 2)
    amount = round(float(refund_amount), 2)
    supplier = round(float(supplier_amount), 2)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="退款金额需大于 0")
    if amount > ceiling + 0.01:
        raise HTTPException(status_code=400, detail=f"退款金额超过上限 ¥{ceiling:.2f}")
    if supplier > amount + 0.01:
        raise HTTPException(status_code=400, detail="供应商退款金额不能超过退款金额")

    db.add(
        OrderRefund(
            order_id=order.id,
            session_id=session.session_id if session is not None else None,
            actor_id=actor.id,
            quantity=quantity,
            refund_amount=amount,
            supplier_amount=supplier,
            rule_id=quote.get("rule_id"),
            rule_version=quote.get("rule_version") or "",
            note=note.strip(),
            manual=manual,
        )
    )
    refunded = int(order.refunded_quantity or 0) + quantity
    order.refunded_quantity = refunded
    order.status = "已退款" if refunded >= int(order.ticket_count or 1) else "部分退款"

    # 订单抽屉就是退款落账入口：全额退完后，同一订单的未结工单同步到已退款，
    # 避免工单还停在「待退款」、客服又被要求去工单里点一次执行。
    from .tickets import OPEN_STATUSES, add_event as add_ticket_event

    ticket_filters = [
        Ticket.order_id == order.id,
        Ticket.status.in_(OPEN_STATUSES),
    ]
    if session is not None:
        ticket_filters.insert(0, Ticket.session_id == session.session_id)
    ticket = (
        db.query(Ticket)
        .filter(*ticket_filters)
        .order_by(Ticket.id.desc())
        .first()
    )
    if ticket is not None:
        before_status = ticket.status
        if refunded >= int(order.ticket_count or 1):
            ticket.status = "refunded"
            ticket.open_order_id = None
            ticket.execution_status = "executed"
            ticket.execution_ref = f"SIM-{ticket.ticket_no}"
            ticket.executed_by_id = actor.id
            ticket.executed_at = datetime.utcnow()
            add_ticket_event(
                db,
                ticket,
                actor,
                "execute",
                before_status,
                "refunded",
                f"订单抽屉退款：{quantity} 份 · ¥{amount:.2f}（供应商 ¥{supplier:.2f}）",
            )
        else:
            add_ticket_event(
                db,
                ticket,
                actor,
                "order_refund",
                before_status,
                before_status,
                f"订单抽屉部分退款：{quantity} 份 · ¥{amount:.2f}（供应商 ¥{supplier:.2f}）",
            )

    if session is not None:
        from .conversations import add_event

        add_event(
            db,
            session,
            actor,
            "order_refund",
            "",
            order.order_no,
            ("人工退款 · " if manual else "")
            + f"订单 {order.order_no} 退款 {quantity} 份 · 退款 ¥{amount:.2f} · 供应商 ¥{supplier:.2f}"
            + (f" · {note.strip()}" if note.strip() else ""),
        )


def update_customer(
    db: Session,
    session: ChatSession | None,
    order: Order,
    actor: User,
    *,
    customer_name: str | None = None,
    customer_phone: str | None = None,
    customer_id_no: str | None = None,
) -> None:
    changes: list[str] = []
    name = (customer_name or "").strip()
    phone = (customer_phone or "").strip()
    id_no = (customer_id_no or "").strip()

    if name:
        if len(name) < 2 or len(name) > 30:
            raise HTTPException(status_code=400, detail="请填写 2–30 个字的出行人姓名")
        if name != order.customer_name:
            order.customer_name = name
            changes.append("姓名")
    if phone:
        if not PHONE_RE.fullmatch(phone):
            raise HTTPException(status_code=400, detail="请填写 11 位手机号")
        old_phone = order.customer_phone
        if phone != old_phone:
            # 同一个手机号是同一顾客：一起改，避免订单散在旧号下找不到。
            db.query(Order).filter(Order.customer_phone == old_phone).update(
                {Order.customer_phone: phone}, synchronize_session=False
            )
            changes.append(f"手机号 {mask_phone(phone)}")
    if id_no:
        if not ID_NO_RE.fullmatch(id_no):
            raise HTTPException(status_code=400, detail="请填写 15 位或 18 位身份证号")
        normalized = id_no.upper()
        if normalized != (order.customer_id_no or ""):
            order.customer_id_no = normalized
            changes.append("证件号")
    if not changes:
        raise HTTPException(status_code=400, detail="没有需要保存的修改")

    if session is not None:
        from .conversations import add_event

        add_event(
            db,
            session,
            actor,
            "order_customer_edit",
            "",
            order.order_no,
            f"修改订单 {order.order_no} 出行人信息：{'、'.join(changes)}",
        )
