from __future__ import annotations

from .context import ResolveContext


def handle_missing(ctx: ResolveContext):
    state = ctx.state
    missing = state.get("missing") or []
    if "phone" in missing and "order_no" in missing:
        state["reply"] = "麻烦您把手机号和订单号发我一下，我帮您查查这笔订单～"
    elif "phone" in missing:
        state["reply"] = "还需要手机号哦，麻烦把下单手机号发我一下。"
    else:
        state["reply"] = "还需要订单号哦，您可以在「我的订单」里找到它。"
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    ctx.set_session("collecting")
    return state


def handle_not_found(ctx: ResolveContext):
    state = ctx.state
    state["reply"] = "没查到这个订单，麻烦核对一下手机号和订单号，或者告诉我订单号在哪看到的。"
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    ctx.set_session("collecting")
    return state
