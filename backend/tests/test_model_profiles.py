"""模型提供商 + 模型目录 API：保存/复用/节点快照/密钥不回明文/占用时禁删。"""

from __future__ import annotations

import json

import pytest

from app.models import ModelProfile, ModelProvider, ModelProviderEvent, User
from app.permissions import defaults_for
from app.security import hash_password


@pytest.fixture()
def admin_headers(client, db):
    user = User(
        email="dev@test.local",
        employee_no="D001",
        password_hash=hash_password("demo1234"),
        name="开发者",
        role="developer",
        status="online",
        permissions=json.dumps(defaults_for("developer")),
    )
    db.add(user)
    db.commit()
    response = client.post(
        "/api/auth/login",
        json={"employee_no": "D001", "password": "demo1234"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _payload(**overrides):
    payload = {
        "key": "acme-gateway",
        "name": "Acme 中转",
        "protocol": "openai-chat",
        "vendor": "openai-compatible",
        "base_url": "https://gateway.example/v1",
        "retry_policy": "default",
        "is_custom": True,
        "api_key": "sk-own-key-9999",
        "models": [
            {
                "model": "acme-fast",
                "name": "Acme Fast",
                "context_window": "1M",
                "max_output_tokens": "128K",
                "input_text": True,
                "input_image": True,
                "reasoning_effort": "high",
            },
            {
                "model": "acme-deep",
                "name": "Acme Deep",
                "context_window": "256K",
                "max_output_tokens": "64K",
                "input_text": True,
                "input_image": False,
                "reasoning_effort": "off",
            },
        ],
    }
    payload.update(overrides)
    return payload


def _create(client, headers, **overrides):
    response = client.post(
        "/api/settings/model-providers", headers=headers, json=_payload(**overrides)
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_create_provider_never_returns_key(client, admin_headers, db):
    provider = _create(client, admin_headers)

    assert provider["api_key_set"] is True
    assert provider["api_key_source"] == "provider"
    assert provider["api_key_last4"] == "9999"
    assert "sk-own-key-9999" not in json.dumps(provider)
    assert len(provider["models"]) == 2
    assert provider["models"][0]["reasoning_effort"] == "high"
    row = db.query(ModelProvider).one()
    assert row.api_key_encrypted and "9999" not in row.api_key_encrypted


def test_multiple_providers_and_model_directory(client, admin_headers):
    _create(client, admin_headers)
    _create(
        client,
        admin_headers,
        key="deepseek-official",
        name="DeepSeek",
        vendor="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key="",
        models=[
            {
                "model": "deepseek-chat",
                "name": "DeepSeek-V4.1-Flash",
                "reasoning_effort": "medium",
            }
        ],
    )

    listing = client.get("/api/settings/model-providers", headers=admin_headers).json()
    assert [item["key"] for item in listing] == ["acme-gateway", "deepseek-official"]
    assert listing[1]["models"][0]["model"] == "deepseek-chat"
    assert listing[1]["api_key_source"] in ("global", "none")


def test_select_model_copies_snapshot_and_delete_is_blocked(client, admin_headers):
    provider = _create(client, admin_headers)
    entry = provider["models"][0]

    response = client.put(
        "/api/settings/llm-nodes/safety",
        headers=admin_headers,
        json={
            "model_profile_id": entry["id"],
            "temperature": 0.1,
            "max_tokens": 600,
            "timeout_s": 20,
        },
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["model"] == "acme-fast"
    assert saved["model_profile_id"] == entry["id"]
    assert saved["model_snapshot"]["profile_name"] == "Acme Fast"
    assert saved["model_snapshot"]["provider_name"] == "Acme 中转"
    assert saved["model_snapshot"]["protocol"] == "openai-chat"
    assert saved["model_snapshot"]["reasoning_effort"] == "high"
    assert saved["model_snapshot"]["context_window"] == "1M"
    # 节点自己的参数仍独立
    assert saved["temperature"] == 0.1
    assert saved["max_tokens"] == 600

    listing = client.get("/api/settings/model-providers", headers=admin_headers).json()
    assert listing[0]["models"][0]["used_by_nodes"] == ["safety"]

    blocked = client.delete(
        f"/api/settings/model-providers/{provider['id']}", headers=admin_headers
    )
    assert blocked.status_code == 400

    cleared = client.put(
        "/api/settings/llm-nodes/safety",
        headers=admin_headers,
        json={"use_global_model": True},
    ).json()
    assert cleared["model"] is None
    assert cleared["model_snapshot"] is None
    assert cleared["model_profile_id"] is None

    deleted = client.delete(
        f"/api/settings/model-providers/{provider['id']}", headers=admin_headers
    )
    assert deleted.status_code == 200
    assert client.get("/api/settings/model-providers", headers=admin_headers).json() == []


def test_snapshot_survives_provider_and_model_edits(client, admin_headers):
    provider = _create(client, admin_headers)
    entry = provider["models"][0]
    client.put(
        "/api/settings/llm-nodes/route",
        headers=admin_headers,
        json={"model_profile_id": entry["id"]},
    )

    updated = client.put(
        f"/api/settings/model-providers/{provider['id']}",
        headers=admin_headers,
        json={
            "name": "Acme 新名字",
            "models": [
                {
                    "id": entry["id"],
                    "model": "acme-fast-v2",
                    "name": "Acme Fast V2",
                    "reasoning_effort": "off",
                }
            ],
        },
    )
    assert updated.status_code == 200, updated.text
    assert len(updated.json()["models"]) == 1

    node = client.get("/api/settings/llm-nodes", headers=admin_headers).json()
    route = next(item for item in node if item["node_id"] == "route")
    # 已选节点保留选中时的快照，不被模型库后续修改影响
    assert route["model_snapshot"]["model"] == "acme-fast"
    assert route["model_snapshot"]["profile_name"] == "Acme Fast"
    assert route["model_snapshot"]["reasoning_effort"] == "high"
    assert route["model_snapshot"]["provider_name"] == "Acme 中转"


def test_removing_model_in_use_is_blocked(client, admin_headers):
    provider = _create(client, admin_headers)
    entry = provider["models"][0]
    client.put(
        "/api/settings/llm-nodes/safety",
        headers=admin_headers,
        json={"model_profile_id": entry["id"]},
    )

    response = client.put(
        f"/api/settings/model-providers/{provider['id']}",
        headers=admin_headers,
        json={"models": [{"id": provider["models"][1]["id"], "model": "acme-deep"}]},
    )
    assert response.status_code == 400
    assert "仍被节点使用" in response.text


def test_model_id_required(client, admin_headers):
    response = client.post(
        "/api/settings/model-providers",
        headers=admin_headers,
        json=_payload(models=[{"model": "", "name": "空模型"}]),
    )
    assert response.status_code == 400
    assert "模型 1" in response.text


def test_audit_does_not_store_key(client, admin_headers, db):
    provider = _create(client, admin_headers)
    client.put(
        f"/api/settings/model-providers/{provider['id']}",
        headers=admin_headers,
        json={"api_key": "", "retry_policy": "none"},
    )

    events = db.query(ModelProviderEvent).order_by(ModelProviderEvent.id).all()
    assert len(events) == 2
    dumped = json.dumps([event.before for event in events] + [event.after for event in events])
    assert "sk-own-key-9999" not in dumped
    provider_row = db.query(ModelProvider).one()
    assert provider_row.api_key_encrypted is None
    assert db.query(ModelProfile).count() == 2


def test_complete_for_uses_snapshot_provider_and_thinking(db, client, admin_headers, monkeypatch):
    from app.agent.core import llm_config

    provider = _create(client, admin_headers)
    entry = provider["models"][0]
    client.put(
        "/api/settings/llm-nodes/safety",
        headers=admin_headers,
        json={"model_profile_id": entry["id"]},
    )

    calls: list[dict] = []

    def fake_chat_completion(db_session, messages, **kwargs):
        calls.append(kwargs)
        return "OK"

    monkeypatch.setattr(llm_config, "chat_completion", fake_chat_completion)
    llm_config.complete_for(db, [], node_id="safety")
    call = calls[-1]
    assert call["model"] == "acme-fast"
    assert call["protocol"] == "openai-chat"
    assert call["provider"] == "openai-compatible"
    assert call["base_url"] == "https://gateway.example/v1"
    assert call["api_key"] == "sk-own-key-9999"
    assert call["reasoning_effort"] == "high"
    assert call["retry_policy"] == "default"

    # 节点级覆盖优先于模型目录默认值；清空后回到模型目录的 high。
    client.put(
        "/api/settings/llm-nodes/safety",
        headers=admin_headers,
        json={"reasoning_effort": "low"},
    )
    llm_config.complete_for(db, [], node_id="safety")
    assert calls[-1]["reasoning_effort"] == "low"

    client.put(
        "/api/settings/llm-nodes/safety",
        headers=admin_headers,
        json={"reasoning_effort": None},
    )
    llm_config.complete_for(db, [], node_id="safety")
    assert calls[-1]["reasoning_effort"] == "high"


def test_minimax_reasoning_mapping():
    from app.agent.llm import _apply_reasoning

    kwargs: dict = {}
    _apply_reasoning(
        kwargs,
        provider="minimax",
        reasoning_effort="medium",
        legacy_reasoning=False,
        model="MiniMax-M3.1-Flash",
    )
    assert kwargs["reasoning_effort"] == "medium"

    kwargs = {}
    _apply_reasoning(
        kwargs,
        provider="minimax",
        reasoning_effort="off",
        legacy_reasoning=False,
        model="MiniMax-M3",
    )
    assert kwargs["extra_body"]["thinking"]["type"] == "disabled"


def test_presets_available(client, admin_headers):
    presets = client.get(
        "/api/settings/model-provider-presets", headers=admin_headers
    ).json()
    keys = {item["key"] for item in presets}
    assert {"deepseek-official", "openai", "qwen", "kimi"} <= keys
