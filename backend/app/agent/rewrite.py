"""语言重写四级降级（L1 → L1b → L2 → L3）。

只为意图识别服务：不写工单字段、不向顾客复述（设计 §6 / ADR-010）。
rewrite 节点在 graph.py 中调用 run_rewrite，complete 参数注入 chat_completion，
保证测试打桩点与现有契约一致（tests monkeypatch app.agent.graph.chat_completion）。
"""

from __future__ import annotations

import json
import re

from .text import history_message

LEVEL_L1 = "L1"
LEVEL_L1B = "L1b"
LEVEL_L2 = "L2"
LEVEL_L3 = "L3"
LEVEL_SKIPPED = "skipped"

# 校验参照窗口 = 当前消息 + 历史 + 会话已有槽位（设计 §6）。
NEGATION_WORDS = ("不退", "取消", "算了", "先不")
DIGITS_RE = re.compile(r"\d+")
JSON_RE = re.compile(r"\{.*\}", re.S)
PHONE_RE = re.compile(r"1[3-9]\d{9}")
ORDER_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")

# L2 词典：只做替换与规范化，不新增数字、不改变否定（设计 §6）。
L2_REPLACEMENTS = (
    ("娃", "孩子"),
    ("去不了", "无法前往"),
    ("去不成", "无法前往"),
    ("能退不", "能否退款"),
    ("能不能退", "能否退款"),
    ("咋", "怎么"),
    ("俺", "我"),
)
L2_FILLERS = ("那个", "就是", "呃", "嗯", "哈", "呗", "啦", "呀", "哦")

L1_SYSTEM = (
    "你是客服对话的语句规范化器，只输出 JSON。"
    "输入是顾客的一句口语消息，把它改写成一句规范、完整的中文陈述（normalized_query），"
    "供后续意图识别使用：保留顾客的全部信息（诉求、原因、数字），不新增任何顾客没说的内容，"
    "不改变肯定/否定，语气中性。"
    "同时判断这条原话是否包含敏感内容（涉政 political / 涉黄 porn），没有则 semantic 为 null，"
    "有则输出 {\"category\": \"political|porn\", \"confidence\": 0到1}。"
    "输出格式：{\"normalized_query\": \"...\", \"semantic\": {\"category\": \"...\", \"confidence\": 0.0} 或 null}"
)

L1B_SYSTEM = (
    "把这句话改写成规范、完整的中文陈述，只输出 JSON：{\"normalized_query\": \"...\"}。"
    "保留全部信息与数字，不新增内容，不改变肯定/否定。"
)


def _parse_json(text: str) -> dict | None:
    match = JSON_RE.search(text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _source_text(message: str, history: list[dict], slots: dict) -> str:
    parts = [message]
    parts.extend(str(item.get("content") or "") for item in history)
    parts.extend(str(value) for value in slots.values())
    return "\n".join(parts)


def extract_intent_slots(message: str) -> dict[str, object]:
    phone_matches = list(PHONE_RE.finditer(message))
    phone = phone_matches[0].group(0) if phone_matches else None
    order_no = None
    explicit_order = re.search(r"订单号?\s*[:：]?\s*(\d{4,8})", message)
    if explicit_order:
        order_no = explicit_order.group(1)
    else:
        for match in ORDER_RE.finditer(message):
            if any(
                match.start() >= phone_match.start()
                and match.end() <= phone_match.end()
                for phone_match in phone_matches
            ):
                continue
            order_no = match.group(1)
            break

    cancellation = any(
        key in message
        for key in (
            "不退",
            "不想退",
            "不要退",
            "不退款",
            "不准备退",
            "没打算退",
            "不打算退",
            "无需退",
            "不用退",
            "取消退",
            "先不退",
        )
    )
    intent = None
    if any(key in message for key in ("改期", "改到", "换一天")):
        intent = "change"
    elif any(key in message for key in ("查", "到哪", "进度")):
        intent = "query"
    elif any(key in message for key in ("投诉", "人工", "客服", "领导")):
        intent = "complaint"
    elif not cancellation and any(key in message for key in ("退", "退款")):
        intent = "refund"
    elif cancellation:
        intent = "cancel"

    reason = None
    if any(key in message for key in ("生病", "发烧", "医院", "病")):
        reason = "illness"
    elif any(key in message for key in ("雨", "天气", "台风", "下雪")):
        reason = "weather"
    elif any(key in message for key in ("去过了", "消费", "玩完")):
        reason = "consumed"
    elif any(key in message for key in ("去不了", "临时有事", "改期", "改到", "换一天")):
        reason = "change_of_plan"

    human_withdrawal = any(
        key in message
        for key in (
            "不用人工",
            "不要人工",
            "不想人工",
            "不想找人工",
            "不需要人工",
            "取消人工",
            "撤回人工",
        )
    )
    if human_withdrawal:
        wants_human = False
    elif any(key in message for key in ("人工", "领导", "投诉")):
        wants_human = True
    else:
        wants_human = None

    if any(key in message for key in ("投诉", "垃圾", "骗")):
        emotion = "angry"
    elif any(key in message for key in ("平静", "不生气", "不急")):
        emotion = "calm"
    else:
        emotion = None
    return {
        "intent": intent,
        "phone": phone,
        "order_no": order_no,
        "reason": reason,
        "wants_human": wants_human,
        "emotion": emotion,
    }


def _validate(normalized: str, message: str, history: list[dict], slots: dict) -> str | None:
    """返回失败原因；None 表示通过。"""
    if not normalized or not normalized.strip():
        return "empty"
    if len(normalized) > 2 * len(message) + 50:
        return "too_long"
    source = _source_text(message, history, slots)
    source_digits = set(DIGITS_RE.findall(source))
    for run in DIGITS_RE.findall(normalized):
        if run not in source_digits:
            return f"new_digits:{run}"
    for word in NEGATION_WORDS:
        if word in normalized and word not in source:
            return f"new_negation:{word}"
    original_fields = extract_intent_slots(message)
    normalized_fields = extract_intent_slots(normalized)
    for field in (
        "intent",
        "phone",
        "order_no",
        "reason",
        "wants_human",
        "emotion",
    ):
        if original_fields[field] != normalized_fields[field]:
            return f"{field}_changed"
    return None


def _semantic_of(data: dict | None) -> tuple[dict | None, bool]:
    if not isinstance(data, dict) or "semantic" not in data:
        return None, True
    semantic = data.get("semantic")
    if semantic is None:
        return None, False
    if not isinstance(semantic, dict):
        return None, True
    category = semantic.get("category")
    if category not in ("political", "porn"):
        return None, True
    try:
        confidence = float(semantic["confidence"])
    except (TypeError, ValueError):
        return None, True
    if not 0 <= confidence <= 1:
        return None, True
    return {"category": category, "confidence": confidence}, False


def _call_llm(complete, db, system: str, message: str, history: list[dict]) -> dict | None:
    messages = [{"role": "system", "content": system}]
    for item in history[-10:]:
        messages.append(history_message(item))
    messages.append({"role": "user", "content": message})
    raw = complete(db, messages, temperature=0, response_format={"type": "json_object"})
    return _parse_json(raw)


def _rewrite_l2(message: str) -> str:
    text = message
    for word in L2_FILLERS:
        text = text.replace(word, "")
    for old, new in L2_REPLACEMENTS:
        text = text.replace(old, new)
    return re.sub(r"\s+", " ", text).strip() or message.strip()


def run_rewrite(
    db,
    message: str,
    history: list[dict],
    slots: dict,
    complete,
) -> dict:
    """执行四级降级，返回 {normalized_query, level, reason, text, semantic}。

    text 是该级产出的改写文本；semantic 是 LLM 语义筛查结果（可能为 None）。
    """
    # L1 主路径
    try:
        data = _call_llm(complete, db, L1_SYSTEM, message, history)
    except Exception as exc:  # noqa: BLE001 - 模型未配置/超时/异常都走降级
        fallback = _rewrite_l2(message)
        level = LEVEL_L2 if fallback != message.strip() else LEVEL_L3
        return {
            "normalized_query": fallback,
            "level": level,
            "reason": f"model_unavailable:{exc.__class__.__name__}",
            "text": fallback,
            "semantic": None,
            "semantic_unavailable": True,
        }
    semantic, initial_semantic_unavailable = _semantic_of(data)
    normalized = str((data or {}).get("normalized_query") or "").strip()
    failure = _validate(normalized, message, history, slots)
    if data is not None and failure is None:
        return {
            "normalized_query": normalized,
            "level": LEVEL_L1,
            "reason": "ok",
            "text": normalized,
            "semantic": semantic,
            "semantic_unavailable": initial_semantic_unavailable,
        }

    # L1b 严格重试（L1 调用成功但校验失败）
    reason = failure or "parse_failed"
    retry_unavailable = False
    try:
        retry_data = _call_llm(complete, db, L1B_SYSTEM, message, history)
        retry_text = str((retry_data or {}).get("normalized_query") or "").strip()
        retry_failure = _validate(retry_text, message, history, slots)
        if retry_data is not None and retry_failure is None:
            return {
                "normalized_query": retry_text,
                "level": LEVEL_L1B,
                "reason": f"l1_failed:{reason}",
                "text": retry_text,
                "semantic": semantic,
                "semantic_unavailable": initial_semantic_unavailable or retry_unavailable,
            }
    except Exception:  # noqa: BLE001 - 重试失败继续降级
        retry_unavailable = True

    # L2 规则改写
    fallback = _rewrite_l2(message)
    level = LEVEL_L2 if fallback != message.strip() else LEVEL_L3
    return {
        "normalized_query": fallback,
        "level": level,
        "reason": f"l1_failed:{reason}",
        "text": fallback,
        "semantic": semantic,
        "semantic_unavailable": initial_semantic_unavailable or retry_unavailable,
    }
