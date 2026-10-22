from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..models import Order, RefundRule


@dataclass
class RefundQuote:
    eligible: bool
    refundable_amount: float
    fee_amount: float
    rule_id: int
    rule_version: str
    policy_text: str
    evidence_required: bool
    evidence_types: list = field(default_factory=list)
    reason: str = ""


def quote_refund(
    order: Order, rule: RefundRule, now: datetime | None = None
) -> RefundQuote:
    now = now or datetime.utcnow()
    paid = float(order.paid_amount or 0)
    hours = (order.travel_time - now).total_seconds() / 3600

    def result(eligible: bool, refundable: float, fee: float, reason: str) -> RefundQuote:
        return RefundQuote(
            eligible=eligible,
            refundable_amount=round(refundable, 2),
            fee_amount=round(fee, 2),
            rule_id=rule.id,
            rule_version=rule.version,
            policy_text=rule.policy_text,
            evidence_required=bool(rule.evidence_required),
            evidence_types=list(rule.evidence_types or []),
            reason=reason,
        )

    if order.status in ("已消费", "已取消"):
        return result(False, 0.0, 0.0, f"订单状态为「{order.status}」，按规则不可退")

    if hours <= 0:
        return result(False, 0.0, 0.0, "已过出行时间，按规则不可退")

    if hours >= rule.refund_window_hours:
        return result(
            True,
            paid,
            0.0,
            f"距出行 {hours:.1f} 小时，超过 {rule.refund_window_hours} 小时窗口，可全额退",
        )

    fee = paid * float(rule.fee_rate or 0)
    refundable = paid - fee
    if refundable <= 0:
        return result(
            False,
            0.0,
            fee,
            f"距出行不足 {rule.refund_window_hours} 小时，扣费后无可退金额",
        )
    return result(
        True,
        refundable,
        fee,
        f"距出行不足 {rule.refund_window_hours} 小时，按规则收取 {fee:.2f} 元手续费",
    )
