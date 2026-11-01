"""换票引导工具测试：`check_availability` 只读查新票余位，`get_product` 提供新票链接/价格。

改期 = 退旧票 + 买新票，所以只查「后台当前有没有余位数据」，不锁库存、不编造余位，
也不对客报改期费（quote_reschedule 保留实现但不作为对客工具）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.agent import toolbox
from app.models import ProductAvailability


def _future(days: int) -> str:
    return (datetime.now().date() + timedelta(days=days)).isoformat()


def _fact_map(result) -> dict:
    return {fact["key"]: fact["value"] for fact in result.facts}


# --- check_availability：有票 / 没票 / 无数据 ----------------------------------


def test_check_availability_reports_stock(db, seeded):
    target = _future(2)

    result = toolbox.call_tool(
        db, "check_availability", product_id=seeded.zoo.id, date=target
    )

    assert result.ok, result.error
    assert result.data["product_id"] == seeded.zoo.id
    assert result.data["target_date"] == target
    assert result.data["available"] is True
    assert result.data["remaining"] == 10
    assert result.data["data_missing"] is False
    facts = _fact_map(result)
    assert facts["product.available"] is True
    assert facts["product.remaining"] == 10
    assert facts["product.target_date"] == target
    # 不对客报改期费/改期事实。
    assert not any(key.startswith("reschedule.") for key in facts)


def test_check_availability_sold_out(db, seeded):
    target = _future(4)
    row = (
        db.query(ProductAvailability)
        .filter(
            ProductAvailability.product_id == seeded.zoo.id,
            ProductAvailability.slot_date == target,
        )
        .first()
    )
    assert row is not None
    row.remaining = 0
    db.flush()

    result = toolbox.check_availability(db, seeded.zoo.id, target)

    assert result.ok, result.error
    assert result.data["available"] is False
    assert result.data["remaining"] == 0
    assert result.data["data_missing"] is False
    facts = _fact_map(result)
    assert facts["product.available"] is False
    assert facts["product.remaining"] == 0


def test_check_availability_no_data_does_not_invent(db, seeded):
    target = "2030-01-01"

    result = toolbox.check_availability(db, seeded.zoo.id, target)

    assert result.ok, result.error
    assert result.data["target_date"] == target
    assert result.data["data_missing"] is True
    assert result.data["available"] is False
    assert result.data["remaining"] is None  # 不编造余位数字
    facts = _fact_map(result)
    assert facts["product.data_missing"] is True
    assert facts["product.target_date"] == target
    assert "product.remaining" not in facts


# --- 参数与只读 ---------------------------------------------------------------


def test_check_availability_rejects_invalid_date(db, seeded):
    for bad in ("2026/11/05", "20261105", "", "2026-13-45"):
        result = toolbox.check_availability(db, seeded.zoo.id, bad)
        assert not result.ok, bad
        assert result.error.code == "invalid_input", bad


def test_check_availability_rejects_invalid_or_missing_product(db, seeded):
    invalid = toolbox.check_availability(db, "abc", _future(2))  # type: ignore[arg-type]
    assert not invalid.ok
    assert invalid.error.code == "invalid_input"

    missing = toolbox.check_availability(db, 999999, _future(2))
    assert not missing.ok
    assert missing.error.code == "not_found"


def test_check_availability_is_read_only(db, seeded):
    target = _future(2)
    row = (
        db.query(ProductAvailability)
        .filter(
            ProductAvailability.product_id == seeded.zoo.id,
            ProductAvailability.slot_date == target,
        )
        .first()
    )
    remaining_before = row.remaining
    availability_count = db.query(ProductAvailability).count()

    first = toolbox.check_availability(db, seeded.zoo.id, target)
    second = toolbox.check_availability(db, seeded.zoo.id, target)

    assert first.ok and second.ok
    assert first.data == second.data  # 幂等
    assert row.remaining == remaining_before  # 不扣/不锁库存
    assert db.query(ProductAvailability).count() == availability_count
    assert not db.new and not db.dirty


def test_check_availability_registered_as_read_tool(db, seeded):
    assert "check_availability" in toolbox.READ_TOOLS
    assert "check_availability" not in toolbox.WRITE_TOOLS
    # quote_reschedule 保留实现，避免破坏历史测试；只是不对客。
    assert "quote_reschedule" in toolbox.TOOL_SPECS


# --- get_product：新票链接与价格 ----------------------------------------------


def test_get_product_provides_link_and_price_for_new_ticket(db, seeded):
    result = toolbox.call_tool(db, "get_product", product_id=seeded.zoo.id)

    assert result.ok, result.error
    assert result.data["product_id"] == seeded.zoo.id
    assert result.data["page_url"].startswith("https://")
    assert result.data["list_price"] == 80.0
    facts = _fact_map(result)
    assert facts["product.page_url"].startswith("https://")
    assert facts["product.list_price"] == 80.0
