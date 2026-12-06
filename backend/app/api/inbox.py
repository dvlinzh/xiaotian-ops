"""统一提醒的读接口：红点/数字一次取全，看过就记一笔。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import require_roles
from ..services import inbox as inbox_service

router = APIRouter(prefix="/api/inbox", tags=["inbox"])

STAFF = require_roles("agent", "supervisor", "developer")
MANAGER = require_roles("supervisor", "developer")


class SeenIn(BaseModel):
    key: str = Field(min_length=1, max_length=40)


class DutyStageIn(BaseModel):
    month: str = Field(min_length=1, max_length=20)
    stage: str = Field(min_length=1, max_length=20)


@router.get("/summary")
def inbox_summary(
    db: Session = Depends(get_db),
    user: User = Depends(STAFF),
):
    return inbox_service.summary(db, user)


@router.post("/seen")
def inbox_seen(
    payload: SeenIn,
    db: Session = Depends(get_db),
    user: User = Depends(STAFF),
):
    """进过这个页面：把它记成看过，之后只数新变化。"""
    if payload.key not in inbox_service.INBOX_KEYS:
        raise HTTPException(status_code=400, detail="未知的提醒类型")
    inbox_service.mark_seen(db, user.id, payload.key)
    db.commit()
    return {"ok": True}


@router.get("/duty/stages")
def duty_stages(
    db: Session = Depends(get_db),
    user: User = Depends(STAFF),
):
    """排班发布状态：草稿 / 已确认 / 已发布。"""
    return {"stages": inbox_service.duty_stages(db)}


@router.post("/duty/stage")
def set_duty_stage(
    payload: DutyStageIn,
    db: Session = Depends(get_db),
    user: User = Depends(MANAGER),
):
    if payload.stage not in ("draft", "confirmed", "published"):
        raise HTTPException(status_code=400, detail="未知的排班状态")
    inbox_service.set_duty_stage(db, payload.month, payload.stage, user)
    db.commit()
    return {"stages": inbox_service.duty_stages(db)}
