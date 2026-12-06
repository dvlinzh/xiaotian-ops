"""退款办理工具、工单状态与证据转写测试（refund-apply-capability tasks 2/4 组）。

只测本轮写区：toolbox 的 create/cancel/get_ticket_status、tickets.bot_withdraw 状态机、
evidence 服务与上传接口；不驱动 Agent 图（core 由其他任务覆盖）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.agent import toolbox
from app.config import settings as app_settings
from app.models import ChatSession, ConversationFact, Order, Product, RefundRule, Ticket
from app.services import conversation_state as cs
from app.services import evidence as evidence_service
from app.services.rules import quote_refund
from app.services.tickets import create_ticket, transition_ticket

SESSION = "S-refund-tools"


# --- 测试数据与工具 -----------------------------------------------------------


@pytest.fixture()
def refund_session(db):
    row = ChatSession(
        session_id=SESSION, state={}, handling_mode="ai", conversation_no="C-REF-1"
    )
    db.add(row)
    db.flush()
    return row


def _make_task(
    db,
    *,
    session_id: str = SESSION,
    order_no: str = "8821",
    source: str = "customer",
    confirmed: bool = True,
    confirmed_text: str = "确认退款，订单 8821",
    cancel_confirmed: bool = False,
    cancel_text: str = "",
    material_status: str = "none",
    statement: str = "",
    sop: str = "refund_apply",
):
    task = cs.create_task(db, session_id, sop, status="active", stage="confirming")
    task.kind = "refund"
    task.slots = {"order_no": order_no}
    task.slot_evidence = {"order_no": {"quote": f"订单{order_no}", "source": source}}
    task.confirmation = (
        {"confirmed": True, "text": confirmed_text, "at": datetime.utcnow().isoformat()}
        if confirmed
        else {}
    )
    task.cancel_confirmation = (
        {"confirmed": True, "text": cancel_text or "取消退款", "at": datetime.utcnow().isoformat()}
        if cancel_confirmed
        else {}
    )
    task.material_status = material_status
    task.customer_statement = statement
    db.flush()
    return task


def _write_quote_facts(db, session_id, order, quote, *, calculated_at: datetime | None = None):
    at = calculated_at or datetime.utcnow()
    ref = f"refund:{order.order_no}"
    for key, value, source_type in (
        ("order.order_no", order.order_no, "tool"),
        ("refund.calculated_at", at.isoformat(), "system"),
        ("refund.refundable_amount", quote.refundable_amount, "system"),
        ("refund.fee_amount", quote.fee_amount, "system"),
        ("refund.rule_version", quote.rule_version, "rule"),
        ("refund.rule_id", quote.rule_id, "rule"),
        ("refund.can_refund", quote.eligible, "system"),
    ):
        cs.upsert_fact(
            db,
            session_id,
            key,
            value,
            source_type=source_type,
            source_ref=ref,
        )
    db.flush()


def _ready_create(db, session, order, rule, **kwargs):
    """准备好任务 + 报价事实，返回 (task, quote)。"""
    task = _make_task(db, **kwargs)
    quote = quote_refund(order, rule)
    _write_quote_facts(db, session.session_id, order, quote)
    return task, quote


def _evidence_order(db):
    """规则要求材料的订单：可退 200，需就诊记录。"""
    product = Product(name="温泉病假退票", price=200.0, scenic_area_id="SA-EVIDENCE")
    db.add(product)
    db.flush()
    rule = RefundRule(
        product_id=product.id,
        version="v-evidence-1",
        policy_text="出行前 24 小时可退，病假需提供就诊记录。",
        refund_window_hours=24,
        fee_rate=0.0,
        evidence_required=True,
        evidence_types=["就诊记录"],
    )
    db.add(rule)
    db.flush()
    order = Order(
        order_no="9900",
        product_id=product.id,
        customer_name="孙女士",
        customer_phone="13500009900",
        travel_time=datetime.utcnow() + timedelta(days=3),
        paid_amount=200.0,
    )
    db.add(order)
    db.commit()
    return order, rule


def _stage_evidence(db, session, *, text="就诊记录：2026-10-01 市医院 病假三天", tmp_path=None):
    item = evidence_service.store_evidence(
        filename="record.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
        session_id=session.session_id,
    )
    item["evidence_text"] = text
    item["extraction_status"] = "ok"
    evidence_service.stage_evidence(session, item)
    cs.upsert_fact(
        db,
        session.session_id,
        "refund.evidence_text",
        text,
        source_type="document",
        source_ref=f"evidence:{item['file_id']}",
    )
    cs.upsert_fact(
        db,
        session.session_id,
        "refund.evidence_files",
        [item["storage_ref"]],
        source_type="document",
        source_ref=f"evidence:{item['file_id']}",
    )
    db.flush()
    return item


# --- create_refund_ticket ------------------------------------------------------


def test_create_refund_ticket_success(db, seeded, refund_session):
    order = seeded.order_full
    task, _quote = _ready_create(db, refund_session, order, seeded.zoo_rule)

    result = toolbox.call_tool(
        db,
        "create_refund_ticket",
        order_no="8821",
        customer_request="我要退款，行程变了",
        task=task,
        session_id=SESSION,
    )

    assert result.ok, result.error
    assert result.data["ticket_no"].startswith("T-")
    assert result.data["kind_text"] == "退款申请"
    assert result.data["status_text"] == "待处理"
    assert result.data["refundable_amount"] == pytest.approx(128.0)
    fact_keys = {fact["key"]: fact["value"] for fact in result.facts}
    assert fact_keys["after_sales_ticket.ticket_no"] == result.data["ticket_no"]
    assert fact_keys["after_sales_ticket.kind_text"] == "退款申请"
    assert fact_keys["after_sales_ticket.status_text"] == "待处理"
    assert fact_keys["after_sales_ticket.updated_at"]

    ticket = db.query(Ticket).one()
    assert ticket.intent == "refund"
    assert ticket.source == "chat"
    assert ticket.created_by == "bot"
    assert ticket.status == "new"
    assert ticket.session_id == SESSION
    assert ticket.task_id == task.id
    assert ticket.refundable_amount == pytest.approx(128.0)
    assert ticket.id in (task.ticket_ids or [])
    assert task.stage == "submitted"


def test_create_requires_confirmation_original_text(db, seeded, refund_session):
    order = seeded.order_full
    task = _make_task(db, confirmed=False)
    quote_refund_ = quote_refund(order, seeded.zoo_rule)
    _write_quote_facts(db, refund_session.session_id, order, quote_refund_)

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "not_confirmed"
    assert db.query(Ticket).count() == 0


def test_create_requires_refund_apply_skill(db, seeded, refund_session):
    order = seeded.order_full
    task, _ = _ready_create(db, refund_session, order, seeded.zoo_rule, sop="order_query")

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "rejected"
    assert db.query(Ticket).count() == 0


def test_create_rejects_order_mismatch(db, seeded, refund_session):
    order = seeded.order_full
    task = _make_task(db, order_no="8790")
    quote = quote_refund(order, seeded.zoo_rule)
    _write_quote_facts(db, refund_session.session_id, order, quote)

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "order_mismatch"
    assert db.query(Ticket).count() == 0


def test_create_rejects_order_without_customer_source(db, seeded, refund_session):
    order = seeded.order_full
    task = _make_task(db, source="")
    quote = quote_refund(order, seeded.zoo_rule)
    _write_quote_facts(db, refund_session.session_id, order, quote)
    task.slot_evidence = {"order_no": {"quote": "", "source": "guess"}}
    db.flush()

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "order_mismatch"


def test_create_rejects_stale_quote(db, seeded, refund_session):
    order = seeded.order_full
    task = _make_task(db)
    quote = quote_refund(order, seeded.zoo_rule)
    _write_quote_facts(
        db,
        refund_session.session_id,
        order,
        quote,
        calculated_at=datetime.utcnow() - timedelta(minutes=31),
    )

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "stale_quote"
    assert db.query(Ticket).count() == 0


def test_create_rejects_quote_amount_drift(db, seeded, refund_session):
    order = seeded.order_full
    task = _make_task(db)
    quote = quote_refund(order, seeded.zoo_rule)
    _write_quote_facts(db, refund_session.session_id, order, quote)
    cs.upsert_fact(
        db,
        refund_session.session_id,
        "refund.refundable_amount",
        99.0,
        source_type="system",
        source_ref="refund:8821",
    )
    db.flush()

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "stale_quote"


def test_create_rejects_duplicate_open_ticket(db, seeded, refund_session):
    order = seeded.order_full
    create_ticket(
        db,
        order,
        seeded.zoo_rule,
        quote_refund(order, seeded.zoo_rule),
        "之前提交过",
        "退款：订单 8821",
        "other",
        summary="已有申请",
        intent="refund",
    )
    db.commit()
    task, _ = _ready_create(db, refund_session, order, seeded.zoo_rule)

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "duplicate_ticket"
    assert result.error.details.get("ticket_no")
    assert db.query(Ticket).count() == 1


def test_create_rejects_ineligible_status(db, seeded, refund_session):
    order = seeded.order_full
    order.status = "已取消"
    db.flush()
    task, _ = _ready_create(db, refund_session, order, seeded.zoo_rule)

    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "status_ineligible"
    assert db.query(Ticket).count() == 0


def test_create_rejects_past_travel_time(db, seeded, refund_session):
    order = seeded.order_past
    task = _make_task(db, order_no=order.order_no)
    quote = quote_refund(order, seeded.zoo_rule)
    _write_quote_facts(db, refund_session.session_id, order, quote)
    assert quote.eligible is False

    result = toolbox.create_refund_ticket(
        db, order.order_no, "来不及了", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "status_ineligible"


# --- 材料：建单前上传、口述不算证据 -------------------------------------------


def test_create_with_evidence_bound_to_ticket(db, refund_session, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    order, rule = _evidence_order(db)
    task, _ = _ready_create(
        db, refund_session, order, rule, order_no="9900", material_status="provided"
    )
    item = _stage_evidence(db, refund_session)

    result = toolbox.create_refund_ticket(
        db, "9900", "生病去不了，申请退款", task=task, session_id=SESSION
    )

    assert result.ok, result.error
    ticket = db.query(Ticket).one()
    assert ticket.evidence_status == "provided"
    assert ticket.evidence_items[0]["file_id"] == item["file_id"]
    assert ticket.evidence_items[0]["file_name"] == "record.png"
    assert "就诊记录" in ticket.evidence_notes
    assert evidence_service.staged_items(refund_session) == []


def test_create_rejects_oral_statement_for_required_evidence(db, refund_session):
    order, rule = _evidence_order(db)
    task, _ = _ready_create(
        db,
        refund_session,
        order,
        rule,
        order_no="9900",
        material_status="none",
        statement="我确实生病了，病历回头再说",
    )

    result = toolbox.create_refund_ticket(
        db, "9900", "生病去不了", task=task, session_id=SESSION
    )

    assert not result.ok
    assert result.error.code == "material_missing"
    assert db.query(Ticket).count() == 0


# --- cancel_refund_ticket ------------------------------------------------------


def _create_ticket_via_tool(db, seeded, refund_session):
    order = seeded.order_full
    task, _ = _ready_create(db, refund_session, order, seeded.zoo_rule)
    result = toolbox.create_refund_ticket(
        db, "8821", "我要退款", task=task, session_id=SESSION
    )
    assert result.ok, result.error
    return task, db.query(Ticket).one()


def test_cancel_unprocessed_ticket_closes_with_customer_withdrew(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)
    task.cancel_confirmation = {
        "confirmed": True,
        "text": "算了不退了",
        "at": datetime.utcnow().isoformat(),
    }
    db.flush()
    order_status = ticket.order.status

    cancel = toolbox.cancel_refund_ticket(
        db, "8821", task=task, session_id=SESSION
    )

    assert cancel.ok, cancel.error
    assert cancel.data["status_text"] == "已取消"
    fact_keys = {fact["key"]: fact["value"] for fact in cancel.facts}
    assert fact_keys["after_sales_ticket.status_text"] == "已取消"
    assert fact_keys["after_sales_ticket.kind_text"] == "退款申请"
    db.refresh(ticket)
    assert ticket.status == "closed"
    assert ticket.close_reason == "customer_withdrew"
    assert ticket.closed_at is not None
    assert ticket.order.status == order_status  # 不改订单状态


def test_cancel_requires_cancel_confirmation(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)

    result = toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION)

    assert not result.ok
    assert result.error.code == "not_confirmed"
    db.refresh(ticket)
    assert ticket.status == "new"


def test_cancel_after_staff_decision_not_allowed(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)
    transition_ticket(db, ticket, "open", seeded.agent)
    transition_ticket(db, ticket, "approve", seeded.agent, note="同意", rule_confirmed=True)
    task.cancel_confirmation = {"confirmed": True, "text": "取消退款"}
    db.flush()

    result = toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION)

    assert not result.ok
    assert result.error.code == "cancel_not_allowed"
    db.refresh(ticket)
    assert ticket.status == "refund_pending"


def test_cancel_loses_race_to_staff_conditional_update(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)
    task.cancel_confirmation = {"confirmed": True, "text": "取消退款"}
    db.flush()
    # 模拟客服在 bot 读到工单之后、条件更新之前先做决定：底层库状态已变，
    # 条件 UPDATE 的 WHERE status 不再命中，只能失败转人工。
    db.query(Ticket).filter(Ticket.id == ticket.id).update(
        {
            Ticket.status: "in_review",
            Ticket.decision: "refund",
            Ticket.approved_at: datetime.utcnow(),
        },
        synchronize_session=False,
    )
    db.flush()

    result = toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION)

    assert not result.ok
    assert result.error.code == "cancel_not_allowed"


def test_cancel_twice_not_allowed(db, seeded, refund_session):
    task, _ticket = _create_ticket_via_tool(db, seeded, refund_session)
    task.cancel_confirmation = {"confirmed": True, "text": "取消退款"}
    db.flush()
    assert toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION).ok

    second = toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION)

    assert not second.ok
    assert second.error.code == "cancel_not_allowed"


def test_withdraw_allowed_from_in_review_and_evidence_needed(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)
    transition_ticket(db, ticket, "open", seeded.agent)
    assert ticket.status == "in_review"
    transition_ticket(db, ticket, "request_evidence", None)
    assert ticket.status == "evidence_needed"

    transition_ticket(db, ticket, "bot_withdraw", None, note="顾客撤回")
    db.flush()

    assert ticket.status == "closed"
    assert ticket.close_reason == "customer_withdrew"
    assert [event.action for event in ticket.events][-1] == "bot_withdraw"


def test_reapply_after_withdraw_creates_new_ticket(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)
    task.cancel_confirmation = {"confirmed": True, "text": "先不退了"}
    db.flush()
    assert toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION).ok

    result = toolbox.create_refund_ticket(
        db, "8821", "还是退了吧", task=task, session_id=SESSION
    )

    assert result.ok, result.error
    assert db.query(Ticket).count() == 2
    assert result.data["ticket_no"] != ticket.ticket_no


def test_reapply_after_withdraw_reuses_previous_evidence(
    db, refund_session, tmp_path, monkeypatch
):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    order, rule = _evidence_order(db)
    task, _ = _ready_create(
        db, refund_session, order, rule, order_no="9900", material_status="provided"
    )
    _stage_evidence(db, refund_session)
    assert toolbox.create_refund_ticket(
        db, "9900", "生病去不了", task=task, session_id=SESSION
    ).ok
    task.cancel_confirmation = {"confirmed": True, "text": "先不退了"}
    db.flush()
    assert toolbox.cancel_refund_ticket(db, "9900", task=task, session_id=SESSION).ok

    result = toolbox.create_refund_ticket(
        db, "9900", "还是申请吧", task=task, session_id=SESSION
    )

    assert result.ok, result.error
    tickets = db.query(Ticket).order_by(Ticket.id.asc()).all()
    assert len(tickets) == 2
    assert tickets[1].evidence_items[0]["file_id"] == tickets[0].evidence_items[0]["file_id"]
    assert tickets[1].evidence_notes.count("材料文字：") == 1


# --- get_ticket_status ---------------------------------------------------------


def test_get_ticket_status_prefers_open_ticket(db, seeded, refund_session):
    task, first = _create_ticket_via_tool(db, seeded, refund_session)
    task.cancel_confirmation = {"confirmed": True, "text": "先不退了"}
    db.flush()
    toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION)
    second = toolbox.create_refund_ticket(
        db, "8821", "还是退了吧", task=task, session_id=SESSION
    )
    assert second.ok, second.error

    result = toolbox.get_ticket_status(db, order_no="8821")

    assert result.ok, result.error
    assert result.data["ticket_no"] == second.data["ticket_no"]
    assert result.data["kind_text"] == "退款申请"
    assert result.data["status_text"] == "待处理"
    fact_keys = {fact["key"]: fact["value"] for fact in result.facts}
    assert fact_keys["after_sales_ticket.ticket_no"] == second.data["ticket_no"]
    assert fact_keys["after_sales_ticket.kind_text"] == "退款申请"
    assert fact_keys["after_sales_ticket.updated_at"]
    # 旧前缀保留，07 订单查询的进度字段仍可引用。
    assert fact_keys["refund_ticket.ticket_no"] == second.data["ticket_no"]


def test_get_ticket_status_closed_withdrew_text(db, seeded, refund_session):
    task, ticket = _create_ticket_via_tool(db, seeded, refund_session)
    task.cancel_confirmation = {"confirmed": True, "text": "取消"}
    db.flush()
    assert toolbox.cancel_refund_ticket(db, "8821", task=task, session_id=SESSION).ok

    result = toolbox.get_ticket_status(db, order_no="8821")

    assert result.ok, result.error
    assert result.data["status_text"] == "已取消"
    assert result.data["status"] == "closed"


# --- 证据：视觉模型转文字 / 可重试错误 ----------------------------------------


def test_extract_evidence_success(db, refund_session, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    item = evidence_service.store_evidence(
        filename="record.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\n" + b"1" * 16,
        session_id=SESSION,
    )
    monkeypatch.setattr(
        evidence_service,
        "_call_vision_model",
        lambda db, messages: '{"clear": true, "text": "就诊记录 2026-10-01 市医院"}',
    )

    extraction = evidence_service.extract_evidence(db, item)

    assert extraction.ok
    assert extraction.text == "就诊记录 2026-10-01 市医院"
    assert extraction.retryable is False


def test_extract_evidence_blurry_is_retryable(db, refund_session, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    item = evidence_service.store_evidence(
        filename="blur.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\n" + b"2" * 16,
        session_id=SESSION,
    )
    monkeypatch.setattr(
        evidence_service,
        "_call_vision_model",
        lambda db, messages: '{"clear": false, "text": ""}',
    )

    extraction = evidence_service.extract_evidence(db, item)

    assert extraction.status == "unclear"
    assert extraction.retryable is True


def test_extract_evidence_model_error_is_not_customer_retry(db, refund_session, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    item = evidence_service.store_evidence(
        filename="record.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\n" + b"3" * 16,
        session_id=SESSION,
    )

    def boom(db, messages):
        raise RuntimeError("vision api down")

    monkeypatch.setattr(evidence_service, "_call_vision_model", boom)

    extraction = evidence_service.extract_evidence(db, item)

    assert extraction.status == "unavailable"
    assert extraction.retryable is False


def test_upload_stages_evidence_before_ticket(
    client, db, seeded, refund_session, tmp_path, monkeypatch, agent_headers
):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    task = _make_task(db)
    monkeypatch.setattr(
        evidence_service,
        "_call_vision_model",
        lambda db, messages: '{"clear": true, "text": "就诊记录 2026-10-01"}',
    )
    db.commit()

    response = client.post(
        f"/api/chat/{SESSION}/evidence",
        files={"file": ("record.png", b"\x89PNG\r\n\x1a\n" + b"4" * 16, "image/png")},
        headers=agent_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["staged"] is True
    assert body["needs_confirm"] is True
    assert body["retry_required"] is False
    assert body["evidence_text"] == "就诊记录 2026-10-01"
    assert body["material_status"] == "extracted"
    assert body["file_name"] == "record.png"
    db.refresh(task)
    assert task.material_status == "extracted"
    row = (
        db.query(ConversationFact)
        .filter(
            ConversationFact.session_id == SESSION,
            ConversationFact.key == "refund.evidence_text",
        )
        .first()
    )
    assert row is not None and "就诊记录" in str(row.value)
    db.refresh(refund_session)
    assert len(refund_session.state["evidence"]) == 1


def test_upload_blurry_returns_retry_required(
    client, db, seeded, refund_session, tmp_path, monkeypatch, agent_headers
):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    task = _make_task(db)
    monkeypatch.setattr(
        evidence_service,
        "_call_vision_model",
        lambda db, messages: '{"clear": false, "text": ""}',
    )
    db.commit()

    response = client.post(
        f"/api/chat/{SESSION}/evidence",
        files={"file": ("blur.png", b"\x89PNG\r\n\x1a\n" + b"5" * 16, "image/png")},
        headers=agent_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["staged"] is True
    assert body["needs_confirm"] is False
    assert body["retry_required"] is True
    assert body["evidence_text"] == ""
    assert body["material_status"] == "uploaded"
    db.refresh(task)
    assert task.material_status == "uploaded"
    assert (
        db.query(ConversationFact)
        .filter(
            ConversationFact.session_id == SESSION,
            ConversationFact.key == "refund.evidence_text",
        )
        .first()
        is None
    )


def test_upload_accepts_pdf(
    client, db, seeded, refund_session, tmp_path, monkeypatch, agent_headers
):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    _make_task(db)
    monkeypatch.setattr(
        evidence_service,
        "_call_vision_model",
        lambda db, messages: '{"clear": true, "text": "病假条 2026-10-02"}',
    )
    db.commit()

    response = client.post(
        f"/api/chat/{SESSION}/evidence",
        files={"file": ("record.pdf", b"%PDF-1.4 test", "application/pdf")},
        headers=agent_headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mime"] == "application/pdf"
    assert body["staged"] is True
    assert body["evidence_text"] == "病假条 2026-10-02"


def test_upload_rejects_unsupported_type(client, db, seeded, refund_session, agent_headers):
    _make_task(db)
    db.commit()

    response = client.post(
        f"/api/chat/{SESSION}/evidence",
        files={"file": ("notes.txt", b"plain text", "text/plain")},
        headers=agent_headers,
    )

    assert response.status_code == 400
    assert "图片" in response.json()["detail"]
