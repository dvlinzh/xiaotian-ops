from __future__ import annotations

import json
import re
import unicodedata

from .state import ChatState

PHONE_RE = re.compile(r"1[3-9]\d{9}")
ORDER_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")
CJK_RE = re.compile(r"[一-鿿]")
ASCII_RE = re.compile(r"^[\x00-\x7f]+$")


def is_unclear_input(message: str) -> bool:
    """纯 ASCII 短串、拼音或重复字符视为看不懂；中文、纯数字与订单号不算。"""
    text = (message or "").strip()
    if not text or CJK_RE.search(text):
        return False
    if not ASCII_RE.match(text):
        return False
    if re.fullmatch(r"[\d\s\-]+", text):
        return False
    if len(re.sub(r"\D", "", text)) >= 3:
        return False
    letters = re.sub(r"[^a-z]", "", text.lower())
    if letters and len(letters) <= 12 and len(text) <= 16:
        return True
    return bool(re.search(r"(.)\1{3,}", text))


ACK_HINTS = (
    "谢谢",
    "好的",
    "好",
    "收到",
    "嗯",
    "哦",
    "行",
    "可以",
    "知道了",
    "明白",
    "没事",
)

REPEAT_REQUEST_HINTS = (
    "再说一遍",
    "重复",
    "刚说",
    "刚才说",
    "不是说过了",
    "多少钱",
    "什么价",
    "再讲",
    "再说下",
)


def is_repeat_request(message: str) -> bool:
    text = message or ""
    return any(hint in text for hint in REPEAT_REQUEST_HINTS)


COMMAND_HINTS = ("你查", "查吧", "你看着办", "都行", "随便", "你定", "听你的")


def looks_like_question(text: str) -> bool:
    value = (text or "").strip()
    if not value:
        return False
    markers = (
        "？",
        "?",
        "吗",
        "呢",
        "麻烦",
        "方便",
        "还需要",
        "哪个",
        "哪天",
        "几个人",
        "多少",
        "要不要",
        "想不想",
    )
    return any(marker in value for marker in markers)


def needs_clarification(
    message: str,
    *,
    intent: str = "other",
    answers_pending: bool = False,
    has_pending_question: bool = False,
    bot_just_asked: bool = False,
) -> bool:
    """无法归类的中文含糊输入也需要澄清，不只乱码。"""
    if answers_pending or has_pending_question or bot_just_asked:
        return False
    if is_unclear_input(message):
        return True
    if intent in ("refund", "change", "complaint"):
        return False
    text = (message or "").strip()
    if not text:
        return False
    if is_greeting(text) or is_open_ended(text):
        return False
    if any(hint in text.lower() for hint in IDENTITY_HINTS):
        return False
    if text in ACK_HINTS or any(text.startswith(hint) for hint in ACK_HINTS):
        return False
    if any(hint in text for hint in COMMAND_HINTS):
        return False
    return True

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

GREETING_HINTS = (
    "你好",
    "您好",
    "在吗",
    "在不在",
    "有人吗",
    "有人在吗",
    "有人接待吗",
    "客服在不在",
    "早上好",
    "晚上好",
    "喂，有人",
)

REFUND_HINTS = (
    "退",
    "退款",
    "退票",
    "退钱",
    "退订",
    "手续费",
    "能退",
    "可退",
    "扣多少",
    "扣几个点",
    "扣掉",
    "全额退",
    "部分退",
    "退款政策",
    "退款规则",
    "退改",
    "提前多久",
    "最晚什么时候",
    "去不了",
    "去不成",
    "不想去",
    "不去",
)

REFUND_STATUS_HINTS = (
    "退款到哪",
    "退款进度",
    "退款状态",
    "到账",
    "退到哪",
    "退款失败",
    "钱到哪",
)

REFUND_NEGATION_HINTS = (
    "不退",
    "先不退",
    "不退了",
    "不用退",
    "不想退",
    "不退款",
    "取消退款",
)

RESCHEDULE_HINTS = (
    "改期",
    "改到",
    "换一天",
    "改签",
    "推迟",
    "换个日期",
    "改时间",
    "换日期",
)

QUERY_HINTS = (
    "查订单",
    "订单到哪",
    "订单状态",
    "订单进度",
    "查到哪",
    "订单有没有成功",
    "到哪了",
    "进度",
    "出票",
)

AMBIGUOUS_HINTS = (
    "那个",
    "这个",
    "之前",
    "就是",
    "那个东西",
)

IDENTITY_HINTS = (
    "你是真人",
    "真人吗",
    "是不是真人",
    "是真人吗",
    "你是机器人",
    "是不是机器人",
    "机器人吗",
    "是机器人吗",
    "跟机器人说",
    "和机器人说",
    "不想跟机器人",
    "不想和机器人",
    "你是ai",
    "是ai吗",
    "ai吗",
    "人工智能吗",
    "你是人工智能",
    "你是chatbot",
    "chatbot吗",
)

OFFTOPIC_HINTS = (
    "推荐",
    "好玩",
    "好吃",
    "美食",
    "天气",
    "笑话",
    "请假条",
    "酒店",
    "旅游",
    "景点",
    "活动",
    "去哪",
)

COMPLAINT_HINTS = (
    "投诉",
    "骗人",
    "骗",
    "曝光",
    "举报",
    "气死",
    "太差",
    "垃圾",
    "负责人",
    "找领导",
    "要领导",
    "你们领导",
    "说法",
    "你们这是",
)

NEGATIVE_CONFIRM = (
    "不退",
    "取消",
    "算了",
    "先不",
    "不用",
    "再想",
    "考虑",
    "不了",
    "不行",
)

AFFIRM_CONFIRM = (
    "确认",
    "同意",
    "退吧",
    "退了吧",
    "就按这个",
    "没问题",
    "好的",
    "可以",
    "行，退",
    "嗯，退",
    "麻烦退",
    "办吧",
    "行吧",
)

QUESTION_HINTS = ("多少", "吗", "?", "？", "怎么", "哪", "什么")

FABRICATION_HINTS = ("编的", "编造", "瞎编", "假的", "骗你", "骗人", "不想找", "懒得找", "懒得弄")


def normalize_text(message: str) -> str:
    """全角转半角，并把数字之间的空格/连字符去掉，便于手机号和订单号抽取。"""
    text = unicodedata.normalize("NFKC", message or "")
    return re.sub(r"(?<=\d)[ \-](?=\d)", "", text)


PHONE_MASK_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
HUMAN_AGENT_PREFIX = "[人工客服] "


def mask_phone(text: str) -> str:
    """上下文包默认脱敏手机号，只保留后四位供核对。"""
    return PHONE_MASK_RE.sub(
        lambda match: f"{match.group(1)[:3]}****{match.group(1)[-4:]}", text or ""
    )


def model_role(role: str) -> str:
    """把库里的消息角色映射成模型可接受的角色；客服消息按人工客服处理。"""
    if role in ("agent", "bot"):
        return "assistant"
    if role in ("user", "assistant", "system"):
        return role
    return "user"


def history_message(item: dict) -> dict:
    role = item.get("role") or "user"
    content = item.get("content") or ""
    if role == "agent":
        content = HUMAN_AGENT_PREFIX + content
    return {"role": model_role(role), "content": content}


TEXT_SIGNAL_RE = re.compile(r"[一-鿿A-Za-z0-9]")


def has_text_signal(message: str) -> bool:
    return bool(TEXT_SIGNAL_RE.search(normalize_text(message)))


def fallback_understand(message: str) -> dict:
    text = normalize_text(message)
    phone_match = PHONE_RE.search(text)
    phone = phone_match.group(0) if phone_match else None
    order_nos = [match.group(1) for match in ORDER_RE.finditer(text)]
    explicit_order = re.search(r"订单号?\s*[:：]?\s*(\d{4,8})(?!\d)", text)
    if explicit_order and not (phone and explicit_order.group(1) in phone):
        order_nos = [explicit_order.group(1)] + [
            no for no in order_nos if no != explicit_order.group(1)
        ]
    order_nos = list(dict.fromkeys(order_nos))
    order_no = order_nos[0] if order_nos else None
    intent = "refund" if any(k in text for k in ("退", "退款")) else "other"
    if any(k in text for k in ("改期", "改到", "换一天")):
        intent = "change"
    if any(k in text for k in ("查", "到哪", "进度")):
        intent = "query"
    if any(k in text for k in COMPLAINT_HINTS):
        intent = "complaint"
    reason = "other"
    if any(k in text for k in ("去不了", "去不成", "不想去", "不去", "临时有事", "行程有变")):
        reason = "change_of_plan"
    if any(k in text for k in ("生病", "发烧", "医院", "病")):
        reason = "illness"
    elif any(k in text for k in ("雨", "天气", "台风", "下雪")):
        reason = "weather"
    elif any(k in text for k in ("去过了", "消费", "玩完")):
        reason = "consumed"
    return {
        "intent": intent,
        "phone": phone,
        "order_no": order_no,
        "order_nos": order_nos,
        "reason": reason,
        "wants_human": any(
            k in text
            for k in ("人工", "领导", "投诉", "找真人", "要真人", "真人客服", "跟真人", "和真人")
        ),
        "emotion": "angry" if any(k in text for k in ("投诉", "垃圾", "骗")) else "calm",
        "confidence": 1.0,
    }


def is_greeting(message: str) -> bool:
    text = normalize_text(message).strip(" \t\r\n，。！？!?~～")
    if not text or len(text) > 20:
        return False
    if any(k in text for k in ("退", "订单", "票", "改", "查", "投诉", "人工", "退款")):
        return False
    return any(k in text for k in GREETING_HINTS)


def apply_intent_guard(message: str, result: dict) -> dict:
    """模型可能把退款政策/金额/订单号里的话判成改期/查单，这里用确定性规则兜底。"""
    text = normalize_text(message)

    if any(k in text.lower() for k in IDENTITY_HINTS):
        # 「你是真人吗」是身份追问，不是要人工；交给对客接待分支如实回答。
        result["intent"] = "other"
        result["wants_human"] = False
        result["emotion"] = "calm"
        return result

    if is_greeting(text):
        result["intent"] = "other"
        result["wants_human"] = False
        result["emotion"] = "calm"
        return result

    if any(k in text for k in REFUND_STATUS_HINTS):
        result["intent"] = "query"
        result["wants_human"] = False
        return result

    has_refund = any(k in text for k in REFUND_HINTS)
    if has_refund and ("退" in text) and any(k in text for k in REFUND_NEGATION_HINTS):
        has_refund = any(
            k in text
            for k in (
                "退款",
                "退票",
                "退钱",
                "退订",
                "手续费",
                "能退",
                "可退",
                "扣多少",
                "扣几个点",
                "扣掉",
                "全额退",
                "部分退",
                "退款政策",
                "退款规则",
                "退改",
                "提前多久",
                "最晚什么时候",
                "去不了",
                "去不成",
                "不想去",
                "不去",
            )
        )
    has_complaint = any(k in text for k in COMPLAINT_HINTS) and not any(
        k in text for k in ("不投诉", "别投诉")
    )
    if has_refund and not any(
        k in text for k in ("人工", "领导", "投诉", "真人", "客服")
    ):
        # 普通退款问题不因为模型误判而变成「要人工」。
        result["wants_human"] = False
    if result.get("wants_human") and not has_complaint and result.get("intent") == "complaint":
        # 纯「转人工」不是投诉；保留 wants_human，交给对客接待分支。
        result["intent"] = "other"
    has_reschedule = any(k in text for k in RESCHEDULE_HINTS)
    has_query = any(k in text for k in QUERY_HINTS)
    has_number = bool(PHONE_RE.search(text) or ORDER_RE.search(text))
    has_ambiguous = any(k in text for k in AMBIGUOUS_HINTS)
    has_offtopic = any(k in text for k in OFFTOPIC_HINTS)

    if has_complaint:
        result["intent"] = "complaint"
        result["wants_human"] = True
        return result
    if has_refund:
        result["intent"] = "refund"
        return result
    if has_number and not has_reschedule and not has_query:
        result["intent"] = "refund"
        return result
    if has_ambiguous and not has_reschedule and not has_query:
        result["intent"] = "other"
        result["wants_human"] = False
        result["emotion"] = "calm"
        return result
    if has_offtopic and not has_reschedule and not has_query:
        result["intent"] = "other"
        result["wants_human"] = False
        return result
    return result


def confirmation_choice(message: str) -> str | None:
    """返回 confirm / cancel / None（需要再问一次）。"""
    text = normalize_text(message)
    if any(k in text for k in NEGATIVE_CONFIRM):
        return "cancel"
    if any(k in text for k in QUESTION_HINTS):
        return None
    if any(k in text for k in AFFIRM_CONFIRM):
        return "confirm"
    return None


def mentions_fabrication(message: str) -> bool:
    return any(k in normalize_text(message) for k in FABRICATION_HINTS)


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
    travel = dict(slots.get("travel") or {})
    updates = (state.get("slot_updates") or {}).get("travel") or {}
    if isinstance(updates, dict):
        for key, value in updates.items():
            if value not in (None, "", []):
                travel[key] = value
    if travel:
        slots["travel"] = travel
    order_nos = list(dict.fromkeys((slots.get("order_nos") or []) + list(state.get("order_nos") or [])))
    if state.get("order_no") and state["order_no"] not in order_nos:
        order_nos.append(state["order_no"])
    if order_nos:
        slots["order_nos"] = order_nos
        orders = [dict(item) for item in (slots.get("orders") or [])]
        for order_no in order_nos:
            if not any(item.get("order_no") == order_no for item in orders):
                orders.append({"phone": state.get("phone"), "order_no": order_no})
        slots["orders"] = orders
    session_state["slots"] = slots
    if state.get("intent") == "refund":
        session_state["flow"] = "refund"
    elif (
        session_state.get("flow") == "refund"
        and state.get("intent") in ("other",)
        and not state.get("wants_human")
        and (state.get("phone") or state.get("order_no") or state.get("order_nos"))
    ):
        # 退款流程中的槽位补答通常不带退款关键词，继承会话里的退款意图。
        state["intent"] = "refund"
    state["session_state"] = session_state
    state["mode"] = session_state.get("mode", "collecting")
