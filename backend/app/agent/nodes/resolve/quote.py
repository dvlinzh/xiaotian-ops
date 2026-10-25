from __future__ import annotations

from dataclasses import asdict

from ....models import ConversationTask, Order, RefundRule
from ....services.rules import RefundQuote
from ....services.tickets import add_supplement, find_open_ticket, transition_ticket
from ... import persona
from ...text import confirmation_choice
from ...tools import reason_label
from ...actions import create_refund_ticket
from .context import ResolveContext


def handle_quote(ctx: ResolveContext):
    state = ctx.state
    if not state.get("quote"):
        return state

    order = ctx.db.get(Order, state["order_id"])
    rule = ctx.db.get(RefundRule, state["rule_id"])
    quote = RefundQuote(**state["quote"])
    reason = state.get("reason", "other")
    normalized = f"退款：订单 {order.order_no}，原因 {reason_label(reason)}"

    existing = find_open_ticket(ctx.db, order.id)
    if existing is not None:
        choice = confirmation_choice(ctx.message)
        if choice == "confirm":
            state["ticket_id"] = existing.id
            state["ticket_status"] = existing.status
            state["reply"] = "嗯嗯，好的～"
            state["mode"] = "done"
            state["route"] = "deterministic"
            ctx.set_session("done")
            return state
        if choice == "cancel":
            if existing.status == "new":
                transition_ticket(
                    ctx.db,
                    existing,
                    "bot_withdraw",
                    None,
                    note="顾客在对话中撤回退款申请",
                )
                state["reply"] = "好的，那这边帮您把申请取消了。"
            else:
                add_supplement(
                    ctx.db,
                    existing,
                    ctx.message,
                    source="customer",
                    session_id=state["session_id"],
                )
                state["reply"] = "这个工单已经交给供应商/领导处理了，我把您想撤回的情况记上去了。"
            state["ticket_id"] = existing.id
            state["ticket_status"] = existing.status
            state["mode"] = "done"
            state["route"] = "deterministic"
            ctx.set_session("done")
            return state
        if ctx.message:
            add_supplement(
                ctx.db,
                existing,
                ctx.message,
                source="customer",
                session_id=state["session_id"],
            )
        state["ticket_id"] = existing.id
        state["ticket_status"] = existing.status
        state["reply"] = (
            f"这个订单已经有一张处理中的工单 {existing.ticket_no}，"
            "我把您这次补充的情况记上去了。"
        )
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state

    if reason in ("illness", "weather", "consumed") or rule.evidence_required:
        return _request_evidence(ctx, order, rule, quote, reason, normalized)
    if not quote.eligible:
        return _escalate_ineligible(ctx, order, rule, quote, reason, normalized)
    return _prepare_pending(ctx, order, rule, quote, reason, normalized)


def _request_evidence(ctx, order, rule, quote, reason, normalized):
    state = ctx.state
    ticket = create_refund_ticket(
        ctx.db,
        order,
        rule,
        quote,
        ctx.message,
        normalized,
        reason,
        state["session_id"],
        "evidence_needed",
        "requested",
        "例外情形，需材料后转人工",
        task_id=state.get("task_id"),
    )
    evidence_types = "、".join(rule.evidence_types or ["就诊记录", "就医付款凭证"])
    state["reply"] = persona.render(
        "evidence_request",
        ctx.message,
        {"evidence_types": evidence_types},
    )
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["mode"] = "awaiting_evidence"
    state["route"] = "deterministic"
    ctx.set_session("awaiting_evidence", ticket_id=ticket.id)
    return state


def _escalate_ineligible(ctx, order, rule, quote, reason, normalized):
    state = ctx.state
    ticket = create_refund_ticket(
        ctx.db,
        order,
        rule,
        quote,
        ctx.message,
        normalized,
        reason,
        state["session_id"],
        "escalated",
        "none",
        "规则判定不可退或可退金额为 0，转人工",
        task_id=state.get("task_id"),
    )
    state["reply"] = (
        f"查到了：{quote.reason}。这个金额我这边改不了，"
        "但我可以把您的情况和诉求整理给领导，让他们帮您看看。"
    )
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state


def _prepare_pending(ctx, order, rule, quote, reason, normalized):
    state = ctx.state
    pending = {
        "order_id": order.id,
        "order_no": order.order_no,
        "phone": order.customer_phone,
        "rule_id": rule.id,
        "reason": reason,
        "request": ctx.message,
        "normalized": normalized,
        "quote": asdict(quote),
    }
    task = (
        ctx.db.get(ConversationTask, state["task_id"])
        if state.get("task_id")
        else None
    )
    if task is not None:
        task_slots = dict(task.slots or {})
        orders = [dict(item) for item in (task_slots.get("orders") or [])]
        target = next(
            (item for item in orders if item.get("order_no") == order.order_no), None
        )
        if target is None:
            orders.append({"phone": order.customer_phone, "order_no": order.order_no})
        else:
            target["phone"] = order.customer_phone
        task_slots["orders"] = orders
        task.slots = task_slots
    previous = [dict(item) for item in (ctx.session_state.get("pending_orders") or [])]
    if not previous and ctx.session_state.get("pending"):
        previous = [dict(ctx.session_state["pending"])]
    pending_orders = [item for item in previous if item.get("order_no") != pending["order_no"]]
    pending_orders.append(pending)

    if len(pending_orders) > 1:
        lines = "；".join(
            f"订单 {item['order_no']} 可退 ¥{item['quote']['refundable_amount']:.2f}"
            for item in pending_orders
        )
        state["reply"] = (
            f"好的，一共 {len(pending_orders)} 单：{lines}。"
            "都确认要退的话，回复「确认退款」；如果先不退，回复「先不退」。"
        )
    else:
        state["reply"] = (
            f"查到了：订单 {order.order_no}，{order.product.name}，实付 ¥{order.paid_amount:.2f}。"
            f"{quote.policy_text} 按规则可退 ¥{quote.refundable_amount:.2f}。"
            "还有其他订单要一起退吗？如果就这些，回复「确认退款」，我帮您生成退款申请；"
            "如果先不退，回复「先不退」。"
        )
    state["mode"] = "awaiting_confirmation"
    state["route"] = "deterministic"
    ctx.set_session(
        "awaiting_confirmation",
        pending=pending,
        pending_orders=pending_orders,
    )
    return state
