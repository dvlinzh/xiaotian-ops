from __future__ import annotations

from sqlalchemy.orm import Session

from ..llm import chat_completion
from ..prompts import UNDERSTAND_SYSTEM
from ..state import ChatState
from ..text import apply_intent_guard, fallback_understand, merge_slots, parse_json


def understand_message(
    db: Session,
    state: ChatState,
    complete=chat_completion,
) -> dict:
    # 意图识别读改写后的规范句（ADR-010）；原话仍作为兜底与槽位来源。
    message = state.get("normalized_query") or state["message"]
    history = state.get("history", [])
    messages = [{"role": "system", "content": UNDERSTAND_SYSTEM}]
    for item in history[-10:]:
        messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": message})
    fallback = fallback_understand(message)
    try:
        raw = complete(
            db, messages, temperature=0, response_format={"type": "json_object"}
        )
        parsed = parse_json(raw) or {}
    except Exception:  # 模型未配置或调用失败：语言理解回落到关键词规则，不阻断确定性退款流程
        parsed = fallback
    if not parsed:
        parsed = fallback
    return apply_intent_guard(
        state["message"],
        {
            "intent": parsed.get("intent") or fallback["intent"],
            "phone": (str(parsed.get("phone")).strip() if parsed.get("phone") else fallback["phone"]),
            "order_no": (str(parsed.get("order_no")).strip() if parsed.get("order_no") else fallback["order_no"]),
            "reason": parsed.get("reason") or fallback["reason"],
            "wants_human": bool(parsed.get("wants_human", fallback["wants_human"])),
            "emotion": parsed.get("emotion") or fallback["emotion"],
        },
    )


def understand_node(
    state: ChatState,
    db: Session,
    complete=chat_completion,
) -> ChatState:
    if state.get("blocked") or state.get("screening_stop"):
        return state
    session_state = dict(state.get("session_state") or {})
    mode = session_state.get("mode", "collecting")
    if mode in ("awaiting_confirmation", "awaiting_evidence"):
        # 确认与材料阶段不调模型；只做关键词槽位抽取，支持中途改单。
        extracted = fallback_understand(state["message"])
        slots = dict(session_state.get("slots") or {})
        for key in ("phone", "order_no"):
            if extracted.get(key):
                state[key] = extracted[key]  # type: ignore[literal-required]
                slots[key] = extracted[key]
        session_state["slots"] = slots
        state["intent"] = session_state.get("flow", "refund")
        state["mode"] = mode
        state["session_state"] = session_state
        return state
    state.update(understand_message(db, state, complete))
    merge_slots(state)
    return state
