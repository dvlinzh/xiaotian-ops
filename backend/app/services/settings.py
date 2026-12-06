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


def _manual_model_config(db: Session) -> dict:
    saved_key = get_setting(db, "llm_api_key_encrypted")
    api_key = decrypt(saved_key) if saved_key else settings.llm_api_key
    base_url = get_setting(db, "llm_base_url") or settings.llm_base_url
    model = get_setting(db, "llm_model") or settings.llm_model
    provider = get_setting(db, "llm_provider") or settings.llm_provider
    temperature = float(get_setting(db, "llm_temperature") or settings.llm_temperature)
    raw_context = get_setting(db, "llm_context_window")
    raw_top_k = get_setting(db, "llm_top_k")
    context_window = int(raw_context) if raw_context and raw_context.isdigit() else None
    top_k = int(raw_top_k) if raw_top_k and raw_top_k.isdigit() else None
    reasoning_effort = (get_setting(db, "llm_reasoning_effort") or "").strip() or None
    source = (
        "settings"
        if saved_key or get_setting(db, "llm_model")
        else ("env" if settings.llm_api_key else "none")
    )
    return {
        "provider": provider,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "temperature": temperature,
        "context_window": context_window,
        "top_k": top_k,
        "reasoning_effort": reasoning_effort,
        "model_profile_id": None,
        "model_profile_name": "",
        "protocol": None,
        "vendor": None,
        "retry_policy": None,
        "source": source,
    }


def _profile_model_config(db: Session, profile_id: int) -> dict | None:
    """全局默认选中模型目录：连接信息、密钥、参数都跟随该条目。"""
    from ..models import ModelProfile, ModelProvider

    profile = db.get(ModelProfile, profile_id)
    if profile is None or not profile.enabled:
        return None
    provider = db.get(ModelProvider, profile.provider_id)
    if provider is None or not provider.enabled:
        return None
    own_key = (
        decrypt(provider.api_key_encrypted or "")
        if provider.api_key_encrypted
        else ""
    )
    saved_key = get_setting(db, "llm_api_key_encrypted")
    fallback_key = decrypt(saved_key) if saved_key else settings.llm_api_key
    from ..agent.core.llm_config import parse_context_window

    return {
        "provider": provider.vendor,
        "base_url": provider.base_url or settings.llm_base_url,
        "model": profile.model,
        "api_key": own_key or fallback_key,
        "temperature": float(
            get_setting(db, "llm_temperature") or settings.llm_temperature
        ),
        "context_window": parse_context_window(profile.context_window),
        "top_k": profile.top_k,
        "reasoning_effort": profile.reasoning_effort or None,
        "model_profile_id": profile.id,
        "model_profile_name": profile.name or profile.model,
        "protocol": provider.protocol,
        "vendor": provider.vendor,
        "retry_policy": provider.retry_policy,
        "source": "profile",
    }


def get_model_config(db: Session) -> dict:
    raw_profile = get_setting(db, "llm_model_profile_id")
    cfg = None
    if raw_profile and str(raw_profile).isdigit():
        cfg = _profile_model_config(db, int(raw_profile))
    if cfg is None:
        cfg = _manual_model_config(db)
    override = _model_override.get() or {}
    if override:
        cfg = dict(cfg)
        cfg["provider"] = override.get("provider") or cfg["provider"]
        cfg["base_url"] = override.get("base_url") or cfg["base_url"]
        cfg["model"] = override.get("model") or cfg["model"]
        cfg["source"] = "override"
    return cfg


def get_judge_model(db: Session) -> dict:
    """裁判模型：空 = 继承全局；显式值只覆盖裁判，不影响客服 agent。"""
    configured = str(get_setting(db, "judge_model") or "").strip()
    profile_id = str(get_setting(db, "judge_model_profile_id") or "").strip()
    profile = None
    if profile_id.isdigit():
        from ..models import ModelProfile

        profile = db.get(ModelProfile, int(profile_id))
        if profile is not None and not profile.enabled:
            profile = None
    global_model = str(
        get_setting(db, "llm_model") or settings.llm_model or ""
    ).strip()
    effective = profile.model if profile is not None else (configured or global_model)
    return {
        "model": configured,
        "model_profile_id": profile.id if profile is not None else None,
        "model_profile_name": (
            profile.name or profile.model if profile is not None else ""
        ),
        "global_model": global_model,
        "effective_model": effective,
        "inherited": not bool(configured) and profile is None,
    }


def save_judge_model(
    db: Session,
    model: str,
    user: User | None = None,
    model_profile_id: int | None = None,
) -> dict:
    set_setting(db, "judge_model", str(model or "").strip(), user)
    set_setting(
        db,
        "judge_model_profile_id",
        str(model_profile_id or ""),
        user,
    )
    db.commit()
    return get_judge_model(db)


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
    set_setting(
        db,
        "llm_model_profile_id",
        str(payload.model_profile_id) if payload.model_profile_id else "",
        user,
    )
    set_setting(db, "llm_provider", payload.provider, user)
    set_setting(db, "llm_base_url", payload.base_url, user)
    set_setting(db, "llm_model", payload.model, user)
    set_setting(db, "llm_temperature", str(payload.temperature), user)
    set_setting(
        db,
        "llm_context_window",
        str(payload.context_window) if payload.context_window else "",
        user,
    )
    set_setting(db, "llm_top_k", str(payload.top_k) if payload.top_k else "", user)
    set_setting(db, "llm_reasoning_effort", payload.reasoning_effort or "", user)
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
        "model_profile_id": cfg.get("model_profile_id"),
        "model_profile_name": cfg.get("model_profile_name") or "",
        "context_window": cfg["context_window"],
        "top_k": cfg["top_k"],
        "reasoning_effort": cfg["reasoning_effort"],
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
