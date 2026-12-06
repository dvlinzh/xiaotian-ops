from __future__ import annotations

from datetime import datetime, timedelta

from app.models import Order
from app.services.rules import quote_refund


def test_full_refund_outside_window(seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    assert quote.eligible is True
    assert quote.refundable_amount == 128.0
    assert quote.fee_amount == 0.0
    assert quote.rule_version == "v2026-09"
    assert "全额退" in quote.reason


def test_fee_after_window_deadline(seeded):
    quote = quote_refund(seeded.order_fee, seeded.museum_rule)
    assert quote.eligible is True
    assert quote.refundable_amount == 26.4
    assert quote.fee_amount == 61.6
    assert "手续费" in quote.reason


def test_within_window_not_refundable(seeded):
    order = Order(
        order_no="8889",
        product_id=seeded.museum.id,
        customer_name="临期",
        customer_phone="13800008889",
        travel_time=datetime.utcnow() + timedelta(hours=1),
        paid_amount=88.0,
    )
    quote = quote_refund(order, seeded.museum_rule)
    assert quote.eligible is False
    assert quote.refundable_amount == 0.0
    assert quote.fee_amount == 0.0
    assert "已过退款窗口" in quote.reason


def test_no_refund_when_fee_consumes_amount(seeded):
    quote = quote_refund(seeded.order_no_refund, seeded.hot_rule)
    assert quote.eligible is False
    assert quote.refundable_amount == 0.0
    assert quote.fee_amount == 256.0
    assert quote.evidence_required is True
    assert quote.evidence_types == ["就诊记录", "就医付款凭证"]


def test_past_travel_time_not_refundable(seeded):
    quote = quote_refund(seeded.order_past, seeded.zoo_rule)
    assert quote.eligible is False
    assert quote.refundable_amount == 0.0
    assert "已过出行时间" in quote.reason


def test_consumed_order_not_refundable(seeded, db):
    order = seeded.order_full
    order.status = "已消费"
    db.commit()
    quote = quote_refund(order, seeded.zoo_rule)
    assert quote.eligible is False
    assert "已消费" in quote.reason


def test_window_boundary_is_inclusive(seeded, db):
    order = Order(
        order_no="8888",
        product_id=seeded.zoo.id,
        customer_name="边界",
        customer_phone="13800008888",
        travel_time=datetime.utcnow() + timedelta(hours=24),
        paid_amount=100.0,
    )
    quote = quote_refund(order, seeded.zoo_rule)
    assert quote.eligible is True
    assert quote.refundable_amount == 100.0
