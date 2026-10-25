"""A5 改期场景卡：查改期规则与目标日期余位；缺数据或超规则时转人工，不编造。"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from ...models import Order, ProductAvailability, RescheduleRule
from ...agent.tools import get_order
from .. import persona
from ..actions import create_handoff_ticket
from . import questions
from .base import ScenarioCard, ScenarioTurn, attach_ticket, set_session

DATE_RE = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")


def _target_date(text: str) -> date | None:
    text = text or ""
    today = date.today()
    if "大后天" in text:
        return today + timedelta(days=3)
    if "后天" in text:
        return today + timedelta(days=2)
    if "明天" in text:
        return today + timedelta(days=1)
    for hint, weekday in (("周六", 5), ("周末", 5), ("周日", 6), ("星期天", 6)):
        if hint in text:
            days = (weekday - today.weekday()) % 7
            return today + timedelta(days=days or 7)
    match = DATE_RE.search(text)
    if match:
        try:
            return date(today.year, int(match.group(1)), int(match.group(2)))
        except ValueError:
            return None
    return None


def _target_text(turn: ScenarioTurn) -> str:
    slots = turn.slots
    if slots.get("date"):
        return str(slots["date"])
    updates = (turn.state.get("slot_updates") or {}).get("travel") or {}
    return str(updates.get("date") or "")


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
    facts = {
        "order_id": order.id,
        "order_no": order.order_no,
        "status": order.status or "待出行",
        "travel_time": order.travel_time.strftime("%Y-%m-%d %H:%M")
        if order.travel_time
        else "",
        "product": order.product.name if order.product else "",
    }
    rule = (
        turn.db.query(RescheduleRule)
        .filter(
            RescheduleRule.product_id == order.product_id,
            RescheduleRule.active.is_(True),
        )
        .order_by(RescheduleRule.created_at.desc())
        .first()
    )
    facts["reschedule_rule"] = (
        {
            "id": rule.id,
            "version": rule.version,
            "policy_text": rule.policy_text,
            "window_hours": rule.window_hours,
            "fee_rate": rule.fee_rate,
        }
        if rule is not None
        else None
    )
    if rule is None:
        state["lookup_error"] = "no_reschedule_rule"
    target = _target_text(turn)
    if target:
        facts["target_date"] = target
        target_date = _target_date(target)
        facts["target_date_iso"] = target_date.isoformat() if target_date else None
        if target_date is None:
            facts["target_date_unparsed"] = True
        else:
            availability = (
                turn.db.query(ProductAvailability)
                .filter(
                    ProductAvailability.product_id == order.product_id,
                    ProductAvailability.slot_date == target_date.isoformat(),
                )
                .first()
            )
            facts["remaining"] = availability.remaining if availability is not None else None
    state["card_facts"] = facts


def verify(turn: ScenarioTurn) -> None:
    facts = dict(turn.state.get("card_facts") or {})
    if not facts:
        return
    rule = facts.get("reschedule_rule")
    facts["rule_checked"] = rule is not None
    facts["availability_checked"] = facts.get("remaining") is not None
    facts["availability_ok"] = (facts.get("remaining") or 0) > 0
    if rule is not None and facts.get("travel_time"):
        order = turn.db.get(Order, facts.get("order_id"))
        if order is not None and order.travel_time:
            deadline = order.travel_time - timedelta(hours=int(rule["window_hours"]))
            facts["within_window"] = datetime.utcnow() <= deadline
    turn.state["card_facts"] = facts


def _missing_reply(state: dict) -> str:
    missing = state.get("missing") or []
    if "phone" in missing and "order_no" in missing:
        return "麻烦您把手机号和订单号发我一下，我帮您看看能不能改期～"
    if "order_no" in missing:
        return "还需要订单号哦，您可以在「我的订单」里找到它。"
    return "还需要下单手机号哦，麻烦发我一下～"


def _ask(
    turn: ScenarioTurn,
    slots: list[str],
    reply: str,
    answer_type: str,
) -> None:
    state = turn.state
    state["reply"] = reply
    state["mode"] = "collecting"
    state["route"] = "deterministic"
    if turn.task is not None:
        questions.ask(
            turn.task,
            scenario="A5",
            slots=slots,
            missing=slots,
            question=reply,
            answer_type=answer_type,
        )
    session = set_session(turn, "collecting")
    questions.sync_session(session, turn.task)


def _handoff(turn: ScenarioTurn, note: str, reply: str, *, mode: str = "done") -> None:
    state = turn.state
    order = turn.db.get(Order, (state.get("card_facts") or {}).get("order_id"))
    if order is not None:
        ticket = create_handoff_ticket(
            turn.db,
            order,
            turn.message,
            turn.message[:200],
            state.get("reason") or "other",
            state["session_id"],
            note,
            intent="other",
            task_id=state.get("task_id"),
        )
        attach_ticket(turn, ticket)
    state["handoff_reason"] = note
    state["reply"] = reply
    state["mode"] = mode
    state["route"] = "deterministic"
    questions.clear(turn.task)
    session = set_session(turn, mode)
    questions.sync_session(session, turn.task)


def resolve(turn: ScenarioTurn) -> None:
    state = turn.state
    facts = state.get("card_facts") or {}
    if state.get("missing"):
        _ask(turn, list(state["missing"]), _missing_reply(state), "+".join(state["missing"]))
        return
    if state.get("lookup_error") == "not_found":
        state["reply"] = persona.render("invalid_order", turn.message)
        state["mode"] = "collecting"
        state["route"] = "deterministic"
        set_session(turn, "collecting")
        return
    if not facts:
        _ask(
            turn,
            ["phone", "order_no"],
            "麻烦您把手机号和订单号发我一下，我帮您看看能不能改期～",
            "phone+order_no",
        )
        return

    rule = facts.get("reschedule_rule")
    if rule is None:
        _handoff(
            turn,
            "该产品查不到改期规则，转人工",
            "这个产品的改期规则我这边暂时查不到，我先帮您登记，稍后请供应商/领导帮您确认～",
        )
        return

    target = facts.get("target_date")
    if not target:
        _ask(
            turn,
            ["date"],
            f"查到订单 {facts.get('order_no')}。改期规则：{rule['policy_text']}"
            "您想改到哪天？告诉我日期，我帮您看看余位。",
            "date",
        )
        return
    if facts.get("target_date_unparsed"):
        _ask(
            turn,
            ["date"],
            "麻烦告诉我具体想改到哪天，比如「11 月 2 日」或「下周六」。",
            "date",
        )
        return
    if facts.get("remaining") is None:
        _handoff(
            turn,
            "目标日期余位查不到，需人工确认",
            "目标日期的余位我这边查不到，我先帮您登记，稍后请供应商/领导帮您确认～",
        )
        return
    if not facts.get("within_window", True):
        _handoff(
            turn,
            f"按改期规则（{rule['version']}）已超过自助改期时限",
            f"按这个产品的改期规则，现在已经不能直接改期了；我先帮您登记，稍后请供应商/领导帮您看能不能通融～",
        )
        return
    if not facts.get("availability_ok"):
        _ask(
            turn,
            ["date"],
            f"{facts.get('target_date')} 这天暂时没有余位了，您方便换个日期吗？我帮您再查查。",
            "date",
        )
        return

    state["reply"] = (
        f"查到订单 {facts.get('order_no')}。改期规则：{rule['policy_text']}"
        f"{facts.get('target_date')} 还有余位，您可以在「我的订单」里提交改期，"
        "也可以告诉我，我帮您登记后由供应商/领导确认～"
    )
    state["mode"] = "done"
    state["route"] = "deterministic"
    questions.clear(turn.task)
    session = set_session(turn, "done")
    questions.sync_session(session, turn.task)


CARD = ScenarioCard(
    id="A5",
    name="改期",
    triggers=("改期", "改到", "换一天", "改签"),
    required_slots=("phone", "order_no"),
    optional_slots=("date",),
    lookup=lookup,
    verify=verify,
    resolve=resolve,
    handoff_rules=(
        "查不到改期规则",
        "查不到目标日期余位",
        "超过改期时限需人工判断",
    ),
)
