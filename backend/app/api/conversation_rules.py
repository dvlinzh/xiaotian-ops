"""会话生命周期规则的阈值读写与手动扫描；仅主管可用。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import require_roles
from ..services import conversation_rules as rules_service

router = APIRouter(prefix="/api/admin/conversation-rules", tags=["conversation-rules"])


class ConversationRulesIn(BaseModel):
    minutes: dict[str, int] = Field(default_factory=dict)
    enabled: dict[str, bool] = Field(default_factory=dict)


@router.get("")
def get_conversation_rules(
    db: Session = Depends(get_db),
    # 客服可读（只读展示），只有主管能改阈值。
    user: User = Depends(require_roles("agent", "supervisor")),
):
    return rules_service.rules_out(db)


@router.put("")
def put_conversation_rules(
    payload: ConversationRulesIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    try:
        rules_service.save_thresholds(db, payload.minutes, payload.enabled, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return rules_service.rules_out(db)


@router.post("/run")
def run_conversation_rules(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """手动触发一次扫描，供演示与排查。"""
    result = rules_service.sweep(db)
    db.commit()
    return result
