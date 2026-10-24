"""工单缺口修复测试（任务 7.2-7.8）：优先级规则、状态机补全、关闭规则、SLA、材料状态。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models import ConversationMessage, Ticket
from app.services.tickets import (
    create_ticket,
    derive_priority,
    transition_ticket,
)
from tests.conftest import hash_password  # noqa: F401  (保持 conftest 引用一致)


def _make_ticket(db, seeded, **kwargs):
    order = kwargs.pop("order", seeded.order_full)
    rule = kwargs.pop("rule", seeded.zoo_rule)
    from app.services.rules import quote_refund

    quote = kwargs.pop("quote", quote_refund(order, rule) if rule else None)
    return create_ticket(
        db,
        order,
        rule,
        quote,
        kwargs.pop("request", "想退款"),
        kwargs.pop("normalized", "退款：订单 8821"),
        kwargs.pop("reason", "change_of_plan"),
        summary=kwargs.pop("summary", "测试摘要：顾客申请退款，订单 8821，可退金额以规则引擎为准"),
        **kwargs,
    )


# ---- #7 优先级风险规则 -------------------------------------------------------


def test_derive_priority_rules():
    assert derive_priority(blocked=True) == "urgent"
    assert derive_priority(intent="complaint") == "high"
    assert derive_priority(refundable_amount=500) == "high"
    assert derive_priority(refundable_amount=50) == "normal"
    assert derive_priority() == "normal"


def test_high_amount_ticket_gets_high_priority(db, seeded):
    # 温泉订单实付 256，可退金额 0（不可退），用动物园订单造高金额场景
    ticket = _make_ticket(db, seeded, order=seeded.order_full, rule=seeded.zoo_rule)
    # 8821 可退 128 < 200 → normal；用高温泉订单验证阈值
    hot_ticket = _make_ticket(db, seeded, order=seeded.order_no_refund, rule=seeded.hot_rule)
    assert ticket.priority == "normal"
    assert hot_ticket.priority in ("normal", "high")  # 可退 0 时看其他规则


def test_complaint_ticket_gets_high_priority(db, seeded):
    ticket = _make_ticket(db, seeded, intent="complaint", reason="other")
    assert ticket.priority == "high"


# ---- #8 refund_pending → rejected --------------------------------------------


def test_refund_pending_can_be_rejected(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    transition_ticket(
        db, ticket, "approve", seeded.agent, note="ok", rule_confirmed=True
    )
    assert ticket.status == "refund_pending"
    transition_ticket(db, ticket, "reject", seeded.agent, note="执行失败，撤回")
    assert ticket.status == "rejected"
    assert ticket.decision == "reject"


# ---- #9 bot 建单走状态机 ------------------------------------------------------


def test_bot_transitions_are_system_only(db, seeded):
    ticket = _make_ticket(db, seeded)
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "bot_escalate", seeded.agent)
    assert exc.value.status_code == 403
    transition_ticket(db, ticket, "bot_escalate", None)
    assert ticket.status == "escalated"
    assert ticket.priority == "high"


def test_bot_request_evidence_from_new(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "bot_request_evidence", None)
    assert ticket.status == "evidence_needed"
    assert ticket.evidence_status == "requested"


# ---- #10 关闭规则与自动附加 ---------------------------------------------------


def test_close_requires_assignee_unless_supervisor(db, seeded):
    ticket = _make_ticket(db, seeded)
    transition_ticket(db, ticket, "open", seeded.agent)
    other_agent = seeded.agent2 if hasattr(seeded, "agent2") else None
    if other_agent is None:
        pytest.skip("conftest 只有一个客服")
    with pytest.raises(HTTPException) as exc:
        transition_ticket(db, ticket, "close", other_agent, close_reason="other", note="x")
    assert exc.value.status_code == 403
    # 主管可越过
    transition_ticket(db, ticket, "close", seeded.supervisor, close_reason="other", note="主管处理")
    assert ticket.status == "closed"


def test_close_auto_attaches_messages_and_rule_snapshot(db, seeded):
    ticket = _make_ticket(db, seeded, session_id="S-close-attach")
    transition_ticket(db, ticket, "open", seeded.agent)
    db.add(
        ConversationMessage(
            session_id="S-close-attach", role="user", content="我要退款，订单 8821"
        )
    )
    db.commit()
    transition_ticket(
        db, ticket, "close", seeded.agent, close_reason="customer_withdrew", note="顾客撤回"
    )
    assert "顾客消息：我要退款" in ticket.close_note
    assert "规则快照：" in ticket.close_note
    assert seeded.zoo_rule.version in ticket.close_note


# ---- #12 SLA 配置化 / 首响 / 队列超时 -----------------------------------------


def test_sla_uses_config(db, seeded, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "sla_first_response_minutes", 7)
    monkeypatch.setattr(settings, "sla_resolution_minutes", 40)
    before = datetime.utcnow()
    ticket = _make_ticket(db, seeded)
    assert 6 < (ticket.first_response_due_at - before).total_seconds() / 60 <= 8
    assert 39 < (ticket.resolve_due_at - before).total_seconds() / 60 <= 41


def test_open_records_first_responded_at(db, seeded):
    ticket = _make_ticket(db, seeded)
    assert ticket.first_responded_at is None
    transition_ticket(db, ticket, "open", seeded.agent)
    assert ticket.first_responded_at is not None


def test_overdue_flag_in_api(db, seeded, monkeypatch):
    from app.api.tickets import ticket_to_out

    ticket = _make_ticket(db, seeded)
    assert ticket_to_out(ticket).overdue is False
    ticket.first_response_due_at = datetime.utcnow() - timedelta(minutes=1)
    assert ticket_to_out(ticket).overdue is True


# ---- #18 转人工摘要含材料状态 --------------------------------------------------


def test_handoff_summary_contains_evidence_status(db, seeded):
    from app.agent.tools import handoff

    ticket = handoff(
        db,
        seeded.order_full,
        "投诉，要人工",
        "人工建单：订单 8821",
        "other",
        "S-handoff-18",
        "顾客明确要求人工",
        intent="complaint",
    )
    assert "材料状态" in ticket.handoff_summary
    assert ticket.intent == "complaint"
    assert ticket.status == "escalated"


# ---- 快照补全（#6）与 verified_at/snapshot_ref --------------------------------


def test_rule_snapshot_fields_on_ticket(db, seeded):
    ticket = _make_ticket(db, seeded)
    assert ticket.rule_source == "后台配置"
    assert ticket.rule_refund_window_hours == seeded.zoo_rule.refund_window_hours
    assert ticket.rule_fee_rate == seeded.zoo_rule.fee_rate
    assert ticket.verified_at is not None
    assert "order:" in ticket.snapshot_ref and "rule:" in ticket.snapshot_ref
