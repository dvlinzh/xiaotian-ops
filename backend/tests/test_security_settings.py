from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.models import User
from app.schemas import ModelSettingsIn
from app.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.services import settings as settings_service

pytestmark = pytest.mark.key


def test_password_hash_and_verify():
    hashed = hash_password("showcase1234")
    assert hashed != "showcase1234"
    assert verify_password("showcase1234", hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("showcase1234", "not-a-bcrypt-hash") is False


def test_jwt_roundtrip(seeded):
    token = create_access_token(seeded.agent)
    payload = decode_access_token(token)
    assert payload["sub"] == str(seeded.agent.id)
    assert payload["role"] == "agent"


def test_invalid_jwt_rejected():
    with pytest.raises(HTTPException) as exc:
        decode_access_token("not-a-token")
    assert exc.value.status_code == 401


def test_encrypt_decrypt_roundtrip():
    ciphertext = settings_service.encrypt("sk-test-secret")
    assert ciphertext != "sk-test-secret"
    assert settings_service.decrypt(ciphertext) == "sk-test-secret"


def test_mask_key():
    assert settings_service.mask_key("sk-abcdef1234") == "1234"
    assert settings_service.mask_key("") == ""


def test_save_model_config_masks_and_encrypts(db, seeded, monkeypatch):
    monkeypatch.setattr(settings_service.settings, "llm_api_key", "")
    payload = ModelSettingsIn(
        provider="openai-compatible",
        base_url="https://api.example.com/v1",
        model="showcase-model",
        api_key="sk-test-5678",
        temperature=0.3,
    )
    settings_service.save_model_config(db, payload, seeded.supervisor)

    out = settings_service.settings_out(db)
    assert out["base_url"] == "https://api.example.com/v1"
    assert out["model"] == "showcase-model"
    assert out["temperature"] == 0.3
    assert out["api_key_set"] is True
    assert out["api_key_last4"] == "5678"
    assert out["source"] == "settings"

    raw = settings_service.get_setting(db, "llm_api_key_encrypted")
    assert raw and "sk-test-5678" not in raw
    assert settings_service.decrypt(raw) == "sk-test-5678"


def test_test_model_without_key(db, seeded, monkeypatch):
    monkeypatch.setattr(settings_service.settings, "llm_api_key", "")
    result = settings_service.test_model(db)
    assert result["ok"] is False
    assert "API Key" in result["message"]


def test_test_model_success_with_stub(db, seeded, monkeypatch):
    monkeypatch.setattr(settings_service.settings, "llm_api_key", "")
    settings_service.save_model_config(
        db,
        ModelSettingsIn(
            provider="openai-compatible",
            base_url="https://api.example.com/v1",
            model="showcase-model",
            api_key="sk-test-5678",
        ),
        seeded.supervisor,
    )

    def fake_chat_completion(db, messages, temperature=0.2, response_format=None):
        return "OK"

    monkeypatch.setattr("app.agent.llm.chat_completion", fake_chat_completion)
    result = settings_service.test_model(db)
    assert result["ok"] is True
    assert "OK" in result["message"]
