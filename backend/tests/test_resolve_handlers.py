from __future__ import annotations

from app.agent.nodes.resolve import collect, confirm, evidence, handoff, quote
from app.agent.nodes.resolve.context import ResolveContext


def _ctx(db, state, message="", *, session_state=None, slots=None):
    session_state = session_state or {}
    slots = slots if slots is not None else dict(session_state.get("slots") or {})
    return ResolveContext(
        db=db,
        state=state,
        session_state=session_state,
        slots=slots,
        message=message,
    )


def test_confirm_cancel_sets_done(db):
    state = {"session_id": "S-h", "message": "先不退", "mode": "awaiting_confirmation"}
    session_state = {"pending": {"order_no": "8821", "phone": "13800008821"}, "slots": {}}
    result = confirm.handle_confirmation(_ctx(db, state, "先不退", session_state=session_state))
    assert result["mode"] == "done"
    assert result["session_state"]["mode"] == "done"
    assert "先不申请退款" in result["reply"]


def test_confirm_new_order_falls_through_and_keeps_pending(db):
    state = {"session_id": "S-h", "message": "订单 9999", "order_no": "9999"}
    session_state = {
        "mode": "awaiting_confirmation",
        "pending": {"order_no": "8821", "phone": "13800008821"},
        "slots": {},
    }
    result = confirm.handle_confirmation(_ctx(db, state, "订单 9999", session_state=session_state))
    assert result is None
    assert session_state["mode"] == "collecting"
    # 确认前追加订单：已报价订单保留，交给 quote 合并成多订单。
    assert session_state["pending"]["order_no"] == "8821"


def test_collect_missing_phone(db):
    state = {"session_id": "S-h", "missing": ["phone"]}
    result = collect.handle_missing(_ctx(db, state))
    assert result["mode"] == "collecting"
    assert "还需要手机号" in result["reply"]


def test_handoff_human_without_order_asks_for_contact(db):
    state = {"session_id": "S-h", "wants_human": True}
    result = handoff.handle_human_request(_ctx(db, state, "我要人工"))
    assert result["mode"] == "collecting"
    assert result.get("handoff") is not True
    assert "手机号和订单号" in result["reply"]


def test_persona_human_without_order_does_not_announce_transfer(db):
    state = {"session_id": "S-h", "wants_human": True}
    result = handoff.handle_persona_human(_ctx(db, state, "转人工"))
    assert result["mode"] == "collecting"
    assert result.get("handoff") is not True
    assert "转给领导" not in result["reply"]
    assert "帮您转接" not in result["reply"]
    assert "已转人工" not in result["reply"]


def test_evidence_missing_ticket_resets_collecting(db):
    state = {"session_id": "S-h", "mode": "awaiting_evidence"}
    session_state = {"mode": "awaiting_evidence", "ticket_id": 999}
    result = evidence.handle_evidence(_ctx(db, state, "发了", session_state=session_state))
    assert result["mode"] == "collecting"
    assert "退款申请信息已失效" in result["reply"]


def test_quote_without_quote_returns_unchanged(db):
    state = {"session_id": "S-h"}
    result = quote.handle_quote(_ctx(db, state))
    assert result is state
