"""任务本与事实本：覆盖写、覆盖审计、slot_evidence、pending_question 与收口。"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.models import AgentEvent, ConversationFact
from app.services import conversation_state as cs


def _fresh(db):
    """新建一个绑定同一 SQLite 的会话，模拟下一轮/另一进程读取。"""
    return Session(bind=db.get_bind(), expire_on_commit=False)


# --- 事实本：按 key 覆盖 + 覆盖审计 ---


def test_fact_upsert_overwrites_by_key_and_keeps_single_row(db):
    first = cs.upsert_fact(
        db,
        "S-fact",
        "order.order_no",
        "8821",
        source_type="tool",
        source_ref="order:8821",
    )
    assert first.status == "active"
    assert db.query(ConversationFact).count() == 1
    # 首次写入不写覆盖审计
    assert db.query(AgentEvent).filter(AgentEvent.type == "fact_overwrite").count() == 0

    second = cs.upsert_fact(
        db,
        "S-fact",
        "order.order_no",
        "9914",
        source_type="tool",
        source_ref="order:9914",
    )
    db.commit()
    assert second.id == first.id
    assert db.query(ConversationFact).count() == 1  # 唯一约束下仍只有一行

    with _fresh(db) as other:
        state = cs.load_state(other, "S-fact")
        assert state.fact("order.order_no").value == "9914"
        events = cs.list_events(other, "S-fact", type="fact_overwrite")
        assert len(events) == 1
        payload = events[0].payload
        assert payload["key"] == "order.order_no"
        assert payload["old_value"] == "8821"
        assert payload["new_value"] == "9914"
        assert payload["source_ref"] == "order:9914"


def test_fact_upsert_same_value_is_idempotent(db):
    for _ in range(2):
        cs.upsert_fact(
            db,
            "S-same",
            "order.status",
            "已支付",
            source_type="tool",
            source_ref="order:8821",
        )
    assert db.query(AgentEvent).filter(AgentEvent.type == "fact_overwrite").count() == 0
    assert db.query(ConversationFact).count() == 1


def test_fact_requires_source_and_customer_quote(db):
    with pytest.raises(ValueError, match="来源"):
        cs.upsert_fact(db, "S-bad", "order.order_no", "8821", source_type="tool", source_ref="")
    with pytest.raises(ValueError, match="原文"):
        cs.upsert_fact(
            db,
            "S-bad",
            "order.order_no",
            "8821",
            source_type="customer",
            source_ref="message:1",
            quote="订单 9914",
            message="订单 8821",
        )
    assert db.query(ConversationFact).count() == 0


def test_fact_survives_task_done_and_reused_by_next_task(db):
    first = cs.create_task(db, "S-reuse", "order_query")
    cs.upsert_fact(
        db,
        "S-reuse",
        "order.order_no",
        "8821",
        source_type="tool",
        source_ref="order:8821",
        task_id=first.id,
    )
    db.commit()
    from app.services import conversation_state

    other = Session(bind=db.get_bind(), expire_on_commit=False)
    loaded = conversation_state.load_state(other, "S-reuse").task(first.id)
    conversation_state.finish_task(other, loaded, status="done", reason="查询完成")
    other.commit()
    other.close()

    second = cs.create_task(db, "S-reuse", "order_query")
    cs.upsert_fact(
        db,
        "S-reuse",
        "order.order_no",
        "8821",
        source_type="tool",
        source_ref="order:8821",
        task_id=second.id,
    )
    db.commit()

    state = cs.load_state(db, "S-reuse")
    assert [task.sop for task in state.tasks] == ["order_query"]  # done 不再进入上下文
    assert state.fact("order.order_no").task_id == second.id  # 事实复用并挂到新任务
    assert db.query(ConversationFact).count() == 1


# --- 任务本：stage/slots/slot_evidence 与收口 ---


def test_task_advances_only_selected_task(db):
    first = cs.create_task(db, "S-multi", "order_query", stage="collecting")
    second = cs.create_task(db, "S-multi", "order_query", stage="collecting", priority=20)
    cs.touch_task(first, stage="looking_up", next_step="查订单")
    db.commit()
    assert first.stage == "looking_up"
    assert second.stage == "collecting"
    assert second.next_step == ""


def test_slot_evidence_records_customer_and_candidate_sources(db):
    task = cs.create_task(db, "S-slot", "order_query")
    cs.bind_slot(task, slot="phone", value="13800008821", quote="手机号 13800008821", source="customer")
    cs.bind_slot(task, slot="order_no", value="8821", quote="第一笔", source="candidate")
    db.commit()
    assert task.slots == {"phone": "13800008821", "order_no": "8821"}
    assert task.slot_evidence["phone"] == {
        "quote": "手机号 13800008821",
        "source": "customer",
    }
    assert task.slot_evidence["order_no"] == {"quote": "第一笔", "source": "candidate"}
    assert cs.slot_evidence_for(task, "order_no")["source"] == "candidate"
    with pytest.raises(ValueError, match="来源"):
        cs.bind_slot(task, slot="order_no", value="8821", quote="x", source="guess")


def test_pending_question_contract_and_asked_count(db):
    task = cs.create_task(db, "S-pending", "order_query")
    pending = cs.set_pending_question(db, task, type="ask_identifier", slot="order_no")
    assert pending == {"type": "ask_identifier", "slot": "order_no", "asked_count": 1, "cursor": 0}
    assert task.pending_question == pending

    again = cs.set_pending_question(db, task, type="ask_identifier", slot="order_no")
    assert again["asked_count"] == 2
    assert task.pending_question["asked_count"] == 2

    # 换一个问题重新计数
    other = cs.set_pending_question(db, task, type="confirm_candidate", slot="candidate", cursor=5)
    assert other["asked_count"] == 1
    assert other["cursor"] == 5
    db.commit()

    events = cs.list_events(db, "S-pending", type="pending_question_set")
    assert [event.payload["asked_count"] for event in events] == [1, 2, 1]

    with pytest.raises(ValueError, match="类型"):
        cs.set_pending_question(db, task, type="ask_anything", slot="order_no")
    with pytest.raises(ValueError, match="槽位"):
        cs.set_pending_question(db, task, type="ask_identifier", slot="phone_no")


def test_pending_question_answered_and_cleared(db):
    task = cs.create_task(db, "S-answer", "order_query")
    cs.set_pending_question(db, task, type="ask_identifier", slot="order_no")
    cs.mark_pending_answered(db, task, slot="order_no", value="8821", quote="订单 8821")
    assert task.pending_question == {}
    event = cs.list_events(db, "S-answer", type="pending_question_answered")[0]
    assert event.payload == {"slot": "order_no", "value": "8821", "quote": "订单 8821"}


def test_finish_task_done_clears_pending_but_keeps_facts(db):
    task = cs.create_task(db, "S-finish", "order_query")
    cs.set_pending_question(db, task, type="ask_identifier", slot="phone")
    cs.upsert_fact(
        db,
        "S-finish",
        "order.order_no",
        "8821",
        source_type="tool",
        source_ref="order:8821",
        task_id=task.id,
    )
    cs.finish_task(db, task, status="done", reason="查询完成")
    assert task.status == "done"
    assert task.pending_question == {}
    assert task.status_reason == "查询完成"
    state = cs.load_state(db, "S-finish")
    assert state.tasks == []
    facts = cs.load_state(db, "S-finish", include_finished=True).facts
    assert [(fact.key, fact.value) for fact in facts] == [("order.order_no", "8821")]


def test_serialize_task_exposes_new_state_fields(db):
    task = cs.create_task(db, "S-serialize", "order_query", goal="查订单")
    cs.bind_slot(task, slot="order_no", value="8821", quote="订单 8821", source="customer")
    cs.set_pending_question(db, task, type="confirm_detail", slot="order_no", cursor=0)
    data = cs.serialize_task(task)
    assert data["pending_question"] == {
        "type": "confirm_detail",
        "slot": "order_no",
        "asked_count": 1,
        "cursor": 0,
    }
    assert data["slot_evidence"]["order_no"]["source"] == "customer"
    assert data["slots"] == {"order_no": "8821"}


def test_unknown_audit_event_type_rejected(db):
    with pytest.raises(ValueError, match="未知审计事件"):
        cs.record_event(db, session_id="S-e", type="planner_decision")


def test_unique_index_prevents_duplicate_fact_rows(db):
    from sqlalchemy.exc import IntegrityError

    cs.upsert_fact(
        db, "S-uniq", "order.status", "已支付", source_type="tool", source_ref="r1"
    )
    db.add(
        ConversationFact(
            session_id="S-uniq",
            key="order.status",
            value="已取消",
            source_type="tool",
            source_ref="r2",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
