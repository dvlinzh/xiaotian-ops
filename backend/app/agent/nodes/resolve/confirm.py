from __future__ import annotations

from ....models import Order, RefundRule
from ....services.rules import RefundQuote
from ...actions import create_refund_ticket
from ...text import confirmation_choice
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


def _create_tickets(ctx: ResolveContext, pending_orders: list[dict]):
    state = ctx.state
    tickets = []
    for item in pending_orders:
        order = ctx.db.get(Order, item.get("order_id"))
        rule = ctx.db.get(RefundRule, item.get("rule_id"))
        if not order or not rule:
            state["reply"] = "订单信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"
            state["mode"] = "collecting"
            ctx.set_session("collecting")
            return state
        ticket = create_refund_ticket(
            ctx.db,
            order,
            rule,
            RefundQuote(**item["quote"]),
            item["request"],
            item["normalized"],
            item["reason"],
            state["session_id"],
            "new",
            "none",
            task_id=state.get("task_id"),
        )
        tickets.append((order, ticket))

    if not tickets:
        state["reply"] = "订单信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"
        state["mode"] = "collecting"
        ctx.set_session("collecting")
        return state

    if len(tickets) == 1:
        order, ticket = tickets[0]
        state["reply"] = (
            f"好的，已经帮您把退款申请整理好交给{HANDOFF_TARGET}了。工单号 {ticket.ticket_no}，"
            "稍后会有工作人员帮您处理。"
        )
    else:
        lines = "；".join(
            f"订单 {order.order_no} → 工单 {ticket.ticket_no}" for order, ticket in tickets
        )
        state["reply"] = (
            f"好的，已经帮您把 {len(tickets)} 笔退款申请整理好了：{lines}。"
            f"{HANDOFF_TARGET}会一张一张处理。"
        )
    state["ticket_id"] = tickets[0][1].id
    state["ticket_ids"] = [ticket.id for _, ticket in tickets]
    state["ticket_status"] = tickets[0][1].status
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state
