"""新 loop 工具层：查询、政策、报价、建单、进度与结构化错误。"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.agent import toolbox
from app.models import Order


def _add_order(
    db,
    seeded,
    order_no: str,
    *,
    phone: str = "13800008821",
    travel_in: timedelta = timedelta(days=10),
    paid: float = 100.0,
) -> Order:
    order = Order(
        order_no=order_no,
        product_id=seeded.zoo.id,
        customer_name="张女士",
        customer_phone=phone,
        travel_time=datetime.utcnow().replace(microsecond=0) + travel_in,
        paid_amount=paid,
    )
    db.add(order)
    db.commit()
    return order


# --- 4.1 list_orders / get_order ---


def test_list_orders_by_phone_and_date_hint(db, seeded):
    _add_order(db, seeded, "9914")

    result = toolbox.list_orders(db, "13800008821")
    assert result.ok is True
    assert {item["order_no"] for item in result.data} == {"8821", "9914"}
    candidate = next(item for item in result.data if item["order_no"] == "8821")
    assert candidate["product"]["name"] == "市动物园成人票"
    assert candidate["product"]["scenic_area_id"] == "SA-TEST-1"
    assert candidate["product"]["customer_page_url"].startswith("https://")

    day = seeded.order_full.travel_time.date().isoformat()
    filtered = toolbox.list_orders(db, "13800008821", date_hint=day)
    assert filtered.ok is True
    assert [item["order_no"] for item in filtered.data] == ["8821"]

    # 该手机号没有订单：返回空列表，不是错误
    empty = toolbox.list_orders(db, "13100000000")
    assert empty.ok is True
    assert empty.data == []


def test_list_orders_requires_phone(db):
    result = toolbox.list_orders(db, "")
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "invalid_input"


def test_get_order_locates_by_order_no_and_phone(db, seeded):
    result = toolbox.get_order(db, "8821", "13800008821")
    assert result.ok is True
    assert result.data["order_no"] == "8821"
    assert result.data["paid_amount"] == 128.0
    assert result.data["product"]["scenic_area_id"] == "SA-TEST-1"
    assert result.data["product"]["customer_page_url"].startswith("https://")
    facts = {fact["key"]: fact for fact in result.facts}
    assert facts["order.order_no"]["value"] == "8821"
    assert facts["order.order_no"]["source_type"] == "tool"
    assert facts["order.order_no"]["source_ref"] == "order:8821"
    assert facts["order.paid_amount"]["value"] == 128.0

    wrong_phone = toolbox.get_order(db, "8821", "13900000000")
    assert wrong_phone.ok is False
    assert wrong_phone.error.code == "not_found"

    # 顾客明确给出订单号时手机号可选：只凭订单号也能核验。
    without_phone = toolbox.get_order(db, "8821", "")
    assert without_phone.ok is True
    assert without_phone.data["order_no"] == "8821"


# --- 4.2 get_product / search_knowledge / check_availability ---


def test_get_product_returns_three_fields_and_facts(db, seeded):
    result = toolbox.get_product(db, product_id=seeded.zoo.id)
    assert result.ok is True
    assert result.data["scenic_area_id"] == "SA-TEST-1"
    assert result.data["customer_page_url"] == "https://ttzm.example.com/products/test-1"
    facts = {fact["key"]: fact for fact in result.facts}
    assert facts["product.id"]["value"] == seeded.zoo.id
    assert facts["product.scenic_area_id"]["value"] == "SA-TEST-1"
    assert facts["product.customer_page_url"]["source_ref"] == (
        f"product:{seeded.zoo.id}"
    )

    by_name = toolbox.get_product(db, name="市动物园成人票")
    assert by_name.ok is True
    assert by_name.data["id"] == seeded.zoo.id

    missing = toolbox.get_product(db, product_id=99999)
    assert missing.ok is False
    assert missing.error.code == "not_found"


def test_search_knowledge_returns_markdown_sources(db):
    result = toolbox.search_knowledge(db, "天天周末", limit=3)
    assert result.ok is True
    assert result.data
    first = result.data[0]
    assert first["path"].endswith(".md")
    assert first["title"]
    assert first["text"]
    facts = {fact["key"]: fact for fact in result.facts}
    fact = facts[f"doc:{first['doc_id']}"]
    assert fact["source_type"] == "document"
    assert fact["source_ref"] == first["doc_id"]

    empty = toolbox.search_knowledge(db, "zzzz不存在的词zzzz")
    assert empty.ok is True
    assert empty.data == []


def test_check_availability_known_and_missing_date(db, seeded):
    date = (datetime.now().date() + timedelta(days=2)).isoformat()
    result = toolbox.check_availability(db, seeded.zoo.id, date)
    assert result.ok is True
    assert result.data["known"] is True
    assert result.data["remaining"] == 10
    facts = {fact["key"]: fact for fact in result.facts}
    assert facts["availability.remaining"]["value"] == 10
    assert facts["availability.remaining"]["source_ref"] == (
        f"product:{seeded.zoo.id}:availability:{date}"
    )

    far = (datetime.now().date() + timedelta(days=30)).isoformat()
    missing = toolbox.check_availability(db, seeded.zoo.id, far)
    assert missing.ok is True
    assert missing.data["known"] is False
    assert missing.data["remaining"] is None  # 缺数据不编造余位

    bad_date = toolbox.check_availability(db, seeded.zoo.id, "下个周末")
    assert bad_date.ok is False
    assert bad_date.error.code == "invalid_input"


# --- 4.3 quote_refund / get_policy ---


def test_quote_refund_calculates_amount_fee_and_facts(db, seeded):
    full = toolbox.quote_refund(db, seeded.order_full)
    assert full.ok is True
    assert full.data["eligible"] is True
    assert full.data["refundable_amount"] == 128.0
    assert full.data["fee_amount"] == 0.0
    assert full.data["policy_text"] == "出行前 24 小时可退，手续费 0。"
    facts = {fact["key"]: fact for fact in full.facts}
    assert facts["refund.refundable_amount"]["value"] == 128.0
    assert facts["refund.fee_amount"]["value"] == 0.0
    assert facts["refund.policy_text"]["quote"] == "出行前 24 小时可退，手续费 0。"
    # 来源用订单号，不用内部规则 id
    assert facts["refund.refundable_amount"]["source_ref"] == "quote:8821"

    partial = toolbox.quote_refund(db, seeded.order_fee)
    assert partial.ok is True
    assert partial.data["refundable_amount"] == 26.4
    assert partial.data["fee_amount"] == 61.6


def test_quote_refund_without_policy_returns_error(db, seeded):
    from app.models import Product

    bare = Product(name="无退款规则产品", price=10.0)
    db.add(bare)
    db.flush()
    order = Order(
        order_no="9900",
        product_id=bare.id,
        customer_name="测试",
        customer_phone="13000000000",
        travel_time=datetime.utcnow() + timedelta(days=3),
        paid_amount=10.0,
    )
    db.add(order)
    db.flush()

    result = toolbox.quote_refund(db, order)
    assert result.ok is False
    assert result.error.code == "not_found"


def test_get_policy_reads_refund_and_reschedule(db, seeded):
    refund = toolbox.get_policy(db, seeded.zoo.id, kind="refund")
    assert refund.ok is True
    assert refund.data["policy_text"] == "出行前 24 小时可退，手续费 0。"
    assert refund.data["version"] == "v2026-09"
    assert refund.data["fee_rate"] == 0.0
    facts = {fact["key"]: fact for fact in refund.facts}
    assert facts["refund.policy_text"]["source_ref"] == (
        f"policy:refund:{seeded.zoo.id}"
    )

    reschedule = toolbox.get_policy(db, seeded.zoo.id, kind="reschedule")
    assert reschedule.ok is True
    assert "改期" in reschedule.data["policy_text"]

    unknown_kind = toolbox.get_policy(db, seeded.zoo.id, kind="other")
    assert unknown_kind.ok is False
    assert unknown_kind.error.code == "invalid_input"


# --- 4.4 create_refund_ticket 前置条件、幂等与失效工单 ---


def _create_kwargs(db, seeded, task, *, confirmed=True):
    quote = toolbox.quote_refund(db, seeded.order_full).data
    return dict(
        order=seeded.order_full,
        quote=quote,
        task=task,
        session_id=task.session_id,
        customer_request="孩子生病去不了，想退款",
        reason_category="illness",
        confirmed=confirmed,
    )


def test_create_refund_ticket_requires_confirmation_and_preconditions(db, seeded):
    from app.models import Ticket
    from app.services import conversation_state

    task = conversation_state.create_task(
        db, "S-create", "refund_apply", scenario="A4"
    )
    kwargs = _create_kwargs(db, seeded, task, confirmed=False)
    refused = toolbox.create_refund_ticket(db, **kwargs)
    assert refused.ok is False
    assert refused.error.code == "not_confirmed"

    kwargs["confirmed"] = True
    kwargs["quote"] = None
    no_quote = toolbox.create_refund_ticket(db, **kwargs)
    assert no_quote.ok is False
    assert no_quote.error.code == "missing_precondition"

    kwargs["quote"] = toolbox.quote_refund(db, seeded.order_full).data
    kwargs["order"] = None
    no_order = toolbox.create_refund_ticket(db, **kwargs)
    assert no_order.ok is False
    assert no_order.error.code == "missing_precondition"

    assert db.query(Ticket).count() == 0


def test_create_refund_ticket_is_idempotent_and_returns_facts(db, seeded):
    from app.models import Ticket
    from app.services import conversation_state

    task = conversation_state.create_task(
        db, "S-idem", "refund_apply", scenario="A4"
    )
    kwargs = _create_kwargs(db, seeded, task)

    first = toolbox.create_refund_ticket(db, **kwargs)
    assert first.ok is True
    assert first.data["reused"] is False
    ticket = db.get(Ticket, first.data["ticket_id"])
    assert ticket is not None
    assert ticket.task_id == task.id
    assert ticket.status == "new"
    assert task.ticket_ids == [ticket.id]
    facts = {fact["key"]: fact for fact in first.facts}
    assert facts["ticket.ticket_no"]["value"] == ticket.ticket_no
    assert facts["ticket.status"]["value"] == "new"
    assert facts["ticket.ticket_no"]["source_type"] == "ticket"

    second = toolbox.create_refund_ticket(db, **kwargs)
    assert second.ok is True
    assert second.data["reused"] is True
    assert second.data["ticket_id"] == first.data["ticket_id"]
    assert db.query(Ticket).count() == 1


def test_create_refund_ticket_does_not_reuse_invalidated_ticket(db, seeded):
    from app.models import Ticket
    from app.services import conversation_state

    task = conversation_state.create_task(
        db, "S-invalid", "refund_apply", scenario="A4"
    )
    kwargs = _create_kwargs(db, seeded, task)
    first = toolbox.create_refund_ticket(db, **kwargs)
    ticket = db.get(Ticket, first.data["ticket_id"])
    ticket.status = "invalidated"
    ticket.open_order_id = None
    db.flush()

    second = toolbox.create_refund_ticket(db, **kwargs)
    assert second.ok is True
    assert second.data["reused"] is False
    assert second.data["ticket_id"] != ticket.id
    assert db.query(Ticket).count() == 2


def test_create_refund_ticket_rejects_stale_quote(db, seeded):
    from app.services import conversation_state

    task = conversation_state.create_task(
        db, "S-stale", "refund_apply", scenario="A4"
    )
    task.commitment_ledger = {
        "quote_snapshot": {"order_no": "9999", "refundable_amount": 128.0}
    }
    kwargs = _create_kwargs(db, seeded, task)
    stale = toolbox.create_refund_ticket(db, **kwargs)
    assert stale.ok is False
    assert stale.error.code == "stale_quote"


# --- 4.5 get_ticket_status / bump_priority / handoff ---


def test_get_ticket_status_by_ticket_no_and_order(db, seeded):
    from app.models import Ticket

    ticket = Ticket(
        order_id=seeded.order_full.id,
        ticket_no="T-100",
        status="in_review",
        priority="normal",
        execution_status="pending",
        refundable_amount=128.0,
    )
    db.add(ticket)
    db.flush()

    result = toolbox.get_ticket_status(db, ticket_no="T-100")
    assert result.ok is True
    assert result.data["ticket_no"] == "T-100"
    assert result.data["status"] == "in_review"
    assert result.data["status_label"] == "处理中"
    assert result.data["eta"]
    facts = {fact["key"]: fact for fact in result.facts}
    assert facts["ticket.ticket_no"]["value"] == "T-100"

    by_order = toolbox.get_ticket_status(db, order_no="8821")
    assert by_order.ok is True
    assert by_order.data["ticket_no"] == "T-100"

    assert toolbox.get_ticket_status(db, ticket_no="T-404").error.code == "not_found"
    assert toolbox.get_ticket_status(db).error.code == "invalid_input"


def test_bump_priority_updates_open_ticket_only(db, seeded):
    from app.models import Ticket, TicketEvent

    ticket = Ticket(
        order_id=seeded.order_full.id,
        ticket_no="T-101",
        status="new",
        priority="normal",
    )
    db.add(ticket)
    db.flush()

    result = toolbox.bump_priority(
        db, ticket, priority="high", reason="顾客已等待较久"
    )
    assert result.ok is True
    assert ticket.priority == "high"
    events = (
        db.query(TicketEvent).filter(TicketEvent.ticket_id == ticket.id).all()
    )
    assert any(event.action == "bump_priority" for event in events)

    assert (
        toolbox.bump_priority(db, ticket, priority="急").error.code
        == "invalid_input"
    )

    ticket.status = "invalidated"
    db.flush()
    refused = toolbox.bump_priority(db, ticket, priority="urgent")
    assert refused.ok is False
    assert refused.error.code == "not_allowed"


def test_handoff_card_packages_task_facts_and_progress(db, seeded):
    from app.models import Ticket
    from app.services import conversation_state

    task = conversation_state.create_task(
        db, "S-handoff", "refund_apply", scenario="A4", goal="申请退款"
    )
    conversation_state.add_fact(
        db,
        "S-handoff",
        "order.paid_amount",
        128.0,
        source_type="tool",
        source_ref="order:8821",
        task_id=task.id,
    )
    ticket = Ticket(
        order_id=seeded.order_full.id,
        ticket_no="T-102",
        status="new",
        task_id=task.id,
    )
    db.add(ticket)
    db.flush()

    result = toolbox.handoff(db, task, reason="顾客要求人工复核金额")
    assert result.ok is True
    card = result.data
    assert card["task_id"] == task.id
    assert card["sop"] == "refund_apply"
    assert card["blocker"] == "顾客要求人工复核金额"
    assert card["facts"][0]["key"] == "order.paid_amount"
    assert card["facts"][0]["value"] == 128.0
    assert card["tickets"][0]["ticket_no"] == "T-102"
    assert card["tickets"][0]["status"] == "new"
    assert card["summary"]

    missing = toolbox.handoff(db, None, reason="无任务")
    assert missing.ok is False
    assert missing.error.code == "missing_precondition"


# --- 4.6 读写分离与结构化错误 ---


def test_tool_registry_classifies_read_and_write():
    assert toolbox.is_read_tool("get_order") is True
    assert toolbox.is_read_tool("create_refund_ticket") is False
    assert toolbox.is_write_tool("create_refund_ticket") is True
    assert toolbox.is_write_tool("bump_priority") is True
    assert toolbox.is_write_tool("get_order") is False
    assert toolbox.is_read_tool("not_a_tool") is False


def test_call_tool_write_without_preconditions_returns_structured_error(db, seeded):
    from app.services import conversation_state

    task = conversation_state.create_task(
        db, "S-dispatch", "refund_apply", scenario="A4"
    )
    result = toolbox.call_tool(
        db,
        "create_refund_ticket",
        task=task,
        session_id="S-dispatch",
        order=seeded.order_full,
        quote=None,
        customer_request="想退款",
        confirmed=True,
    )
    assert result.ok is False
    assert result.error.code == "missing_precondition"

    unknown = toolbox.call_tool(db, "delete_everything")
    assert unknown.ok is False
    assert unknown.error.code == "unsupported"


def test_call_tool_read_has_no_side_effects(db, seeded):
    from app.models import AgentEvent, Ticket, TicketEvent

    before = (
        db.query(Ticket).count(),
        db.query(TicketEvent).count(),
        db.query(AgentEvent).count(),
    )
    result = toolbox.call_tool(
        db, "get_order", order_no="8821", phone="13800008821"
    )
    assert result.ok is True
    after = (
        db.query(Ticket).count(),
        db.query(TicketEvent).count(),
        db.query(AgentEvent).count(),
    )
    assert after == before


def test_tool_registry_has_no_money_operation():
    forbidden = {"execute", "execute_refund", "approve", "approve_refund", "reschedule"}
    assert forbidden.isdisjoint(toolbox.TOOL_SPECS)
    assert toolbox.TOOL_SPECS["create_refund_ticket"].kind == "write"
    # 建单工具只创建申请，不包含任何资金执行入口。
    assert not any("execute" in name for name in toolbox.TOOL_SPECS)
