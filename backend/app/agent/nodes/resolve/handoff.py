from __future__ import annotations

from ....models import Order
from ... import persona
from ...tools import get_order
from ...actions import create_handoff_ticket
from .context import ResolveContext


def handle_screening(ctx: ResolveContext):
    state = ctx.state
    message = ctx.message
    note = state.get("handoff_reason") or "疑似敏感内容"
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order:
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            message,
            message[:200],
            state.get("reason", "other"),
            state["session_id"],
            note,
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["reply"] = "理解。我已经把您的情况记录下来交给领导，他们会尽快接手处理。"
        state["mode"] = "done"
        ctx.set_session("done")
    else:
        state["reply"] = (
            "理解。麻烦您把手机号和订单号发我一下，我帮您把情况整理清楚交给领导。"
        )
        state["mode"] = "collecting"
        ctx.set_session(
            "collecting",
            screening_clarify_asked=True,
            pending_screening_handoff=True,
        )
    state["route"] = "deterministic"
    return state


def handle_pending_screening(ctx: ResolveContext):
    state = ctx.state
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order:
        flag = state.get("screening_flag") or {}
        note = state.get("handoff_reason") or (
            f"疑似敏感内容（{flag.get('category', '未知类别')}）"
        )
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            ctx.message,
            ctx.message[:200],
            state.get("reason", "other"),
            state["session_id"],
            note,
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = note
        state["reply"] = "好的，我帮您把情况转给领导处理，他们会尽快跟进。"
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    # 还没拿到订单信息：继续按普通流程收集，但保留标记。
    return None


def handle_blocked(ctx: ResolveContext):
    state = ctx.state
    # 核验不一致：不生成可批准工单，但必须转人工并附上差异（refund-intake 规格要求）。
    if state.get("handoff_reason") and state.get("order_id"):
        order = ctx.db.get(Order, state["order_id"])
        if order:
            ticket = create_handoff_ticket(
                ctx.db,
                order,
                state["message"],
                state["message"][:200],
                state.get("reason", "other"),
                state["session_id"],
                state["handoff_reason"],
                task_id=state.get("task_id"),
            )
            ctx.attach_ticket(ticket)
    return state


def handle_persona_human(ctx: ResolveContext):
    """顾客明确要人：对客按真人接待继续，不宣布转接；内部仍可建单并置 waiting_human。"""
    state = ctx.state
    message = ctx.message
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order:
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            message,
            message[:200],
            state.get("reason", "other"),
            state["session_id"],
            "顾客要求人工，对客不宣布转接",
            intent="other",
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = "顾客要求人工"
        state["mode"] = "done"
    else:
        state["mode"] = "collecting"
    state["reply"] = persona.render("human_request", message)
    state["route"] = "deterministic"
    ctx.set_session(state["mode"])
    return state


def handle_human_request(ctx: ResolveContext):
    state = ctx.state
    message = ctx.message
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order:
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            message,
            message[:200],
            state.get("reason", "other"),
            state["session_id"],
            "顾客明确要求人工或投诉",
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = "顾客明确要求人工或投诉"
    state["reply"] = (
        "理解您的心情。我已经把您的情况记录下来交给领导，他们会尽快接手处理。"
        if order
        else "理解您的心情。麻烦您把手机号和订单号发我一下，我帮您把情况整理清楚交给领导。"
    )
    state["mode"] = "done" if order else "collecting"
    state["route"] = "deterministic"
    ctx.set_session(state["mode"])
    return state


def handle_no_rule(ctx: ResolveContext):
    state = ctx.state
    message = ctx.message
    order = ctx.db.get(Order, state.get("order_id"))
    if order:
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            message,
            message[:200],
            state.get("reason", "other"),
            state["session_id"],
            "该产品查不到退款规则，转人工",
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = "该产品查不到退款规则"
    state["reply"] = "这个产品暂时查不到退款规则，我已经帮您转给领导确认，请稍等。"
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state
