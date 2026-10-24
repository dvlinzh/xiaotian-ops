from __future__ import annotations

from dataclasses import asdict

from ....models import Order, RefundRule
from ....services.rules import RefundQuote
from ....services.tickets import add_supplement, find_open_ticket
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
            "我把您这次补充的情况记上去了，供应商/领导会一起看。"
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
    )
    evidence_types = "、".join(rule.evidence_types or ["就诊记录", "就医付款凭证"])
    state["reply"] = (
        f"先别着急。这个产品的退款需要提供证明材料，比如{evidence_types}。"
        "您方便发图片给我吗？我帮您一起交给领导。"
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
    state["reply"] = (
        f"查到了：订单 {order.order_no}，{order.product.name}，实付 ¥{order.paid_amount:.2f}。"
        f"{quote.policy_text} 按规则可退 ¥{quote.refundable_amount:.2f}。"
        "您确认的话回复「确认退款」，我帮您生成退款申请；如果先不退，回复「先不退」。"
    )
    state["mode"] = "awaiting_confirmation"
    state["route"] = "deterministic"
    ctx.set_session("awaiting_confirmation", pending=pending)
    return state
