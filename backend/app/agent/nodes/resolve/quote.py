from __future__ import annotations

from dataclasses import asdict

from ....models import ConversationTask, Order, RefundRule
from ....services.rules import RefundQuote
from ....services.tickets import add_supplement, find_open_ticket, transition_ticket
from ... import persona
from ...text import confirmation_choice
from ...tools import mark_reused_ticket, reason_label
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
        reused_evidence = existing.status == "escalated" or (
            existing.status == "evidence_needed"
            and (reason in ("illness", "weather", "consumed") or rule.evidence_required)
        )
        if reused_evidence:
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
            state["ticket_reused"] = True
            state["pending_human_resolved"] = True
            state["handoff"] = True
            state["handoff_reason"] = "订单已有处理中的退款工单"
            state["reply"] = persona.reused_ticket(existing.status)
            state["mode"] = "done"
            state["route"] = "deterministic"
            ctx.set_session("done")
            return state
        choice = confirmation_choice(ctx.message)
        if choice == "confirm":
            state["ticket_id"] = existing.id
            state["ticket_status"] = existing.status
            state["reply"] = persona.quote_confirmed()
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
                state["reply"] = persona.quote_cancelled()
            else:
                add_supplement(
                    ctx.db,
                    existing,
                    ctx.message,
                    source="customer",
                    session_id=state["session_id"],
                )
                state["reply"] = persona.quote_withdraw_recorded()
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
        state["reply"] = persona.quote_existing(existing.ticket_no)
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
    if mark_reused_ticket(state, ticket):
        state["reply"] = persona.reused_ticket(ticket.status)
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    evidence_types = "、".join(rule.evidence_types or ["就诊记录", "就医付款凭证"])
    state["reply"] = persona.render(
        "evidence_request",
        ctx.message,
        {"evidence_types": evidence_types},
    )
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["handoff"] = True
    state["handoff_reason"] = "例外情形，需材料后转人工"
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
    if mark_reused_ticket(state, ticket):
        state["reply"] = persona.reused_ticket(ticket.status)
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    state["reply"] = persona.quote_ineligible(quote.reason)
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
        "rule_snapshot": {
            "id": rule.id,
            "version": rule.version,
            "policy_text": rule.policy_text,
            "refund_window_hours": rule.refund_window_hours,
            "fee_rate": float(rule.fee_rate or 0),
            "evidence_required": bool(rule.evidence_required),
            "evidence_types": list(rule.evidence_types or []),
        },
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
        state["reply"] = persona.quote_multi(
            [
                (item["order_no"], float(item["quote"]["refundable_amount"]))
                for item in pending_orders
            ]
        )
    else:
        state["reply"] = persona.quote_ready(
            order.order_no,
            order.product.name,
            float(order.paid_amount),
            quote.policy_text,
            float(quote.refundable_amount),
        )
    state["mode"] = "awaiting_confirmation"
    state["route"] = "deterministic"
    ctx.set_session(
        "awaiting_confirmation",
        pending=pending,
        pending_orders=pending_orders,
    )
    return state
