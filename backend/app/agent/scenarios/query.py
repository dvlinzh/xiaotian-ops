"""A1/A2 查单场景卡：查订单状态与退款进度，缺数据时先收集再转下一步。"""

from __future__ import annotations

from ...models import Ticket
from ...agent.tools import get_order
from .. import persona
from . import questions
from .base import ScenarioCard, ScenarioTurn, set_session

TICKET_STATUS_LABELS = {
    "new": "待受理",
    "in_review": "处理中",
    "evidence_needed": "待补材料",
    "approved": "已通过，等待退款",
    "refunded": "已退款",
    "escalated": "已转主管处理",
    "closed": "已关闭",
}


def lookup(turn: ScenarioTurn) -> None:
    state = turn.state
    slots = turn.slots
    order_no = slots.get("order_no")
    phone = state.get("phone") or slots.get("phone")
    if not order_no or not phone:
        missing = []
        if not phone:
            missing.append("phone")
        if not order_no:
            missing.append("order_no")
        state["missing"] = missing
        return
    order = get_order(turn.db, order_no, phone)
    if order is None:
        state["lookup_error"] = "not_found"
        return
    state["card_facts"] = {
        "order_id": order.id,
        "order_no": order.order_no,
        "status": order.status or "待出行",
        "travel_time": order.travel_time.strftime("%Y-%m-%d %H:%M")
        if order.travel_time
        else "",
        "product": order.product.name if order.product else "",
    }


def verify(turn: ScenarioTurn) -> None:
    facts = dict(turn.state.get("card_facts") or {})
    if not facts:
        return
    facts["order_match"] = bool(facts.get("order_no"))
    turn.state["card_facts"] = facts


def _missing_reply(state: dict) -> str:
    missing = state.get("missing") or []
    if "phone" in missing and "order_no" in missing:
        return "麻烦您把手机号和订单号发我一下，我帮您查查订单情况～"
    if "order_no" in missing:
        return "还需要订单号哦，您可以在「我的订单」里找到它。"
    return "还需要下单手机号哦，麻烦发我一下～"


def resolve(turn: ScenarioTurn) -> None:
    state = turn.state
    facts = state.get("card_facts") or {}
    if state.get("missing"):
        state["reply"] = _missing_reply(state)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        if turn.task is not None:
            questions.ask(
                turn.task,
                scenario=state.get("scenario") or "A1",
                slots=list(state["missing"]),
                missing=list(state["missing"]),
                question=state["reply"],
                answer_type="+".join(state["missing"]),
            )
        session = set_session(turn, "collecting")
        questions.sync_session(session, turn.task)
        return
    if state.get("lookup_error") == "not_found":
        state["reply"] = persona.render("invalid_order", turn.message)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        set_session(turn, "collecting")
        return
    if not facts:
        state["reply"] = "麻烦您把手机号和订单号发我一下，我帮您查查订单情况～"
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        set_session(turn, "collecting")
        return

    order_no = facts.get("order_no")
    if state.get("scenario") == "A2":
        ticket = (
            turn.db.query(Ticket)
            .filter(Ticket.order_id == facts.get("order_id"))
            .order_by(Ticket.id.desc())
            .first()
        )
        if ticket is None:
            reply = f"查到订单 {order_no}，目前状态：{facts.get('status')}；这笔订单还没有退款申请记录，您是想申请退款吗？"
        else:
            label = TICKET_STATUS_LABELS.get(ticket.status, "处理中")
            reply = f"查到订单 {order_no} 的退款申请，当前进展：{label}。有结果会及时同步给您～"
    else:
        reply = (
            f"查到订单 {order_no}，目前状态：{facts.get('status')}"
            + (f"，出行时间 {facts['travel_time']}" if facts.get("travel_time") else "")
            + "。您还需要我帮您看什么？"
        )
    state["reply"] = reply
    state["mode"] = "done"
    state["route"] = "deterministic"
    questions.clear(turn.task)
    session = set_session(turn, "done")
    questions.sync_session(session, turn.task)


CARD = ScenarioCard(
    id="A1",
    name="查订单",
    triggers=("查订单", "订单状态", "到哪了", "出票"),
    required_slots=("phone", "order_no"),
    optional_slots=(),
    lookup=lookup,
    verify=verify,
    resolve=resolve,
)

REFUND_STATUS_CARD = ScenarioCard(
    id="A2",
    name="退款进度",
    triggers=("退款到哪", "退款进度", "到账"),
    required_slots=("order_no",),
    optional_slots=("phone",),
    lookup=lookup,
    verify=verify,
    resolve=resolve,
)
