"""换票引导 E2E（OpenSpec refund-repurchase-guidance）。

改期 = 退旧票 + 买新票；不存在改期工单/改期费。
用 ``run_chat`` + fake complete（think/respond）驱动真实图与 toolbox：
- 说明退旧买新、旧票退款报价 + 新票可售（check_availability/get_product）
- 顾客选择先退 / 只退 / 只买 / 先买新 / 不改
- 部分票整单说明、发火安抚 + handoff
- 不建改期单、不写 reschedule.* 对客事实、不编余位、不对客报改期费

fake 的 think 输出复用 ``tests.test_core_nodes._think``，与 core 测试同一契约。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.agent.graph import run_chat
from app.models import ConversationFact, ConversationTask, Order, PlatformRule, Ticket
from tests.test_core_nodes import _think, _understanding

pytestmark = pytest.mark.key

SAFE_PASS = '{"category": "pass", "confidence": 0.9, "reason": "正常咨询"}'
ROUTE_SLOW = (
    '{"route": "slow", "confidence": 0.95, "reason": "需要读后台处理换票咨询", '
    '"risk_flags": ["order", "refund", "reschedule"], "doc_query": ""}'
)

TARGET_DATE = (datetime.now() + timedelta(days=5)).date().isoformat()
NO_STOCK_DATE = (datetime.now() + timedelta(days=30)).date().isoformat()


# --- fake complete：按 node_id 出队 ---


class FakeModel:
    def __init__(self, *, safety=(SAFE_PASS,), route=(ROUTE_SLOW,), think=(), respond=()):
        self.queues = {
            "safety": list(safety),
            "route": list(route),
            "think": list(think),
            "respond": list(respond),
        }
        self.calls: list[str | None] = []

    def __call__(self, db, messages, node_id=None, **kwargs):
        del db, messages, kwargs
        self.calls.append(node_id)
        queue = self.queues.get(node_id) or []
        if not queue:
            raise AssertionError(
                f"fake 没有为节点 {node_id} 准备输出；调用顺序 {self.calls}"
            )
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _fake(*, think=(), respond=(), safety=(SAFE_PASS,), route=(ROUTE_SLOW,)) -> FakeModel:
    return FakeModel(safety=safety, route=route, think=think, respond=respond)


# --- think 输出构造（换票引导视角） ---

CHANGE = _understanding(
    intent="apply_reschedule",
    caps=["refund_apply"],
    goal="换票（退旧买新）",
    reason="顾客想改日期/规格，需要退旧票再买新票",
)


def tool_think(
    tool: str,
    args: dict | None = None,
    *,
    understanding=None,
    slots=(),
    plan_steps=None,
    current: int = 0,
    task_updates=None,
):
    steps = list(plan_steps or [tool])
    return _think(
        "tool",
        understanding=understanding or CHANGE,
        slots=list(slots),
        plan={"steps": steps, "current": current},
        plan_step={"tool": tool, "args": dict(args or {})},
        task_updates=task_updates or {},
    )


def ask_think(
    ask_type: str,
    slot: str,
    hint: str = "",
    *,
    understanding=None,
    plan_steps=(),
):
    return _think(
        "ask",
        understanding=understanding or CHANGE,
        plan={"steps": list(plan_steps), "current": len(plan_steps)},
        ask_intent={"type": ask_type, "slot": slot, "question_hint": hint or None},
    )


def reply_think(
    order_no: str,
    fields,
    *,
    understanding=None,
    plan_steps=(),
):
    return _think(
        "reply",
        understanding=understanding or CHANGE,
        plan={"steps": list(plan_steps), "current": len(plan_steps)},
        reply_intent={"order_no": order_no, "fields": list(fields)},
    )


def handoff_think(reason: str = "unsupported_sop"):
    return _think(
        "handoff",
        understanding=_understanding(intent="apply_reschedule", caps=["refund_apply"], goal="换票"),
        handoff_reason=reason,
    )


# --- DB 辅助 ---


def latest_task(db, session_id: str) -> ConversationTask:
    task = (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.id.desc())
        .first()
    )
    assert task is not None
    return task


def facts_of(db, session_id: str) -> dict:
    return {
        fact.key: fact.value
        for fact in db.query(ConversationFact)
        .filter(ConversationFact.session_id == session_id)
        .all()
    }


def tickets_of(db, session_id: str) -> list[Ticket]:
    return (
        db.query(Ticket)
        .filter(Ticket.session_id == session_id)
        .order_by(Ticket.id.asc())
        .all()
    )


def tool_call_names(db, session_id: str) -> list[str]:
    from app.models import AgentEvent

    return [
        str((event.payload or {}).get("tool") or "")
        for event in db.query(AgentEvent)
        .filter(
            AgentEvent.session_id == session_id,
            AgentEvent.type == "tool_call",
        )
        .order_by(AgentEvent.id.asc())
        .all()
    ]


def event_payloads(db, session_id: str, event_type: str) -> list[dict]:
    from app.models import AgentEvent

    return [
        event.payload or {}
        for event in db.query(AgentEvent)
        .filter(
            AgentEvent.session_id == session_id,
            AgentEvent.type == event_type,
        )
        .order_by(AgentEvent.id.asc())
        .all()
    ]


def make_order(db, seeded, *, order_no: str, ticket_count: int = 1) -> Order:
    order = Order(
        order_no=order_no,
        product_id=seeded.zoo.id,
        customer_name="测试顾客",
        customer_phone="13000000077",
        travel_time=datetime.utcnow() + timedelta(days=3),
        paid_amount=128.0,
        ticket_count=ticket_count,
        status="待出行",
    )
    db.add(order)
    db.commit()
    return order


def assert_no_repurchase_ticket(db, session_id: str):
    """不建改期工单：工单只能是退款单，不能出现 intent=reschedule。"""
    tickets = tickets_of(db, session_id)
    assert all(ticket.intent == "refund" for ticket in tickets), [
        (ticket.ticket_no, ticket.intent) for ticket in tickets
    ]


def add_platform_rules(db) -> None:
    """补平台退款规则（生产 seed 有，测试库按需补），供 quote_refund 出到账/退回事实。"""
    db.add_all(
        [
            PlatformRule(
                topic="refund",
                key="refund_arrival_text",
                value="退款审核通过后 1-3 个工作日原路退回",
                version="v2026-09",
            ),
            PlatformRule(
                topic="refund",
                key="refund_destination_text",
                value="原支付渠道退回（微信、支付宝或银行卡）",
                version="v2026-09",
            ),
        ]
    )
    db.commit()


def change_explain_turn(db, seeded, session_id: str, order: Order, *, message: str):
    """第一轮：查旧票退款 + 新票可售/价格，回复说明退旧买新与可选顺序。"""
    if order.order_no not in message:
        message = f"订单 {order.order_no}，{message}"
    add_platform_rules(db)
    plan = ["get_order", "quote_refund", "get_product", "check_availability"]
    reply_text = (
        f"您想改到 {TARGET_DATE}：目前平台不能直接改期，需要退旧票再买新票。"
        "旧票可退 128.00 元、手续费 0 元、退款原路退回；"
        f"{TARGET_DATE} 还有 10 张余票，票价 80.00 元，可以在产品页购买。"
        "您可以选先买新再退旧（推荐）、先退旧再买新、只退旧、只买新或先不改，我按您的选择帮您办。"
    )
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=plan,
                current=0,
                task_updates={"change_target": TARGET_DATE},
            ),
            tool_think("quote_refund", plan_steps=plan, current=1),
            tool_think("get_product", plan_steps=plan, current=2),
            tool_think(
                "check_availability",
                {"product_id": seeded.zoo.id, "date": TARGET_DATE},
                plan_steps=plan,
                current=3,
            ),
            reply_think(
                order.order_no,
                [
                    "order.status",
                    "refund.can_refund",
                    "refund.refundable_amount",
                    "refund.fee_amount",
                    "refund.arrival_text",
                    "product.available",
                    "product.remaining",
                    "product.target_date",
                    "product.list_price",
                    "product.page_url",
                ],
                plan_steps=plan,
            ),
        ],
        respond=[reply_text],
    )
    result = run_chat(db, session_id, message, complete=fake)
    return result, reply_text


# --- C-01/C-02：改期请求 → 说明退旧买新，查两边信息，不建单 ---


def test_change_request_explains_refund_and_repurchase(db, seeded):
    order = seeded.order_full
    session_id = "S-change-explain"
    travel_before = order.travel_time
    result, reply_text = change_explain_turn(
        db,
        seeded,
        session_id,
        order,
        message=f"我明天去不了，能改到 {TARGET_DATE} 吗",
    )

    assert result["handoff"] is False, result["handoff_reason"]
    assert result["verify_result"]["passed"] is True
    assert result["reply"] == reply_text
    # 说明退旧买新，并给出可选顺序；不出现改期费报价。
    assert "退旧票" in result["reply"] and "买新票" in result["reply"]
    assert "先买新" in result["reply"] and "只退旧" in result["reply"]
    assert "12.80" not in result["reply"]

    assert tool_call_names(db, session_id) == [
        "get_order",
        "quote_refund",
        "get_product",
        "check_availability",
    ]
    facts = facts_of(db, session_id)
    assert facts["order.order_no"] == order.order_no
    assert facts["refund.can_refund"] is True
    assert facts["refund.refundable_amount"] == 128.0
    assert facts["refund.fee_amount"] == 0.0
    assert facts["product.available"] is True
    assert facts["product.remaining"] == 10
    assert facts["product.target_date"] == TARGET_DATE
    assert facts["product.list_price"] == 80.0
    assert str(facts["product.page_url"]) != ""
    # 不对客写改期事实。
    assert not [key for key in facts if key.startswith("reschedule.")]

    # 不建改期工单，也不建任何工单。
    assert tickets_of(db, session_id) == []
    assert_no_repurchase_ticket(db, session_id)
    task = latest_task(db, session_id)
    assert task.sop == "refund_apply"
    assert task.kind == "refund"
    assert task.slots["change_target"] == TARGET_DATE
    assert "change_choice" not in (task.slots or {})
    assert task.status == "done"
    # 不直接改订单。
    db.refresh(order)
    assert order.travel_time == travel_before


# --- C-07：只问改期费 → 没有单独改期费，只有退款规则 + 新票价格 ---


def test_change_fee_question_has_no_reschedule_fee(db, seeded):
    order = seeded.order_full
    session_id = "S-change-fee"
    plan = ["get_order", "quote_refund", "get_product"]
    reply_text = (
        "改期没有单独的手续费：旧票按退款规则处理（可退 128.00 元、手续费 0 元），"
        "新票按购买时的价格和库存算，当前票价 80.00 元，可以在产品页购买。"
    )
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=plan,
                current=0,
            ),
            tool_think("quote_refund", plan_steps=plan, current=1),
            tool_think("get_product", plan_steps=plan, current=2),
            reply_think(
                order.order_no,
                [
                    "refund.rule_text",
                    "refund.refundable_amount",
                    "refund.fee_amount",
                    "product.list_price",
                    "product.page_url",
                ],
                plan_steps=plan,
            ),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db, session_id, f"订单 {order.order_no} 改期费多少？", complete=fake
    )

    assert result["handoff"] is False
    assert result["verify_result"]["passed"] is True
    assert result["reply"] == reply_text
    assert "没有单独" in result["reply"]
    assert "12.80" not in result["reply"]
    # 不调用改期报价工具、不写改期事实。
    assert "quote_reschedule" not in tool_call_names(db, session_id)
    facts = facts_of(db, session_id)
    assert not [key for key in facts if key.startswith("reschedule.")]
    assert facts["product.list_price"] == 80.0


# --- C-11/退款确认：先退旧 → 风险提示 → 确认 → 建退款单 ---


def test_change_refund_first_then_confirm_creates_refund_ticket(db, seeded):
    order = seeded.order_full
    session_id = "S-change-refund-first"
    change_explain_turn(
        db, seeded, session_id, order, message=f"能改到 {TARGET_DATE} 吗"
    )

    risk_fake = _fake(
        think=[
            tool_think(
                "quote_refund",
                plan_steps=["quote_refund"],
                task_updates={"change_choice": "refund_first"},
            ),
            ask_think(
                "confirm_apply",
                "apply_confirm",
                "先退旧票的话，新票可能售罄或涨价；旧票可退 128.00 元、手续费 0 元、原路退回，确认提交退款吗？",
                plan_steps=["quote_refund"],
            ),
        ],
        respond=[
            "可以，我先提醒一下：旧票退了之后，新票可能卖完或涨价。"
            "旧票可退 128.00 元、手续费 0 元、退款原路退回；您确认的话我就帮您提交退款。"
        ],
    )
    second = run_chat(db, session_id, "先退旧再买新的", complete=risk_fake)

    assert second["think_decision"] == "ask"
    assert second["handoff"] is False
    task = latest_task(db, session_id)
    assert task.sop == "refund_apply"
    assert task.slots["change_choice"] == "refund_first"
    assert task.pending_question["type"] == "confirm_apply"
    assert "128.00" in second["reply"]
    assert "新票可能" in second["reply"]  # 风险提示
    assert tickets_of(db, session_id) == []

    create_fake = _fake(
        think=[
            tool_think(
                "create_refund_ticket",
                plan_steps=["create_refund_ticket"],
                task_updates={"confirmation": {"confirmed": True, "text": "确认退款"}},
            ),
            reply_think(
                order.order_no,
                [
                    "after_sales_ticket.kind_text",
                    "after_sales_ticket.status_text",
                    "refund.refundable_amount",
                ],
                plan_steps=["create_refund_ticket"],
            ),
        ],
        respond=["已经帮您提交旧票退款申请，工作人员会审核；审核通过后按原支付渠道退回。"],
    )
    third = run_chat(db, session_id, "确认退款", complete=create_fake)

    assert third["handoff"] is False, third["handoff_reason"]
    assert third["verify_result"]["passed"] is True
    tickets = tickets_of(db, session_id)
    assert len(tickets) == 1
    ticket = tickets[0]
    assert ticket.intent == "refund"
    assert ticket.status == "new"
    assert ticket.ticket_no not in third["reply"]  # 申请编号内部
    facts = facts_of(db, session_id)
    assert facts["after_sales_ticket.status_text"] == "待处理"
    assert not [key for key in facts if key.startswith("reschedule.")]
    # 退款任务仍是 refund_apply，不产生改期任务。
    assert latest_task(db, session_id).sop == "refund_apply"
    assert_no_repurchase_ticket(db, session_id)


# --- 只退旧：按退款规则办理，不以「没买新票」为由拒绝 ---


def test_change_refund_only_goes_through_refund_rules(db, seeded):
    order = seeded.order_full
    session_id = "S-change-refund-only"
    change_explain_turn(
        db, seeded, session_id, order, message=f"能改到 {TARGET_DATE} 吗"
    )

    quote_fake = _fake(
        think=[
            tool_think(
                "quote_refund",
                plan_steps=["quote_refund"],
                task_updates={"change_choice": "refund_only"},
            ),
            ask_think(
                "confirm_apply",
                "apply_confirm",
                "新票没买到也可以只退旧票：可退 128.00 元、手续费 0 元、原路退回，确认提交退款吗？",
                plan_steps=["quote_refund"],
            ),
        ],
        respond=[
            "新票没买到不影响旧票退款，按旧票退款规则处理：可退 128.00 元、"
            "手续费 0 元、退款原路退回。确认的话我帮您提交。"
        ],
    )
    second = run_chat(
        db, session_id, "新票没买到，但旧票我想退", complete=quote_fake
    )
    assert second["handoff"] is False
    task = latest_task(db, session_id)
    assert task.slots["change_choice"] == "refund_only"
    assert task.pending_question["type"] == "confirm_apply"

    create_fake = _fake(
        think=[
            tool_think(
                "create_refund_ticket",
                plan_steps=["create_refund_ticket"],
                task_updates={"confirmation": {"confirmed": True, "text": "确认退款"}},
            ),
            reply_think(
                order.order_no,
                ["after_sales_ticket.kind_text", "after_sales_ticket.status_text"],
                plan_steps=["create_refund_ticket"],
            ),
        ],
        respond=["已经帮您提交旧票退款申请，工作人员会审核处理。"],
    )
    third = run_chat(db, session_id, "确认退款", complete=create_fake)
    assert third["handoff"] is False
    assert len(tickets_of(db, session_id)) == 1
    assert facts_of(db, session_id)["after_sales_ticket.status_text"] == "待处理"


# --- 只买新：给新票信息，不提交退款 ---


def test_change_buy_only_does_not_submit_refund(db, seeded):
    order = seeded.order_full
    session_id = "S-change-buy-only"
    change_explain_turn(
        db, seeded, session_id, order, message=f"能改到 {TARGET_DATE} 吗"
    )
    calls_before = tool_call_names(db, session_id)

    reply_text = (
        f"好的，旧票不退。{TARGET_DATE} 还有 10 张余票，票价 80.00 元；"
        "您可以在产品页购买新票，需要的话我把链接发您。"
    )
    fake = _fake(
        think=[
            tool_think(
                "check_availability",
                {"product_id": seeded.zoo.id, "date": TARGET_DATE},
                plan_steps=["check_availability", "get_product"],
                current=0,
                task_updates={"change_choice": "buy_only"},
            ),
            tool_think(
                "get_product",
                plan_steps=["check_availability", "get_product"],
                current=1,
            ),
            reply_think(
                order.order_no,
                [
                    "product.available",
                    "product.remaining",
                    "product.target_date",
                    "product.list_price",
                    "product.page_url",
                ],
                plan_steps=["check_availability", "get_product"],
            ),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db, session_id, "旧票不退，我只买新的", complete=fake
    )

    assert result["handoff"] is False
    assert result["verify_result"]["passed"] is True
    calls = tool_call_names(db, session_id)
    assert calls == calls_before + ["check_availability", "get_product"]
    assert "create_refund_ticket" not in calls
    assert "cancel_refund_ticket" not in calls
    # 全程没有建退款单。
    assert tickets_of(db, session_id) == []
    facts = facts_of(db, session_id)
    assert "after_sales_ticket.ticket_no" not in facts
    assert facts["product.available"] is True
    assert facts["product.remaining"] == 10
    task = latest_task(db, session_id)
    assert task.slots["change_choice"] == "buy_only"


# --- 先买新：给链接并提示买到后再退，不默认提交 ---


def test_change_buy_new_first_does_not_auto_submit_refund(db, seeded):
    order = seeded.order_full
    session_id = "S-change-buy-first"
    change_explain_turn(
        db, seeded, session_id, order, message=f"能改到 {TARGET_DATE} 吗"
    )

    reply_text = (
        f"建议先买新票：{TARGET_DATE} 票价 80.00 元，您可以在产品页购买。"
        "买到新票后回来告诉我，我再按退款规则帮您提交旧票退款。"
    )
    fake = _fake(
        think=[
            tool_think(
                "check_availability",
                {"product_id": seeded.zoo.id, "date": TARGET_DATE},
                plan_steps=["check_availability", "get_product"],
                current=0,
                task_updates={"change_choice": "buy_new_first"},
            ),
            tool_think(
                "get_product",
                plan_steps=["check_availability", "get_product"],
                current=1,
            ),
            reply_think(
                order.order_no,
                [
                    "product.available",
                    "product.remaining",
                    "product.list_price",
                    "product.page_url",
                ],
                plan_steps=["check_availability", "get_product"],
            ),
        ],
        respond=[reply_text],
    )
    result = run_chat(db, session_id, "我先买新票，再退旧票", complete=fake)

    assert result["handoff"] is False
    assert result["verify_result"]["passed"] is True
    assert tickets_of(db, session_id) == []
    task = latest_task(db, session_id)
    assert task.slots["change_choice"] == "buy_new_first"
    assert task.pending_question == {}
    assert "产品页" in result["reply"]


# --- 部分票：整单说明 + handoff ---


def test_change_partial_tickets_hands_off(db, seeded):
    order = make_order(db, seeded, order_no="9401", ticket_count=2)
    session_id = "S-change-partial"
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=["get_order"],
            ),
            handoff_think("unsupported_sop"),
        ],
        respond=[
            "一个订单只能整单处理，不能只改其中一张票；我帮您把情况整理好，转人工同事帮您确认。"
        ],
    )
    result = run_chat(
        db,
        session_id,
        f"订单 {order.order_no}，这个订单有两张票，我只想改其中一张",
        complete=fake,
    )

    assert result["handoff"] is True
    assert result["handling_mode"] == "waiting_human"
    assert result["handoff_reason"] == "unsupported_sop"
    assert "整单" in result["reply"]
    facts = facts_of(db, session_id)
    assert facts["order.ticket_count"] == 2
    assert tickets_of(db, session_id) == []
    assert_no_repurchase_ticket(db, session_id)


# --- 发火：先安抚再 handoff，不硬顶 ---


def test_change_angry_customer_empathy_then_handoff(db, seeded):
    session_id = "S-change-angry"
    fake = _fake(
        think=[handoff_think("unsupported_sop")],
        respond=[
            "理解您着急，您的情况我已经记下来了，转人工同事帮您处理，不用您再重复一遍。"
        ],
    )
    result = run_chat(
        db, session_id, "你们就是不想给我改，我要投诉", complete=fake
    )

    assert result["handoff"] is True
    assert result["handling_mode"] == "waiting_human"
    assert "理解" in result["reply"]
    assert tool_call_names(db, session_id) == []
    assert tickets_of(db, session_id) == []
    assert event_payloads(db, session_id, "handoff")


# --- 新票无货：不编造余位 ---


def test_change_new_ticket_unavailable_does_not_fabricate(db, seeded):
    order = seeded.order_full
    session_id = "S-change-no-stock"
    plan = ["get_order", "quote_refund", "check_availability"]
    reply_text = (
        f"我这边暂时查不到 {NO_STOCK_DATE} 的可售信息，不确认有没有余票，"
        "您可以换一个日期再查；旧票退款规则不受影响：可退 128.00 元、手续费 0 元。"
    )
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=plan,
                current=0,
                task_updates={"change_target": NO_STOCK_DATE},
            ),
            tool_think("quote_refund", plan_steps=plan, current=1),
            tool_think(
                "check_availability",
                {"product_id": seeded.zoo.id, "date": NO_STOCK_DATE},
                plan_steps=plan,
                current=2,
            ),
            reply_think(
                order.order_no,
                [
                    "refund.can_refund",
                    "refund.refundable_amount",
                    "refund.fee_amount",
                    "product.available",
                    "product.data_missing",
                ],
                plan_steps=plan,
            ),
        ],
        respond=[reply_text],
    )
    result = run_chat(
        db,
        session_id,
        f"订单 {order.order_no}，能改到 {NO_STOCK_DATE} 吗",
        complete=fake,
    )

    assert result["handoff"] is False, result["handoff_reason"]
    assert result["verify_result"]["passed"] is True
    assert "check_availability" in tool_call_names(db, session_id)
    facts = facts_of(db, session_id)
    # 没有余位数据：只写 available=false + data_missing，不写余位数字、不编造可售。
    assert facts["product.available"] is False
    assert facts["product.data_missing"] is True
    assert "product.remaining" not in facts
    assert result["reply"] == reply_text
    assert tickets_of(db, session_id) == []


# --- 改期报价字段已内部化：fake reply 带 reschedule.* 会被 verify 打回 ---


def test_reschedule_fields_are_not_displayable(db, seeded):
    order = seeded.order_full
    session_id = "S-change-internal-fields"
    change_explain_turn(
        db, seeded, session_id, order, message=f"能改到 {TARGET_DATE} 吗"
    )

    fake = _fake(
        think=[
            # 故意引用已内部化的改期报价字段。
            reply_think(
                order.order_no,
                ["reschedule.fee_amount", "order.status"],
                plan_steps=[],
            ),
            handoff_think("unsupported_sop"),
        ],
        respond=["您的情况我整理好了，转人工同事帮您处理。"],
    )
    result = run_chat(db, session_id, "那到底要多少改期费", complete=fake)

    assert result["handoff"] is True
    assert result["handoff_reason"] == "unsupported_sop"
    verify_events = event_payloads(db, session_id, "verify")
    assert verify_events
    problems = verify_events[-1].get("problems") or []
    assert any(item.get("code") == "field_not_allowed" for item in problems), problems
    # 不产生改期事实。
    facts = facts_of(db, session_id)
    assert not [key for key in facts if key.startswith("reschedule.")]
