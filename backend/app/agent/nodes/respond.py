from __future__ import annotations

from sqlalchemy.orm import Session

from ...config import settings
from ...services import ledger as ledger_service
from ...services.settings import get_behavior_config
from .. import persona
from ..context import build_context_packet
from ..guard import validate_reply
from ..llm import ModelNotConfigured, chat_completion
from ..prompts import (
    FALLBACK_OPEN_REPLY,
    PERSONA_VERSION,
    PROMPT_VERSION,
    compose_system,
)
from ..reply_policy import (
    DETERMINISTIC_FACT,
    DETERMINISTIC_SAFETY,
    DETERMINISTIC_TASK,
    TEMPLATE_FALLBACK,
    decide_reply_plan,
)
from ..state import ChatState
from ..text import is_repeat_request

DETERMINISTIC_MODES = (DETERMINISTIC_SAFETY, DETERMINISTIC_FACT, DETERMINISTIC_TASK)


GOAL_BY_SCENARIO = {
    "A4": "处理顾客的退款申请",
    "A5": "处理顾客的改期请求",
    "A1": "查询订单状态",
    "A2": "查询退款进度",
    "A3": "说明退款规则",
    "P2": (
        "一次问全缺失的城市、人数、日期、时长、预算、偏好，"
        "信息齐全后给 2–3 个候选与产品链接"
    ),
    "P3": (
        "一次问全缺失的城市、人数、时长、预算、天气/室内外、偏好，"
        "信息齐全后给 2–3 个候选、产品链接与一天时间轴"
    ),
    "complaint": "安抚顾客并记录投诉",
}


def _minimal_fact_reply(state: ChatState, packet) -> str:
    """模型失败时的最小事实句；不使用 handler 写的整句模板。"""
    if state.get("unclear_input"):
        return persona.clarify_unclear()
    facts = packet.facts or {}
    pending = (packet.tasks or {}).get("pending_question") or {}
    if pending.get("question"):
        return pending["question"]
    if state.get("scenario") == "P3":
        travel = ((packet.tasks or {}).get("slots") or {}).get("travel") or {}
        missing = [
            slot
            for slot in (
                "city",
                "people",
                "duration",
                "budget",
                "weather_pref",
                "preference",
            )
            if not travel.get(slot)
        ]
        if missing:
            return persona.itinerary_question(missing)
        products = facts.get("products") or []
        if products:
            return persona.itinerary_plan(travel, products)
        return persona.itinerary_placeholder()
    if facts.get("ticket_no"):
        return f"申请编号 {facts['ticket_no']}，这边会尽快帮您处理。"
    if facts.get("order_no") and facts.get("refundable_amount") is not None:
        return (
            f"订单 {facts['order_no']} 按规则可退 "
            f"¥{float(facts['refundable_amount']):.2f}。"
        )
    pending_state = state.get("pending_question") or {}
    if pending_state.get("question"):
        return pending_state["question"]
    return FALLBACK_OPEN_REPLY


def _task_spec(state: ChatState, packet) -> dict:
    ledger = packet.ledger or {}
    pending = (packet.tasks or {}).get("pending_question") or {}
    confirmed = dict(ledger.get("confirmed_facts") or {})
    slots = (packet.tasks or {}).get("slots") or {}
    travel = slots.get("travel") or {}
    for key in (
        "city",
        "people",
        "duration",
        "budget",
        "preference",
        "weather_pref",
        "date",
    ):
        if travel.get(key) not in (None, "", [], {}):
            confirmed.setdefault(key, travel[key])
    if slots.get("phone"):
        confirmed.setdefault("phone", slots["phone"])
    if (packet.facts or {}).get("order_no"):
        confirmed.setdefault("order_no", packet.facts["order_no"])
    missing = pending.get("slots") or state.get("missing") or []
    missing = [item for item in missing if item not in confirmed]
    goal = GOAL_BY_SCENARIO.get(
        state.get("scenario") or "", "接住顾客当前的问题并推进下一步"
    )
    if state.get("unclear_input"):
        goal = (
            "顾客这句话看不懂：用一句澄清请顾客自己说想办什么，"
            "不要猜诉求、不要给预设选项、不要重复上一句问候"
        )
    next_action = ledger.get("next_action") or (
        "ask_customer" if pending.get("question") else ""
    )
    last_turn = ledger.get("last_bot_turn_summary") or {}
    do_not_repeat = [
        value
        for value in (last_turn.get("told"), last_turn.get("waiting_for"))
        if value and value != "顾客回复"
    ]
    return {
        "goal": goal,
        "confirmed": confirmed,
        "known": (packet.tasks or {}).get("slots") or {},
        "missing": missing,
        "next_action": next_action,
        "facts": packet.facts,
        "do_not_repeat": do_not_repeat,
        "recent_openings": ledger.get("recent_openings") or [],
    }


def _last_turn_summary(state: ChatState, packet) -> dict:
    ledger = packet.ledger or {}
    facts = packet.facts or {}
    if facts.get("ticket_no"):
        told = f"已生成退款申请，申请编号 {facts['ticket_no']}"
        next_step = "等待供应商/领导处理"
    elif facts.get("refundable_amount") is not None:
        told = (
            f"订单 {facts.get('order_no')} 按规则可退 "
            f"¥{float(facts['refundable_amount']):.2f}"
        )
        next_step = "等待顾客确认"
    else:
        told = "回应了顾客当前问题"
        next_step = ledger.get("next_action") or "继续跟进"
    pending = ledger.get("pending_question") or (
        packet.tasks or {}
    ).get("pending_question") or {}
    waiting_for = pending.get("question") or "顾客回复"
    return {"told": told, "waiting_for": waiting_for, "next_step": next_step}


def _attempt_model(
    db: Session,
    complete,
    messages: list[dict],
    facts: dict,
    max_chars: int,
    *,
    temperature: float = 0.5,
    ledger: dict | None = None,
    recent_bot_lines: list[str] | None = None,
    customer_message: str = "",
    allow_repeat: bool = False,
) -> dict:
    """调用模型最多两次（guard 失败重试一次），返回候选与校验结果。"""
    attempts = 0
    reasons: list[str] = []
    reply = ""
    last = ""
    while attempts < 2:
        attempts += 1
        try:
            raw = complete(db, messages, temperature=temperature)
        except ModelNotConfigured:
            reasons.append("model_not_configured")
            break
        except Exception as exc:  # noqa: BLE001 - 模型失败回落最小事实句
            reasons.append(f"model_error:{exc.__class__.__name__}")
            break
        candidate = (raw or "").strip()
        last = candidate
        result = validate_reply(
            candidate,
            facts,
            max_chars=max_chars,
            ledger=ledger,
            recent_bot_lines=recent_bot_lines,
            customer_message=customer_message,
            allow_repeat=allow_repeat,
        )
        if result.ok:
            reply = candidate
            reasons = []
            break
        reasons.extend(result.reasons)
        if attempts == 1:
            messages = messages + [
                {
                    "role": "user",
                    "content": (
                        "上一条回复不合规（" + "、".join(result.reasons) + "）。"
                        "请严格按给定事实与回复要求重新回复一次，不要编造或承诺。"
                    ),
                }
            ]
    return {
        "reply": reply,
        "last": last,
        "attempts": attempts,
        "reasons": list(dict.fromkeys(reasons)),
    }


def _shadow_snapshot(
    db: Session,
    complete,
    packet,
    plan,
    behavior: dict,
    state: ChatState,
    *,
    template_reply: str,
) -> dict:
    """影子模式：额外生成模型回复写入 trace，不改变对客回复。"""
    system = compose_system(
        scenario_card=packet.policy.get("scenario_card"),
        task_spec=_task_spec(state, packet),
        identity_question=bool((packet.safety or {}).get("identity_question")),
        constraints=plan.constraints,
        extra=packet.context_prompt(),
    )
    messages = packet.to_model_messages(system)
    result = _attempt_model(
        db,
        complete,
        messages,
        packet.facts,
        behavior["max_reply_chars"],
        temperature=plan.temperature,
        ledger=packet.ledger,
        recent_bot_lines=packet.recent_bot_lines,
        customer_message=state.get("message", ""),
        allow_repeat=is_repeat_request(state.get("message", ""))
        or bool((packet.safety or {}).get("identity_question")),
    )
    snapshot = {
        "model_reply": result["reply"] or result["last"],
        "template_reply": template_reply,
        "sent": "template",
        "validation": {
            "ok": bool(result["reply"]),
            "attempts": result["attempts"],
            "reasons": result["reasons"],
        },
    }
    return snapshot


def _append_secondary(state: ChatState, meta: dict) -> None:
    extras = [item for item in (state.get("secondary_replies") or []) if item]
    if not extras:
        return
    reply = (state.get("reply") or "").strip()
    state["reply"] = f"{reply}\n" + "\n".join(extras) if reply else "\n".join(extras)
    meta["secondary_replies"] = extras


def _record_ledger(db: Session, state: ChatState, packet) -> None:
    task = ledger_service.for_state(db, state)
    if task is None:
        return
    facts = packet.facts or {}
    pending = (packet.tasks or {}).get("pending_question") or {}
    if state.get("mode") in ("awaiting_confirmation", "done") and not state.get(
        "missing"
    ):
        # 信息已齐或已报价/建单：清掉上一轮追问契约，避免下一轮仍显示“正在等”。
        pending = {}
        task.pending_question = {}
        ledger_service.clear_pending_question(task)
    if pending.get("question"):
        ledger_service.record_asked(
            task,
            question=str(pending["question"]),
            slots=list(pending.get("slots") or []),
        )
    if facts.get("order_no") and facts.get("refundable_amount") is not None:
        ledger_service.record_quote(
            task,
            order_no=str(facts["order_no"]),
            paid_amount=float(facts.get("paid_amount") or 0),
            refundable_amount=float(facts["refundable_amount"]),
            policy_text=str(facts.get("policy_text") or ""),
        )
    if facts.get("ticket_no"):
        ledger_service.record_ticket(
            task,
            ticket_no=str(facts["ticket_no"]),
            status=str(facts.get("ticket_status") or ""),
        )
    if state.get("handoff"):
        ledger_service.record_handoff(
            task,
            status="waiting_human",
            reason=str(state.get("handoff_reason") or ""),
        )
    ledger_service.record_known_slots(
        task, (packet.tasks or {}).get("slots") or {}
    )
    slots = (packet.tasks or {}).get("slots") or {}
    travel = slots.get("travel") or {}
    confirmed: dict = {}
    for key in (
        "city",
        "people",
        "duration",
        "budget",
        "preference",
        "weather_pref",
        "date",
    ):
        if travel.get(key) not in (None, "", [], {}):
            confirmed[key] = travel[key]
    for key in ("phone",):
        if slots.get(key):
            confirmed[key] = slots[key]
    for key in ("order_no", "refundable_amount", "ticket_no"):
        if facts.get(key) not in (None, "", [], {}):
            confirmed[key] = facts[key]
    ledger_service.record_confirmed(task, confirmed)
    reply = (state.get("reply") or "").strip()
    if reply:
        ledger_service.record_bot_line(task, reply)
        ledger_service.record_opening(task, reply)
    if facts:
        ledger_service.record_facts(task, facts)
    ledger_service.record_last_turn(task, **_last_turn_summary(state, packet))


def respond_node(
    state: ChatState,
    db: Session,
    complete=chat_completion,
) -> ChatState:
    packet = build_context_packet(db, state)
    behavior = get_behavior_config(db)
    plan = decide_reply_plan(
        state,
        facts=packet.facts,
        v2_enabled=bool(getattr(settings, "reply_policy_v2", False)),
    )
    shadow_enabled = bool(getattr(settings, "reply_policy_shadow", False))
    state["reply_mode"] = plan.mode
    meta = packet.to_meta()
    meta.update(
        {
            "reply_plan": plan.mode,
            "persona_version": PERSONA_VERSION,
            "prompt_version": PROMPT_VERSION,
            "task_spec": _task_spec(state, packet),
        }
    )

    if plan.mode in DETERMINISTIC_MODES:
        state["reply"] = state.get("reply") or _minimal_fact_reply(state, packet)
        state["route"] = "deterministic"
        meta["validation"] = {"ok": True, "skipped": "deterministic"}
        if shadow_enabled and plan.mode == DETERMINISTIC_TASK and state["reply"]:
            meta["shadow"] = _shadow_snapshot(
                db,
                complete,
                packet,
                plan,
                behavior,
                state,
                template_reply=state["reply"],
            )
        _append_secondary(state, meta)
        _record_ledger(db, state, packet)
        state["reply_meta"] = meta
        return state

    if plan.mode == TEMPLATE_FALLBACK:
        state["reply"] = _minimal_fact_reply(state, packet)
        state["route"] = "template"
        meta["validation"] = {
            "ok": False,
            "reason": "model_unavailable",
            "fallback": True,
        }
        _append_secondary(state, meta)
        _record_ledger(db, state, packet)
        state["reply_meta"] = meta
        return state

    # llm_task / llm_open：人设 + 场景卡 + 任务规格 + 事实白名单 + 上下文包。
    system = compose_system(
        scenario_card=packet.policy.get("scenario_card"),
        task_spec=_task_spec(state, packet),
        identity_question=bool((packet.safety or {}).get("identity_question")),
        constraints=plan.constraints,
        extra=packet.context_prompt(),
    )
    messages = packet.to_model_messages(system)
    result = _attempt_model(
        db,
        complete,
        messages,
        packet.facts,
        behavior["max_reply_chars"],
        temperature=plan.temperature,
        ledger=packet.ledger,
        recent_bot_lines=packet.recent_bot_lines,
        customer_message=state.get("message", ""),
        allow_repeat=is_repeat_request(state.get("message", ""))
        or bool((packet.safety or {}).get("identity_question")),
    )
    fallback_reply = _minimal_fact_reply(state, packet)

    if result["reply"]:
        state["reply"] = result["reply"]
        state["route"] = "llm"
        state["reply_mode"] = plan.mode
        meta["validation"] = {
            "ok": True,
            "attempts": result["attempts"],
            "reasons": [],
            "fallback": False,
        }
    else:
        state["reply"] = fallback_reply
        state["route"] = "template"
        state["reply_mode"] = TEMPLATE_FALLBACK
        meta["validation"] = {
            "ok": False,
            "attempts": result["attempts"],
            "reasons": result["reasons"],
            "fallback": True,
        }
    if shadow_enabled:
        meta["shadow"] = {
            "model_reply": result["reply"] or result["last"],
            "template_reply": fallback_reply,
            "sent": "model" if result["reply"] else "template",
            "validation": meta["validation"],
        }
    _append_secondary(state, meta)
    _record_ledger(db, state, packet)
    state["reply_meta"] = meta
    return state
