from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.models import Ticket, TicketSupplement
from app.services.rules import quote_refund
from app.services.tickets import (
    assign_unassigned_tickets,
    create_ticket,
    ticket_no_for,
    transition_ticket,
)

pytestmark = pytest.mark.key


def _make_ticket(db, seeded, *, status="new", order=None, rule=None):
    order = order or seeded.order_full
    rule = rule or seeded.zoo_rule
    quote = quote_refund(order, rule)
    return create_ticket(
        db,
        order,
        rule,
        quote,
        "明天去不了了，能退吗",
        "退款：订单 8821，原因 临时去不了",
        "change_of_plan",
        session_id="S-test-1",
        summary="顾客因临时去不了申请退款；规则可退 ¥128.00；无需材料。",
        key_facts=[],
        status=status,
    )


def test_create_ticket_assigns_online_agent_without_status_change(db, seeded):
    ticket = _make_ticket(db, seeded)
    db.commit()
    assert ticket.ticket_no == ticket_no_for(ticket.id)
    assert ticket.ticket_no.startswith("T-")
    # 分配只设置 assignee，工单保持 new（任务 2.3a）
    assert ticket.status == "new"
    assert ticket.assignee_id == seeded.agent.id
    assert ticket.requested_amount is None
    assert ticket.refundable_amount == 128.0
    assert ticket.open_order_id == seeded.order_full.id
    assert [event.action for event in ticket.events] == ["create", "assign"]
    assert ticket.events[1].actor_role == "system"
    assert ticket.events[1].before == "new"
    assert ticket.events[1].after == "new"

    # 客服打开后才进入 in_review
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()
    assert ticket.status == "in_review"


def test_ticket_no_uses_autoincrement_id(db, seeded):
    t1 = _make_ticket(db, seeded)
    t2 = _make_ticket(db, seeded, order=seeded.order_fee, rule=seeded.museum_rule)
    db.commit()
    assert t1.ticket_no == f"T-{1042 + t1.id}"
    assert t2.ticket_no == f"T-{1042 + t2.id}"
    assert t1.ticket_no != t2.ticket_no


def test_same_order_dedup_writes_supplement(db, seeded):
    t1 = _make_ticket(db, seeded)
    db.commit()

    again = _make_ticket(db, seeded)
    db.commit()
    # 同一订单已有未结工单：不新建，追加信息写入独立补充条目（任务 2.3b）
    assert again.id == t1.id
    assert db.query(Ticket).count() == 1
    supplements = (
        db.query(TicketSupplement).filter(TicketSupplement.ticket_id == t1.id).all()
    )
    assert len(supplements) == 1
    assert supplements[0].source == "customer"
    assert supplements[0].session_id == "S-test-1"
    assert supplements[0].content == "明天去不了了，能退吗"
    assert supplements[0].supplement_no.startswith("SUP-")
    assert supplements[0].created_at is not None


def test_closed_ticket_allows_new_ticket_for_same_order(db, seeded):
    t1 = _make_ticket(db, seeded)
    transition_ticket(
        db, t1, "close", seeded.agent, close_reason="customer_withdrew", note="顾客撤回"
    )
    db.commit()
    assert t1.status == "closed"

    t2 = _make_ticket(db, seeded)
    db.commit()
    assert t2.id != t1.id


def test_approve_then_execute_writes_audit(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()

    transition_ticket(db, ticket, "approve", seeded.agent, note="双检通过", rule_confirmed=True)
    assert ticket.status == "refund_pending"
    assert ticket.decision == "refund"
    assert ticket.refund_amount == 128.0

    transition_ticket(db, ticket, "execute", seeded.agent)
    db.commit()
    assert ticket.status == "refunded"
    assert ticket.open_order_id is None
    assert ticket.execution_status == "executed"
    assert ticket.execution_ref == f"SIM-{ticket.ticket_no}"
    assert ticket.executed_by_id == seeded.agent.id
    assert [event.action for event in ticket.events] == [
        "create",
        "assign",
        "open",
        "approve",
        "execute",
    ]


def test_blocked_facts_prevent_approval(db, seeded):
    bad_facts = [
        {
            "text": "订单 9999，实付 ¥128.00",
            "source_type": "order",
            "source_ref": "order_no,paid_amount",
            "quote": "9999",
        }
    ]
    ticket = _make_ticket(db, seeded)
    ticket.key_facts = list(bad_facts)
    from app.services.tickets import bind_key_facts

    bind_key_facts(
        ticket,
        customer_request=ticket.customer_request,
        order=seeded.order_full,
        rule=seeded.zoo_rule,
        quote=quote_refund(seeded.order_full, seeded.zoo_rule),
    )
    db.commit()
    assert ticket.blocked is True
    assert ticket.blocked_reasons
    assert ticket.key_facts[0]["supported"] is False

    transition_ticket(db, ticket, "open", seeded.agent)
    # 批准门禁（任务 2.6）：blocked 时服务端拒绝批准
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "approve", seeded.agent)
    assert exc.value.status_code == 409


def test_valid_facts_are_bound_and_not_blocked(db, seeded):
    facts = [
        {
            "text": "顾客诉求：退款：订单 8821，原因 临时去不了",
            "source_type": "conversation",
            "source_ref": "customer_message",
            "quote": "明天去不了了，能退吗",
        },
        {
            "text": "订单 8821，实付 ¥128.00",
            "source_type": "order",
            "source_ref": "order_no,paid_amount",
            "quote": "8821",
        },
    ]
    ticket = _make_ticket(db, seeded)
    ticket.key_facts = facts
    from app.services.tickets import bind_key_facts

    bind_key_facts(
        ticket,
        customer_request=ticket.customer_request,
        order=seeded.order_full,
        rule=seeded.zoo_rule,
        quote=quote_refund(seeded.order_full, seeded.zoo_rule),
    )
    db.commit()
    assert ticket.blocked is False
    assert ticket.blocked_reasons == []
    assert all(fact["supported"] for fact in ticket.key_facts)


def test_escalated_ticket_requires_supervisor(db, seeded):
    quote = quote_refund(seeded.order_fee, seeded.museum_rule)
    ticket = create_ticket(
        db,
        seeded.order_fee,
        seeded.museum_rule,
        quote,
        "手续费太高了",
        "退款：订单 8790",
        "change_of_plan",
        status="escalated",
    )
    db.commit()
    assert ticket.assignee_id is None

    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "approve", seeded.agent)
    assert exc.value.status_code == 403

    transition_ticket(db, ticket, "approve", seeded.supervisor, note="主管复核", rule_confirmed=True)
    db.commit()
    assert ticket.status == "refund_pending"
    assert ticket.approved_by_id == seeded.supervisor.id


def test_invalid_transition_rejected(db, seeded):
    ticket = _make_ticket(db, seeded)
    db.commit()
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "execute", seeded.agent)
    assert exc.value.status_code == 409


def test_unknown_action_rejected(db, seeded):
    ticket = _make_ticket(db, seeded)
    db.commit()
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "teleport", seeded.agent)
    assert exc.value.status_code == 400


def test_system_can_request_and_receive_evidence(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()

    transition_ticket(db, ticket, "request_evidence", None)
    assert ticket.status == "evidence_needed"
    assert ticket.evidence_status == "requested"

    transition_ticket(db, ticket, "evidence_provided", None)
    db.commit()
    assert ticket.status == "in_review"
    assert ticket.evidence_status == "provided"
    assert [event.actor_role for event in ticket.events][-2:] == ["system", "system"]


def test_close_records_validated_reason(db, seeded):
    ticket = _make_ticket(db, seeded)
    db.commit()
    with pytest.raises(HTTPException) as refunded_error:
        transition_ticket(
            db,
            ticket,
            "close",
            seeded.agent,
            close_reason="refunded",
        )
    assert refunded_error.value.status_code == 400
    assert ticket.status == "new"

    transition_ticket(
        db, ticket, "close", seeded.agent, note="顾客自行取消", close_reason="customer_withdrew"
    )
    db.commit()
    assert ticket.status == "closed"
    assert ticket.close_reason == "customer_withdrew"
    assert ticket.closed_by_id == seeded.agent.id

    # 枚举外的原因被拒绝（任务 2.8）
    other = _make_ticket(db, seeded)
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, other, "close", seeded.agent, close_reason="customer_cancel")
    assert exc.value.status_code == 400


def test_unknown_evidence_status_rejected_at_creation(db, seeded):
    with pytest.raises(HTTPException) as exc:
        create_ticket(
            db,
            seeded.order_full,
            seeded.zoo_rule,
            quote_refund(seeded.order_full, seeded.zoo_rule),
            "想退票",
            "退款：订单 8821",
            "change_of_plan",
            evidence_status="half_provided",
        )
    assert exc.value.status_code == 400


def test_approve_requires_rule_confirmation(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()

    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "approve", seeded.agent, note="没勾核对")
    assert exc.value.status_code == 400
    assert "rule_confirmed" in exc.value.detail

    transition_ticket(
        db, ticket, "approve", seeded.agent, note="核对过了", rule_confirmed=True
    )
    assert ticket.status == "refund_pending"


def test_refund_amount_must_match_rule_amount_for_approve_and_execute(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()

    with pytest.raises(HTTPException) as approve_error:
        transition_ticket(
            db,
            ticket,
            "approve",
            seeded.agent,
            refund_amount=999999,
            rule_confirmed=True,
        )
    assert approve_error.value.status_code == 400
    assert ticket.status == "in_review"

    transition_ticket(
        db,
        ticket,
        "approve",
        seeded.agent,
        refund_amount=128,
        rule_confirmed=True,
    )
    db.commit()
    assert ticket.refund_amount == 128

    with pytest.raises(HTTPException) as execute_error:
        transition_ticket(
            db,
            ticket,
            "execute",
            seeded.agent,
            refund_amount=999999,
        )
    assert execute_error.value.status_code == 400
    assert ticket.status == "refund_pending"

    transition_ticket(
        db,
        ticket,
        "execute",
        seeded.agent,
        refund_amount=128,
    )
    db.commit()
    assert ticket.status == "refunded"
    assert ticket.execution_status == "executed"


def test_open_requires_core_fields(db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
        summary="",
    )
    db.commit()
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "open", seeded.agent)
    assert exc.value.status_code == 409
    assert "必备字段" in exc.value.detail


def test_close_attaches_execution_ref(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    transition_ticket(db, ticket, "approve", seeded.agent, rule_confirmed=True)
    transition_ticket(db, ticket, "execute", seeded.agent)
    transition_ticket(
        db, ticket, "close", seeded.agent, close_reason="refunded", note="已完成"
    )
    db.commit()
    assert "SIM-" in ticket.close_note
    assert "退款单号" in ticket.close_note


def test_close_duplicate_links_original_ticket(db, seeded):
    first = _make_ticket(db, seeded)
    db.commit()
    transition_ticket(
        db, first, "close", seeded.agent, close_reason="customer_withdrew"
    )
    db.commit()

    # 同订单再建一张并按「重复」关闭：应自动关联原工单号
    second = _make_ticket(db, seeded)
    db.commit()
    transition_ticket(db, second, "close", seeded.agent, close_reason="duplicate")
    db.commit()
    assert second.close_reason == "duplicate"
    assert f"关联原工单：{first.ticket_no}" in second.close_note


def test_assign_sweep_when_agent_comes_online(db, seeded):
    # 无人值班：没有在线客服，工单留在队列
    seeded.agent.status = "busy"
    ticket = _make_ticket(db, seeded)
    db.commit()
    assert ticket.assignee_id is None
    assert ticket.status == "new"

    # 有人上线：按创建时间从旧到新补分配，状态仍保持 new
    seeded.agent.status = "online"
    db.flush()  # autoflush=False：先落库在线状态，扫库才能看到
    assigned = assign_unassigned_tickets(db)
    db.commit()
    assert assigned == 1
    assert ticket.assignee_id == seeded.agent.id
    assert ticket.status == "new"
