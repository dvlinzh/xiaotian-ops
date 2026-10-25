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


def contact_prompt(slots: dict) -> str:
    missing = [key for key in ("phone", "order_no") if not slots.get(key)]
    if "phone" in missing and "order_no" in missing:
        return "麻烦您把手机号和订单号发我一下，我帮您核实订单。"
    if "phone" in missing:
        return "还需要手机号哦，麻烦把下单手机号发我一下。"
    if "order_no" in missing:
        return "还需要订单号哦，您可以在「我的订单」里找到它。"
    return "没查到这个手机号和订单号对应的订单，麻烦核对后再发我一次。"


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
        state["reply"] = "好的，已撤回人工请求。还需要我帮您处理退款吗？"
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
        state["reply"] = "好的，我帮您把情况转给领导处理，他们会尽快跟进。"
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state
    state["reply"] = contact_prompt(ctx.slots)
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
    if ctx.session_state.get("escalated_handback"):
        state["reply"] = "这个会话已经转交过一次，不能重复转交；您直接说需求就行～"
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
    state["reply"] = (
        "理解您的心情。我已经把您的情况记录下来交给领导，他们会尽快接手处理。"
        if order
        else "理解您的心情。麻烦您把手机号和订单号发我一下，我帮您把情况整理清楚交给领导。"
    )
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
    state["reply"] = "这个产品暂时查不到退款规则，我已经帮您转给领导确认，请稍等。"
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state
