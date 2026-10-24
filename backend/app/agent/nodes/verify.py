from __future__ import annotations

from sqlalchemy.orm import Session

from ...models import Order, RefundRule
from ...services.rules import RefundQuote
from ...services.tickets import verify_snapshot
from ..state import ChatState


def verify_node(state: ChatState, db: Session) -> ChatState:
    if state.get("blocked") or state.get("screening_stop") or not state.get("quote"):
        return state
    order = db.get(Order, state["order_id"])
    rule = db.get(RefundRule, state["rule_id"])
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
        state["reply"] = "这笔订单的核验信息对不上，我已经帮您转给领导人工确认，请稍等。"
        state["mode"] = "done"
    return state
