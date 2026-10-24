from __future__ import annotations

from ....models import Order, RefundRule
from ....services.rules import RefundQuote
from ...actions import create_refund_ticket
from ...text import confirmation_choice
from .context import ResolveContext

HANDOFF_TARGET = "供应商/领导"


def handle_confirmation(ctx: ResolveContext):
    state = ctx.state
    pending = ctx.session_state.get("pending") or {}
    changed = bool(pending) and (
        (state.get("order_no") and state["order_no"] != pending.get("order_no"))
        or (state.get("phone") and state["phone"] != pending.get("phone"))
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
            order = ctx.db.get(Order, pending.get("order_id"))
            rule = ctx.db.get(RefundRule, pending.get("rule_id"))
            if not order or not rule:
                state["reply"] = "订单信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"
                state["mode"] = "collecting"
                ctx.set_session("collecting")
                return state
            ticket = create_refund_ticket(
                ctx.db,
                order,
                rule,
                RefundQuote(**pending["quote"]),
                pending["request"],
                pending["normalized"],
                pending["reason"],
                state["session_id"],
                "new",
                "none",
            )
            state["reply"] = (
                f"好的，已经帮您把退款申请整理好交给{HANDOFF_TARGET}了。工单号 {ticket.ticket_no}，"
                "稍后会有工作人员帮您处理。"
            )
            state["ticket_id"] = ticket.id
            state["ticket_status"] = ticket.status
            state["mode"] = "done"
            state["route"] = "deterministic"
            ctx.set_session("done")
            return state
        state["reply"] = (
            "您确认的话回复「确认退款」，我帮您生成退款申请；如果先不退，回复「先不退」。"
        )
        state["mode"] = "awaiting_confirmation"
        state["route"] = "deterministic"
        ctx.set_session("awaiting_confirmation", pending=pending)
        return state
    # 顾客中途改了手机号或订单号：丢掉旧报价，按新槽位重新查。
    ctx.session_state.pop("pending", None)
    ctx.session_state["mode"] = "collecting"
    return None
