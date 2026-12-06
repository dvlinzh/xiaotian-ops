"""规则计算：只做确定性报价，不读写规则表以外的数据。

- ``quote_refund``：按产品退款规则 + 订单 + 当前时间算退款快照（是否可退、金额、
  手续费、窗口、最晚退款时间）；平台到账/退回口径由调用方从 ``platform_rules`` 读取。
- ``quote_reschedule``：按产品改期规则 + 订单 + 当前时间算改期快照（是否可改、改期费、
  窗口）；目标日期余位由 ``quote_reschedule`` 工具层查。

报价是快照，不写规则表；规则原文 / 版本由调用方写事实本与工单快照。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..models import Order, RefundRule, RescheduleRule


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
    window_hours: int = 0
    fee_rate: float = 0.0
    deadline_at: datetime | None = None


def _deadline(travel_time: datetime, window_hours: int) -> datetime:
    return travel_time - timedelta(hours=int(window_hours or 0))


def quote_refund(
    order: Order, rule: RefundRule, now: datetime | None = None
) -> RefundQuote:
    now = now or datetime.utcnow()
    paid = float(order.paid_amount or 0)
    hours = (order.travel_time - now).total_seconds() / 3600
    window = int(rule.refund_window_hours or 0)
    deadline = _deadline(order.travel_time, window)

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
            window_hours=window,
            fee_rate=float(rule.fee_rate or 0),
            deadline_at=deadline,
        )

    if order.status in ("已消费", "已取消", "已完成", "退款中", "已退款"):
        return result(False, 0.0, 0.0, f"订单状态为「{order.status}」，按规则不可退")

    if hours <= 0:
        return result(False, 0.0, 0.0, "已过出行时间，按规则不可退")

    # 规则表只有一个退款窗口：窗口内可退，窗口外不可退；可退时按费率扣手续费。
    # 「出行前 2 小时内不可退」这类更细的截止点暂未单独建模，后续需要再补字段。
    if hours < window:
        return result(
            False,
            0.0,
            0.0,
            f"距出行不足 {window} 小时，已过退款窗口，按规则不可退",
        )

    fee = paid * float(rule.fee_rate or 0)
    refundable = paid - fee
    if refundable <= 0:
        return result(
            False,
            0.0,
            fee,
            f"按规则收取 {fee:.2f} 元手续费后无可退金额",
        )
    if fee <= 0:
        return result(
            True,
            refundable,
            fee,
            f"距出行 {hours:.1f} 小时，按规则可全额退",
        )
    return result(
        True,
        refundable,
        fee,
        f"距出行 {hours:.1f} 小时，按规则收取 {fee:.2f} 元手续费",
    )


@dataclass
class RescheduleQuote:
    can_reschedule: bool
    fee_amount: float
    rule_id: int
    rule_version: str
    rule_text: str
    window_hours: int
    fee_rate: float
    reason: str = ""


def quote_reschedule(
    order: Order, rule: RescheduleRule, now: datetime | None = None
) -> RescheduleQuote:
    """改期快照：出行前超过窗口小时数才可改，按规则费率收改期费。"""
    now = now or datetime.utcnow()
    window = int(rule.window_hours or 0)
    fee_rate = float(rule.fee_rate or 0)
    paid = float(order.paid_amount or 0)
    hours = (order.travel_time - now).total_seconds() / 3600

    def result(can: bool, fee: float, reason: str) -> RescheduleQuote:
        return RescheduleQuote(
            can_reschedule=can,
            fee_amount=round(fee, 2),
            rule_id=rule.id,
            rule_version=rule.version,
            rule_text=rule.policy_text,
            window_hours=window,
            fee_rate=fee_rate,
            reason=reason,
        )

    if order.status in ("已取消", "已完成", "退款中", "已退款"):
        return result(False, 0.0, f"订单状态为「{order.status}」，按规则不可改期")
    if hours <= 0:
        return result(False, 0.0, "已过出行时间，不能改期")
    if hours < window:
        return result(
            False, 0.0, f"距出行不足 {window} 小时，已过改期窗口，不能改期"
        )
    return result(True, paid * fee_rate, f"距出行 {hours:.1f} 小时，可改期")
