"""A4 退款场景卡：包装现有订单/规则查询与三项核验，行为与改造前一致。"""

from __future__ import annotations

from dataclasses import asdict

from ...models import Order, RefundRule
from ...services.rules import RefundQuote, quote_refund
from ...services.tickets import verify_snapshot
from ...agent.tools import get_order, get_refund_rule
from .. import persona
from .base import ScenarioCard, ScenarioTurn


def lookup(turn: ScenarioTurn) -> None:
    state = turn.state
    slots = turn.slots
    order_no = slots.get("order_no")
    current_phone = state.get("phone")
    order_entry = next(
        (
            item
            for item in (slots.get("orders") or [])
            if item.get("order_no") == order_no
        ),
        None,
    )
    lookup_phone = current_phone or slots.get("phone") or (order_entry or {}).get("phone")
    if not order_no:
        # 订单号能定位准确订单；只给手机号时仍补问订单号（手机号列表能力后续再做）。
        state["missing"] = (
            ["order_no"] if (current_phone or slots.get("phone")) else ["phone", "order_no"]
        )
        return
    if not lookup_phone:
        state["missing"] = ["phone"]
        return
    order = get_order(turn.db, order_no, lookup_phone)
    if order is None:
        state["lookup_error"] = "not_found"
        return
    state["order_id"] = order.id
    rule = get_refund_rule(turn.db, order.product_id)
    if rule is None:
        state["lookup_error"] = "no_rule"
        return
    quote = quote_refund(order, rule)
    state["rule_id"] = rule.id
    state["quote"] = asdict(quote)


def verify(turn: ScenarioTurn) -> None:
    state = turn.state
    if not state.get("quote"):
        return
    order = turn.db.get(Order, state["order_id"])
    rule = turn.db.get(RefundRule, state["rule_id"])
    quote = RefundQuote(**state["quote"])
    verification = verify_snapshot(
        order,
        rule,
        quote,
        order_id=state.get("order_id"),
        refundable_amount=quote.refundable_amount,
        rule_version=quote.rule_version,
    )
    state["verification"] = verification
    if not (
        verification["order_match"]
        and verification["amount_match"]
        and verification["policy_version_match"]
    ):
        state["blocked"] = True
        notes = "；".join(verification.get("notes") or [])
        state["handoff_reason"] = f"三项核验不一致（{notes}）" if notes else "三项核验不一致"
        state["reply"] = persona.verification_blocked()
        state["mode"] = "done"


CARD = ScenarioCard(
    id="A4",
    name="退款",
    triggers=("退款", "退票", "退钱", "手续费"),
    required_slots=("phone", "order_no"),
    optional_slots=("reason", "evidence"),
    lookup=lookup,
    verify=verify,
    handoff_rules=("三项核验不一致", "查不到退款规则"),
)
