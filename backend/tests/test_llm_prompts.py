"""提示词版本落库 + 运行时读取/覆盖：settings API、DB 优先回落、ContextVar 覆盖。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.agent.core import llm_config, nodes, prompts
from app.agent.graph import _prompt_trace_version
from app.db import get_db
from app.main import app
from app.models import LLMNodePrompt


@pytest.fixture(autouse=True)
def _clean_runtime_overrides():
    yield
    prompts.clear_prompt_overrides()
    llm_config.clear_run_override()


@pytest.fixture()
def client(db):
    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


def _auth(client, email, password="demo1234"):
    response = client.post(
        "/api/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _add_prompt(db, node_id: str, version: str, body: str, current: bool = False):
    row = LLMNodePrompt(
        node_id=node_id,
        version=version,
        body=body,
        is_current=current,
        created_by="测试",
    )
    db.add(row)
    db.commit()
    return row


# --- 读取：DB 当前版本优先，取不到回落代码常量 ---


def test_code_baseline_when_no_db_rows(db):
    assert prompts.get_system_prompt(db, "safety") == (
        prompts.SAFETY_SYSTEM,
        "safety-v1",
    )
    assert prompts.get_system_prompt(db, "route") == (
        prompts.ROUTE_SYSTEM,
        "route-v1",
    )
    assert prompts.get_system_prompt(db, "think") == (
        prompts.THINK_SYSTEM,
        "think-v6",
    )
    assert prompts.get_system_prompt(db, "respond") == (
        prompts.RESPOND_SYSTEM,
        "respond-v3",
    )


def test_unknown_node_prompt_rejected(db):
    for node_id in ("ask", "handoff", "planner", "unknown"):
        with pytest.raises(KeyError):
            prompts.get_system_prompt(db, node_id)


def test_db_current_version_wins(db):
    _add_prompt(db, "think", "think-v6", "旧版本")
    _add_prompt(db, "think", "think-v7", "DB 当前 think", current=True)
    assert prompts.get_system_prompt(db, "think") == ("DB 当前 think", "think-v7")
    # 其他节点不受影响
    assert prompts.get_system_prompt(db, "respond")[1] == "respond-v3"


# --- 运行期指定版本：优先 DB 查得到的那一版，查不到回落代码常量 ---


def test_prompt_override_uses_db_version(db):
    _add_prompt(db, "think", "think-v7", "DB 当前", current=True)
    _add_prompt(db, "think", "think-v8", "指定版本")
    prompts.set_prompt_overrides({"think": "think-v8"})
    assert prompts.get_system_prompt(db, "think") == ("指定版本", "think-v8")
    # 未指定的节点仍取 DB 当前版本
    assert prompts.get_system_prompt(db, "safety")[1] == "safety-v1"


def test_prompt_override_missing_version_falls_back_to_code(db):
    _add_prompt(db, "think", "think-v7", "DB 当前", current=True)
    prompts.set_prompt_overrides({"think": "think-v99"})
    assert prompts.get_system_prompt(db, "think") == (
        prompts.THINK_SYSTEM,
        "think-v6",
    )
    prompts.clear_prompt_overrides()
    assert prompts.get_system_prompt(db, "think") == ("DB 当前", "think-v7")


def test_prompt_override_clear_restores_current(db):
    _add_prompt(db, "respond", "respond-v3", "DB respond", current=True)
    prompts.set_prompt_overrides({"respond": "respond-v3"})
    assert prompts.get_system_prompt(db, "respond") == ("DB respond", "respond-v3")
    prompts.clear_prompt_overrides()
    assert prompts.get_system_prompt(db, "respond") == ("DB respond", "respond-v3")
    # 清空后再指定空 dict 等价于不覆盖
    prompts.set_prompt_overrides({})
    assert prompts.get_system_prompt(db, "respond") == ("DB respond", "respond-v3")


# --- 节点确实按 get_system_prompt 取提示词 ---


def test_safety_node_uses_db_current_prompt(db):
    _add_prompt(db, "safety", "safety-v2", "DB 安全提示词", current=True)
    calls: list[list[dict]] = []

    def fake_complete(db_, messages, **kwargs):
        calls.append(messages)
        return json.dumps({"category": "pass", "confidence": 0.9, "reason": "正常"})

    state = {
        "session_id": "S-prompt-db",
        "message": "订单 8821 到哪了",
        "message_id": 1,
        "history": [],
        "session_state": {},
        "act_count": 0,
        "verify_bounces": 0,
    }
    result = nodes.safety_node(state, db, fake_complete)
    assert result["safety_action"] == "pass"
    assert calls[0][0] == {"role": "system", "content": "DB 安全提示词"}


def test_trace_prompt_version_uses_actual_versions(db):
    _add_prompt(db, "think", "think-v7", "DB think", current=True)
    _add_prompt(db, "respond", "respond-v3", "DB respond", current=True)
    assert _prompt_trace_version(db) == "think@think-v7/respond@respond-v3"
    prompts.set_prompt_overrides({"think": "think-v7", "respond": "respond-v3"})
    assert _prompt_trace_version(db) == "think@think-v7/respond@respond-v3"


# --- llm_config 运行期参数覆盖：覆盖值 > 节点配置；显式 kwargs 最优先 ---


@pytest.fixture()
def captured_chat(monkeypatch):
    captured: dict = {}

    def fake_chat_completion(db, messages, **kwargs):
        captured.update(kwargs)
        return "OK"

    monkeypatch.setattr(llm_config, "chat_completion", fake_chat_completion)
    return captured


def test_run_override_beats_node_config(db, captured_chat):
    llm_config.save_node_config(
        db, "respond", {"temperature": 0.9, "max_tokens": 1200, "timeout_s": 90}
    )
    llm_config.set_run_override(
        {"temperature": 0.1, "max_tokens": 500, "timeout_s": 60}
    )
    assert llm_config.complete_for(db, [{"role": "user", "content": "hi"}], node_id="respond") == "OK"
    assert captured_chat["temperature"] == 0.1
    assert captured_chat["max_tokens"] == 500
    assert captured_chat["timeout"] == 60


def test_run_override_cleared_restores_node_config(db, captured_chat):
    llm_config.save_node_config(db, "respond", {"temperature": 0.9})
    llm_config.set_run_override({"temperature": 0.1})
    llm_config.complete_for(db, [], node_id="respond")
    assert captured_chat["temperature"] == 0.1
    llm_config.clear_run_override()
    llm_config.complete_for(db, [], node_id="respond")
    assert captured_chat["temperature"] == 0.9
    assert captured_chat["max_tokens"] == 4096
    assert captured_chat["timeout"] == 120


def test_explicit_kwargs_beat_run_override(db, captured_chat):
    llm_config.set_run_override({"temperature": 0.1, "max_tokens": 500})
    llm_config.complete_for(db, [], node_id="think", temperature=0.7)
    assert captured_chat["temperature"] == 0.7
    assert captured_chat["max_tokens"] == 500


def test_run_override_ignores_unsupported_fields():
    llm_config.set_run_override(
        {"model": "other-model", "enabled": False, "temperature": 0.2}
    )
    assert llm_config.get_run_override() == {"temperature": 0.2}
    llm_config.set_run_override({"temperature": None})
    assert llm_config.get_run_override() == {}
    llm_config.clear_run_override()
    assert llm_config.get_run_override() == {}


# --- settings API：新建 / 列表 / 激活（互斥）/ 权限 / 校验 ---


def test_prompt_versions_crud_and_activate(client, db, seeded):
    headers = _auth(client, "supervisor@test.local")

    created = client.post(
        "/api/settings/llm-nodes/think/prompts",
        json={"version": "think-v7", "body": "新 think 提示词"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()["prompt"]
    assert body["node_id"] == "think"
    assert body["version"] == "think-v7"
    assert body["body"] == "新 think 提示词"
    assert body["is_current"] is False  # 新建不自动生效，激活是独立动作
    assert body["created_by"] == "林主管"
    assert body["created_at"]

    assert (
        client.post(
            "/api/settings/llm-nodes/think/prompts",
            json={"version": "think-v8", "body": "第二版"},
            headers=headers,
        ).status_code
        == 200
    )

    listing = client.get("/api/settings/llm-nodes/think/prompts", headers=headers)
    assert listing.status_code == 200
    data = listing.json()
    assert data["node_id"] == "think"
    assert data["current_version"] == ""  # 还没有激活任何版本
    versions = [item["version"] for item in data["prompts"]]
    assert versions == ["think-v8", "think-v7"]  # 新的在前

    first = client.post(
        "/api/settings/llm-nodes/think/prompts/think-v7/activate", headers=headers
    )
    assert first.status_code == 200, first.text
    assert first.json()["prompt"]["is_current"] is True
    # 激活后 agent 实际读 DB 当前版本
    assert prompts.get_system_prompt(db, "think") == ("新 think 提示词", "think-v7")
    listing = client.get("/api/settings/llm-nodes/think/prompts", headers=headers).json()
    assert listing["current_version"] == "think-v7"

    second = client.post(
        "/api/settings/llm-nodes/think/prompts/think-v8/activate", headers=headers
    )
    assert second.status_code == 200
    rows = {
        row.version: row
        for row in db.query(LLMNodePrompt).filter(LLMNodePrompt.node_id == "think").all()
    }
    assert rows["think-v8"].is_current is True
    assert rows["think-v7"].is_current is False
    assert sum(1 for row in rows.values() if row.is_current) == 1

    # 再激活一次同一版本：保持唯一 current
    again = client.post(
        "/api/settings/llm-nodes/think/prompts/think-v8/activate", headers=headers
    )
    assert again.status_code == 200
    assert (
        db.query(LLMNodePrompt)
        .filter(LLMNodePrompt.node_id == "think", LLMNodePrompt.is_current.is_(True))
        .count()
        == 1
    )


def test_prompt_versions_are_per_node(client, seeded):
    headers = _auth(client, "supervisor@test.local")
    client.post(
        "/api/settings/llm-nodes/think/prompts",
        json={"version": "think-v7", "body": "think 新版"},
        headers=headers,
    )
    client.post(
        "/api/settings/llm-nodes/think/prompts/think-v7/activate", headers=headers
    )
    listing = client.get("/api/settings/llm-nodes/respond/prompts", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["prompts"] == []
    assert listing.json()["current_version"] == ""


def test_prompt_unknown_node_404(client, seeded):
    headers = _auth(client, "supervisor@test.local")
    for node_id in ("ask", "handoff", "planner", "unknown"):
        assert (
            client.get(
                f"/api/settings/llm-nodes/{node_id}/prompts", headers=headers
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/settings/llm-nodes/{node_id}/prompts",
                json={"version": "v1", "body": "x"},
                headers=headers,
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/settings/llm-nodes/{node_id}/prompts/v1/activate",
                headers=headers,
            ).status_code
            == 404
        )


def test_prompt_invalid_params_400(client, db, seeded):
    headers = _auth(client, "supervisor@test.local")
    cases = [
        {"version": "", "body": "x"},
        {"version": "   ", "body": "x"},
        {"version": "v" * 51, "body": "x"},
        {"version": "v1", "body": ""},
        {"version": "v1", "body": "   "},
        {},
    ]
    for payload in cases:
        response = client.post(
            "/api/settings/llm-nodes/think/prompts",
            json=payload,
            headers=headers,
        )
        assert response.status_code == 400, (payload, response.text)
    assert db.query(LLMNodePrompt).count() == 0


def test_prompt_duplicate_version_409(client, seeded):
    headers = _auth(client, "supervisor@test.local")
    payload = {"version": "think-v7", "body": "x"}
    assert (
        client.post(
            "/api/settings/llm-nodes/think/prompts", json=payload, headers=headers
        ).status_code
        == 200
    )
    duplicate = client.post(
        "/api/settings/llm-nodes/think/prompts", json=payload, headers=headers
    )
    assert duplicate.status_code == 409


def test_prompt_activate_unknown_version_404(client, seeded):
    headers = _auth(client, "supervisor@test.local")
    response = client.post(
        "/api/settings/llm-nodes/think/prompts/think-v99/activate", headers=headers
    )
    assert response.status_code == 404


def test_agent_cannot_manage_prompts(client, seeded):
    headers = _auth(client, "agent@test.local")
    assert (
        client.get("/api/settings/llm-nodes/think/prompts", headers=headers).status_code
        == 403
    )
    assert (
        client.post(
            "/api/settings/llm-nodes/think/prompts",
            json={"version": "think-v7", "body": "x"},
            headers=headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/settings/llm-nodes/think/prompts/think-v7/activate",
            headers=headers,
        ).status_code
        == 403
    )
