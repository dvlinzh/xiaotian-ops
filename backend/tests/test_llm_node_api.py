"""开发者节点配置 API：新主链只有 safety/route/think/respond 四个节点。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from app.models import LLMNodeConfigEvent, User
from app.permissions import defaults_for
from app.security import hash_password

DEVELOPER_EMAIL = "dev@test.local"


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


def _auth(client, db, email=DEVELOPER_EMAIL, password="demo1234"):
    """登录按工号；seeded 用户没有工号和权限表，这里补默认值再登。"""
    user = db.query(User).filter(User.email == email).first()
    if user is None and email == DEVELOPER_EMAIL:
        user = User(
            email=DEVELOPER_EMAIL,
            employee_no="D001",
            password_hash=hash_password(password),
            name="开发者",
            role="developer",
            status="online",
            permissions=json.dumps(defaults_for("developer")),
        )
        db.add(user)
        db.commit()
    if user is not None:
        if not user.employee_no:
            user.employee_no = "D001" if user.role == "developer" else "A001"
        if not user.permissions:
            user.permissions = json.dumps(defaults_for(user.role))
        db.commit()
    employee_no = user.employee_no if user is not None else ""
    response = client.post(
        "/api/auth/login", json={"employee_no": employee_no, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_developer_reads_node_configs(client, db, seeded):
    headers = _auth(client, db)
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


def test_developer_updates_node_config_with_audit(client, db, seeded):
    headers = _auth(client, db)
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


def test_invalid_node_values_rejected(client, db, seeded):
    headers = _auth(client, db)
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


def test_agent_cannot_access_node_configs(client, db, seeded):
    headers = _auth(client, db, "agent@test.local")
    assert client.get("/api/settings/llm-nodes", headers=headers).status_code == 403
    assert (
        client.put(
            "/api/settings/llm-nodes/think",
            json={"temperature": 0.5},
            headers=headers,
        ).status_code
        == 403
    )


def test_node_config_drafts_are_published_all_at_once(client, db, seeded):
    headers = _auth(client, db)

    # 存两份草稿：线上不受影响
    think = client.put(
        "/api/settings/llm-node-config-drafts/think",
        json={"temperature": 0.7, "max_tokens": 2048},
        headers=headers,
    )
    assert think.status_code == 200, think.text
    assert think.json()["values"]["temperature"] == 0.7
    respond = client.put(
        "/api/settings/llm-node-config-drafts/respond",
        json={"temperature": 0.2, "max_tokens": 1024, "timeout_s": 90},
        headers=headers,
    )
    assert respond.status_code == 200, respond.text

    live = client.get("/api/settings/llm-nodes", headers=headers).json()
    live_think = next(item for item in live if item["node_id"] == "think")
    live_respond = next(item for item in live if item["node_id"] == "respond")
    assert live_think["temperature"] == 0.0
    assert live_think["max_tokens"] == 8192
    assert live_respond["temperature"] == 0.4
    assert db.query(LLMNodeConfigEvent).count() == 0

    drafts = client.get("/api/settings/llm-node-config-drafts", headers=headers).json()
    assert [item["node_id"] for item in drafts] == ["think", "respond"]
    assert drafts[0]["updated_by"] == "开发者"

    # 整页发布：两份草稿一起生效，草稿清空，逐节点写审计
    published = client.post(
        "/api/settings/llm-node-config-drafts/publish", headers=headers
    )
    assert published.status_code == 200, published.text
    assert published.json()["published"] == ["think", "respond"]

    live = client.get("/api/settings/llm-nodes", headers=headers).json()
    live_think = next(item for item in live if item["node_id"] == "think")
    live_respond = next(item for item in live if item["node_id"] == "respond")
    assert live_think["temperature"] == 0.7
    assert live_think["max_tokens"] == 2048
    assert live_respond["temperature"] == 0.2
    assert live_respond["timeout_s"] == 90
    assert client.get("/api/settings/llm-node-config-drafts", headers=headers).json() == []

    events = (
        db.query(LLMNodeConfigEvent)
        .order_by(LLMNodeConfigEvent.id.asc())
        .all()
    )
    assert [event.node_id for event in events] == ["think", "respond"]
    assert events[0].before["max_tokens"] == 8192
    assert events[0].after["max_tokens"] == 2048


def test_agent_cannot_save_or_publish_node_config_drafts(client, db, seeded):
    headers = _auth(client, db, "agent@test.local")
    assert (
        client.put(
            "/api/settings/llm-node-config-drafts/think",
            json={"temperature": 0.5},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/settings/llm-node-config-drafts/publish", headers=headers
        ).status_code
        == 403
    )


def test_node_config_history_api_and_save_as_draft(client, db, seeded):
    headers = _auth(client, db)

    for temperature in (0.5, 0.6):
        saved = client.put(
            "/api/settings/llm-node-config-drafts/think",
            json={"temperature": temperature},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        published = client.post(
            "/api/settings/llm-node-config-drafts/publish", headers=headers
        )
        assert published.status_code == 200, published.text

    history = client.get(
        "/api/settings/llm-nodes/think/config-versions", headers=headers
    )
    assert history.status_code == 200, history.text
    versions = history.json()["versions"]
    assert len(versions) == 1
    assert versions[0]["temperature"] == 0.5

    restored = client.post(
        f"/api/settings/llm-nodes/think/config-versions/{versions[0]['id']}/draft",
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["values"]["temperature"] == 0.5

    live = client.get("/api/settings/llm-nodes", headers=headers).json()
    live_think = next(item for item in live if item["node_id"] == "think")
    assert live_think["temperature"] == 0.6
