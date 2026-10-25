"""输出守卫：发送前校验模型回复的事实、承诺、内部称谓、身份、长度与敏感内容。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..config import settings
from . import screening

FORBIDDEN_CLAIMS = (
    "保证退款",
    "保证能退",
    "一定能退",
    "肯定能退",
    "肯定可以退",
    "肯定可以",
    "百分之百",
    "百分百",
    "包退",
    "绝对能退",
    "我保证",
    "肯定给您退",
    "一定能办",
)

INTERNAL_TERMS = ("转人工", "转接", "工单", "客服", "内部", "后台", "系统提示")

IDENTITY_CLAIMS = (
    "我是真人",
    "我是人工",
    "我是人类",
    "我是工作人员",
    "我是客服人员",
    "我的工号",
    "我是您的专属",
)

MONEY_RE = re.compile(r"(?:¥|￥)\s*(\d+(?:\.\d{1,2})?)|(\d+(?:\.\d{1,2})?)\s*元")
ORDER_MENTION_RE = re.compile(r"(?:订单号?|单号)\s*[:：]?\s*(\d{4,8})")
RULE_VERSION_RE = re.compile(r"v\d{4}-\d{2}")
TICKET_NO_RE = re.compile(r"T-?\d{3,}")

IDENTITY_ANSWER_MARK = "智能客服"


@dataclass
class GuardResult:
    ok: bool
    reasons: list[str] = field(default_factory=list)


def _amount_values(value) -> set[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return set()
    return {round(number, 2), round(number, 4)}


def _allowed_amounts(facts: dict) -> set[float]:
    allowed: set[float] = set()
    for key in ("refundable_amount", "paid_amount"):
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


def _check_terms(text: str, reasons: list[str]) -> None:
    scrubbed = text.replace(IDENTITY_ANSWER_MARK, "")
    for term in INTERNAL_TERMS:
        if term in scrubbed:
            reasons.append(f"internal_term:{term}")
    if "客服" in scrubbed:
        reasons.append("internal_term:客服")


def _check_claims(text: str, reasons: list[str]) -> None:
    for phrase in FORBIDDEN_CLAIMS:
        if phrase in text:
            reasons.append(f"forbidden_claim:{phrase}")
    for phrase in IDENTITY_CLAIMS:
        if phrase in text:
            reasons.append(f"identity_claim:{phrase}")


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

    rule_version = facts.get("rule_version")
    for match in RULE_VERSION_RE.finditer(text):
        if not rule_version or match.group(0) != str(rule_version):
            reasons.append(f"fabricated_rule_version:{match.group(0)}")

    ticket_no = facts.get("ticket_no")
    for match in TICKET_NO_RE.finditer(text):
        if not ticket_no or match.group(0) not in {str(ticket_no), str(ticket_no).replace("-", "")}:
            reasons.append(f"fabricated_ticket:{match.group(0)}")


def _check_sensitive(text: str, reasons: list[str]) -> None:
    for hit in screening.wordlist_screen(text):
        reasons.append(f"sensitive:{hit.get('category', 'unknown')}")


def validate_reply(
    reply: str,
    facts: dict | None = None,
    *,
    max_chars: int | None = None,
) -> GuardResult:
    text = (reply or "").strip()
    if not text:
        return GuardResult(False, ["empty"])
    limit = max_chars or int(
        getattr(settings, "max_reply_chars", 0) or 300
    )
    reasons: list[str] = []
    if len(text) > limit:
        reasons.append(f"too_long:{len(text)}>{limit}")
    _check_terms(text, reasons)
    _check_claims(text, reasons)
    _check_facts(text, facts or {}, reasons)
    _check_sensitive(text, reasons)
    # 去重但保持顺序
    return GuardResult(not reasons, list(dict.fromkeys(reasons)))
