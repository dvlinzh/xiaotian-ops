from __future__ import annotations

from ...tools import get_order
from ...actions import create_handoff_ticket
from ...text import is_greeting, is_open_ended
from .context import ResolveContext


def handle_non_refund(ctx: ResolveContext):
    state = ctx.state
    if is_greeting(ctx.message):
        state["reply"] = "在的，您好，我是天天周末的客服助手。您是想咨询退款，还是想了解别的？"
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        ctx.set_session("collecting")
        return state
    intent = state.get("intent", "other")
    if intent in ("change", "query"):
        state["reply"] = (
            "改期、查订单这类需求目前还需要人工帮您处理，您可以回复「人工」，我帮您转给领导。"
        )
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    if is_open_ended(ctx.message):
        # 混合路由：开放表达交给 LLM，reply 留空由 respond 节点生成。
        state["route"] = "llm"
        state["mode"] = "done"
        ctx.set_session("done")
        return state
    clarify_count = int(ctx.session_state.get("clarify_count") or 0) + 1
    if clarify_count <= 2:
        state["reply"] = (
            "我这边主要帮您处理退款相关的问题。您是想咨询退款，还是需要我帮您转给领导？"
        )
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        ctx.set_session("collecting", clarify_count=clarify_count)
        return state
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order:
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            ctx.message,
            ctx.message[:200],
            state.get("reason", "other"),
            state["session_id"],
            "连续两轮无法澄清意图，转人工",
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = "连续两轮无法澄清意图"
        state["reply"] = "好的，我帮您把情况转给领导处理，他们会尽快跟进。"
        state["mode"] = "done"
    else:
        state["reply"] = "好的，我帮您转给领导，麻烦您把手机号和订单号发我一下，方便他们接手。"
        state["mode"] = "collecting"
    state["route"] = "deterministic"
    ctx.set_session(state["mode"])
    return state
