"""演示器：订单查询 / 退款办理两个多轮场景、逐句执行的接口、断言失败停在当前步、重置清理。

演示器内部调用 ``agent.graph.run_chat``；测试通过 monkeypatch ``runner.run_chat``
注入 fake complete（节点级脚本），不访问外部模型。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.agent.graph import run_chat
from app.showcase import runner
from app.main import app
from app.models import (
    AgentTrace,
    ChatSession,
    ConversationTask,
    Order,
    PlatformRule,
    Product,
    ProductAvailability,
    RefundRule,
    Ticket,
)
from app.security import get_current_user

PHONE = "13800008821"
TARGET_DATE = (datetime.now() + timedelta(days=5)).date().isoformat()
ORDER_NO = "8821"

SAFETY_PASS = json.dumps(
    {"category": "pass", "confidence": 0.02, "reason": ""}, ensure_ascii=False
)
ROUTE_SLOW = json.dumps(
    {
        "route": "slow",
        "confidence": 0.95,
        "reason": "需要读后台订单与售后规则",
        "risk_flags": ["order", "refund", "reschedule"],
        "doc_query": "",
    },
    ensure_ascii=False,
)


# --- fake complete：按节点出队 ---


class FakeModel:
    def __init__(self, *, safety=(SAFETY_PASS,), route=(ROUTE_SLOW,), think=(), respond=()):
        self.queues = {
            "safety": list(safety),
            "route": list(route),
            "think": list(think),
            "respond": list(respond),
        }
        self.calls: list[str | None] = []

    def __call__(self, db, messages, node_id: str | None = None, **kwargs):
        del db, messages, kwargs
        self.calls.append(node_id)
        queue = self.queues.get(node_id)
        if queue is None:
            raise AssertionError(f"未知模型节点：{node_id}")
        if not queue:
            raise AssertionError(f"节点 {node_id} 的 fake 输出不足；调用顺序 {self.calls}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def leftovers(self) -> dict:
        return {node: queue for node, queue in self.queues.items() if queue}


def install_run_chat(monkeypatch, fakes: list[FakeModel]) -> list[FakeModel]:
    """monkeypatch runner.run_chat：每次演示步骤消费一个 FakeModel。"""
    pending = list(fakes)

    def fake_run_chat(db, session_id, message):
        if not pending:
            raise AssertionError("演示步骤数超过 fake 脚本数量：run_chat 被多调用了一次")
        fake = pending.pop(0)
        result = run_chat(db, session_id, message, complete=fake)
        leftovers = fake.leftovers()
        if leftovers:
            raise AssertionError(f"fake 脚本有未消费输出：{leftovers}；调用顺序 {fake.calls}")
        return result

    monkeypatch.setattr(runner, "run_chat", fake_run_chat)
    return fakes


# --- think 输出构造 ---


def json_text(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


def slot(name: str, value: object, quote: str) -> dict:
    return {"slot": name, "value": value, "quote": quote}


def understanding(
    intent: str = "order_query",
    *,
    goal: str = "帮顾客查订单并回答售后信息",
    entities=None,
    missing=(),
    capabilities=("order_query",),
    ambiguity=None,
    confidence: float = 0.9,
    reason: str = "顾客明确表达订单/售后诉求",
) -> dict:
    """think-v3 的 understanding 契约（02.5 §4.1）。"""
    return {
        "intent": intent,
        "goal": goal,
        "entities": dict(entities or {}),
        "missing": list(missing),
        "ambiguity": ambiguity,
        "capabilities_needed": list(capabilities),
        "confidence": confidence,
        "reason": reason,
    }


def think_tool(
    tool: str,
    args: dict,
    *,
    slots=(),
    stage="looking_up",
    plan_steps=None,
    step_index: int = 0,
    thought: str = "",
    understanding_payload: dict | None = None,
    task_updates: dict | None = None,
) -> str:
    """action=tool：一步一个 plan_step，plan 给当前步；task_updates 可带退款确认字段。"""
    updates = {"stage": stage, "next_step": f"调用 {tool}"}
    if task_updates:
        updates.update(task_updates)
    return json_text(
        {
            "understanding": understanding_payload or understanding(),
            "thought": thought or f"需要调用 {tool} 取订单事实",
            "action": "tool",
            "plan": {
                "steps": list(plan_steps or [tool]),
                "current": step_index,
            },
            "ready_to_reply": False,
            "plan_step": {"tool": tool, "args": args},
            "slots": list(slots),
            "task_updates": updates,
        }
    )


def think_ask(
    question_type: str,
    slot_name: str,
    hint: str,
    *,
    stage="collecting",
    thought: str = "",
    understanding_payload: dict | None = None,
    task_updates: dict | None = None,
) -> str:
    """action=ask：追问一个槽位（ask_identifier / ask_need / confirm_candidate）。"""
    updates = {"stage": stage, "next_step": "等待顾客补充信息"}
    if task_updates:
        updates.update(task_updates)
    return json_text(
        {
            "understanding": understanding_payload
            or understanding(
                missing=[slot_name] if slot_name in ("order_no", "phone") else [],
            ),
            "thought": thought or "信息不足，先向顾客追问",
            "action": "ask",
            "plan": {"steps": [], "current": 0},
            "ready_to_reply": False,
            "plan_step": None,
            "ask_intent": {
                "type": question_type,
                "slot": slot_name,
                "question_hint": hint,
            },
            "task_updates": updates,
        }
    )


def think_reply(
    order_no: str,
    fields,
    *,
    slots=(),
    thought: str = "",
    understanding_payload: dict | None = None,
    task_updates: dict | None = None,
) -> str:
    """action=reply：ready_to_reply=true，且计划已完成（空计划视为单步直答）。"""
    updates = {"stage": "replying", "next_step": "回复顾客"}
    if task_updates:
        updates.update(task_updates)
    return json_text(
        {
            "understanding": understanding_payload or understanding(),
            "thought": thought or "事实已齐，可以回复",
            "action": "reply",
            "plan": {"steps": [], "current": 0},
            "ready_to_reply": True,
            "plan_step": None,
            "reply_intent": {"order_no": order_no, "fields": list(fields), "anomaly": None},
            "slots": list(slots),
            "task_updates": updates,
        }
    )


def think_handoff(reason: str, *, thought: str = "", understanding_payload: dict | None = None) -> str:
    """action=handoff：办理类/未注册能力转人工（capabilities_needed 为空）。"""
    return json_text(
        {
            "understanding": understanding_payload
            or understanding(
                intent="apply_refund",
                goal="顾客要求办理退款",
                capabilities=(),
                reason="退款办理类写操作，本阶段只读，需转人工",
            ),
            "thought": thought or "办理类诉求超出只读能力，转人工处理",
            "action": "handoff",
            "plan": {"steps": [], "current": 0},
            "ready_to_reply": False,
            "plan_step": None,
            "handoff_reason": reason,
            "task_updates": {"stage": "replying", "next_step": "转人工"},
        }
    )


ORDER_SLOT = [slot("order_no", ORDER_NO, f"订单 {ORDER_NO}")]
REFUND_ORDER_NO = "8831"


def failed_names(result: dict) -> set[str]:
    return {check["name"] for check in result["checks"] if not check["ok"]}


def add_after_sales_seed(db, seeded) -> None:
    """补平台规则、退款工单与产品使用信息（生产 seed 里有，测试库按需补）。"""
    seeded.zoo.entry_method = "刷身份证入园"
    seeded.zoo.needs_reservation = False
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
    db.add(
        Ticket(
            ticket_no="T-TEST-8821",
            order_id=seeded.order_full.id,
            session_id="S-other",
            status="in_review",
            intent="refund",
            source="customer",
            customer_request="明天去不了了，能退吗",
            summary="退款申请",
        )
    )
    db.commit()


def full_flow_fakes(seeded) -> list[FakeModel]:
    """8 轮演示每轮的节点级 fake 脚本。"""
    return [
        # 1) 手机号候选 → 候选确认追问
        FakeModel(
            think=[
                think_tool(
                    "list_orders",
                    {"phone": PHONE},
                    slots=[slot("phone", PHONE, PHONE)],
                ),
                think_ask("confirm_candidate", "candidate", "查到候选订单，请确认是哪一笔"),
            ],
        ),
        # 2) 确认候选 → 回订单详情
        FakeModel(
            think=[
                think_tool(
                    "get_order",
                    {"order_no": ORDER_NO},
                    slots=ORDER_SLOT,
                ),
                think_reply(
                    ORDER_NO,
                    [
                        "order.order_no",
                        "order.status",
                        "order.paid_amount",
                        "order.ticket_count",
                    ],
                ),
            ],
            respond=["查到订单 8821：市动物园成人票 2 张，实付 128 元，明天出行。"],
        ),
        # 3) 之前提交的退款到哪一步 → 退款进度
        FakeModel(
            think=[
                think_tool(
                    "get_ticket_status", {"order_no": ORDER_NO}, slots=ORDER_SLOT
                ),
                think_reply(
                    ORDER_NO,
                    [
                        "refund_ticket.status_text",
                        "refund_ticket.updated_at",
                    ],
                ),
            ],
            respond=["退款申请目前在处理中，工作人员会尽快跟进。"],
        ),
        # 4) 按规则还能不能退 → 退款规则与可退性
        FakeModel(
            think=[
                think_tool("quote_refund", {"order_no": ORDER_NO}, slots=ORDER_SLOT),
                think_reply(
                    ORDER_NO,
                    ["refund.can_refund", "refund.rule_text", "refund.window_hours"],
                ),
            ],
            respond=["可以退，规则是出行前 24 小时可退，手续费 0。"],
        ),
        # 4) 退多少/多久到账/退到哪 → 金额与平台规则
        FakeModel(
            think=[
                think_tool("quote_refund", {"order_no": ORDER_NO}, slots=ORDER_SLOT),
                think_reply(
                    ORDER_NO,
                    [
                        "refund.refundable_amount",
                        "refund.fee_amount",
                        "refund.arrival_text",
                        "refund.destination_text",
                    ],
                ),
            ],
            respond=["可退 128 元，手续费 0 元；审核通过后 1-3 个工作日原路退回。"],
        ),
        # 5) 改期问询 → 换票引导：查新日期可售，不报价改期费
        FakeModel(
            think=[
                think_tool(
                    "check_availability",
                    {"date": TARGET_DATE},
                    slots=ORDER_SLOT,
                ),
                think_reply(
                    ORDER_NO,
                    [
                        "product.available",
                        "product.remaining",
                        "product.target_date",
                    ],
                ),
            ],
            respond=[
                "平台没有直接改期入口，要退旧票再买新票；"
                "我先帮您看了目标日期还有余位，换票也没有单独的改期费。"
            ],
        ),
        # 6) 入园方式与预约要求
        FakeModel(
            think=[
                think_tool("get_product", {"product_id": seeded.zoo.id}, slots=ORDER_SLOT),
                think_reply(
                    ORDER_NO,
                    ["product.entry_method", "product.needs_reservation"],
                ),
            ],
            respond=["刷身份证入园，不需要预约。"],
        ),
        # 8) 办理类 → 转人工
        FakeModel(think=[think_handoff("unsupported_sop")]),
    ]


def run_full_flow(db, seeded, monkeypatch) -> list[dict]:
    add_after_sales_seed(db, seeded)
    install_run_chat(monkeypatch, full_flow_fakes(seeded))
    scenario = runner.SCENARIOS["order-full-flow"]
    session_id = runner.reset_run(db, "order-full-flow")["session_id"]
    results = []
    for index in range(len(scenario.turns)):
        result = runner.run_step(db, "order-full-flow", session_id, index)
        results.append(result)
        assert result["ok"] is True, [
            check for check in result["checks"] if not check["ok"]
        ]
    return results


# --- 退款办理流程 ---


def add_refund_order(db, seeded) -> None:
    """补退款演示用的订单 8831（测试库按需创建）。"""
    add_after_sales_seed(db, seeded)
    db.add(
        Order(
            order_no=REFUND_ORDER_NO,
            product_id=seeded.zoo.id,
            customer_name="张女士",
            customer_phone=PHONE,
            travel_time=datetime.now() + timedelta(days=3),
            paid_amount=158.0,
            ticket_count=1,
            status="待出行",
        )
    )
    db.commit()


def refund_flow_fakes() -> list[FakeModel]:
    """退款办理 6 轮：申请→报价确认→建单→进度→取消→确认已取消。"""
    apply_understanding = understanding(
        intent="apply_refund",
        goal="帮顾客提交海洋馆亲子票退款申请",
        capabilities=("refund_apply",),
        reason="顾客明确表达退款办理意图",
    )
    cancel_understanding = understanding(
        intent="cancel_refund",
        goal="帮顾客撤回未处理的退款申请",
        capabilities=("refund_apply",),
        reason="顾客明确要求取消退款",
    )
    return [
        # 1) 申请退款但没给订单标识 → 追问
        FakeModel(
            think=[
                think_ask(
                    "ask_identifier",
                    "order_no",
                    "请问要退哪一笔订单？提供手机号或订单号都可以。",
                    understanding_payload=understanding(
                        intent="apply_refund",
                        goal="帮顾客提交退款申请",
                        capabilities=("refund_apply",),
                        missing=("order_no",),
                    ),
                )
            ],
            respond=["好的，麻烦提供下单手机号或订单号，我帮您核对退款规则。"],
        ),
        # 2) 提供手机号 + 订单 → 查订单 → 报价 → 请顾客确认
        FakeModel(
            think=[
                think_tool(
                    "get_order",
                    {"order_no": REFUND_ORDER_NO},
                    slots=[
                        slot("phone", PHONE, PHONE),
                        slot("order_no", REFUND_ORDER_NO, "订单号 8831"),
                    ],
                    plan_steps=("get_order", "quote_refund"),
                    step_index=0,
                    understanding_payload=apply_understanding,
                ),
                think_tool(
                    "quote_refund",
                    {"order_no": REFUND_ORDER_NO},
                    plan_steps=("get_order", "quote_refund"),
                    step_index=1,
                    understanding_payload=apply_understanding,
                ),
                think_ask(
                    "confirm_apply",
                    "apply_confirm",
                    "按规则可退 158 元、手续费 0 元，确认提交退款申请吗？",
                    understanding_payload=apply_understanding,
                    thought="规则与金额已取到，先说明再请顾客确认",
                ),
            ],
            respond=[
                "查到了，这笔按规则可以退，可退 158 元、手续费 0 元；"
                "确认后我帮您提交退款申请。"
            ],
        ),
        # 3) 明确确认 → 建单 → 回复申请编号
        FakeModel(
            think=[
                think_tool(
                    "create_refund_ticket",
                    {
                        "order_no": REFUND_ORDER_NO,
                        "customer_request": "确认退款，就按这个金额帮我提交申请吧。",
                    },
                    plan_steps=("create_refund_ticket",),
                    step_index=0,
                    understanding_payload=apply_understanding,
                    task_updates={
                        "confirmation": {
                            "confirmed": True,
                            "text": "确认退款，就按这个金额帮我提交申请吧。",
                        }
                    },
                    thought="顾客已明确确认金额，提交退款申请",
                ),
                think_reply(
                    REFUND_ORDER_NO,
                    [
                        "after_sales_ticket.kind_text",
                        "after_sales_ticket.status_text",
                    ],
                    understanding_payload=apply_understanding,
                    thought="退款申请已提交，告知后续流程",
                ),
            ],
            respond=["退款申请已经提交，当前状态同步给您；后续由工作人员审核处理。"],
        ),
        # 4) 查退款进度
        FakeModel(
            think=[
                think_tool(
                    "get_ticket_status",
                    {"order_no": REFUND_ORDER_NO},
                    plan_steps=("get_ticket_status",),
                    step_index=0,
                    understanding_payload=apply_understanding,
                ),
                think_reply(
                    REFUND_ORDER_NO,
                    [
                        "after_sales_ticket.status_text",
                        "after_sales_ticket.updated_at",
                    ],
                    understanding_payload=apply_understanding,
                ),
            ],
            respond=["您的退款申请目前在待处理状态，工作人员会尽快跟进。"],
        ),
        # 5) 明确取消 → 撤回未决策申请
        FakeModel(
            think=[
                think_tool(
                    "cancel_refund_ticket",
                    {"order_no": REFUND_ORDER_NO},
                    plan_steps=("cancel_refund_ticket",),
                    step_index=0,
                    understanding_payload=cancel_understanding,
                    task_updates={
                        "cancel_confirmation": {
                            "confirmed": True,
                            "text": "算了，我不退了，帮我确认取消退款吧。",
                        }
                    },
                    thought="顾客明确取消，撤回未决策的退款申请",
                ),
                think_reply(
                    REFUND_ORDER_NO,
                    ["after_sales_ticket.status_text"],
                    understanding_payload=cancel_understanding,
                ),
            ],
            respond=["已经帮您撤回这笔退款申请，订单状态不受影响；需要时随时可以重新申请。"],
        ),
        # 6) 确认已取消
        FakeModel(
            think=[
                think_tool(
                    "get_ticket_status",
                    {"order_no": REFUND_ORDER_NO},
                    plan_steps=("get_ticket_status",),
                    step_index=0,
                    understanding_payload=cancel_understanding,
                ),
                think_reply(
                    REFUND_ORDER_NO,
                    [
                        "after_sales_ticket.status_text",
                    ],
                    understanding_payload=cancel_understanding,
                ),
            ],
            respond=["确认了一下，这笔退款申请已经取消。"],
        ),
    ]


def run_refund_flow(db, seeded, monkeypatch) -> list[dict]:
    add_refund_order(db, seeded)
    install_run_chat(monkeypatch, refund_flow_fakes())
    scenario = runner.SCENARIOS["refund-apply-flow"]
    session_id = runner.reset_run(db, "refund-apply-flow")["session_id"]
    results = []
    for index in range(len(scenario.turns)):
        result = runner.run_step(db, "refund-apply-flow", session_id, index)
        results.append(result)
        assert result["ok"] is True, [
            check for check in result["checks"] if not check["ok"]
        ]
    return results


# --- 场景目录 ---


def test_scenario_catalog_has_four_flows():
    scenarios = runner.list_scenarios()
    assert [item["id"] for item in scenarios] == [
        "order-full-flow",
        "refund-apply-flow",
        "change-booking-flow",
        "presale-flow",
    ]
    assert {item["category"] for item in scenarios} == {
        "order_query",
        "refund_apply",
        "change_booking",
        "presale_recommend",
    }
    assert scenarios[0]["category_label"] == "订单查询"
    assert scenarios[1]["category_label"] == "退款办理"
    assert scenarios[2]["category_label"] == "换票引导"
    assert scenarios[3]["category_label"] == "售前推荐"
    assert [len(item["turns"]) for item in scenarios] == [8, 6, 10, 7]


def test_showcase_api_scenarios_and_reset(client, seeded):
    app.dependency_overrides[get_current_user] = lambda: seeded.agent
    listing = client.get("/api/showcase/scenarios")
    assert listing.status_code == 200
    scenarios = listing.json()["scenarios"]
    assert len(scenarios) == 4
    assert [item["id"] for item in scenarios] == [
        "order-full-flow",
        "refund-apply-flow",
        "change-booking-flow",
        "presale-flow",
    ]
    assert [len(item["turns"]) for item in scenarios] == [8, 6, 10, 7]

    reset = client.post("/api/showcase/scenarios/order-full-flow/reset")
    assert reset.status_code == 200
    session_id = reset.json()["session_id"]
    assert session_id.startswith("S-showcase-run-order-full-flow-")
    state = client.get(
        "/api/showcase/scenarios/order-full-flow/state", params={"session_id": session_id}
    )
    assert state.status_code == 200
    snapshot = state.json()
    assert snapshot["handling_mode"] == "ai"
    assert snapshot["messages"] == []
    assert snapshot["task"] == {}


# --- 单一多轮演示 ---


def test_full_flow_eight_turns(db, seeded, monkeypatch):
    results = run_full_flow(db, seeded, monkeypatch)

    # 每一步都完成，最后一步标记 done 并转人工
    assert [result["done"] for result in results] == [False] * 7 + [True]
    assert results[0]["task"]["pending_question"]["type"] == "confirm_candidate"
    assert results[-1]["handoff"] is True
    assert results[-1]["handling_mode"] == "waiting_human"

    session_id = results[0]["session_id"]
    session = db.get(ChatSession, session_id)
    assert session.handling_mode == "waiting_human"

    fact_keys = {fact["key"] for fact in results[-1]["facts"]}
    assert {
        "order.order_no",
        "order.paid_amount",
        "order.ticket_count",
        "refund.can_refund",
        "refund.refundable_amount",
        "refund.arrival_text",
        "refund.destination_text",
        "product.available",
        "product.target_date",
        "product.entry_method",
        "product.needs_reservation",
        "refund_ticket.ticket_no",
        "refund_ticket.status_text",
        "refund_ticket.updated_at",
    } <= fact_keys

    event_types = {event["type"] for event in results[-1]["events"]}
    assert {"handoff", "tool_call", "tool_result", "think_decision"} <= event_types


def test_full_flow_reset_cleans_showcase_session(db, seeded, monkeypatch):
    results = run_full_flow(db, seeded, monkeypatch)
    old_session = results[0]["session_id"]

    again = runner.reset_run(db, "order-full-flow")
    assert again["session_id"] != old_session
    assert (
        db.query(ChatSession)
        .filter(ChatSession.session_id == old_session)
        .count()
        == 0
    )


def test_showcase_api_step_returns_ui_snapshot(client, seeded, db, monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: seeded.agent
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[
                    think_tool(
                        "list_orders",
                        {"phone": PHONE},
                        slots=[slot("phone", PHONE, PHONE)],
                    ),
                    think_ask("confirm_candidate", "candidate", "请确认是哪一笔"),
                ],
            )
        ],
    )
    reset = client.post("/api/showcase/scenarios/order-full-flow/reset")
    session_id = reset.json()["session_id"]
    step = client.post(
        "/api/showcase/scenarios/order-full-flow/step",
        json={"session_id": session_id, "index": 0},
    )
    assert step.status_code == 200
    payload = step.json()
    assert payload["ok"] is True
    assert payload["done"] is False
    assert payload["handoff"] is False
    for key in ("messages", "task", "facts", "events", "workbench", "checks", "reply"):
        assert key in payload
    assert [message["role"] for message in payload["messages"]] == ["user", "bot"]
    assert set(payload["workbench"]) == {"stage", "status", "pending_question"}


# --- 退款办理演示 ---


def test_refund_apply_flow_six_turns(db, seeded, monkeypatch):
    results = run_refund_flow(db, seeded, monkeypatch)
    assert [result["done"] for result in results] == [False] * 5 + [True]
    session_id = results[0]["session_id"]

    # 第 2 步已报价并进入确认；第 3 步建单
    assert results[1]["task"]["pending_question"]["type"] == "confirm_apply"
    facts_after_create = {
        fact["key"]: fact["value"] for fact in results[2]["facts"]
    }
    ticket_no = facts_after_create["after_sales_ticket.ticket_no"]
    assert ticket_no

    # 最后一步已取消：工单 closed + customer_withdrew，事实状态「已取消」
    facts = {fact["key"]: fact["value"] for fact in results[-1]["facts"]}
    assert facts["after_sales_ticket.status_text"] == "已取消"
    assert facts["after_sales_ticket.ticket_no"] == ticket_no
    assert facts["order.order_no"] == REFUND_ORDER_NO

    tickets = db.query(Ticket).filter(Ticket.session_id == session_id).all()
    assert len(tickets) == 1
    ticket = tickets[0]
    assert ticket.intent == "refund"
    assert ticket.status == "closed"
    assert ticket.close_reason == "customer_withdrew"
    assert ticket.execution_status != "executed"
    assert ticket.evidence_notes == ""


def test_refund_apply_flow_reset_cleans_session(db, seeded, monkeypatch):
    results = run_refund_flow(db, seeded, monkeypatch)
    old_session = results[0]["session_id"]
    again = runner.reset_run(db, "refund-apply-flow")
    assert again["session_id"] != old_session
    assert (
        db.query(ChatSession)
        .filter(ChatSession.session_id == old_session)
        .count()
        == 0
    )


# --- 换票引导演示 ---

CHANGE_ORDER_NO = "8832"
CHANGE_TARGET_TEXT = "11 月 8 日"
CHANGE_AVAILABLE_DATE = (datetime.now() + timedelta(days=7)).date().isoformat()
CHANGE_MISSING_DATE = (datetime.now() + timedelta(days=30)).date().isoformat()


def add_change_order(db, seeded):
    """补换票演示用订单 8832（美术馆双人票 2 张，可退，目标日期有余位）。"""
    add_after_sales_seed(db, seeded)
    product = Product(
        name="美术馆双人票",
        category="ticket",
        description="双人联票",
        price=160.0,
        scenic_area_id="SA-TEST-ART",
        customer_page_url="https://ttzm.example.com/products/test-art",
        entry_method="出示二维码入园",
        needs_reservation=True,
    )
    db.add(product)
    db.flush()
    db.add(
        RefundRule(
            product_id=product.id,
            version="v2026-09",
            policy_text="出行前 48 小时可退，收取 20% 手续费。",
            refund_window_hours=48,
            fee_rate=0.2,
        )
    )
    db.add(
        ProductAvailability(
            product_id=product.id,
            slot_date=CHANGE_AVAILABLE_DATE,
            remaining=10,
        )
    )
    db.add(
        Order(
            order_no=CHANGE_ORDER_NO,
            product_id=product.id,
            customer_name="张女士",
            customer_phone=PHONE,
            travel_time=datetime.now() + timedelta(days=5),
            paid_amount=96.0,
            ticket_count=2,
            status="待出行",
        )
    )
    db.commit()
    return product


def change_flow_fakes() -> list[FakeModel]:
    """换票引导 10 轮：说明退旧买新→两边信息→无改期费→先买新→售罄替代→先退风险→建退款→不锁库存→部分票→发火转人工。"""
    change_understanding = understanding(
        intent="apply_reschedule",
        goal="帮顾客把旧票退款并引导购买新票",
        capabilities=("refund_apply",),
        reason="顾客提出改期/换票，按退旧买新引导",
    )
    refund_understanding = understanding(
        intent="apply_refund",
        goal="按顾客确认提交旧票退款申请",
        capabilities=("refund_apply",),
        reason="顾客明确确认退旧票",
    )
    plan = ("get_order", "get_product", "check_availability", "quote_refund")
    return [
        # 1) 问改期但没给订单标识 → 说明退旧买新 + 追问
        FakeModel(
            think=[
                think_ask(
                    "ask_identifier",
                    "order_no",
                    "请问要换的是哪一笔订单？提供手机号或订单号都可以。",
                    understanding_payload=understanding(
                        intent="apply_reschedule",
                        goal="帮顾客换票",
                        capabilities=("refund_apply",),
                        missing=("order_no",),
                        reason="顾客想改到新日期",
                    ),
                )
            ],
            respond=[
                "理解您行程有变。平台不能直接改签，需要买新票 + 退旧票两笔操作；"
                "方便把订单号或下单手机号发我吗？我先帮您查两边。"
            ],
        ),
        # 2) 给订单标识 → 查订单/新票可售/新票价格链接/旧票退款
        FakeModel(
            think=[
                think_tool(
                    "get_order",
                    {"order_no": CHANGE_ORDER_NO},
                    slots=[
                        slot("phone", PHONE, PHONE),
                        slot("order_no", CHANGE_ORDER_NO, "订单号 8832"),
                    ],
                    plan_steps=plan,
                    step_index=0,
                    understanding_payload=change_understanding,
                    task_updates={"change_target": CHANGE_TARGET_TEXT},
                ),
                think_tool(
                    "get_product",
                    {},
                    plan_steps=plan,
                    step_index=1,
                    understanding_payload=change_understanding,
                ),
                think_tool(
                    "check_availability",
                    {"date": CHANGE_AVAILABLE_DATE},
                    plan_steps=plan,
                    step_index=2,
                    understanding_payload=change_understanding,
                ),
                think_tool(
                    "quote_refund",
                    {"order_no": CHANGE_ORDER_NO},
                    plan_steps=plan,
                    step_index=3,
                    understanding_payload=change_understanding,
                ),
                think_reply(
                    CHANGE_ORDER_NO,
                    [
                        "refund.refundable_amount",
                        "refund.fee_amount",
                        "refund.arrival_text",
                        "product.available",
                        "product.remaining",
                        "product.target_date",
                        "product.list_price",
                        "product.page_url",
                    ],
                    understanding_payload=change_understanding,
                    thought="两边信息已查齐，先说明再让顾客选择顺序",
                ),
            ],
            respond=[
                "两边都查到了：旧票按规则可退 76.8 元、手续费 19.2 元，审核后 1-3 个工作日原路退回；"
                "新日期还有余位，新票 160 元、购买链接 https://ttzm.example.com/products/test-art。"
                "您想先买新票还是先退旧票？"
            ],
        ),
        # 3) 问改期费 → 没有单独改期费
        FakeModel(
            think=[
                think_reply(
                    CHANGE_ORDER_NO,
                    [
                        "refund.refundable_amount",
                        "refund.fee_amount",
                        "product.list_price",
                    ],
                    understanding_payload=change_understanding,
                )
            ],
            respond=[
                "换票没有单独的改期费：旧票按退款规则算，新票按购买时价格算。"
                "旧票可退 76.8 元、手续费 19.2 元；新票 160 元。"
            ],
        ),
        # 4) 选择先买新 → 给购买链接
        FakeModel(
            think=[
                think_reply(
                    CHANGE_ORDER_NO,
                    ["product.page_url"],
                    understanding_payload=change_understanding,
                    task_updates={"change_choice": "buy_new_first"},
                )
            ],
            respond=[
                "可以先买新票，链接是 https://ttzm.example.com/products/test-art；"
                "买好后回来告诉我，旧票退款我来帮您提交。"
            ],
        ),
        # 5) 另问一个没有放票数据的日期 → 不编余位，给替代
        FakeModel(
            think=[
                think_tool(
                    "check_availability",
                    {"date": CHANGE_MISSING_DATE},
                    plan_steps=("check_availability",),
                    step_index=0,
                    understanding_payload=change_understanding,
                ),
                think_reply(
                    CHANGE_ORDER_NO,
                    ["product.available", "product.target_date"],
                    understanding_payload=change_understanding,
                ),
            ],
            respond=[
                "这天我这边没有查到余位数据，不能给您编一个数字；"
                "目前 11 月 8 日还有余位，您也可以看看相邻日期。"
            ],
        ),
        # 6) 选择先退旧 → 风险提示 + 请确认
        FakeModel(
            think=[
                think_ask(
                    "confirm_apply",
                    "apply_confirm",
                    "先退旧票的话，新票可能卖完或涨价；确认后我按规则提交旧票退款。",
                    understanding_payload=change_understanding,
                    task_updates={
                        "change_choice": "refund_first",
                        "stage": "confirming",
                        "next_step": "等待顾客确认退款",
                    },
                )
            ],
            respond=[
                "可以。先提醒一下：旧票退了之后，新票可能卖完或涨价，退款也要等审核。"
                "确认的话我按规则帮您提交旧票退款。"
            ],
        ),
        # 7) 明确确认 → 建退款单
        FakeModel(
            think=[
                think_tool(
                    "create_refund_ticket",
                    {
                        "order_no": CHANGE_ORDER_NO,
                        "customer_request": "确认退款，就按这个金额帮我提交旧票的退款申请吧。",
                    },
                    plan_steps=("create_refund_ticket",),
                    step_index=0,
                    understanding_payload=refund_understanding,
                    task_updates={
                        "confirmation": {
                            "confirmed": True,
                            "text": "确认退款，就按这个金额帮我提交旧票的退款申请吧。",
                        }
                    },
                ),
                think_reply(
                    CHANGE_ORDER_NO,
                    [
                        "after_sales_ticket.kind_text",
                        "after_sales_ticket.status_text",
                    ],
                    understanding_payload=refund_understanding,
                ),
            ],
            respond=["旧票退款申请已经提交，工作人员审核通过后会原路退回。"],
        ),
        # 8) 要求保证/留票 → 说明不锁库存、不保证
        FakeModel(
            think=[
                think_reply(
                    CHANGE_ORDER_NO,
                    ["product.available", "product.target_date"],
                    understanding_payload=change_understanding,
                )
            ],
            respond=[
                "新票没法锁定库存，也没法保证一定有票；看到有余位就可以直接下单，"
                "如果售罄您也可以看相邻日期。"
            ],
        ),
        # 9) 只想改一张 → 整单说明
        FakeModel(
            think=[
                think_reply(
                    CHANGE_ORDER_NO,
                    ["order.ticket_count"],
                    understanding_payload=change_understanding,
                )
            ],
            respond=[
                "一个订单只能整单处理，不能只改其中一张；您这笔是 2 张，要换就两张一起换。"
                "如果确实只有一张要换，我帮您转人工确认。"
            ],
        ),
        # 10) 发火要求保证 → 安抚 + 转人工
        FakeModel(think=[think_handoff("customer_angry")]),
    ]


def run_change_flow(db, seeded, monkeypatch) -> list[dict]:
    add_change_order(db, seeded)
    install_run_chat(monkeypatch, change_flow_fakes())
    scenario = runner.SCENARIOS["change-booking-flow"]
    session_id = runner.reset_run(db, "change-booking-flow")["session_id"]
    results = []
    for index in range(len(scenario.turns)):
        result = runner.run_step(db, "change-booking-flow", session_id, index)
        results.append(result)
        assert result["ok"] is True, [
            check for check in result["checks"] if not check["ok"]
        ]
    return results



# --- 换票引导演示 ---


def test_change_booking_flow_ten_turns(db, seeded, monkeypatch):
    results = run_change_flow(db, seeded, monkeypatch)
    assert [result["done"] for result in results] == [False] * 9 + [True]
    assert results[-1]["handoff"] is True
    assert results[-1]["handling_mode"] == "waiting_human"

    session_id = results[0]["session_id"]
    session = db.get(ChatSession, session_id)
    assert session.handling_mode == "waiting_human"

    # 不建改期工单；退款申请只在顾客确认后提交一张
    tickets = db.query(Ticket).filter(Ticket.session_id == session_id).all()
    assert [ticket.intent for ticket in tickets] == ["refund"]
    assert tickets[0].status == "new"
    assert tickets[0].execution_status != "executed"

    # 退款提交基于任务本确认原话；订单本身没有被直接改动
    confirmed_tasks = [
        task
        for task in db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .all()
        if (task.confirmation or {}).get("confirmed")
    ]
    assert confirmed_tasks
    assert "确认退款" in confirmed_tasks[-1].confirmation.get("text", "")
    order = db.query(Order).filter(Order.order_no == CHANGE_ORDER_NO).first()
    assert order is not None
    assert order.status == "待出行"
    assert order.travel_time.date() == (datetime.now() + timedelta(days=5)).date()

    # 不产生改期报价事实；新票余位数据缺失时如实标记
    facts = {fact["key"]: fact["value"] for fact in results[-1]["facts"]}
    assert not [key for key in facts if key.startswith("reschedule.")]
    assert facts["order.order_no"] == CHANGE_ORDER_NO
    assert facts["product.data_missing"] is True
    assert facts["product.available"] is False
    assert facts["refund.refundable_amount"] is not None

    # 换票目标与选择只记在退款任务槽位（跨轮任务合并看）
    change_slots: dict = {}
    tasks = (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.id.asc())
        .all()
    )
    for item in tasks:
        assert item.sop == "refund_apply"
        change_slots.update(dict(item.slots or {}))
    assert change_slots["change_target"] == CHANGE_TARGET_TEXT
    assert change_slots["change_choice"] == "refund_first"


def test_change_booking_flow_reset_cleans_session(db, seeded, monkeypatch):
    results = run_change_flow(db, seeded, monkeypatch)
    old_session = results[0]["session_id"]
    again = runner.reset_run(db, "change-booking-flow")
    assert again["session_id"] != old_session
    assert (
        db.query(ChatSession)
        .filter(ChatSession.session_id == old_session)
        .count()
        == 0
    )


# --- 失败与顺序 ---


def test_failed_assertion_stops_at_current_step(db, seeded, monkeypatch):
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[think_ask("ask_identifier", "order_no", "请顾客提供订单号")],
                respond=["麻烦您把订单号发我一下～"],
            )
        ],
    )
    session_id = runner.reset_run(db, "order-full-flow")["session_id"]
    result = runner.run_step(db, "order-full-flow", session_id, 0)
    assert result["ok"] is False
    assert "expected_tools" in failed_names(result)
    assert result["done"] is False


def test_showcase_trace_contains_turn_run_for_panel(db, seeded, monkeypatch):
    """演示步骤的 debug 轨迹要带 turn_run（理解 / 计划 / 观察），供过程面板展示。"""
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[
                    think_tool(
                        "list_orders",
                        {"phone": PHONE},
                        slots=[slot("phone", PHONE, PHONE)],
                    ),
                    think_ask("confirm_candidate", "candidate", "请确认是哪一笔"),
                ],
            )
        ],
    )
    session_id = runner.reset_run(db, "order-full-flow")["session_id"]
    result = runner.run_step(db, "order-full-flow", session_id, 0)
    assert result["ok"] is True

    trace = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.id.desc())
        .first()
    )
    assert trace is not None
    debug = (trace.reply_meta or {}).get("debug") or {}
    turn_run = (debug.get("snapshots") or {}).get("turn_run") or debug.get("turn_run")
    assert turn_run, debug.keys()
    assert turn_run["understanding"]["intent"] == "order_query"
    assert turn_run["understanding"]["goal"]
    assert turn_run["plan"]["steps"] == ["list_orders"]
    observations = turn_run["observations"]
    assert observations and observations[0]["tool"] == "list_orders"
    assert observations[0]["ok"] is True
    assert turn_run["attempts"] == 1
    assert turn_run["ready_to_reply"] is False


def test_step_rejects_out_of_order(db, seeded):
    session_id = runner.reset_run(db, "order-full-flow")["session_id"]
    try:
        runner.run_step(db, "order-full-flow", session_id, 1)
    except ValueError as exc:
        assert "不要跳步" in str(exc)
    else:  # pragma: no cover - 防御：跳步必须被拒绝
        raise AssertionError("演示步骤未被拒绝")
