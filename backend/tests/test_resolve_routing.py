from __future__ import annotations

import app.agent.nodes.resolve.collect as collect_mod
import app.agent.nodes.resolve.confirm as confirm_mod
import app.agent.nodes.resolve.evidence as evidence_mod
import app.agent.nodes.resolve.handoff as handoff_mod
import app.agent.nodes.resolve.open as open_mod
import app.agent.nodes.resolve.quote as quote_mod
from app.agent.nodes.resolve import resolve_node


def _state(**overrides):
    state = {
        "session_id": "S-routing",
        "message": "你好",
        "history": [],
        "session_state": {},
    }
    state.update(overrides)
    return state


def _stub(monkeypatch, module, name):
    called = []

    def fake(ctx):
        called.append(name)
        return ctx.state

    monkeypatch.setattr(module, name, fake)
    return called


def test_routes_screening_handoff(monkeypatch):
    called = _stub(monkeypatch, handoff_mod, "handle_screening")
    resolve_node(_state(screening_handoff=True), None)
    assert called == ["handle_screening"]


def test_routes_pending_screening(monkeypatch):
    called = _stub(monkeypatch, handoff_mod, "handle_pending_screening")
    state = _state(session_state={"pending_screening_handoff": True})
    resolve_node(state, None)
    assert called == ["handle_pending_screening"]


def test_routes_screening_stop_returns_state():
    state = _state(screening_stop=True)
    assert resolve_node(state, None) is state


def test_routes_blocked_to_handoff(monkeypatch):
    called = _stub(monkeypatch, handoff_mod, "handle_blocked")
    resolve_node(_state(blocked=True, reply="核验不一致"), None)
    assert called == ["handle_blocked"]


def test_routes_awaiting_confirmation(monkeypatch):
    called = _stub(monkeypatch, confirm_mod, "handle_confirmation")
    resolve_node(_state(mode="awaiting_confirmation"), None)
    assert called == ["handle_confirmation"]


def test_routes_awaiting_evidence(monkeypatch):
    called = _stub(monkeypatch, evidence_mod, "handle_evidence")
    resolve_node(_state(mode="awaiting_evidence"), None)
    assert called == ["handle_evidence"]


def test_routes_human_request(monkeypatch):
    called = _stub(monkeypatch, handoff_mod, "handle_persona_human")
    resolve_node(_state(wants_human=True), None)
    assert called == ["handle_persona_human"]


def test_routes_complaint_to_handoff(monkeypatch):
    called = _stub(monkeypatch, handoff_mod, "handle_human_request")
    resolve_node(_state(intent="complaint"), None)
    assert called == ["handle_human_request"]


def test_routes_non_refund_to_open(monkeypatch):
    called = _stub(monkeypatch, open_mod, "handle_non_refund")
    resolve_node(_state(intent="other"), None)
    assert called == ["handle_non_refund"]


def test_routes_missing_to_collect(monkeypatch):
    called = _stub(monkeypatch, collect_mod, "handle_missing")
    resolve_node(_state(intent="refund", missing=["phone"]), None)
    assert called == ["handle_missing"]


def test_routes_not_found_to_collect(monkeypatch):
    called = _stub(monkeypatch, collect_mod, "handle_not_found")
    resolve_node(_state(intent="refund", lookup_error="not_found"), None)
    assert called == ["handle_not_found"]


def test_routes_no_rule_to_handoff(monkeypatch):
    called = _stub(monkeypatch, handoff_mod, "handle_no_rule")
    resolve_node(_state(intent="refund", lookup_error="no_rule"), None)
    assert called == ["handle_no_rule"]


def test_routes_quote_flow(monkeypatch):
    called = _stub(monkeypatch, quote_mod, "handle_quote")
    resolve_node(_state(intent="refund", quote={"eligible": True}), None)
    assert called == ["handle_quote"]


def test_confirmation_changed_slots_falls_through_to_quote(monkeypatch):
    def changed(ctx):
        ctx.state["mode"] = "collecting"
        return None

    monkeypatch.setattr(confirm_mod, "handle_confirmation", changed)
    called = _stub(monkeypatch, quote_mod, "handle_quote")
    resolve_node(_state(intent="refund", mode="awaiting_confirmation", phone="13800000000"), None)
    assert called == ["handle_quote"]
