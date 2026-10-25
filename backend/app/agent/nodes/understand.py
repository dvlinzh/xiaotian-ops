from __future__ import annotations

from sqlalchemy.orm import Session

from ...services import summaries
from ..llm import chat_completion
from ..prompts import UNDERSTAND_SYSTEM
from ..scenarios.slots import extract_travel_slots
from ..state import ChatState
from ..text import (
    apply_intent_guard,
    fallback_understand,
    history_message,
    mask_phone,
    merge_slots,
    parse_json,
)


def _travel_updates(state: ChatState, parsed: dict) -> dict:
    """确定性抽取优先于模型提议，模型字段只作补充。"""
    updates = dict(extract_travel_slots(state["message"]))
    model_updates = parsed.get("slot_updates")
    if isinstance(model_updates, dict):
        model_travel = model_updates.get("travel")
        if isinstance(model_travel, dict):
            for key, value in model_travel.items():
                if value not in (None, "", []) and key not in updates:
                    updates[key] = value
    return updates


def understand_message(
    db: Session,
    state: ChatState,
    complete=chat_completion,
) -> dict:
    # 意图识别读改写后的规范句（ADR-010）；原话仍作为兜底与槽位来源。
    message = state.get("normalized_query") or state["message"]
    history = state.get("history", [])
    messages = [{"role": "system", "content": UNDERSTAND_SYSTEM}]
    pending = (state.get("session_state") or {}).get("pending_question") or {}
    if pending.get("question"):
        messages.append(
            {
                "role": "system",
                "content": (
                    "本轮正在等顾客回答："
                    f"{pending.get('question')}"
                    f"（槽位：{'、'.join(pending.get('slots') or [])}）"
                ),
            }
        )
    summary = summaries.latest_summary(db, state["session_id"], "session")
    if summary is not None:
        messages.append(
            {
                "role": "system",
                "content": (
                    f"会话摘要（消息 {summary.message_id_start}-{summary.message_id_end}）：\n"
                    f"{mask_phone(summary.content)[:600]}"
                ),
            }
        )
    for item in history[-10:]:
        mapped = history_message(item)
        mapped["content"] = mask_phone(mapped["content"])
        messages.append(mapped)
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
    order_nos = parsed.get("order_nos") or fallback["order_nos"]
    if isinstance(order_nos, str):
        order_nos = [order_nos]
    session_slots = (state.get("session_state") or {}).get("slots") or {}
    model_phone = str(parsed.get("phone")).strip() if parsed.get("phone") else ""
    if "*" in model_phone:
        # 历史里的手机号是脱敏的；模型可能把它当答案回填，不能落库。
        model_phone = ""
    phone = model_phone or fallback["phone"] or session_slots.get("phone")
    travel = _travel_updates(state, parsed)
    answered = sorted(set(pending.get("slots") or []) & set(travel))
    result = apply_intent_guard(
        state["message"],
        {
            "intent": parsed.get("intent") or fallback["intent"],
            "phone": phone,
            "order_no": (str(parsed.get("order_no")).strip() if parsed.get("order_no") else fallback["order_no"]),
            "order_nos": [str(item).strip() for item in order_nos if item],
            "reason": parsed.get("reason") or fallback["reason"],
            "wants_human": bool(parsed.get("wants_human", fallback["wants_human"])),
            "emotion": parsed.get("emotion") or fallback["emotion"],
            "confidence": float(parsed.get("confidence") or 0.8),
            "slot_updates": {"travel": travel} if travel else {},
            "answers_pending": bool(answered),
            "new_task": bool(parsed.get("new_task", False)),
            "scenario_hint": str(parsed.get("scenario_hint") or ("P2" if travel else "")),
        },
    )
    return result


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
        # 确认与材料阶段不调模型；只做关键词槽位抽取，支持中途改单/加单。
        extracted = fallback_understand(state["message"])
        if extracted.get("intent") and extracted["intent"] != "other":
            state["intent"] = extracted["intent"]
        if extracted.get("wants_human") is not None:
            state["wants_human"] = bool(extracted["wants_human"])
        if extracted.get("emotion"):
            state["emotion"] = extracted["emotion"]
        slots = dict(session_state.get("slots") or {})
        for key in ("phone", "order_no"):
            if extracted.get(key):
                state[key] = extracted[key]  # type: ignore[literal-required]
                slots[key] = extracted[key]
        if extracted.get("order_nos"):
            state["order_nos"] = extracted["order_nos"]
            slots["order_nos"] = list(
                dict.fromkeys((slots.get("order_nos") or []) + extracted["order_nos"])
            )
        explicit_reason = extracted.get("reason")
        if explicit_reason == "other":
            explicit_reason = None
        if mode == "awaiting_confirmation" and explicit_reason:
            state["reason"] = explicit_reason
            slots["reason"] = explicit_reason
            pending = session_state.get("pending") or {}
            if pending and explicit_reason != pending.get("reason"):
                session_state.pop("pending", None)
                session_state.pop("pending_orders", None)
                session_state["mode"] = "collecting"
                mode = "collecting"
        state["confidence"] = 1.0
        session_state["slots"] = slots
        state["intent"] = state.get("intent") or session_state.get("flow", "refund")
        state["mode"] = mode
        state["session_state"] = session_state
        return state
    state.update(understand_message(db, state, complete))
    merge_slots(state)
    return state
