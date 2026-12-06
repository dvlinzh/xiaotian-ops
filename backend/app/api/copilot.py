"""Copilot 配置：全局开关、个人开关与交付参数。

Copilot 没有自己的提示词和版本，始终跟随线上 think / respond。
这里只存「交付方式」相关的配置，不碰 Agent 主链。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..agent.core import prompts as core_prompts
from ..db import get_db
from ..models import User
from ..security import get_current_user, require_roles
from ..services.settings import get_setting, set_setting

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

CONFIG_KEY = "copilot.config"
PREFERENCE_KEY = "copilot.preference"

DEFAULT_CONFIG = {
    "enabled": True,
    "suggestion_limit": 2,
    "show_evidence_link": True,
}


class CopilotConfigIn(BaseModel):
    enabled: bool = True
    suggestion_limit: int = Field(default=2, ge=1, le=3)
    show_evidence_link: bool = True


class CopilotPreferenceIn(BaseModel):
    enabled: bool = True


def _read_config(db: Session) -> dict:
    raw = get_setting(db, CONFIG_KEY)
    if not raw:
        return dict(DEFAULT_CONFIG)
    try:
        saved = json.loads(raw)
    except (TypeError, ValueError):
        return dict(DEFAULT_CONFIG)
    if not isinstance(saved, dict):
        return dict(DEFAULT_CONFIG)
    return {
        "enabled": bool(saved.get("enabled", DEFAULT_CONFIG["enabled"])),
        "suggestion_limit": min(
            3, max(1, int(saved.get("suggestion_limit", DEFAULT_CONFIG["suggestion_limit"])))
        ),
        "show_evidence_link": bool(
            saved.get("show_evidence_link", DEFAULT_CONFIG["show_evidence_link"])
        ),
    }


def _read_preference(db: Session, user_id: int) -> bool:
    raw = get_setting(db, f"{PREFERENCE_KEY}.{user_id}")
    if not raw:
        return True
    try:
        saved = json.loads(raw)
    except (TypeError, ValueError):
        return True
    return bool(saved.get("enabled", True)) if isinstance(saved, dict) else True


def _prompt_versions(db: Session) -> dict:
    return {
        "think": core_prompts.get_system_prompt(db, "think")[1],
        "respond": core_prompts.get_system_prompt(db, "respond")[1],
    }


def _overview(db: Session, user: User) -> dict:
    config = _read_config(db)
    personal_enabled = _read_preference(db, user.id)
    return {
        "config": config,
        "personal_enabled": personal_enabled,
        "effective_enabled": bool(config["enabled"] and personal_enabled),
        "online": _prompt_versions(db),
        "can_manage": user.role == "developer",
    }


@router.get("/overview")
def get_overview(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return _overview(db, user)


@router.put("/config")
def update_config(
    payload: CopilotConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("developer")),
) -> dict:
    set_setting(
        db,
        CONFIG_KEY,
        json.dumps(payload.model_dump(), ensure_ascii=False),
        user=user,
    )
    db.commit()
    return _overview(db, user)


@router.put("/preference")
def update_preference(
    payload: CopilotPreferenceIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    set_setting(
        db,
        f"{PREFERENCE_KEY}.{user.id}",
        json.dumps({"enabled": payload.enabled}, ensure_ascii=False),
        user=user,
    )
    db.commit()
    return _overview(db, user)
