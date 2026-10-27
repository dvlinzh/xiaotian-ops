from __future__ import annotations

from ... import persona
from ...tools import get_order
from ...actions import create_handoff_ticket
from ...text import IDENTITY_HINTS, has_text_signal, is_greeting, is_open_ended
from .context import ResolveContext

WEATHER_HINTS = ("天气", "下雨", "气温", "冷不冷", "热不热", "刮风")
TRAVEL_HINTS = (
    "去哪玩",
    "去哪儿玩",
    "哪里玩",
    "哪儿玩",
    "有什么好玩",
    "带孩子去哪",
    "周末带孩子",
    "周边游",
    "攻略",
    "推荐",
    "好玩",
    "酒店",
    "活动",
)


def _has(message: str, hints: tuple[str, ...]) -> bool:
    text = message.lower()
    return any(hint in text for hint in hints)


def handle_non_refund(ctx: ResolveContext):
    state = ctx.state
    message = ctx.message

    if not has_text_signal(message):
        state["reply"] = persona.clarify_unclear()
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        ctx.set_session("collecting")
        return state

    if state.get("unclear_input"):
        clarify_count = int(ctx.session_state.get("clarify_count") or 0) + 1
        if clarify_count < 3:
            state["reply"] = persona.clarify_unclear()
            state["mode"] = "collecting"
            state["route"] = "deterministic"
            ctx.set_session("collecting", clarify_count=clarify_count)
            return state
        # 三次仍看不懂：整理情况交人工，避免无限澄清。
        order = get_order(ctx.db, ctx.slots.get("order_no"), ctx.slots.get("phone"))
        if order:
            ticket = create_handoff_ticket(
                ctx.db,
                order,
                ctx.message,
                ctx.message[:200],
                state.get("reason", "other"),
                state["session_id"],
                "连续多次无法理解顾客意图，转人工",
                task_id=state.get("task_id"),
            )
            ctx.attach_ticket(ticket)
            state["handoff_reason"] = "连续多次无法理解顾客意图"
            state["reply"] = persona.clarify_handoff()
            state["mode"] = "done"
        else:
            state["reply"] = persona.clarify_handoff()
            state["mode"] = "collecting"
        state["route"] = "deterministic"
        extra = {}
        if not order:
            extra["pending_human_request"] = {
                "request": ctx.message,
                "normalized": ctx.message[:200],
                "reason": state.get("reason", "other"),
                "note": "连续多次无法理解顾客意图，转人工",
            }
        ctx.set_session(state["mode"], **extra)
        return state

    if _has(message, IDENTITY_HINTS):
        state["reply"] = persona.render("identity_question", message)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        ctx.set_session("collecting")
        return state

    if is_greeting(message):
        state["reply"] = persona.render("greeting", message)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        # 招呼也算一次含糊轮，避免「你好 → 闲聊 → 含糊」绕过澄清上限。
        ctx.set_session("collecting", clarify_count=1)
        return state

    intent = state.get("intent", "other")
    if intent in ("change", "query"):
        state["reply"] = persona.render("change_query", message)
        state["mode"] = "done"
        state["route"] = "deterministic"
        ctx.set_session("done")
        return state

    if _has(message, WEATHER_HINTS):
        state["reply"] = persona.render("offtopic_weather", message)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        ctx.set_session("collecting")
        return state

    if _has(message, TRAVEL_HINTS):
        state["reply"] = persona.render("offtopic_travel", message)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        ctx.set_session("collecting")
        return state

    if is_open_ended(message):
        # 混合路由：开放表达交给 LLM，reply 留空由 respond 节点生成。
        state["route"] = "llm"
        state["mode"] = "done"
        ctx.set_session("done")
        return state

    clarify_count = int(ctx.session_state.get("clarify_count") or 0) + 1
    if clarify_count <= 2:
        state["reply"] = persona.render("ambiguous", message)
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
            task_id=state.get("task_id"),
        )
        ctx.attach_ticket(ticket)
        state["handoff_reason"] = "连续两轮无法澄清意图"
        state["reply"] = persona.clarify_handoff()
        state["mode"] = "done"
    else:
        state["reply"] = persona.clarify_generic()
        state["mode"] = "collecting"
    state["route"] = "deterministic"
    extra = {}
    if not order:
        extra["pending_human_request"] = {
            "request": ctx.message,
            "normalized": ctx.message[:200],
            "reason": state.get("reason", "other"),
            "note": "连续两轮无法澄清意图，转人工",
        }
    ctx.set_session(state["mode"], **extra)
    return state
