"""输出守卫：发送前校验模型回复的事实、承诺、内部称谓、身份、长度与敏感内容。"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field

from ..config import settings
from . import screening
from .persona import lint_persona

MONEY_RE = re.compile(r"(?:¥|￥)\s*(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*元")
ORDER_MENTION_RE = re.compile(r"(?:订单号?|单号)\s*[:：]?\s*(\d{4,8})")
TICKET_NO_RE = re.compile(r"T-?\d{3,}")
PRODUCT_LINK_RE = re.compile(r"/product/(\d+)")
EXTERNAL_URL_RE = re.compile(r"https?://[^\s)）]+")
PEOPLE_RE = re.compile(r"(\d+)\s*[个位]人")
BUDGET_MENTION_RE = re.compile(r"(?:人均|预算)\s*(\d{2,5})")
DATE_MENTION_RE = re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]")
RULE_VERSION_RE = re.compile(r"v\d{4}-\d{2}")
BARE_DOMAIN_RE = re.compile(
    r"(?<![\w./])(?:[a-z0-9-]+\.)+(?:com|cn|net|org|io)(?:/\S*)?",
    re.IGNORECASE,
)


@dataclass
class GuardResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)


def _amount_values(value) -> set[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return set()
    return {round(number, 2), round(number, 4)}


def _allowed_amounts(facts: dict) -> set[float]:
    allowed: set[float] = set()
    for key in ("refundable_amount", "paid_amount", "fee_amount"):
        allowed |= _amount_values(facts.get(key))
    fee_rate = facts.get("fee_rate")
    if fee_rate is not None:
        try:
            allowed |= _amount_values(float(fee_rate) * 100)
        except (TypeError, ValueError):
            pass
    return allowed


def _order_numbers(facts: dict) -> set[str]:
    values = set()
    if facts.get("order_no"):
        values.add(str(facts["order_no"]))
    values.update(str(item) for item in facts.get("order_nos") or [])
    return values


def _check_persona(text: str, hard: list[str], soft: list[str]) -> None:
    # 人设禁用词（承诺、内部称谓、编造身份）统一由 persona.lint_persona 维护。
    hard_reasons = [reason for reason in lint_persona(text, hard_only=True) if reason != "empty"]
    soft_reasons = [
        reason
        for reason in lint_persona(text, hard_only=False)
        if reason != "empty" and reason not in hard_reasons
    ]
    hard.extend(hard_reasons)
    soft.extend(soft_reasons)


def _check_facts(text: str, facts: dict, reasons: list[str]) -> None:
    allowed_amounts = _allowed_amounts(facts)
    for match in MONEY_RE.finditer(text):
        raw = match.group(1) or match.group(2)
        if not allowed_amounts or float(raw) not in allowed_amounts:
            reasons.append(f"fabricated_amount:{raw}")

    order_nos = _order_numbers(facts)
    for match in ORDER_MENTION_RE.finditer(text):
        if match.group(1) not in order_nos:
            reasons.append(f"fabricated_order:{match.group(1)}")

    ticket_no = facts.get("ticket_no")
    for match in TICKET_NO_RE.finditer(text):
        if not ticket_no or match.group(0) not in {str(ticket_no), str(ticket_no).replace("-", "")}:
            reasons.append(f"fabricated_ticket:{match.group(0)}")
    if RULE_VERSION_RE.search(text):
        reasons.append("forbidden_rule_version")


def _check_links(text: str, facts: dict, reasons: list[str]) -> None:
    # 文档片段里明确给出的链接与联系方式允许发送；其他外部链接仍拦截。
    allowed_blob = json.dumps(facts or {}, ensure_ascii=False)
    for match in EXTERNAL_URL_RE.finditer(text):
        if match.group(0) in allowed_blob:
            continue
        reasons.append("external_url")
    allowed_ids = {
        str(item.get("id"))
        for item in (facts.get("products") or [])
        if item.get("id") is not None
    }
    for match in PRODUCT_LINK_RE.finditer(text):
        if match.group(1) not in allowed_ids:
            reasons.append(f"fabricated_product_link:{match.group(0)}")
    for match in BARE_DOMAIN_RE.finditer(text):
        if match.group(0) in allowed_blob:
            continue
        reasons.append("external_url")


def _check_sensitive(text: str, reasons: list[str]) -> None:
    for hit in screening.wordlist_screen(text):
        reasons.append(f"sensitive:{hit.get('category', 'unknown')}")


def _check_ledger(text: str, ledger: dict, hard: list[str]) -> None:
    """发送前对账：只拦会直接造成前后矛盾或重复追问的句子。"""
    handoff = str(ledger.get("handoff_status") or "")
    if handoff in ("waiting_human", "human") and re.search(
        r"(要不要|想不想|需不需要).{0,4}(退款|申请)", text
    ):
        hard.append("contradiction:handoff")
    pending = (ledger.get("pending_question") or {}).get("question")
    if pending and pending in text:
        hard.append("repetition:pending_question")
    known = ledger.get("known_slots") or {}
    if known.get("order_no") and "订单号" in text and "发我" in text:
        hard.append("repetition:known_order_no")
    if known.get("phone") and "手机号" in text and "发我" in text:
        hard.append("repetition:known_phone")
    confirmed = ledger.get("confirmed_facts") or {}
    slot_markers = {
        "people": ("几个人", "几位", "多少人"),
        "city": ("哪个城市", "从哪里出发", "从哪出发", "哪个城市出发"),
        "duration": ("玩几天", "几天", "多长时间"),
        "budget": ("预算多少", "预算大概", "人均多少", "预算控制在"),
    }
    for key, markers in slot_markers.items():
        if confirmed.get(key) and any(marker in text for marker in markers):
            hard.append(f"repetition:confirmed:{key}")


def _normalize_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"[\s\W_]+", "", value, flags=re.UNICODE)


def _ngrams(text: str, size: int = 3) -> set[str]:
    if len(text) < size:
        return {text} if text else set()
    return {text[index : index + size] for index in range(len(text) - size + 1)}


def _similarity(left: str, right: str) -> float:
    left_set = _ngrams(left)
    right_set = _ngrams(right)
    if not left_set or not right_set:
        return 0.0
    return len(left_set & right_set) / len(left_set | right_set)


IDENTITY_REPEAT_MARKERS = ("智能客服", "不是真人")
CONDITION_MARKERS = {
    "weekend": ("周末", "周六", "周日"),
    "relative_date": ("今天", "明天", "后天"),
}


def _check_invented_conditions(
    text: str,
    facts: dict,
    ledger: dict,
    customer_message: str,
    reasons: list[str],
) -> None:
    allowed_blob = "\n".join(
        [
            customer_message or "",
            json.dumps(facts or {}, ensure_ascii=False),
            json.dumps(ledger.get("confirmed_facts") or {}, ensure_ascii=False),
        ]
    )
    for key, markers in CONDITION_MARKERS.items():
        if any(marker in text and marker not in allowed_blob for marker in markers):
            reasons.append(f"invented_condition:{key}")
    allowed_numbers = set(re.findall(r"\d+", allowed_blob))
    for match in PEOPLE_RE.finditer(text):
        if match.group(1) not in allowed_numbers:
            reasons.append(f"invented_condition:people:{match.group(1)}")
    for match in BUDGET_MENTION_RE.finditer(text):
        if match.group(1) not in allowed_numbers:
            reasons.append(f"invented_condition:budget:{match.group(1)}")
    compact_allowed = re.sub(r"\s", "", allowed_blob)
    for match in DATE_MENTION_RE.finditer(text):
        raw = re.sub(r"\s", "", match.group(0))
        if raw in compact_allowed:
            continue
        month_day = re.match(r"(\d{1,2})月(\d{1,2})", raw)
        if month_day:
            month, day = (int(part) for part in month_day.groups())
            if re.search(rf"-{month:02d}-{day:02d}", compact_allowed):
                continue
        reasons.append(f"invented_condition:date:{match.group(0)}")


def _longest_common_substring(left: str, right: str) -> int:
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    best = 0
    for i in range(1, len(left) + 1):
        current = [0] * (len(right) + 1)
        for j in range(1, len(right) + 1):
            if left[i - 1] == right[j - 1]:
                current[j] = previous[j - 1] + 1
                best = max(best, current[j])
        previous = current
    return best


SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")


def _sentences(text: str) -> list[str]:
    return [item.strip() for item in SENTENCE_SPLIT_RE.split(text or "") if item.strip()]


def _check_repetition(
    text: str, recent_bot_lines: list[str], hard: list[str]
) -> None:
    normalized = _normalize_text(text)
    if len(normalized) >= 6:
        for line in recent_bot_lines or []:
            if _similarity(normalized, _normalize_text(line)) >= 0.72:
                hard.append("repetition:recent_bot_line")
                return
    # 通用复读：任一候选句子与历史句子有足够长的公共片段，即视为复读。
    candidate_sentences = [
        _normalize_text(item) for item in _sentences(text) if len(item) >= 6
    ]
    for line in recent_bot_lines or []:
        for old in _sentences(line):
            old_normalized = _normalize_text(old)
            if len(old_normalized) < 8:
                continue
            for candidate in candidate_sentences:
                if len(candidate) >= 8 and (
                    _longest_common_substring(candidate, old_normalized) >= 10
                ):
                    hard.append("repetition:phrase")
                    return
    if any(marker in text for marker in IDENTITY_REPEAT_MARKERS) and any(
        any(marker in line for marker in IDENTITY_REPEAT_MARKERS)
        for line in recent_bot_lines or []
    ):
        hard.append("repetition:identity")


def validate_reply(
    reply: str,
    facts: dict | None = None,
    *,
    max_chars: int | None = None,
    ledger: dict | None = None,
    recent_bot_lines: list[str] | None = None,
    customer_message: str = "",
    allow_repeat: bool = False,
) -> GuardResult:
    text = (reply or "").strip()
    if not text:
        return GuardResult(False, ["empty"], ["empty"], [])
    limit = max_chars or int(
        getattr(settings, "max_reply_chars", 0) or 300
    )
    hard: list[str] = []
    soft: list[str] = []
    if len(text) > limit:
        soft.append(f"too_long:{len(text)}>{limit}")
    _check_persona(text, hard, soft)
    _check_facts(text, facts or {}, hard)
    _check_invented_conditions(text, facts or {}, ledger or {}, customer_message, hard)
    _check_links(text, facts or {}, hard)
    _check_sensitive(text, hard)
    if not allow_repeat:
        _check_ledger(text, ledger or {}, hard)
        _check_repetition(text, recent_bot_lines or [], hard)
    hard = list(dict.fromkeys(hard))
    soft = [reason for reason in dict.fromkeys(soft) if reason not in hard]
    return GuardResult(not hard, hard + soft, hard, soft)
