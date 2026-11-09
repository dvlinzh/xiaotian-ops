"""主管节点配置 API：新主链只有 safety/route/think/respond 四个节点。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from app.models import LLMNodeConfigEvent


@pytest.fixture()
def client(db):
    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def _auth(client, email, password="demo1234"):
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_supervisor_reads_node_configs(client, seeded):
    headers = _auth(client, "supervisor@test.local")
    response = client.get("/api/settings/llm-nodes", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert {item["node_id"] for item in body} == {
        "safety",
        "route",
        "think",
        "respond",
    }
    think = next(item for item in body if item["node_id"] == "think")
    assert think["max_tokens"] == 8192
    assert think["timeout_s"] == 180
    assert think["enabled"] is True
    assert "api_key" not in json.dumps(body, ensure_ascii=False)


def test_supervisor_updates_node_config_with_audit(client, db, seeded):
    headers = _auth(client, "supervisor@test.local")
    response = client.put(
        "/api/settings/llm-nodes/think",
        json={"temperature": 0.5, "max_tokens": 4096},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["temperature"] == 0.5
    assert body["max_tokens"] == 4096
    assert body["timeout_s"] == 180  # 未覆盖字段保持默认

    events = db.query(LLMNodeConfigEvent).all()
    assert len(events) == 1
    assert events[0].node_id == "think"
    assert events[0].before["max_tokens"] == 8192
    assert events[0].after["max_tokens"] == 4096

    # 其他节点不受影响
    listing = client.get("/api/settings/llm-nodes", headers=headers).json()
    respond = next(item for item in listing if item["node_id"] == "respond")
    assert respond["max_tokens"] == 4096


def test_invalid_node_values_rejected(client, seeded):
    headers = _auth(client, "supervisor@test.local")
    assert (
        client.put(
            "/api/settings/llm-nodes/route",
            json={"temperature": 5},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/settings/llm-nodes/route",
            json={"timeout_s": 1},
            headers=headers,
        ).status_code
        == 422
    )
    # 旧 planner/output_guard 配置行不再被识别
    for node_id in ("planner", "output_guard", "unknown"):
        assert (
            client.put(
                f"/api/settings/llm-nodes/{node_id}",
                json={"temperature": 0.5},
                headers=headers,
            ).status_code
            == 404
        )


def test_agent_cannot_access_node_configs(client, seeded):
    headers = _auth(client, "agent@test.local")
    assert client.get("/api/settings/llm-nodes", headers=headers).status_code == 403
    assert (
        client.put(
            "/api/settings/llm-nodes/think",
            json={"temperature": 0.5},
            headers=headers,
        ).status_code
        == 403
    )
