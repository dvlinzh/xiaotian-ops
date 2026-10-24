from __future__ import annotations

from dataclasses import asdict

from sqlalchemy.orm import Session

from ...services.rules import quote_refund
from ..state import ChatState
from ..tools import get_order, get_refund_rule


def lookup_node(state: ChatState, db: Session) -> ChatState:
    if state.get("blocked") or state.get("screening_stop"):
        return state
    if state.get("mode") == "awaiting_evidence":
        return state
    if state.get("intent") != "refund":
        return state
    session_state = state.get("session_state") or {}
    slots = session_state.get("slots") or {}
    missing = [key for key in ("phone", "order_no") if not slots.get(key)]
    if missing:
        state["missing"] = missing
        return state
    order = get_order(db, slots.get("order_no"), slots.get("phone"))
    if order is None:
        state["lookup_error"] = "not_found"
        return state
    state["order_id"] = order.id
    rule = get_refund_rule(db, order.product_id)
    if rule is None:
        state["lookup_error"] = "no_rule"
        return state
    quote = quote_refund(order, rule)
    state["rule_id"] = rule.id
    state["quote"] = asdict(quote)
    return state
