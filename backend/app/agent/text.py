from __future__ import annotations

import json
import re

from .state import ChatState

PHONE_RE = re.compile(r"1[3-9]\d{9}")
ORDER_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")

OPEN_ENDED_KEYWORDS = (
    "推荐",
    "好玩",
    "怎么样",
    "建议",
    "附近",
    "吃什么",
    "攻略",
    "介绍",
    "周末去哪",
    "天气",
    "聊聊",
)


def fallback_understand(message: str) -> dict:
    phone_match = PHONE_RE.search(message)
    phone = phone_match.group(0) if phone_match else None
    order_no = None
    explicit_order = re.search(r"订单号?\s*[:：]?\s*(\d{4,8})", message)
    if explicit_order:
        order_no = explicit_order.group(1)
    else:
        for match in ORDER_RE.finditer(message):
            candidate = match.group(1)
            if phone and candidate in phone:
                continue
            order_no = candidate
            break
    intent = "refund" if any(k in message for k in ("退", "退款")) else "other"
    if any(k in message for k in ("改期", "改到", "换一天")):
        intent = "change"
    if any(k in message for k in ("查", "到哪", "进度")):
        intent = "query"
    if any(k in message for k in ("投诉", "人工", "客服", "领导")):
        intent = "complaint"
    reason = "change_of_plan"
    if any(k in message for k in ("生病", "发烧", "医院", "病")):
        reason = "illness"
    elif any(k in message for k in ("雨", "天气", "台风", "下雪")):
        reason = "weather"
    elif any(k in message for k in ("去过了", "消费", "玩完")):
        reason = "consumed"
    return {
        "intent": intent,
        "phone": phone,
        "order_no": order_no,
        "reason": reason,
        "wants_human": any(k in message for k in ("人工", "领导", "投诉")),
        "emotion": "angry" if any(k in message for k in ("投诉", "垃圾", "骗")) else "calm",
    }


def parse_json(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def is_open_ended(message: str) -> bool:
    return any(keyword in message for keyword in OPEN_ENDED_KEYWORDS)


def merge_slots(state: ChatState) -> None:
    session_state = dict(state.get("session_state") or {})
    slots = dict(session_state.get("slots") or {})
    for key in ("phone", "order_no", "reason"):
        if state.get(key):  # type: ignore[literal-required]
            slots[key] = state[key]  # type: ignore[literal-required]
    session_state["slots"] = slots
    if state.get("intent") == "refund":
        session_state["flow"] = "refund"
    elif (
        session_state.get("flow") == "refund"
        and state.get("intent") in ("other",)
        and not state.get("wants_human")
    ):
        # 退款流程中的槽位补答通常不带退款关键词，继承会话里的退款意图。
        state["intent"] = "refund"
    state["session_state"] = session_state
    state["mode"] = session_state.get("mode", "collecting")
