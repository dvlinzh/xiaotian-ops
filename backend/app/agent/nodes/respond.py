from __future__ import annotations

from sqlalchemy.orm import Session

from ...config import settings
from ...services.settings import get_behavior_config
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

DETERMINISTIC_MODES = (DETERMINISTIC_SAFETY, DETERMINISTIC_FACT, DETERMINISTIC_TASK)


def _fallback_reply(state: ChatState, packet) -> str:
    if state.get("reply"):
        return state["reply"]
    pending = (state.get("pending_question") or {}) or (
        (packet.tasks or {}).get("pending_question") if packet is not None else {}
    )
    question = (pending or {}).get("question")
    if question:
        return question
    return FALLBACK_OPEN_REPLY


def _attempt_model(
    db: Session,
    complete,
    messages: list[dict],
    facts: dict,
    max_chars: int,
) -> dict:
    """调用模型最多两次（guard 失败重试一次），返回候选与校验结果。"""
    attempts = 0
    reasons: list[str] = []
    reply = ""
    last = ""
    while attempts < 2:
        attempts += 1
        try:
            raw = complete(db, messages, temperature=0.5)
        except ModelNotConfigured:
            reasons.append("model_not_configured")
            break
        except Exception as exc:  # noqa: BLE001 - 模型失败回落模板
            reasons.append(f"model_error:{exc.__class__.__name__}")
            break
        candidate = (raw or "").strip()
        last = candidate
        result = validate_reply(candidate, facts, max_chars=max_chars)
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
    *,
    template_reply: str,
) -> dict:
    """影子模式：额外生成模型回复写入 trace，不改变对客回复。"""
    system = compose_system(
        scenario_card=packet.policy.get("scenario_card"),
        facts=packet.facts,
        constraints=plan.constraints,
        extra=packet.context_prompt(),
    )
    messages = packet.to_model_messages(system)
    result = _attempt_model(
        db, complete, messages, packet.facts, behavior["max_reply_chars"]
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
        }
    )

    if plan.mode in DETERMINISTIC_MODES:
        state["reply"] = state.get("reply") or _fallback_reply(state, packet)
        state["route"] = "deterministic"
        meta["validation"] = {"ok": True, "skipped": "deterministic"}
        if shadow_enabled and plan.mode == DETERMINISTIC_TASK and state["reply"]:
            meta["shadow"] = _shadow_snapshot(
                db,
                complete,
                packet,
                plan,
                behavior,
                template_reply=state["reply"],
            )
        _append_secondary(state, meta)
        state["reply_meta"] = meta
        return state

    if plan.mode == TEMPLATE_FALLBACK:
        state["reply"] = _fallback_reply(state, packet)
        state["route"] = "template"
        meta["validation"] = {"ok": False, "reason": "model_unavailable"}
        _append_secondary(state, meta)
        state["reply_meta"] = meta
        return state

    # llm_task / llm_open：人设 + 场景卡 + 事实白名单 + 上下文包。
    system = compose_system(
        scenario_card=packet.policy.get("scenario_card"),
        facts=packet.facts,
        constraints=plan.constraints,
        extra=packet.context_prompt(),
    )
    messages = packet.to_model_messages(system)
    result = _attempt_model(
        db, complete, messages, packet.facts, behavior["max_reply_chars"]
    )
    template_reply = _fallback_reply(state, packet)

    if result["reply"]:
        state["reply"] = result["reply"]
        state["route"] = "llm"
        state["reply_mode"] = plan.mode
        meta["validation"] = {
            "ok": True,
            "attempts": result["attempts"],
            "reasons": [],
        }
    else:
        state["reply"] = template_reply
        state["route"] = "template"
        state["reply_mode"] = TEMPLATE_FALLBACK
        meta["validation"] = {
            "ok": False,
            "attempts": result["attempts"],
            "reasons": result["reasons"],
        }
    if shadow_enabled:
        meta["shadow"] = {
            "model_reply": result["reply"] or result["last"],
            "template_reply": template_reply,
            "sent": "model" if result["reply"] else "template",
            "validation": meta["validation"],
        }
    _append_secondary(state, meta)
    state["reply_meta"] = meta
    return state
