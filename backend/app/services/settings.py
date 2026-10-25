from __future__ import annotations

import base64
import hashlib
import os
from contextvars import ContextVar
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from ..config import DATA_DIR, settings
from ..models import AppSetting, User
from ..schemas import ModelSettingsIn

SECRET_PATH: Path = DATA_DIR / ".secret_key"

# 评测运行可以临时指定模型；只影响当前执行线程，不写全局设置。
_model_override: ContextVar[dict | None] = ContextVar("model_override", default=None)


def set_model_override(overrides: dict | None) -> None:
    _model_override.set(overrides or None)


def _fernet() -> Fernet:
    raw = os.getenv("APP_SECRET_KEY", "")
    if raw:
        key = base64.urlsafe_b64encode(hashlib.sha256(raw.encode("utf-8")).digest())
        return Fernet(key)
    if SECRET_PATH.exists():
        return Fernet(SECRET_PATH.read_bytes())
    key = Fernet.generate_key()
    SECRET_PATH.write_bytes(key)
    try:
        os.chmod(SECRET_PATH, 0o600)
    except OSError:
        pass
    return Fernet(key)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def get_setting(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.get(AppSetting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str, user: User | None = None) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key, value=value, updated_by_id=user.id if user else None)
        db.add(row)
    else:
        row.value = value
        row.updated_by_id = user.id if user else None


def get_model_config(db: Session) -> dict:
    saved_key = get_setting(db, "llm_api_key_encrypted")
    api_key = decrypt(saved_key) if saved_key else settings.llm_api_key
    base_url = get_setting(db, "llm_base_url") or settings.llm_base_url
    model = get_setting(db, "llm_model") or settings.llm_model
    provider = get_setting(db, "llm_provider") or settings.llm_provider
    temperature = float(get_setting(db, "llm_temperature") or settings.llm_temperature)
    source = "settings" if saved_key or get_setting(db, "llm_model") else ("env" if settings.llm_api_key else "none")
    override = _model_override.get() or {}
    if override:
        provider = override.get("provider") or provider
        base_url = override.get("base_url") or base_url
        model = override.get("model") or model
        source = "override"
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "temperature": temperature,
        "source": source,
    }


def mask_key(api_key: str) -> str:
    return api_key[-4:] if api_key else ""


BEHAVIOR_DEFAULTS = {"max_tasks_per_turn": 2, "max_reply_chars": 300}
MAX_TASKS_RANGE = (1, 3)
MAX_REPLY_CHARS_RANGE = (40, 1000)


def _bounded_int(db: Session, key: str, default: int, low: int, high: int) -> int:
    raw = get_setting(db, key)
    try:
        value = int(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def get_behavior_config(db: Session) -> dict:
    return {
        "max_tasks_per_turn": _bounded_int(
            db, "max_tasks_per_turn", BEHAVIOR_DEFAULTS["max_tasks_per_turn"], *MAX_TASKS_RANGE
        ),
        "max_reply_chars": _bounded_int(
            db, "max_reply_chars", BEHAVIOR_DEFAULTS["max_reply_chars"], *MAX_REPLY_CHARS_RANGE
        ),
    }


def save_behavior_config(db: Session, payload, user: User) -> None:
    set_setting(db, "max_tasks_per_turn", str(payload.max_tasks_per_turn), user)
    set_setting(db, "max_reply_chars", str(payload.max_reply_chars), user)
    db.commit()


def save_model_config(db: Session, payload: ModelSettingsIn, user: User) -> None:
    set_setting(db, "llm_provider", payload.provider, user)
    set_setting(db, "llm_base_url", payload.base_url, user)
    set_setting(db, "llm_model", payload.model, user)
    set_setting(db, "llm_temperature", str(payload.temperature), user)
    if payload.api_key:
        set_setting(db, "llm_api_key_encrypted", encrypt(payload.api_key), user)
    db.commit()


def settings_out(db: Session) -> dict:
    cfg = get_model_config(db)
    return {
        "provider": cfg["provider"],
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "temperature": cfg["temperature"],
        "api_key_set": bool(cfg["api_key"]),
        "api_key_last4": mask_key(cfg["api_key"]),
        "source": cfg["source"],
    }


def test_model(db: Session) -> dict:
    from ..agent.llm import ModelNotConfigured, chat_completion

    cfg = get_model_config(db)
    if not cfg["api_key"]:
        return {"ok": False, "message": "尚未配置 API Key，请先在设置页保存模型配置"}
    try:
        reply = chat_completion(
            db,
            [
                {"role": "system", "content": "你是连接测试助手，只回复 OK。"},
                {"role": "user", "content": "请回复 OK"},
            ],
            temperature=0,
        )
        return {"ok": True, "message": f"连接成功：{(reply or '')[:80]}"}
    except ModelNotConfigured as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - surfaced to the settings UI
        return {"ok": False, "message": f"连接失败：{exc.__class__.__name__}: {exc}"}
