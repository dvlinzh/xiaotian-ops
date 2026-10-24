from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..schemas import LoginRequest, TokenResponse, UserOut, UserStatusRequest
from ..security import create_access_token, get_current_user, verify_password
from ..services.tickets import assign_unassigned_tickets

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.strip().lower()).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="邮箱或密码错误")
    if user.role in ("agent", "supervisor"):
        # 客服上线后，把无人值班期间积压的 new 工单按创建时间从旧到新分配出去。
        assign_unassigned_tickets(db)
        db.commit()
    return TokenResponse(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)


@router.patch("/status", response_model=UserOut)
def update_status(
    payload: UserStatusRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """客服/主管设置在线状态；上线时把积压的未分配工单按创建时间补分配。"""
    if user.role not in ("agent", "supervisor"):
        raise HTTPException(status_code=403, detail="只有客服或主管可以设置在线状态")
    user.status = payload.status
    db.commit()
    if payload.status == "online":
        assign_unassigned_tickets(db)
        db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)
