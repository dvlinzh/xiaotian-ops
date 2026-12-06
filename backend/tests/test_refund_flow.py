"""退款办理 E2E（OpenSpec refund-apply-capability）。

用 ``run_chat`` + fake complete（think/respond）驱动真实图、真实 toolbox 与落库：
退款申请（核验→报价→确认→建单）、未确认门禁、重复申请、不可退、材料上传后建单、
报价过期重新报价、取消（明确/含糊/已决策）。

fake 的 think 输出复用 ``tests.test_core_nodes._think``，与 core 测试保持同一份契约。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.agent.graph import run_chat
from app.config import settings as app_settings
from app.models import (
    ChatSession,
    ConversationFact,
    ConversationTask,
    Order,
    Product,
    RefundRule,
    Ticket,
)
from app.services import conversation_state as cs
from app.services import evidence as evidence_service
from app.services.tickets import transition_ticket
from tests.test_core_nodes import _think, _understanding

pytestmark = pytest.mark.key

SAFE_PASS = '{"category": "pass", "confidence": 0.9, "reason": "正常咨询"}'
ROUTE_SLOW = (
    '{"route": "slow", "confidence": 0.95, "reason": "需要读后台办理退款", '
    '"risk_flags": ["order", "refund"], "doc_query": ""}'
)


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


# --- think 输出构造（退款办理视角） ---


APPLY = _understanding(intent="apply_refund", caps=["refund_apply"], goal="申请退款")
CANCEL = _understanding(intent="cancel_refund", caps=["refund_apply"], goal="撤回退款申请")


def tool_think(
    tool: str,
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
        understanding=understanding or APPLY,
        slots=list(slots),
        plan={"steps": steps, "current": current},
        plan_step={"tool": tool, "args": {}},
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
        understanding=understanding or APPLY,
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
        understanding=understanding or APPLY,
        plan={"steps": list(plan_steps), "current": len(plan_steps)},
        reply_intent={"order_no": order_no, "fields": list(fields)},
    )


def handoff_think(reason: str = "unsupported_sop"):
    return _think(
        "handoff",
        understanding=_understanding(intent="unknown", caps=[], goal="转人工处理"),
        handoff_reason=reason,
    )


# --- DB 断言辅助 ---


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


def tickets_of(db, session_id: str | None = None) -> list[Ticket]:
    query = db.query(Ticket)
    if session_id is not None:
        query = query.filter(Ticket.session_id == session_id)
    return query.order_by(Ticket.id.asc()).all()


def ticket_for(db, order: Order) -> Ticket | None:
    return (
        db.query(Ticket)
        .filter(Ticket.order_id == order.id)
        .order_by(Ticket.id.desc())
        .first()
    )


def event_types(db, session_id: str) -> list[str]:
    from app.models import AgentEvent

    return [
        event.type
        for event in db.query(AgentEvent)
        .filter(AgentEvent.session_id == session_id)
        .order_by(AgentEvent.id.asc())
        .all()
    ]


# --- 退款申请流程辅助 ---


def quote_and_ask(db, session_id: str, order_no: str, *, message: str):
    """第一轮：get_order → quote_refund → confirm_apply 请顾客确认。"""
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order_no, "quote": order_no}],
                plan_steps=["get_order", "quote_refund"],
            ),
            tool_think(
                "quote_refund", plan_steps=["get_order", "quote_refund"], current=1
            ),
            ask_think(
                "confirm_apply",
                "apply_confirm",
                "可退金额与手续费已确认，确认申请退款吗？",
                plan_steps=["get_order", "quote_refund"],
            ),
        ],
        respond=["可退 128 元、手续费 0 元，退款原路退回；确认申请退款吗？"],
    )
    return run_chat(db, session_id, message, complete=fake)


def confirm_and_create(db, session_id: str, order_no: str, *, message="确认退款", suffix=""):
    """第二轮：顾客明确确认 → create_refund_ticket → 回申请编号。"""
    fake = _fake(
        think=[
            tool_think(
                "create_refund_ticket",
                plan_steps=["create_refund_ticket"],
                task_updates={"confirmation": {"confirmed": True, "text": "确认退款"}},
            ),
            reply_think(
                order_no,
                [
                    "after_sales_ticket.kind_text",
                    "after_sales_ticket.status_text",
                    "after_sales_ticket.updated_at",
                ],
                plan_steps=["create_refund_ticket"],
            ),
        ],
        respond=[f"已经帮您提交退款申请，工作人员会尽快处理，审核通过后按原支付渠道退回。{suffix}"],
    )
    return run_chat(db, session_id, message, complete=fake)


def apply_refund_success(db, seeded, *, session_id: str = "S-refund-e2e"):
    """跑通一次申请退款，返回 (order, ticket, task)。"""
    order = seeded.order_full
    quote_and_ask(db, session_id, order.order_no, message=f"订单 {order.order_no}，我要申请退款")
    result = confirm_and_create(db, session_id, order.order_no)
    ticket = ticket_for(db, order)
    assert result["handoff"] is False, result["handoff_reason"]
    assert ticket is not None
    return order, ticket, latest_task(db, session_id)


# --- 正常退款 ---


def test_refund_apply_creates_ticket_and_facts(db, seeded):
    order = seeded.order_full
    session_id = "S-refund-apply"

    first = quote_and_ask(
        db, session_id, order.order_no, message=f"订单 {order.order_no} 我要申请退款"
    )
    assert first["think_decision"] == "ask"
    assert first["handoff"] is False
    task = latest_task(db, session_id)
    assert task.sop == "refund_apply"
    assert task.kind == "refund"
    assert task.pending_question["type"] == "confirm_apply"
    assert task.pending_question["slot"] == "apply_confirm"
    assert task.confirmation == {}
    assert tickets_of(db, session_id) == []
    quote_facts = facts_of(db, session_id)
    assert quote_facts["refund.can_refund"] is True
    assert quote_facts["refund.refundable_amount"] == 128.0

    second = confirm_and_create(db, session_id, order.order_no)
    assert second["handoff"] is False
    assert second["verify_result"]["passed"] is True

    tickets = tickets_of(db, session_id)
    assert len(tickets) == 1
    ticket = tickets[0]
    assert ticket.intent == "refund"
    assert ticket.source == "chat"
    assert ticket.created_by == "bot"
    assert ticket.status == "new"
    assert ticket.refundable_amount == pytest.approx(128.0)
    assert ticket.task_id == task.id
    assert "已经帮您提交退款申请" in second["reply"]
    # 申请编号是内部信息，不对客展示。
    assert ticket.ticket_no not in second["reply"]

    db.refresh(task)
    assert task.confirmation["confirmed"] is True
    assert task.confirmation["text"] == "确认退款"
    assert task.confirmation["at"]
    assert task.pending_question == {}
    assert task.stage == "replying"
    assert task.status == "done"

    facts = facts_of(db, session_id)
    assert facts["after_sales_ticket.ticket_no"] == ticket.ticket_no
    assert facts["after_sales_ticket.kind_text"] == "退款申请"
    assert facts["after_sales_ticket.status_text"] == "待处理"
    assert facts["after_sales_ticket.updated_at"]
    # 确认只写任务本，不写事实本。
    assert not any(key.startswith("task.") or key == "confirmation" for key in facts)
    # 不执行资金：订单状态不变。
    db.refresh(order)
    assert order.status == "待出行"

    turn_run = second["turn_run"]
    assert [item["tool"] for item in turn_run["observations"]] == [
        "create_refund_ticket"
    ]
    assert turn_run["observations"][0]["ok"] is True


# --- 未确认：代码门禁拦住建单 ---


def test_refund_apply_without_confirmation_is_rejected(db, seeded):
    order = seeded.order_full
    session_id = "S-refund-unconfirmed"
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=["get_order", "quote_refund", "create_refund_ticket"],
            ),
            tool_think(
                "quote_refund",
                plan_steps=["get_order", "quote_refund", "create_refund_ticket"],
                current=1,
            ),
            # 顾客没确认就直接建单：代码应拦截为 invalid_think handoff。
            tool_think(
                "create_refund_ticket",
                plan_steps=["get_order", "quote_refund", "create_refund_ticket"],
                current=2,
            ),
        ],
        respond=["您的情况我整理好了，先帮您转人工同事跟进处理。"],
    )
    result = run_chat(
        db, session_id, f"订单 {order.order_no} 我要申请退款", complete=fake
    )

    assert result["handoff"] is True
    assert result["handoff_reason"] == "invalid_think"
    assert result["handling_mode"] == "waiting_human"
    assert tickets_of(db, session_id) == []
    task = latest_task(db, session_id)
    assert task.confirmation == {}
    assert task.status == "closed"
    facts = facts_of(db, session_id)
    assert "after_sales_ticket.ticket_no" not in facts
    assert "refund.can_refund" in facts  # 报价已查，但没建单


# --- 重复申请：返回已有工单 ---


def test_refund_apply_duplicate_returns_existing_ticket(db, seeded):
    order = seeded.order_full
    existing = Ticket(
        ticket_no="T-EXIST-8821",
        order_id=order.id,
        open_order_id=order.id,
        session_id="S-other",
        status="new",
        intent="refund",
        source="chat",
        created_by="bot",
        customer_request="之前已经申请过",
    )
    db.add(existing)
    db.commit()

    session_id = "S-refund-duplicate"
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=[
                    "get_order",
                    "quote_refund",
                    "create_refund_ticket",
                    "get_ticket_status",
                ],
            ),
            tool_think(
                "quote_refund",
                plan_steps=[
                    "get_order",
                    "quote_refund",
                    "create_refund_ticket",
                    "get_ticket_status",
                ],
                current=1,
            ),
            tool_think(
                "create_refund_ticket",
                plan_steps=[
                    "get_order",
                    "quote_refund",
                    "create_refund_ticket",
                    "get_ticket_status",
                ],
                current=2,
                task_updates={"confirmation": {"confirmed": True, "text": "确认退款"}},
            ),
            tool_think(
                "get_ticket_status",
                plan_steps=[
                    "get_order",
                    "quote_refund",
                    "create_refund_ticket",
                    "get_ticket_status",
                ],
                current=3,
            ),
            reply_think(
                order.order_no,
                [
                    "after_sales_ticket.kind_text",
                    "after_sales_ticket.status_text",
                    "after_sales_ticket.updated_at",
                ],
                plan_steps=[
                    "get_order",
                    "quote_refund",
                    "create_refund_ticket",
                    "get_ticket_status",
                ],
            ),
        ],
        respond=["这笔订单已经有一张退款申请，目前状态是待处理，不用重复提交。"],
    )
    result = run_chat(
        db, session_id, f"订单 {order.order_no} 我要申请退款", complete=fake
    )

    assert result["handoff"] is False, result["handoff_reason"]
    assert "待处理" in result["reply"]
    # 申请编号是内部信息，不对客展示。
    assert "T-EXIST-8821" not in result["reply"]
    all_tickets = tickets_of(db)
    assert len(all_tickets) == 1
    assert all_tickets[0].id == existing.id
    facts = facts_of(db, session_id)
    assert facts["after_sales_ticket.ticket_no"] == "T-EXIST-8821"  # 内部事实
    assert facts["after_sales_ticket.kind_text"] == "退款申请"
    assert facts["after_sales_ticket.status_text"] == "待处理"
    observations = result["turn_run"]["observations"]
    assert [item["tool"] for item in observations] == [
        "get_order",
        "quote_refund",
        "create_refund_ticket",
        "get_ticket_status",
    ]
    duplicate = observations[2]
    assert duplicate["ok"] is False
    assert duplicate["anomaly"] == "tool_error"  # duplicate_ticket 归入工具异常
    assert duplicate["summary"]["error"] == "duplicate_ticket"


# --- 不可退：只说明规则，不建单 ---


def test_refund_apply_ineligible_does_not_create_ticket(db, seeded):
    order = seeded.order_past
    session_id = "S-refund-ineligible"
    fake = _fake(
        think=[
            tool_think(
                "get_order",
                slots=[{"slot": "order_no", "value": order.order_no, "quote": order.order_no}],
                plan_steps=["get_order", "quote_refund"],
            ),
            tool_think(
                "quote_refund", plan_steps=["get_order", "quote_refund"], current=1
            ),
            reply_think(
                order.order_no,
                ["refund.can_refund", "refund.refundable_amount", "refund.rule_text"],
                plan_steps=["get_order", "quote_refund"],
            ),
        ],
        respond=["这笔订单已经过了出行时间，按规则不能退款。"],
    )
    result = run_chat(
        db, session_id, f"订单 {order.order_no} 能退吗", complete=fake
    )

    assert result["handoff"] is False
    assert "不能退款" in result["reply"]
    assert tickets_of(db, session_id) == []
    facts = facts_of(db, session_id)
    assert facts["refund.can_refund"] is False
    assert facts["refund.refundable_amount"] == 0.0
    assert latest_task(db, session_id).status == "done"


# --- 取消：明确直接撤 ---


def cancel_turn(db, session_id: str, order_no: str, *, message="取消退款", vague=False):
    steps = ["get_ticket_status", "cancel_refund_ticket"]
    thinks = [
        tool_think("get_ticket_status", plan_steps=steps, current=0, understanding=CANCEL)
    ]
    if vague:
        thinks.append(
            ask_think(
                "confirm_cancel",
                "cancel_confirm",
                "撤回后这张退款申请会关闭，之后可以重新申请；确认撤回吗？",
                understanding=CANCEL,
                plan_steps=steps,
            )
        )
    else:
        thinks.append(
            tool_think(
                "cancel_refund_ticket",
                plan_steps=steps,
                current=1,
                understanding=CANCEL,
                task_updates={
                    "cancel_confirmation": {"confirmed": True, "text": "取消退款"}
                },
            )
        )
    return thinks


def test_cancel_refund_explicit_closes_ticket(db, seeded):
    order, ticket, _task = apply_refund_success(db, seeded, session_id="S-cancel-explicit")
    session_id = "S-cancel-explicit"
    order_status = order.status

    fake = _fake(
        think=cancel_turn(db, session_id, order.order_no)
        + [
            reply_think(
                order.order_no,
                [
                    "after_sales_ticket.kind_text",
                    "after_sales_ticket.status_text",
                ],
                understanding=CANCEL,
                plan_steps=["get_ticket_status", "cancel_refund_ticket"],
            )
        ],
        respond=["已经帮您取消这张退款申请；之后需要的话可以重新申请。"],
    )
    result = run_chat(db, session_id, "取消退款", complete=fake)

    assert result["handoff"] is False, result["handoff_reason"]
    assert "取消" in result["reply"]
    assert ticket.ticket_no not in result["reply"]
    db.refresh(ticket)
    assert ticket.status == "closed"
    assert ticket.close_reason == "customer_withdrew"
    assert ticket.closed_at is not None
    facts = facts_of(db, session_id)
    assert facts["after_sales_ticket.ticket_no"] == ticket.ticket_no
    assert facts["after_sales_ticket.status_text"] == "已取消"
    assert result["verify_result"]["passed"] is True
    db.refresh(order)
    assert order.status == order_status  # 不改订单
    cancel_task = latest_task(db, session_id)
    assert cancel_task.cancel_confirmation["confirmed"] is True
    assert cancel_task.status == "done"


# --- 取消：含糊先确认，确认后撤 ---


def test_cancel_refund_vague_asks_confirm_then_cancels(db, seeded):
    order, ticket, _task = apply_refund_success(db, seeded, session_id="S-cancel-vague")
    session_id = "S-cancel-vague"

    first = run_chat(
        db,
        session_id,
        "算了，先这样吧",
        complete=_fake(
            think=cancel_turn(db, session_id, order.order_no, vague=True),
            respond=["撤回后这张退款申请会关闭，之后可以重新申请；您确认撤回吗？"],
        ),
    )
    assert first["think_decision"] == "ask"
    assert first["handoff"] is False
    assert "确认" in first["reply"]
    task = latest_task(db, session_id)
    assert task.pending_question["type"] == "confirm_cancel"
    assert task.pending_question["slot"] == "cancel_confirm"
    assert task.cancel_confirmation == {}
    db.refresh(ticket)
    assert ticket.status == "new"

    fake = _fake(
        think=[
            tool_think(
                "cancel_refund_ticket",
                plan_steps=["cancel_refund_ticket"],
                understanding=CANCEL,
                task_updates={
                    "cancel_confirmation": {"confirmed": True, "text": "确认取消"}
                },
            ),
            reply_think(
                order.order_no,
                [
                    "after_sales_ticket.kind_text",
                    "after_sales_ticket.status_text",
                ],
                understanding=CANCEL,
                plan_steps=["cancel_refund_ticket"],
            ),
        ],
        respond=["已经帮您取消这张退款申请了。"],
    )
    second = run_chat(db, session_id, "确认取消", complete=fake)

    assert second["handoff"] is False, second["handoff_reason"]
    assert ticket.ticket_no not in second["reply"]
    db.refresh(ticket)
    assert ticket.status == "closed"
    assert ticket.close_reason == "customer_withdrew"
    task = latest_task(db, session_id)
    assert task.pending_question == {}
    assert task.cancel_confirmation["confirmed"] is True
    assert task.status == "done"


# --- 取消：已决策 → cancel_not_allowed → handoff ---


def test_cancel_refund_after_staff_decision_hands_off(db, seeded):
    order, ticket, _task = apply_refund_success(db, seeded, session_id="S-cancel-decided")
    session_id = "S-cancel-decided"
    transition_ticket(db, ticket, "open", seeded.agent)
    db.commit()
    db.refresh(ticket)
    transition_ticket(db, ticket, "approve", seeded.agent, rule_confirmed=True)
    db.commit()
    db.refresh(ticket)
    assert ticket.status == "refund_pending"

    fake = _fake(
        think=cancel_turn(db, session_id, order.order_no)
        + [handoff_think("unsupported_sop")],
        respond=["您的情况已经整理好，帮您转给人工客服跟进处理。"],
    )
    result = run_chat(db, session_id, "取消退款", complete=fake)

    assert result["handoff"] is True
    assert result["handling_mode"] == "waiting_human"
    assert result["handoff_reason"] == "unsupported_sop"
    assert result["reply"] == "您的情况已经整理好，帮您转给人工客服跟进处理。"
    packet = result["handoff_packet"]
    snapshot = packet.get("queue_snapshot") or {}
    assert {
        "waiting_count",
        "online_agents",
        "position",
        "estimated_wait_minutes",
        "data_available",
    } <= set(snapshot)
    db.refresh(ticket)
    assert ticket.status == "refund_pending"  # 已决策工单不被撤回
    assert "cancel_not_allowed" in str(
        result["tool_result"].get("error")
    ) or result["turn_run"]["observations"][-1]["ok"] is False
    assert latest_task(db, session_id).status == "closed"


# --- 材料：上传暂存 → 确认 material_status=provided → 建单 ---


def _evidence_order(db) -> tuple[Order, RefundRule]:
    product = Product(name="温泉病假退票", price=200.0, scenic_area_id="SA-EVIDENCE")
    db.add(product)
    db.flush()
    rule = RefundRule(
        product_id=product.id,
        version="v-evidence-1",
        policy_text="出行前 24 小时可退，病假需提供就诊记录。",
        refund_window_hours=24,
        fee_rate=0.0,
        evidence_required=True,
        evidence_types=["就诊记录"],
    )
    db.add(rule)
    db.flush()
    order = Order(
        order_no="9900",
        product_id=product.id,
        customer_name="孙女士",
        customer_phone="13500009900",
        travel_time=datetime.utcnow() + timedelta(days=3),
        paid_amount=200.0,
        status="待出行",
    )
    db.add(order)
    db.commit()
    return order, rule


def test_refund_apply_with_staged_material(db, seeded, tmp_path, monkeypatch):
    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    order, _rule = _evidence_order(db)
    session_id = "S-refund-material"

    first = run_chat(
        db,
        session_id,
        f"订单 {order.order_no} 我要申请退款",
        complete=_fake(
            think=[
                tool_think(
                    "get_order",
                    slots=[
                        {"slot": "order_no", "value": order.order_no, "quote": order.order_no}
                    ],
                    plan_steps=["get_order", "quote_refund"],
                ),
                tool_think(
                    "quote_refund", plan_steps=["get_order", "quote_refund"], current=1
                ),
                ask_think(
                    "ask_material",
                    "material",
                    "规则要求提供就诊记录，请上传清晰图片或文件。",
                    plan_steps=["get_order", "quote_refund"],
                ),
            ],
            respond=["这个产品病假退款需要就诊记录，您上传清晰图片或文件就行。"],
        ),
    )
    assert first["think_decision"] == "ask"
    task = latest_task(db, session_id)
    assert task.pending_question["type"] == "ask_material"
    assert task.pending_question["slot"] == "material"
    assert task.material_status == "none"

    session = db.get(ChatSession, session_id)
    item = evidence_service.store_evidence(
        filename="record.png",
        content_type="image/png",
        data=b"\x89PNG\r\n\x1a\n" + b"0" * 32,
        session_id=session_id,
    )
    item["evidence_text"] = "就诊记录：2026-10-01 市医院 病假三天"
    item["extraction_status"] = "ok"
    evidence_service.stage_evidence(session, item)
    db.commit()

    second = run_chat(
        db,
        session_id,
        "材料上传了，确认退款",
        complete=_fake(
            think=[
                tool_think(
                    "create_refund_ticket",
                    plan_steps=["create_refund_ticket"],
                    task_updates={
                        "confirmation": {"confirmed": True, "text": "确认退款"},
                        "material_status": "provided",
                    },
                ),
                reply_think(
                    order.order_no,
                    [
                        "after_sales_ticket.kind_text",
                        "after_sales_ticket.status_text",
                    ],
                    plan_steps=["create_refund_ticket"],
                ),
            ],
            respond=["材料已确认收到，已经帮您提交退款申请，工作人员会审核处理。"],
        ),
    )

    assert second["handoff"] is False, {
        "reason": second.get("handoff_reason"),
        "reply": second.get("reply"),
        "tool_result": second.get("tool_result"),
    }
    tickets = tickets_of(db, session_id)
    assert len(tickets) == 1
    ticket = tickets[0]
    assert ticket.ticket_no not in second["reply"]  # 申请编号内部化
    assert ticket.evidence_status == "provided"
    assert ticket.evidence_items
    assert ticket.evidence_items[0]["file_id"] == item["file_id"]
    assert "就诊记录" in ticket.evidence_notes
    task = latest_task(db, session_id)
    assert task.material_status == "provided"
    assert task.pending_question == {}
    assert task.confirmation["confirmed"] is True
    facts = facts_of(db, session_id)
    assert facts["after_sales_ticket.ticket_no"] == ticket.ticket_no


# --- 报价过期：工具拒绝 → 重新报价并再次确认 ---


def test_refund_apply_stale_quote_requotes(db, seeded):
    order = seeded.order_full
    session_id = "S-refund-stale"
    quote_and_ask(
        db, session_id, order.order_no, message=f"订单 {order.order_no} 我要申请退款"
    )
    stale_at = (datetime.utcnow() - timedelta(minutes=31)).isoformat()
    cs.upsert_fact(
        db,
        session_id,
        "refund.calculated_at",
        stale_at,
        source_type="system",
        source_ref=f"refund:{order.order_no}",
    )
    db.commit()

    fake = _fake(
        think=[
            # 顾客确认后建单：旧报价超过 30 分钟 → stale_quote
            tool_think(
                "create_refund_ticket",
                plan_steps=["create_refund_ticket"],
                task_updates={"confirmation": {"confirmed": True, "text": "确认退款"}},
            ),
            # 按 observations 改道：重新报价
            tool_think("quote_refund", plan_steps=["quote_refund"], current=0),
            # 新报价后再请确认
            ask_think(
                "confirm_apply",
                "apply_confirm",
                "已重新核价，可退 128 元，确认申请退款吗？",
                plan_steps=["quote_refund"],
            ),
        ],
        respond=["价格已重新核对：可退 128 元、手续费 0 元；确认申请退款吗？"],
    )
    result = run_chat(db, session_id, "确认退款", complete=fake)

    assert result["handoff"] is False, result["handoff_reason"]
    assert result["think_decision"] == "ask"
    assert tickets_of(db, session_id) == []
    facts = facts_of(db, session_id)
    assert facts["refund.calculated_at"] != stale_at
    assert "refund.can_refund" in facts
    observations = result["turn_run"]["observations"]
    assert [item["tool"] for item in observations] == [
        "create_refund_ticket",
        "quote_refund",
    ]
    assert observations[0]["ok"] is False
    assert observations[0]["anomaly"] == "tool_error"  # stale_quote 归入工具异常
    assert observations[0]["summary"]["error"] == "stale_quote"
    assert observations[1]["ok"] is True
    task = latest_task(db, session_id)
    assert task.pending_question["type"] == "confirm_apply"
    assert "重新核对" in result["reply"]


# --- 报价/订单参数由选择逻辑兜底：不传 confirmed ---


def test_create_refund_ticket_reads_confirmation_from_task(db, seeded):
    """建单参数不依赖模型传 confirmed：确认状态必须来自任务本。"""
    order = seeded.order_full
    session_id = "S-refund-confirm-source"
    quote_and_ask(
        db, session_id, order.order_no, message=f"订单 {order.order_no} 我要申请退款"
    )
    confirm_and_create(db, session_id, order.order_no)

    task = latest_task(db, session_id)
    assert task.confirmation["confirmed"] is True
    assert task.confirmation["text"] == "确认退款"
    ticket = ticket_for(db, order)
    assert ticket is not None
    assert ticket.task_id == task.id


# --- 申请编号内部化：契约断言 ---


def test_ticket_no_is_internal_not_displayable():
    """申请编号仍是事实/DB 信息，但不进对客展示白名单。"""
    from app.agent.core.sops import get_sop

    for sop_id in ("order_query", "refund_apply"):
        sop = get_sop(sop_id)
        assert "after_sales_ticket.ticket_no" not in sop.allowed_fields
        assert "refund_ticket.ticket_no" not in sop.allowed_fields
        assert "after_sales_ticket.ticket_no" in sop.internal_fields
    # 进度展示字段保留 kind_text / status_text / updated_at。
    sop = get_sop("order_query")
    assert "after_sales_ticket.status_text" in sop.allowed_fields
    assert "after_sales_ticket.updated_at" in sop.allowed_fields
