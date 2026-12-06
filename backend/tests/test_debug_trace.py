"""调试轨迹与 debug 接口：节点/模型调用记录、快照落 trace、可见性与脱敏。"""

from __future__ import annotations

import json

import pytest

from app.agent.core import debug as core_debug
from app.agent.graph import run_chat
from app.models import AgentTrace

SHOWCASE_SESSION = "S-showcase-run-order-query-debug01"


class FakeModel:
    """按 node_id 排队的假模型，与 test_core_graph.GraphFake 同形。"""

    def __init__(self, **queues):
        self.queues = {key: list(value) for key, value in queues.items()}
        self.calls: list[str | None] = []

    def __call__(self, db, messages, node_id=None, **kwargs):
        del db, kwargs
        self.calls.append(node_id)
        queue = self.queues.get(node_id) or []
        if not queue:
            raise RuntimeError(f"假模型没有为 {node_id} 准备输出")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


SAFE_PASS = _json({"category": "pass", "confidence": 0.9, "reason": "正常咨询"})
ROUTE_SLOW = _json(
    {
        "route": "slow",
        "confidence": 0.95,
        "reason": "读后台",
        "risk_flags": ["order"],
        "doc_query": "",
    }
)


def _think(action: str, **payload) -> str:
    """复用节点测试的 think-v3 构造器，保证 debug fake 契约一致。"""
    from tests.test_core_nodes import _think as build_think

    return build_think(action, **payload)


def _order_query_fake() -> FakeModel:
    return FakeModel(
        safety=[SAFE_PASS],
        route=[ROUTE_SLOW],
        think=[
            _think(
                "tool",
                slots=[{"slot": "order_no", "value": "8821", "quote": "订单 8821"}],
                plan={"tool": "get_order", "args": {}},
            ),
            _think(
                "reply",
                reply_intent={"order_no": "8821", "fields": ["order.status"]},
            ),
        ],
        respond=["查到订单 8821，当前状态是待出行。"],
    )


def _run(db, session_id: str) -> dict:
    return run_chat(
        db, session_id, "帮我查订单 8821", complete=_order_query_fake()
    )


def _debug_of_last_trace(db, session_id: str) -> dict:
    trace = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.id.desc())
        .first()
    )
    assert trace is not None
    return (trace.reply_meta or {}).get("debug")


@pytest.fixture()
def agent_headers(client, seeded):
    response = client.post(
        "/api/auth/login",
        json={"employee_no": "1000000", "password": "showcase1234"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# --- 轨迹采集 ---


def test_showcase_session_records_nodes_and_model_calls(db, seeded):
    result = _run(db, SHOWCASE_SESSION)
    assert result["reply"]

    payload = _debug_of_last_trace(db, SHOWCASE_SESSION)
    assert payload is not None
    assert payload["message"] == "帮我查订单 8821"
    assert payload["message_id"] == result["message_id"]
    assert payload["reply_message_id"] == result["reply_message_id"]
    assert payload["route"] == "slow"
    assert payload["handling_mode"] == "ai"
    assert payload["handoff"] is False

    node_names = [node["name"] for node in payload["nodes"]]
    assert node_names == [
        "safety",
        "route",
        "think",
        "act",
        "think",
        "verify",
        "respond",
    ]
    assert all(node["ms"] >= 0 for node in payload["nodes"])
    assert all(node["keys"] for node in payload["nodes"])  # 每个节点返回了 state 键

    model_node_ids = [call["node_id"] for call in payload["model_calls"]]
    assert model_node_ids == ["safety", "route", "think", "think", "respond"]
    first_call = payload["model_calls"][0]
    assert first_call["messages"][0]["role"] == "system"
    assert first_call["messages"][0]["content"]  # 提示词原文可见（本地调试）
    assert isinstance(first_call["ms"], (int, float))
    assert first_call["raw"]
    assert first_call["error"] is None

    snapshots = payload["snapshots"]
    assert snapshots["safety_action"] == "pass"
    assert snapshots["route"] == "slow"
    assert snapshots["think_decision"] == "reply"
    assert snapshots["reply_mode"] == "reply"
    assert snapshots["verify_result"]["passed"] is True
    # 本轮 ReAct 运行状态随 trace 归档：理解/计划/观察/完成度
    turn_run = snapshots["turn_run"]
    assert turn_run["understanding"]["intent"] == "order_query"
    assert turn_run["plan"]["steps"] == ["get_order"]
    assert [obs["tool"] for obs in turn_run["observations"]] == ["get_order"]
    assert turn_run["attempts"] == 1
    assert turn_run["ready_to_reply"] is True
    assert snapshots["understanding"]["capabilities_needed"] == ["order_query"]

    assert [task["sop"] for task in payload["tasks"]] == ["order_query"]
    facts = {fact["key"]: fact["value"] for fact in payload["facts"]}
    assert facts["order.order_no"] == "8821"
    assert facts["order.status"] == "待出行"
    event_types = [event["type"] for event in payload["events"]]
    assert "route_decision" in event_types
    assert "think_decision" in event_types
    assert "tool_call" in event_types
    assert "tool_result" in event_types
    assert "verify" in event_types
    assert payload["created_at"]

    # 一轮结束 contextvar 已清理，不泄漏到下一轮
    assert core_debug.current_recorder() is None


def test_showcase_session_records_model_error(db, seeded):
    session_id = "S-showcase-run-order-query-debug02"
    result = run_chat(
        db,
        session_id,
        "普通消息",
        complete=FakeModel(
            safety=[RuntimeError("timeout"), ValueError("bad json")]
        ),
    )
    assert result["handoff"] is True
    payload = _debug_of_last_trace(db, session_id)
    safety_calls = [
        call for call in payload["model_calls"] if call["node_id"] == "safety"
    ]
    assert len(safety_calls) == 2
    assert safety_calls[0]["error"]["type"] == "RuntimeError"
    assert safety_calls[1]["error"]["type"] == "ValueError"
    assert payload["snapshots"]["handoff_reason"] == "semantic_unavailable"
    node_names = [node["name"] for node in payload["nodes"]]
    assert node_names == ["safety", "handoff"]


def test_ordinary_session_records_debug_by_default(db, seeded):
    """过程展示常驻：普通会话默认也采集轨迹（无需演示会话前缀）。"""
    result = _run(db, "S-normal-default")
    assert result["reply"]
    payload = _debug_of_last_trace(db, "S-normal-default")
    assert payload is not None
    assert payload["message"] == "帮我查订单 8821"
    assert payload["nodes"]
    assert payload["model_calls"]


def test_ordinary_session_with_console_disabled_has_no_debug_payload(db, seeded, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "debug_console", False)
    result = _run(db, "S-normal-off")
    assert result["reply"]
    assert _debug_of_last_trace(db, "S-normal-off") is None


# --- 调试接口 ---


def test_debug_api_showcase_session_returns_turns(client, db, seeded, agent_headers):
    _run(db, SHOWCASE_SESSION)
    response = client.get(
        f"/api/chat/{SHOWCASE_SESSION}/debug?limit=10", headers=agent_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enabled"] is True
    assert len(body["turns"]) == 1
    turn = body["turns"][0]
    assert set(
        [
            "message_id",
            "reply_message_id",
            "reply",
            "route",
            "handling_mode",
            "handoff",
            "nodes",
            "model_calls",
            "snapshots",
            "tasks",
            "facts",
            "events",
            "created_at",
        ]
    ) <= set(turn)
    assert turn["nodes"][0]["name"] == "safety"


def test_debug_api_ordinary_session_disabled_returns_empty(
    client, db, seeded, monkeypatch, agent_headers
):
    from app.config import settings

    monkeypatch.setattr(settings, "debug_console", False)
    _run(db, "S-normal-disabled")
    response = client.get(
        "/api/chat/S-normal-disabled/debug", headers=agent_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is False
    assert body["turns"] == []


def test_debug_api_disabled_even_for_showcase_session(
    client, db, seeded, monkeypatch, agent_headers
):
    """DEBUG_CONSOLE=0 统一关闭，演示会话也不返回轨迹。"""
    from app.config import settings

    monkeypatch.setattr(settings, "debug_console", False)
    _run(db, "S-showcase-run-order-query-off")
    response = client.get(
        "/api/chat/S-showcase-run-order-query-off/debug", headers=agent_headers
    )
    body = response.json()
    assert body["enabled"] is False
    assert body["turns"] == []


def test_debug_api_ordinary_session_enabled_by_default(client, db, seeded, agent_headers):
    _run(db, "S-normal-enabled")
    response = client.get("/api/chat/S-normal-enabled/debug", headers=agent_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert len(body["turns"]) == 1


def test_debug_api_limit_returns_latest_turns(client, db, seeded, agent_headers):
    _run(db, "S-showcase-run-order-query-limit")
    run_chat(
        db,
        "S-showcase-run-order-query-limit",
        "再查一次订单 8821",
        complete=FakeModel(
            safety=[SAFE_PASS],
            route=[ROUTE_SLOW],
            think=[
                _think(
                    "tool",
                    slots=[{"slot": "order_no", "value": "8821", "quote": "订单 8821"}],
                    plan={"tool": "get_order", "args": {}},
                ),
                _think(
                    "reply",
                    reply_intent={"order_no": "8821", "fields": ["order.status"]},
                ),
            ],
            respond=["订单 8821 当前状态是待出行。"],
        ),
    )
    response = client.get(
        "/api/chat/S-showcase-run-order-query-limit/debug?limit=1",
        headers=agent_headers,
    )
    body = response.json()
    assert body["enabled"] is True
    assert len(body["turns"]) == 1
    # 最新一轮在前
    assert body["turns"][0]["message"] == "再查一次订单 8821"


def test_debug_api_unknown_showcase_session_returns_empty(client, db, agent_headers):
    response = client.get(
        "/api/chat/S-showcase-run-not-exists/debug", headers=agent_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["turns"] == []
    assert body["reason"] == "session_not_found"


def test_debug_api_sanitizes_phone_number(client, db, seeded, agent_headers):
    session_id = "S-showcase-run-order-query-phone"
    run_chat(
        db,
        session_id,
        "手机号 13800008821 查订单",
        complete=FakeModel(
            safety=[SAFE_PASS],
            route=[ROUTE_SLOW],
            think=[
                _think(
                    "tool",
                    slots=[
                        {
                            "slot": "phone",
                            "value": "13800008821",
                            "quote": "13800008821",
                        }
                    ],
                    plan={"tool": "list_orders", "args": {"phone": "13800008821"}},
                ),
                _think(
                    "ask",
                    ask_intent={"type": "confirm_candidate", "slot": "candidate"},
                ),
            ],
        ),
    )
    response = client.get(f"/api/chat/{session_id}/debug", headers=agent_headers)
    body = response.json()
    assert body["enabled"] is True
    text = json.dumps(body, ensure_ascii=False)
    assert "13800008821" not in text
    assert "138****8821" in text
    task_slots = body["turns"][0]["tasks"][0]["slots"]
    assert task_slots["phone"] == "138****8821"
