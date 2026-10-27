from __future__ import annotations

from ....models import Order
from ... import persona
from ...text import fallback_understand
from ...tools import get_order
from ...actions import create_handoff_ticket
from .context import ResolveContext

WITHDRAWAL_HINTS = (
    "不用人工",
    "不要人工",
    "不想人工",
    "不想找人工",
    "不需要人工",
    "取消人工",
    "撤回人工",
    "不用了",
    "算了",
)


def handle_pending_human(ctx: ResolveContext):
    """上一轮要人工但缺订单信息：补齐后建单，顾客撤回或换话题则释放。"""
    state = ctx.state
    session_state = ctx.session_state
    pending = session_state.get("pending_human_request")
    if not isinstance(pending, dict):
        return None
    if any(hint in ctx.message for hint in WITHDRAWAL_HINTS):
        session_state.pop("pending_human_request", None)
        state["pending_human_cleared"] = True
        state["reply"] = persona.pending_human_cleared()
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    extracted = fallback_understand(ctx.message)
    if not extracted.get("phone") and not extracted.get("order_no"):
        session_state.pop("pending_human_request", None)
        state["pending_human_cleared"] = True
        state["session_state"] = session_state
        pending = None
    if not isinstance(pending, dict):
        return None
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order is not None:
        note = str(pending.get("note") or "顾客要求人工")
        ticket = create_handoff_ticket(
            ctx.db,
            order,
            str(pending.get("request") or ctx.message),
            str(pending.get("normalized") or ctx.message[:200]),
            str(pending.get("reason") or state.get("reason", "other")),
            state["session_id"],
            note,
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = note
        state["pending_human_resolved"] = True
        state["reply"] = persona.handoff_pending()
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    state["reply"] = persona.contact_prompt(ctx.slots)
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    ctx.set_session("collecting", pending_human_request=pending)
    return state


def handle_screening(ctx: ResolveContext):
    state = ctx.state
    message = ctx.message
    flag = state.get("screening_flag") or {}
    note = state.get("handoff_reason") or (
        f"疑似敏感内容（{flag.get('category', '未知类别')}）"
        if flag
        else "疑似敏感内容"
    )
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
        state["reply"] = persona.handoff_screening(True)
        state["mode"] = "done"
        ctx.set_session("done")
    else:
        state["reply"] = persona.handoff_screening(False)
        state["mode"] = "collecting"
        ctx.set_session(
            "collecting",
            screening_clarify_asked=True,
            pending_screening_handoff=True,
            screening_flag=state.get("screening_flag") or {},
            handoff_reason=note,
        )
    state["route"] = "deterministic"
    return state


def handle_pending_screening(ctx: ResolveContext):
    state = ctx.state
    order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
    if order:
        flag = state.get("screening_flag") or ctx.session_state.get("screening_flag") or {}
        note = (
            state.get("handoff_reason")
            or ctx.session_state.get("handoff_reason")
            or f"疑似敏感内容（{flag.get('category', '未知类别')}）"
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
        state["reply"] = persona.handoff_pending()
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
    if ctx.session_state.get("escalated_handback"):
        state["reply"] = persona.handoff_repeated()
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        state["handoff"] = False
        ctx.set_session("collecting")
        return state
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
    extra = {}
    if not order:
        extra["pending_human_request"] = {
            "request": message,
            "normalized": message[:200],
            "reason": state.get("reason", "other"),
            "note": "顾客要求人工",
        }
    ctx.set_session(state["mode"], **extra)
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
    state["reply"] = persona.handoff_complaint(bool(order))
    state["mode"] = "done" if order else "collecting"
    state["route"] = "deterministic"
    extra = {}
    if not order:
        extra["pending_human_request"] = {
            "request": message,
            "normalized": message[:200],
            "reason": state.get("reason", "other"),
            "note": "顾客明确要求人工或投诉",
        }
    ctx.set_session(state["mode"], **extra)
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
    state["reply"] = persona.no_rule()
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state
