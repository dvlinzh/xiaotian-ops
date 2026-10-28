"""任务本与事实本：结构、SQLite 持久化、多任务并存与跨轮读取（任务 3.1）。"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.services import conversation_state


def _fresh(db):
    """新建一个绑定同一 SQLite 的会话，模拟下一轮/另一进程读取。"""
    return Session(bind=db.get_bind(), expire_on_commit=False)


def test_multiple_open_tasks_coexist_across_sessions(db):
    refund = conversation_state.create_task(
        db, "S-multi", "refund_apply", scenario="A4", goal="申请退款", priority=20
    )
    presale = conversation_state.create_task(
        db,
        "S-multi",
        "product_query",
        scenario="P2",
        goal="找周末活动",
        status="queued",
        priority=50,
    )
    refund.slots = {"phone": "13800008821", "order_no": "8821"}
    refund.pending_question = {
        "task_id": refund.id,
        "slot": "reason",
        "question": "请问退款原因？",
    }
    presale.slots = {"travel": {"city": "深圳", "headcount": 2}}
    presale.pending_question = {
        "task_id": presale.id,
        "slot": "date",
        "question": "计划哪天去？",
    }
    conversation_state.touch_task(refund)
    db.commit()

    with _fresh(db) as other:
        state = conversation_state.load_state(other, "S-multi")
        assert len(state.tasks) == 2
        by_sop = {task.sop: task for task in state.tasks}
        assert by_sop["refund_apply"].slots["order_no"] == "8821"
        assert by_sop["refund_apply"].pending_question["slot"] == "reason"
        assert by_sop["product_query"].slots["travel"]["city"] == "深圳"
        assert by_sop["product_query"].pending_question["slot"] == "date"
        # 任务互不覆盖，优先级高的排在前面；只有一条是 active。
        assert state.tasks[0].sop == "refund_apply"
        assert state.active_task().id == refund.id
        assert by_sop["refund_apply"].last_touched_at is not None


def test_cross_turn_reads_updated_task_state(db):
    task = conversation_state.create_task(
        db, "S-turn", "order_query", scenario="A1", stage="collecting"
    )
    db.commit()
    task_id = task.id

    with _fresh(db) as turn1:
        loaded = conversation_state.load_state(turn1, "S-turn").task(task_id)
        assert loaded is not None
        assert loaded.stage == "collecting"
        assert loaded.last_touched_at is None
        conversation_state.touch_task(
            loaded, stage="looking_up", next_step="按手机号查订单"
        )
        loaded.slots = {**(loaded.slots or {}), "phone": "13800008821"}
        turn1.commit()

    with _fresh(db) as turn2:
        loaded = conversation_state.load_state(turn2, "S-turn").task(task_id)
        assert loaded is not None
        assert loaded.stage == "looking_up"
        assert loaded.next_step == "按手机号查订单"
        assert loaded.slots["phone"] == "13800008821"
        assert loaded.last_touched_at is not None


def test_fact_persists_with_source_and_round_trips(db):
    task = conversation_state.create_task(
        db, "S-fact", "refund_apply", scenario="A4"
    )
    conversation_state.add_fact(
        db,
        "S-fact",
        "order.paid_amount",
        128.0,
        source_type="tool",
        source_ref="order:8821",
        task_id=task.id,
    )
    conversation_state.add_fact(
        db,
        "S-fact",
        "order.status",
        "已出票",
        source_type="customer",
        source_ref="message:12",
        quote="我的订单已经出票了",
        message="我的订单已经出票了，想退款",
        task_id=task.id,
    )
    db.commit()

    with _fresh(db) as other:
        state = conversation_state.load_state(other, "S-fact")
        assert [fact.key for fact in state.facts] == [
            "order.paid_amount",
            "order.status",
        ]
        amount = state.fact("order.paid_amount")
        assert amount is not None
        assert amount.value == 128.0
        assert amount.source_type == "tool"
        assert amount.source_ref == "order:8821"
        assert state.facts_for(task_id=task.id)[1].quote == "我的订单已经出票了"

        data = state.to_dict()
        assert data["session_id"] == "S-fact"
        assert data["tasks"][0]["sop"] == "refund_apply"
        assert set(data["facts"][0]) >= {
            "key",
            "value",
            "source_type",
            "source_ref",
            "quote",
            "status",
        }
        assert data["facts"][1]["source_type"] == "customer"


def test_add_fact_rejects_missing_source(db):
    with pytest.raises(ValueError, match="来源"):
        conversation_state.add_fact(
            db,
            "S-bad",
            "order.order_no",
            "8821",
            source_type="tool",
            source_ref="",
        )
    with pytest.raises(ValueError, match="来源"):
        conversation_state.add_fact(
            db,
            "S-bad",
            "order.order_no",
            "8821",
            source_type="guess",
            source_ref="order:8821",
        )
    assert db.query(conversation_state.ConversationFact).count() == 0


def test_finished_tasks_and_superseded_facts_hidden_by_default(db):
    conversation_state.create_task(db, "S-hide", "refund_apply", priority=20)
    conversation_state.create_task(db, "S-hide", "platform_faq", status="done")
    conversation_state.add_fact(
        db,
        "S-hide",
        "platform.name",
        "天天周末",
        source_type="document",
        source_ref="knowledge/platform.md",
        quote="本地宝天天周末",
    )
    old = conversation_state.add_fact(
        db,
        "S-hide",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821",
    )
    old.status = "superseded"
    db.commit()

    state = conversation_state.load_state(db, "S-hide")
    assert [item.sop for item in state.tasks] == ["refund_apply"]
    assert [item.key for item in state.facts] == ["platform.name"]

    full = conversation_state.load_state(
        db, "S-hide", include_finished=True, include_superseded=True
    )
    assert len(full.tasks) == 2
    assert len(full.facts) == 2


# --- 3.2 pending_question：契约、短答案绑定、换任务保留与两次追问上限 ---


def _ask_city_and_people(task):
    return conversation_state.ask_pending_question(
        task,
        scenario="P2",
        slots=["city", "people"],
        missing=["city", "people"],
        question="您在哪个城市，大概几个人？",
        answer_type="city+people",
    )


def test_pending_question_contract_records_task_slot_and_ask_count(db):
    task = conversation_state.create_task(db, "S-ask", "product_query", scenario="P2")
    pending = _ask_city_and_people(task)

    assert pending["task_id"] == task.id
    assert pending["scenario"] == "P2"
    assert pending["slots"] == ["city", "people"]
    assert pending["missing"] == ["city", "people"]
    assert pending["question"] == "您在哪个城市，大概几个人？"
    assert pending["answer_type"] == "city+people"
    assert pending["asked_at"]
    assert pending["ask_count"] == 1

    again = _ask_city_and_people(task)
    assert again["ask_count"] == 2
    assert conversation_state.asked_twice(task.pending_question, ["city"]) is True
    assert conversation_state.asked_twice(task.pending_question, ["date"]) is False

    third = _ask_city_and_people(task)
    assert third["ask_count"] == 2  # 两次上限，不再累加
    assert conversation_state.pending_exhausted(task) is True

    # 缺失项减少视为顾客已作答，重新计数
    next_ask = conversation_state.ask_pending_question(
        task,
        scenario="P2",
        slots=["people"],
        missing=["people"],
        question="大概几个人？",
        answer_type="people",
    )
    assert next_ask["ask_count"] == 1
    assert conversation_state.pending_exhausted(task) is False


def test_short_answer_binds_to_pending_slot_and_clears_when_done(db):
    task = conversation_state.create_task(db, "S-bind", "product_query", scenario="P2")
    _ask_city_and_people(task)

    first = conversation_state.bind_short_answer(
        task, slot="city", value="深圳", quote="深圳", message="深圳，两个人"
    )
    assert first.bound is True
    assert first.slot == "city"
    assert task.slots["city"] == "深圳"
    assert task.pending_question["slots"] == ["people"]

    second = conversation_state.bind_short_answer(
        task, slot="people", value=2, quote="两个人", message="深圳，两个人"
    )
    assert second.bound is True
    assert task.slots == {"city": "深圳", "people": 2}
    assert task.pending_question == {}
    db.commit()

    with _fresh(db) as other:
        loaded = conversation_state.load_state(other, "S-bind").task(task.id)
        assert loaded.slots == {"city": "深圳", "people": 2}
        assert loaded.pending_question == {}


def test_short_answer_type_mismatch_or_bad_quote_keeps_pending(db):
    task = conversation_state.create_task(db, "S-bind-bad", "order_query", scenario="A1")
    conversation_state.ask_pending_question(
        task,
        scenario="A1",
        slots=["phone"],
        missing=["phone"],
        question="请提供下单手机号",
        answer_type="phone",
    )

    mismatch = conversation_state.bind_short_answer(
        task, value="深圳", quote="深圳", message="深圳"
    )
    assert mismatch.bound is False
    assert mismatch.reason == "type_mismatch"
    assert task.pending_question["answer_type"] == "phone"
    assert task.slots == {}

    bad_quote = conversation_state.bind_short_answer(
        task, value="13800008821", quote="13800008821", message="我想查一下订单"
    )
    assert bad_quote.bound is False
    assert bad_quote.reason == "quote_not_found"
    assert task.pending_question["slots"] == ["phone"]

    ok = conversation_state.bind_short_answer(
        task,
        value="13800008821",
        quote="13800008821",
        message="手机号是 13800008821",
    )
    assert ok.bound is True
    assert task.slots["phone"] == "13800008821"
    assert task.pending_question == {}


def test_pending_question_survives_task_switch_and_session_cache_follows_active(db):
    refund = conversation_state.create_task(
        db, "S-switch", "refund_apply", scenario="A4", priority=20
    )
    presale = conversation_state.create_task(
        db, "S-switch", "product_query", scenario="P2", status="queued", priority=50
    )
    conversation_state.ask_pending_question(
        presale,
        scenario="P2",
        slots=["city"],
        missing=["city"],
        question="您在哪个城市？",
        answer_type="city",
    )
    session_state: dict = {}
    conversation_state.sync_session_pending(session_state, presale)
    assert session_state["pending_question"]["task_id"] == presale.id

    conversation_state.ask_pending_question(
        refund,
        scenario="A4",
        slots=["order_no"],
        missing=["order_no"],
        question="请提供订单号",
        answer_type="order_no",
    )
    conversation_state.sync_session_pending(session_state, refund)
    assert session_state["pending_question"]["task_id"] == refund.id
    db.commit()

    with _fresh(db) as other:
        state = conversation_state.load_state(other, "S-switch")
        assert state.task(presale.id).pending_question["slots"] == ["city"]
        assert state.task(refund.id).pending_question["slots"] == ["order_no"]

    # 关闭退款任务不应清掉售前任务的待答
    conversation_state.clear_pending_question(refund)
    assert presale.pending_question["slots"] == ["city"]
    conversation_state.sync_session_pending(session_state, presale)
    assert session_state["pending_question"]["task_id"] == presale.id


# --- 3.3 拒绝处理：关闭或暂停任务、清除待答、记录原因 ---


def test_reject_task_closes_or_pauses_and_records_reason(db):
    refund = conversation_state.create_task(
        db, "S-reject", "refund_apply", scenario="A4", priority=20
    )
    presale = conversation_state.create_task(
        db, "S-reject", "product_query", scenario="P2", status="queued", priority=50
    )
    conversation_state.ask_pending_question(
        refund,
        scenario="A4",
        slots=["order_no"],
        missing=["order_no"],
        question="请提供订单号",
        answer_type="order_no",
    )
    conversation_state.ask_pending_question(
        presale,
        scenario="P2",
        slots=["city"],
        missing=["city"],
        question="您在哪个城市？",
        answer_type="city",
    )

    conversation_state.reject_task(
        refund, action="close", reason="顾客明确表示不退了"
    )
    assert refund.status == "closed"
    assert refund.pending_question == {}
    assert refund.next_step == ""
    assert refund.status_reason == "顾客明确表示不退了"
    # 其他任务的待答不受影响
    assert presale.pending_question["slots"] == ["city"]
    db.commit()

    with _fresh(db) as other:
        state = conversation_state.load_state(other, "S-reject")
        assert state.task(refund.id) is None  # closed 不再进入上下文
        assert state.task(presale.id).pending_question["slots"] == ["city"]

    conversation_state.reject_task(
        presale, action="pause", reason="顾客先不看售前了"
    )
    assert presale.status == "paused"
    assert presale.pending_question == {}
    assert presale.status_reason == "顾客先不看售前了"
    db.commit()

    with _fresh(db) as other:
        state = conversation_state.load_state(other, "S-reject")
        assert state.task(presale.id).status == "paused"  # 暂停仍留在未结任务里


def test_reject_task_requires_action_and_reason(db):
    task = conversation_state.create_task(db, "S-reject-bad", "order_query")
    with pytest.raises(ValueError, match="拒绝"):
        conversation_state.reject_task(task, action="close", reason="")
    with pytest.raises(ValueError, match="拒绝"):
        conversation_state.reject_task(task, action="delete", reason="顾客不要了")


# --- 3.4 事实本追加、来源校验与 superseded 更正 ---


def test_customer_fact_requires_quote_from_message(db):
    with pytest.raises(ValueError, match="原文"):
        conversation_state.add_fact(
            db,
            "S-src",
            "order.order_no",
            "8821",
            source_type="customer",
            source_ref="message:1",
            quote="",
            message="订单 8821 要退",
        )
    with pytest.raises(ValueError, match="原文"):
        conversation_state.add_fact(
            db,
            "S-src",
            "order.order_no",
            "8821",
            source_type="customer",
            source_ref="message:1",
            quote="订单 9914",
            message="订单 8821 要退",
        )
    assert db.query(conversation_state.ConversationFact).count() == 0

    fact = conversation_state.add_fact(
        db,
        "S-src",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
    )
    assert fact.status == "active"
    assert fact.quote == "订单 8821"


def test_correct_order_no_keeps_old_fact_superseded(db):
    task = conversation_state.create_task(
        db, "S-correct", "refund_apply", scenario="A4"
    )
    old = conversation_state.add_fact(
        db,
        "S-correct",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
        task_id=task.id,
    )
    new = conversation_state.correct_fact(
        db,
        "S-correct",
        "order.order_no",
        "9914",
        source_type="customer",
        source_ref="message:2",
        quote="订单号更正为 9914",
        message="不好意思，订单号更正为 9914",
        reason="顾客更正订单号",
        task_id=task.id,
    )
    db.commit()

    with _fresh(db) as other:
        state = conversation_state.load_state(other, "S-correct")
        active = state.fact("order.order_no")
        assert active is not None
        assert active.value == "9914"  # 新事实生效
        assert active.supersedes_id == old.id
        assert active.correction_reason == "顾客更正订单号"

        full = conversation_state.load_state(other, "S-correct", include_superseded=True)
        history = full.facts_for("order.order_no")
        assert [item.value for item in history] == ["8821", "9914"]  # 旧事实保留
        assert history[0].status == "superseded"
        assert history[0].superseded_by_id == new.id
        assert history[1].status == "active"


def test_correct_fact_requires_reason_and_falls_back_to_append(db):
    with pytest.raises(ValueError, match="原因"):
        conversation_state.correct_fact(
            db,
            "S-correct-bad",
            "order.order_no",
            "9914",
            source_type="tool",
            source_ref="order:9914",
            reason="",
        )

    fact = conversation_state.correct_fact(
        db,
        "S-correct-new",
        "order.order_no",
        "9914",
        source_type="tool",
        source_ref="order:9914",
        reason="首次从工具拿到订单号",
    )
    assert fact.status == "active"
    assert fact.supersedes_id is None


# --- 3.5 关键事实更正后的报价失效与任务回退 ---


def _task_with_quote(db, session_id: str):
    task = conversation_state.create_task(
        db, session_id, "refund_apply", scenario="A4", stage="awaiting_confirmation"
    )
    task.commitment_ledger = {
        "quote_snapshot": {
            "order_no": "8821",
            "paid_amount": 128.0,
            "refundable_amount": 128.0,
            "policy_text": "出行前 24 小时可退，手续费 0。",
        },
        "next_action": "await_confirmation",
    }
    conversation_state.ask_pending_question(
        task,
        scenario="A4",
        slots=["confirm"],
        missing=["confirm"],
        question="是否确认申请退款？",
        answer_type="enum",
    )
    return task


def test_key_fact_correction_invalidates_quote_and_rewinds_task(db):
    from app.services import ledger as ledger_service

    task = _task_with_quote(db, "S-requote")
    conversation_state.add_fact(
        db,
        "S-requote",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
        task_id=task.id,
    )
    new = conversation_state.correct_fact(
        db,
        "S-requote",
        "order.order_no",
        "9914",
        source_type="customer",
        source_ref="message:2",
        quote="订单号更正为 9914",
        message="不好意思，订单号更正为 9914",
        reason="顾客更正订单号",
        task_id=task.id,
    )

    ledger = task.commitment_ledger
    assert "quote_snapshot" not in ledger  # 旧报价失效
    invalidated = ledger["invalidated_quotes"][0]
    assert invalidated["order_no"] == "8821"
    assert invalidated["fact_key"] == "order.order_no"
    assert invalidated["old_value"] == "8821"
    assert invalidated["new_value"] == "9914"
    assert invalidated["invalidated_reason"] == "顾客更正订单号"
    assert invalidated["invalidated_by_fact_id"] == new.id

    assert task.stage == "reverify"  # 回到重新核验
    assert task.next_step == "重新核验并重新报价"
    assert task.status == "active"
    assert task.pending_question == {}  # 旧确认问题作废

    # 重新报价（由后续 quote 工具调用）可以正常记录新快照
    ledger_service.record_quote(
        task,
        order_no="9914",
        paid_amount=256.0,
        refundable_amount=256.0,
        policy_text="出行前 48 小时内不可退。",
    )
    assert task.commitment_ledger["quote_snapshot"]["order_no"] == "9914"


def test_non_key_fact_correction_keeps_quote_and_stage(db):
    task = _task_with_quote(db, "S-nokeys")
    conversation_state.add_fact(
        db,
        "S-nokeys",
        "doc.contact",
        "old@example.com",
        source_type="document",
        source_ref="knowledge/cooperation.md",
    )
    conversation_state.correct_fact(
        db,
        "S-nokeys",
        "doc.contact",
        "new@example.com",
        source_type="document",
        source_ref="knowledge/cooperation.md",
        reason="文档更新",
        task_id=task.id,
    )
    assert task.stage == "awaiting_confirmation"
    assert task.commitment_ledger["quote_snapshot"]["order_no"] == "8821"
    assert task.pending_question["slots"] == ["confirm"]


# --- 3.6 建单后关键事实更正：工单失效与 needs_review ---


def _agent_user():
    from app.models import User

    return User(
        email="agent@test.local", password_hash="x", name="小周", role="agent"
    )


def test_correction_invalidates_open_ticket_and_blocks_execution(db):
    from fastapi import HTTPException

    from app.models import Ticket, TicketEvent
    from app.services.tickets import find_open_ticket, transition_ticket

    task = conversation_state.create_task(
        db, "S-ticket", "refund_apply", scenario="A4"
    )
    ticket = Ticket(
        order_id=1,
        open_order_id=1,
        ticket_no="T-1",
        status="refund_pending",
        execution_status="pending",
        task_id=task.id,
        session_id="S-ticket",
    )
    db.add(ticket)
    db.flush()
    conversation_state.add_fact(
        db,
        "S-ticket",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
        task_id=task.id,
    )
    conversation_state.correct_fact(
        db,
        "S-ticket",
        "order.order_no",
        "9914",
        source_type="customer",
        source_ref="message:2",
        quote="订单号更正为 9914",
        message="订单号更正为 9914",
        reason="顾客更正订单号",
        task_id=task.id,
    )

    assert ticket.status == "invalidated"
    assert ticket.execution_status == "blocked"
    assert ticket.open_order_id is None
    # 失效工单不参与去重，可重新核验后建新单
    assert find_open_ticket(db, 1) is None
    # 人工不能执行失效工单
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "execute", _agent_user())
    assert exc.value.status_code == 409
    events = (
        db.query(TicketEvent)
        .filter(TicketEvent.ticket_id == ticket.id)
        .all()
    )
    assert any(event.action == "invalidate" for event in events)


def test_correction_marks_refunded_ticket_needs_review(db):
    from fastapi import HTTPException

    from app.models import Ticket, TicketEvent
    from app.services.tickets import transition_ticket

    task = conversation_state.create_task(
        db, "S-refunded", "refund_apply", scenario="A4"
    )
    ticket = Ticket(
        order_id=1,
        ticket_no="T-2",
        status="refunded",
        execution_status="executed",
        task_id=task.id,
        session_id="S-refunded",
    )
    db.add(ticket)
    db.flush()
    conversation_state.add_fact(
        db,
        "S-refunded",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
        task_id=task.id,
    )
    conversation_state.correct_fact(
        db,
        "S-refunded",
        "order.order_no",
        "9914",
        source_type="customer",
        source_ref="message:2",
        quote="订单号更正为 9914",
        message="订单号更正为 9914",
        reason="顾客更正订单号",
        task_id=task.id,
    )

    assert ticket.status == "needs_review"  # 已退款不自动作废
    assert ticket.execution_status == "executed"  # 已执行的资金事实不变
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "execute", _agent_user())
    assert exc.value.status_code == 409
    events = (
        db.query(TicketEvent)
        .filter(TicketEvent.ticket_id == ticket.id)
        .all()
    )
    assert any(event.action == "needs_review" for event in events)


# --- 3.7 审计事件：落库并可按会话查询 ---


def test_audit_events_for_pending_question(db):
    task = conversation_state.create_task(
        db, "S-audit-ask", "product_query", scenario="P2"
    )
    conversation_state.ask_pending_question(
        task,
        scenario="P2",
        slots=["city", "people"],
        missing=["city", "people"],
        question="您在哪个城市，大概几个人？",
        answer_type="city+people",
        db=db,
    )
    conversation_state.ask_pending_question(
        task,
        scenario="P2",
        slots=["city", "people"],
        missing=["city", "people"],
        question="您在哪个城市，大概几个人？",
        answer_type="city+people",
        db=db,
    )
    conversation_state.bind_short_answer(
        task,
        slot="city",
        value="深圳",
        quote="深圳",
        message="深圳，两个人",
        db=db,
    )
    db.commit()

    with _fresh(db) as other:
        events = conversation_state.list_events(other, "S-audit-ask")
        assert [event.type for event in events] == [
            "pending_question_set",
            "pending_question_reasked",
            "pending_question_answered",
        ]
        assert events[0].task_id == task.id
        assert events[0].after == "您在哪个城市，大概几个人？"
        assert events[1].payload["ask_count"] == 2
        assert events[2].payload["slot"] == "city"
        assert events[2].payload["value"] == "深圳"


def test_audit_events_for_fact_correction_and_ticket(db):
    from app.models import Ticket

    task = conversation_state.create_task(
        db, "S-audit-ticket", "refund_apply", scenario="A4"
    )
    ticket = Ticket(
        order_id=1,
        open_order_id=1,
        ticket_no="T-9",
        status="refund_pending",
        task_id=task.id,
        session_id="S-audit-ticket",
    )
    db.add(ticket)
    db.flush()
    conversation_state.add_fact(
        db,
        "S-audit-ticket",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
        task_id=task.id,
    )
    conversation_state.correct_fact(
        db,
        "S-audit-ticket",
        "order.order_no",
        "9914",
        source_type="customer",
        source_ref="message:2",
        quote="订单号更正为 9914",
        message="订单号更正为 9914",
        reason="顾客更正订单号",
        task_id=task.id,
    )
    db.commit()

    with _fresh(db) as other:
        events = conversation_state.list_events(other, "S-audit-ticket")
        assert [event.type for event in events] == [
            "fact_correction",
            "ticket_invalidated",
        ]
        correction = events[0]
        assert correction.task_id == task.id
        assert correction.payload["fact_key"] == "order.order_no"
        assert correction.payload["old_value"] == "8821"
        assert correction.payload["new_value"] == "9914"
        assert correction.payload["reason"] == "顾客更正订单号"
        invalidated = events[1]
        assert invalidated.ticket_id == ticket.id
        assert invalidated.before == "refund_pending"
        assert invalidated.after == "invalidated"
        assert invalidated.payload["ticket_no"] == "T-9"

        only = conversation_state.list_events(
            other, "S-audit-ticket", type="ticket_invalidated"
        )
        assert [event.id for event in only] == [invalidated.id]


def test_audit_event_for_refunded_ticket_needs_review(db):
    from app.models import Ticket

    task = conversation_state.create_task(
        db, "S-audit-refunded", "refund_apply", scenario="A4"
    )
    ticket = Ticket(
        order_id=1,
        ticket_no="T-10",
        status="refunded",
        execution_status="executed",
        task_id=task.id,
        session_id="S-audit-refunded",
    )
    db.add(ticket)
    db.flush()
    conversation_state.add_fact(
        db,
        "S-audit-refunded",
        "order.order_no",
        "8821",
        source_type="customer",
        source_ref="message:1",
        quote="订单 8821",
        message="订单 8821 要退",
        task_id=task.id,
    )
    conversation_state.correct_fact(
        db,
        "S-audit-refunded",
        "order.order_no",
        "9914",
        source_type="customer",
        source_ref="message:2",
        quote="订单号更正为 9914",
        message="订单号更正为 9914",
        reason="顾客更正订单号",
        task_id=task.id,
    )
    db.commit()

    with _fresh(db) as other:
        events = conversation_state.list_events(other, "S-audit-refunded")
        types = [event.type for event in events]
        assert "ticket_needs_review" in types
        review = next(event for event in events if event.type == "ticket_needs_review")
        assert review.ticket_id == ticket.id
        assert review.after == "needs_review"

