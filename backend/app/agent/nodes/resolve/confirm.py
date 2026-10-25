from __future__ import annotations

from dataclasses import asdict

from ....models import Order, RefundRule
from ....services.rules import RefundQuote, quote_refund
from ...actions import create_refund_ticket
from ...text import confirmation_choice
from ...tools import mark_reused_ticket, reused_ticket_reply
from .context import ResolveContext

HANDOFF_TARGET = "供应商/领导"


def _pending_orders(session_state: dict) -> list[dict]:
    orders = [dict(item) for item in (session_state.get("pending_orders") or [])]
    if orders:
        return orders
    pending = session_state.get("pending")
    return [dict(pending)] if pending else []


def handle_confirmation(ctx: ResolveContext):
    state = ctx.state
    pending_orders = _pending_orders(ctx.session_state)
    pending = ctx.session_state.get("pending") or (
        pending_orders[-1] if pending_orders else {}
    )
    current_no = state.get("order_no")
    current_phone = state.get("phone")
    pending_nos = {item.get("order_no") for item in pending_orders}
    current_item = next(
        (item for item in pending_orders if item.get("order_no") == current_no), None
    )
    changed = bool(pending_orders) and (
        (current_no and current_no not in pending_nos)
        or (current_item and current_phone and current_phone != current_item.get("phone"))
    )
    if not changed:
        choice = confirmation_choice(ctx.message)
        if choice == "cancel":
            state["reply"] = "好的，这次先不申请退款。如果之后需要，随时告诉我。"
            state["mode"] = "done"
            state["route"] = "deterministic"
            ctx.set_session("done")
            return state
        if choice == "confirm":
            return _create_tickets(ctx, pending_orders)
        state["reply"] = (
            "您确认的话回复「确认退款」，我帮您生成退款申请；如果先不退，回复「先不退」。"
        )
        state["mode"] = "awaiting_confirmation"
        state["route"] = "deterministic"
        ctx.set_session(
            "awaiting_confirmation",
            pending=pending,
            pending_orders=pending_orders,
        )
        return state

    if current_no and current_no not in pending_nos:
        # 顾客在确认前追加订单：保留已报价的 pending_orders，交给 lookup/quote 追加。
        ctx.session_state["mode"] = "collecting"
        return None

    # 同一订单换了手机号：丢掉旧报价，按新槽位重新查。
    ctx.session_state.pop("pending", None)
    ctx.session_state.pop("pending_orders", None)
    ctx.session_state["mode"] = "collecting"
    return None


def _rule_snapshot(rule: RefundRule) -> dict:
    return {
        "id": rule.id,
        "version": rule.version,
        "policy_text": rule.policy_text,
        "refund_window_hours": rule.refund_window_hours,
        "fee_rate": float(rule.fee_rate or 0),
        "evidence_required": bool(rule.evidence_required),
        "evidence_types": list(rule.evidence_types or []),
    }


def _ticket_status(quote, rule, reason: str) -> tuple[str, str, str]:
    if reason in ("illness", "weather", "consumed") or rule.evidence_required:
        return "evidence_needed", "requested", "例外情形，需材料后转人工"
    if not quote.eligible:
        return "escalated", "none", "规则判定不可退或可退金额为 0，转人工"
    return "new", "none", ""


def _create_tickets(ctx: ResolveContext, pending_orders: list[dict]):
    state = ctx.state
    fresh_items = []
    changed = False
    for item in pending_orders:
        order = ctx.db.get(Order, item.get("order_id"))
        rule = ctx.db.get(RefundRule, item.get("rule_id"))
        if not order or not rule:
            state["reply"] = "订单信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"
            state["mode"] = "collecting"
            ctx.set_session("collecting")
            return state
        fresh_quote = quote_refund(order, rule)
        snapshot = _rule_snapshot(rule)
        fresh_item = dict(item)
        fresh_item.update(
            {
                "order_id": order.id,
                "order_no": order.order_no,
                "phone": order.customer_phone,
                "rule_id": rule.id,
                "quote": asdict(fresh_quote),
                "rule_snapshot": snapshot,
            }
        )
        if (
            item.get("order_id") != order.id
            or item.get("rule_id") != rule.id
            or item.get("quote") != fresh_item["quote"]
            or (
                item.get("rule_snapshot") is not None
                and item.get("rule_snapshot") != snapshot
            )
        ):
            changed = True
        fresh_items.append((fresh_item, order, rule, fresh_quote))

    if changed:
        lines = "；".join(
            f"订单 {item['order_no']} 最新可退 ¥{quote.refundable_amount:.2f}"
            for item, _, _, quote in fresh_items
        )
        reason_text = "；".join(
            quote.reason for _, _, _, quote in fresh_items if quote.reason
        )
        state["reply"] = (
            f"退款条件有变化：{reason_text or lines}。{lines}。"
            "请重新回复「确认退款」；如果先不退，回复「先不退」。"
        )
        state["mode"] = "awaiting_confirmation"
        state["route"] = "deterministic"
        ctx.set_session(
            "awaiting_confirmation",
            pending=fresh_items[-1][0],
            pending_orders=[item for item, _, _, _ in fresh_items],
        )
        return state

    tickets = []
    for item, order, rule, fresh_quote in fresh_items:
        status, evidence_status, note = _ticket_status(
            fresh_quote, rule, item.get("reason") or "other"
        )
        ticket = create_refund_ticket(
            ctx.db,
            order,
            rule,
            fresh_quote,
            item["request"],
            item["normalized"],
            item["reason"],
            state["session_id"],
            status,
            evidence_status,
            note,
            task_id=state.get("task_id"),
        )
        tickets.append((order, ticket, status, note, rule))

    reused = next(
        (item for item in tickets if not getattr(item[1], "_created_this_call", True)),
        None,
    )
    if reused is not None:
        mark_reused_ticket(state, reused[1])
        state["reply"] = reused_ticket_reply(reused[1].status)
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state

    state["ticket_id"] = tickets[0][1].id
    state["ticket_ids"] = [ticket.id for _, ticket, _, _, _ in tickets]
    state["ticket_status"] = tickets[0][1].status
    state["route"] = "deterministic"

    evidence_items = [item for item in tickets if item[2] == "evidence_needed"]
    escalated_items = [item for item in tickets if item[2] == "escalated"]
    if evidence_items:
        rule = evidence_items[0][4]
        evidence_types = "、".join(rule.evidence_types or ["就诊记录", "就医付款凭证"])
        state["reply"] = (
            f"退款条件已重新确认。请提供证明材料，比如{evidence_types}，"
            "我帮您一起交给领导。"
        )
        state["handoff"] = True
        state["handoff_reason"] = evidence_items[0][3]
        state["mode"] = "awaiting_evidence"
        ctx.set_session("awaiting_evidence", ticket_id=state["ticket_id"])
        return state
    if escalated_items:
        state["reply"] = (
            f"最新结果：{escalated_items[0][3] or '规则判定不可退'}。"
            "我已把情况转给领导人工判断，请稍等。"
        )
        state["handoff"] = True
        state["handoff_reason"] = escalated_items[0][3]
        state["mode"] = "done"
        ctx.set_session("done")
        return state

    if len(tickets) == 1:
        order, ticket, _, _, _ = tickets[0]
        state["reply"] = (
            f"好的，已经帮您把退款申请整理好交给{HANDOFF_TARGET}了。工单号 {ticket.ticket_no}，"
            "稍后会有工作人员帮您处理。"
        )
    else:
        lines = "；".join(
            f"订单 {order.order_no} → 工单 {ticket.ticket_no}"
            for order, ticket, _, _, _ in tickets
        )
        state["reply"] = (
            f"好的，已经帮您把 {len(tickets)} 笔退款申请整理好了：{lines}。"
            f"{HANDOFF_TARGET}会一张一张处理。"
        )
    state["mode"] = "done"
    ctx.set_session("done")
    return state
