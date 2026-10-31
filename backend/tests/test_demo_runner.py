"""演示器：单一多轮订单查询场景、逐句执行的接口、断言失败停在当前步、重置清理。

演示器内部调用 ``agent.graph.run_chat``；测试通过 monkeypatch ``runner.run_chat``
注入 fake complete（节点级脚本），不访问外部模型。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.agent.graph import run_chat
from app.demo import runner
from app.models import AgentTrace, ChatSession, ConversationTask, PlatformRule, Ticket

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
) -> str:
    """action=tool：一步一个 plan_step，plan 给当前步。"""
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
            "task_updates": {"stage": stage, "next_step": f"调用 {tool}"},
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
) -> str:
    """action=ask：追问一个槽位（ask_identifier / ask_need / confirm_candidate）。"""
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
            "task_updates": {"stage": stage, "next_step": "等待顾客补充信息"},
        }
    )


def think_reply(
    order_no: str,
    fields,
    *,
    slots=(),
    thought: str = "",
    understanding_payload: dict | None = None,
) -> str:
    """action=reply：ready_to_reply=true，且计划已完成（空计划视为单步直答）。"""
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
            "task_updates": {"stage": "replying", "next_step": "回复顾客"},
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
                        "refund_ticket.ticket_no",
                        "refund_ticket.status_text",
                        "refund_ticket.updated_at",
                    ],
                ),
            ],
            respond=["退款单 T-TEST-8821 目前在处理中。"],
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
        # 5) 改期规则/费用/余位
        FakeModel(
            think=[
                think_tool(
                    "quote_reschedule",
                    {"order_no": ORDER_NO, "target_date": TARGET_DATE},
                    slots=ORDER_SLOT,
                ),
                think_reply(
                    ORDER_NO,
                    [
                        "reschedule.can_reschedule",
                        "reschedule.fee_amount",
                        "reschedule.target_available",
                        "reschedule.remaining",
                    ],
                ),
            ],
            respond=["可以改期，改期费 12.8 元，目标日期还有余位。"],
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


# --- 场景目录 ---


def test_scenario_catalog_has_single_full_flow():
    scenarios = runner.list_scenarios()
    assert [item["id"] for item in scenarios] == ["order-full-flow"]
    assert {item["category"] for item in scenarios} == {"order_query"}
    assert scenarios[0]["category_label"] == "订单查询"
    assert len(scenarios[0]["turns"]) == 8


def test_demo_api_scenarios_and_reset(client, seeded):
    listing = client.get("/api/demo/scenarios")
    assert listing.status_code == 200
    scenarios = listing.json()["scenarios"]
    assert len(scenarios) == 1
    assert scenarios[0]["id"] == "order-full-flow"
    assert len(scenarios[0]["turns"]) == 8

    reset = client.post("/api/demo/scenarios/order-full-flow/reset")
    assert reset.status_code == 200
    session_id = reset.json()["session_id"]
    assert session_id.startswith("S-demo-run-order-full-flow-")
    state = client.get(
        "/api/demo/scenarios/order-full-flow/state", params={"session_id": session_id}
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
        "reschedule.fee_amount",
        "reschedule.target_available",
        "reschedule.remaining",
        "product.entry_method",
        "product.needs_reservation",
        "refund_ticket.ticket_no",
        "refund_ticket.status_text",
        "refund_ticket.updated_at",
    } <= fact_keys

    event_types = {event["type"] for event in results[-1]["events"]}
    assert {"handoff", "tool_call", "tool_result", "think_decision"} <= event_types


def test_full_flow_reset_cleans_demo_session(db, seeded, monkeypatch):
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


def test_demo_api_step_returns_ui_snapshot(client, seeded, db, monkeypatch):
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
    reset = client.post("/api/demo/scenarios/order-full-flow/reset")
    session_id = reset.json()["session_id"]
    step = client.post(
        "/api/demo/scenarios/order-full-flow/step",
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


def test_demo_trace_contains_turn_run_for_panel(db, seeded, monkeypatch):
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
