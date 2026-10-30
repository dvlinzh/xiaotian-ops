"""演示器：只含订单查询场景、左侧浮层逐句执行的接口、断言失败停在当前步、重置清理。

演示器内部调用 ``agent.graph.run_chat``；测试通过 monkeypatch ``runner.run_chat``
注入 fake complete（节点级脚本），不访问外部模型。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.agent.graph import run_chat
from app.demo import runner
from app.models import ChatSession, ConversationTask, Order

PHONE = "13800008821"

SAFETY_PASS = json.dumps(
    {"category": "pass", "confidence": 0.02, "reason": ""}, ensure_ascii=False
)
ROUTE_SLOW = json.dumps(
    {
        "route": "slow",
        "confidence": 0.95,
        "reason": "需要读后台订单",
        "risk_flags": ["order"],
        "doc_query": "",
    },
    ensure_ascii=False,
)
ASK_REPLY = "麻烦您把订单号发我一下，我帮您查～"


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


def think_tool(tool: str, args: dict, *, slots=(), stage="looking_up") -> str:
    return json_text(
        {
            "action": "tool",
            "sop": "order_query",
            "slots": list(slots),
            "task_updates": {"stage": stage, "next_step": "读取订单信息"},
            "plan": {"tool": tool, "args": args},
        }
    )


def think_ask(question_type: str, slot_name: str, hint: str, *, stage="collecting") -> str:
    return json_text(
        {
            "action": "ask",
            "sop": "order_query",
            "task_updates": {"stage": stage, "next_step": "等待顾客补充信息"},
            "ask_intent": {"type": question_type, "slot": slot_name, "question_hint": hint},
        }
    )


def think_reply(order_no: str, fields, *, slots=()) -> str:
    return json_text(
        {
            "action": "reply",
            "sop": "order_query",
            "slots": list(slots),
            "task_updates": {"stage": "replying", "next_step": "回复订单信息"},
            "reply_intent": {"order_no": order_no, "fields": list(fields)},
        }
    )


def think_handoff(reason: str, *, sop: str | None = None) -> str:
    payload = {"action": "handoff", "handoff_reason": reason}
    if sop is not None:
        payload["sop"] = sop
    return json_text(payload)


def failed_names(result: dict) -> set[str]:
    return {check["name"] for check in result["checks"] if not check["ok"]}


def task_row(db, session_id: str) -> ConversationTask | None:
    return (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.id.desc())
        .first()
    )


# --- 场景目录 ---


def test_scenario_catalog_only_order_query():
    scenarios = runner.list_scenarios()
    assert [item["id"] for item in scenarios] == [
        "order-lookup",
        "order-phone-candidates",
        "order-missing-id",
        "order-not-found",
        "order-handoff",
    ]
    assert {item["category"] for item in scenarios} == {"order_query"}
    assert all(item["category_label"] == "订单查询" for item in scenarios)
    assert all(1 <= len(item["turns"]) <= 2 for item in scenarios)


def test_demo_api_scenarios_and_reset(client, seeded):
    listing = client.get("/api/demo/scenarios")
    assert listing.status_code == 200
    scenarios = listing.json()["scenarios"]
    assert len(scenarios) == 5
    assert {item["category"] for item in scenarios} == {"order_query"}

    reset = client.post("/api/demo/scenarios/order-lookup/reset")
    assert reset.status_code == 200
    session_id = reset.json()["session_id"]
    assert session_id.startswith("S-demo-run-order-lookup-")
    state = client.get(
        "/api/demo/scenarios/order-lookup/state", params={"session_id": session_id}
    )
    assert state.status_code == 200
    snapshot = state.json()
    assert snapshot["handling_mode"] == "ai"
    assert snapshot["messages"] == []
    assert snapshot["task"] == {}
    assert snapshot["facts"] == []


def test_demo_api_step_returns_ui_snapshot(client, seeded, monkeypatch):
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[
                    think_tool(
                        "get_order",
                        {"order_no": "8821"},
                        slots=[slot("order_no", "8821", "订单 8821")],
                    ),
                    think_reply("8821", ["status", "travel_time"]),
                ],
                respond=["查到订单 8821，状态是待出行。"],
            )
        ],
    )

    reset = client.post("/api/demo/scenarios/order-lookup/reset")
    assert reset.status_code == 200
    session_id = reset.json()["session_id"]
    step = client.post(
        "/api/demo/scenarios/order-lookup/step",
        json={"session_id": session_id, "index": 0},
    )
    assert step.status_code == 200
    payload = step.json()
    assert payload["ok"] is True
    assert payload["done"] is True
    assert payload["handling_mode"] == "ai"
    for key in ("messages", "task", "facts", "events", "workbench", "checks", "reply"):
        assert key in payload
    assert [message["role"] for message in payload["messages"]] == ["user", "bot"]
    assert set(payload["workbench"]) == {"stage", "status", "pending_question"}


# --- 逐句执行 ---


def test_order_lookup_scenario_passes_and_resets(db, seeded, monkeypatch):
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[
                    think_tool(
                        "get_order",
                        {"order_no": "8821"},
                        slots=[slot("order_no", "8821", "订单 8821")],
                    ),
                    think_reply("8821", ["status", "travel_time"]),
                ],
                respond=["查到订单 8821，状态是待出行，明天 10:00 出行。"],
            )
        ],
    )

    reset = runner.reset_run(db, "order-lookup")
    session_id = reset["session_id"]
    result = runner.run_step(db, "order-lookup", session_id, 0)
    assert result["ok"] is True, [
        check for check in result["checks"] if not check["ok"]
    ]
    assert result["done"] is True
    assert result["handoff"] is False
    assert result["reply"]
    assert result["handling_mode"] == "ai"
    assert result["task"]["sop"] == "order_query"
    assert result["task"]["status"] == "done"
    fact_keys = {fact["key"] for fact in result["facts"]}
    assert {"order.order_no", "order.status"} <= fact_keys
    event_types = {event["type"] for event in result["events"]}
    assert {"route_decision", "think_decision", "tool_call", "tool_result"} <= event_types

    again = runner.reset_run(db, "order-lookup")
    assert again["session_id"] != session_id
    assert db.get(ChatSession, session_id) is None


def test_phone_candidates_scenario_two_turns(db, seeded, monkeypatch):
    for order_no, days in (("8831", 3), ("8832", 5)):
        db.add(
            Order(
                order_no=order_no,
                product_id=seeded.zoo.id,
                customer_name="张女士",
                customer_phone=PHONE,
                travel_time=datetime.utcnow() + timedelta(days=days),
                paid_amount=128.0,
                status="待出行",
            )
        )
    db.commit()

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
                    think_ask(
                        "confirm_candidate",
                        "candidate",
                        "查到 3 笔订单，请确认是哪一笔",
                        stage="confirming",
                    ),
                ],
            ),
            FakeModel(
                think=[
                    think_tool(
                        "get_order",
                        {"order_no": "8821"},
                        slots=[slot("order_no", "8821", "订单 8821")],
                    ),
                    think_reply("8821", ["status", "travel_time"]),
                ],
                respond=["查到订单 8821，状态是待出行。"],
            ),
        ],
    )

    session_id = runner.reset_run(db, "order-phone-candidates")["session_id"]
    first = runner.run_step(db, "order-phone-candidates", session_id, 0)
    assert first["ok"] is True, [c for c in first["checks"] if not c["ok"]]
    assert first["done"] is False
    task = task_row(db, session_id)
    assert task.pending_question["type"] == "confirm_candidate"
    candidates = dict((item["key"], item["value"]) for item in first["facts"])
    assert [item["order_no"] for item in candidates["order.candidates"]] == [
        "8821",
        "8831",
        "8832",
    ]

    second = runner.run_step(db, "order-phone-candidates", session_id, 1)
    assert second["ok"] is True, [c for c in second["checks"] if not c["ok"]]
    assert second["done"] is True
    task = task_row(db, session_id)
    assert task.slots["order_no"] == "8821"
    assert task.slot_evidence["order_no"]["source"] == "candidate"
    assert dict(task.pending_question or {}) == {}


def test_missing_identifier_scenario_asks_then_binds(db, seeded, monkeypatch):
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[think_ask("ask_identifier", "order_no", "请顾客提供订单号")],
                respond=[ASK_REPLY],
            ),
            FakeModel(
                think=[
                    think_tool(
                        "get_order",
                        {"order_no": "8821"},
                        slots=[slot("order_no", "8821", "订单号 8821")],
                    ),
                    think_reply("8821", ["status", "travel_time"]),
                ],
                respond=["查到订单 8821，状态是待出行。"],
            ),
        ],
    )

    session_id = runner.reset_run(db, "order-missing-id")["session_id"]
    first = runner.run_step(db, "order-missing-id", session_id, 0)
    assert first["ok"] is True, [c for c in first["checks"] if not c["ok"]]
    assert first["done"] is False
    assert task_row(db, session_id).pending_question["type"] == "ask_identifier"

    second = runner.run_step(db, "order-missing-id", session_id, 1)
    assert second["ok"] is True, [c for c in second["checks"] if not c["ok"]]
    assert second["done"] is True
    task = task_row(db, session_id)
    assert task.slot_evidence["order_no"]["source"] == "customer"


def test_not_found_scenario_reports_anomaly(db, seeded, monkeypatch):
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[
                    think_tool(
                        "get_order",
                        {"order_no": "9999"},
                        slots=[slot("order_no", "9999", "订单 9999")],
                    ),
                    think_ask("ask_identifier", "order_no", "没查到订单，请核对"),
                ],
                respond=["没有查到订单 9999，麻烦核对一下订单号再发我一次。"],
            )
        ],
    )

    session_id = runner.reset_run(db, "order-not-found")["session_id"]
    result = runner.run_step(db, "order-not-found", session_id, 0)
    assert result["ok"] is True, [c for c in result["checks"] if not c["ok"]]
    assert result["done"] is True
    tool_results = [
        event for event in result["events"] if event["type"] == "tool_result"
    ]
    assert tool_results[-1]["payload"]["anomaly"] == "not_found"
    assert "order.order_no" not in {fact["key"] for fact in result["facts"]}


def test_handoff_scenario_stops_and_resets(db, seeded, monkeypatch):
    install_run_chat(
        monkeypatch, [FakeModel(think=[think_handoff("unsupported_sop")])]
    )

    reset = runner.reset_run(db, "order-handoff")
    session_id = reset["session_id"]
    result = runner.run_step(db, "order-handoff", session_id, 0)
    assert result["ok"] is True, [c for c in result["checks"] if not c["ok"]]
    assert result["done"] is True
    assert result["handoff"] is True
    assert result["handling_mode"] == "waiting_human"
    session = db.get(ChatSession, session_id)
    assert session.handling_mode == "waiting_human"
    assert {"handoff"} <= {event["type"] for event in result["events"]}

    again = runner.reset_run(db, "order-handoff")
    assert again["session_id"] != session_id
    assert (
        db.query(ChatSession)
        .filter(ChatSession.session_id == session_id)
        .count()
        == 0
    )


# --- 断言失败停在当前步 ---


def test_failed_assertion_stops_at_current_step(db, seeded, monkeypatch):
    install_run_chat(
        monkeypatch,
        [
            FakeModel(
                think=[think_ask("ask_identifier", "order_no", "请顾客提供订单号")],
                respond=[ASK_REPLY],
            )
        ],
    )

    session_id = runner.reset_run(db, "order-lookup")["session_id"]
    result = runner.run_step(db, "order-lookup", session_id, 0)
    assert result["ok"] is False
    assert "expected_tools" in failed_names(result)
    assert result["done"] is True


def test_step_rejects_out_of_order(db, seeded):
    session_id = runner.reset_run(db, "order-phone-candidates")["session_id"]
    try:
        runner.run_step(db, "order-phone-candidates", session_id, 1)
    except ValueError as exc:
        assert "不要跳步" in str(exc)
    else:  # pragma: no cover - 防御：跳步必须被拒绝
        raise AssertionError("演示步骤未被拒绝")
