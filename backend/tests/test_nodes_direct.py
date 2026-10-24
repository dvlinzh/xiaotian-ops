from __future__ import annotations

from dataclasses import asdict

from app.agent.nodes.lookup import lookup_node
from app.agent.nodes.understand import understand_node
from app.agent.nodes.verify import verify_node
from app.services.rules import quote_refund


def test_understand_confirmation_mode_uses_keyword_fallback(db):
    state = {
        "session_id": "S-node",
        "message": "手机 13800008821，订单 8821",
        "history": [],
        "session_state": {"mode": "awaiting_confirmation", "slots": {}, "flow": "refund"},
    }

    def must_not_call(*args, **kwargs):
        raise AssertionError("确认阶段不应调用模型")

    result = understand_node(state, db, complete=must_not_call)
    assert result["phone"] == "13800008821"
    assert result["order_no"] == "8821"
    assert result["intent"] == "refund"


def test_lookup_reports_missing_slots(db):
    state = {
        "intent": "refund",
        "session_state": {"slots": {}},
    }
    result = lookup_node(state, db)
    assert result["missing"] == ["phone", "order_no"]


def test_lookup_reports_order_not_found(db):
    state = {
        "intent": "refund",
        "session_state": {"slots": {"phone": "13800000000", "order_no": "0000"}},
    }
    result = lookup_node(state, db)
    assert result["lookup_error"] == "not_found"


def test_verify_blocks_when_rule_snapshot_mismatches(db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    payload = asdict(quote)
    payload["rule_version"] = "v-before-change"
    state = {
        "order_id": seeded.order_full.id,
        "rule_id": seeded.zoo_rule.id,
        "quote": payload,
    }
    result = verify_node(state, db)
    assert result["blocked"] is True
    assert "三项核验不一致" in result["handoff_reason"]
