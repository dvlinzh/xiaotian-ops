from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..showcase_accounts import QUICK_LOGIN_ACCOUNTS
from ..models import User
from ..schemas import (
    LoginRequest,
    PasswordChangeRequest,
    PhoneLoginRequest,
    QuickLoginRequest,
    SendCodeRequest,
    TokenResponse,
    UserOut,
    UserStatusRequest,
)
from ..security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ..services.tickets import assign_unassigned_tickets

router = APIRouter(prefix="/api/auth", tags=["auth"])

STAFF_ROLES = ("developer", "supervisor", "agent")

# 登录失败限流：同一个工号 5 分钟内错 5 次，先冷静 5 分钟。
# 六个人的团队不需要分布式计数，进程内存足够。
_LOGIN_ATTEMPTS: dict[str, tuple[int, datetime]] = {}
_LOGIN_WINDOW = timedelta(minutes=5)
_LOGIN_MAX_ATTEMPTS = 5


def _too_many_failures(employee_no: str) -> bool:
    record = _LOGIN_ATTEMPTS.get(employee_no)
    if not record:
        return False
    count, first = record
    if datetime.utcnow() - first > _LOGIN_WINDOW:
        _LOGIN_ATTEMPTS.pop(employee_no, None)
        return False
    return count >= _LOGIN_MAX_ATTEMPTS


def _record_failure(employee_no: str) -> None:
    now = datetime.utcnow()
    count, first = _LOGIN_ATTEMPTS.get(employee_no, (0, now))
    if now - first > _LOGIN_WINDOW:
        count, first = 0, now
    _LOGIN_ATTEMPTS[employee_no] = (count + 1, first)


def _quick_login_enabled() -> bool:
    return os.getenv("SHOWCASE_QUICK_LOGIN", "1") != "0"


# 手机验证码：没接短信网关，码存在进程内存，5 分钟有效、最多试 5 次。
# SHOWCASE_SMS_CODE=0 时不把码回给页面（真接网关后这样用）。
_SMS_CODES: dict[str, tuple[str, datetime, int]] = {}
_SMS_TTL = timedelta(minutes=5)
_SMS_MAX_TRIES = 5


def _sms_dev_mode() -> bool:
    return os.getenv("SHOWCASE_SMS_CODE", "1") != "0"


def _sign_in(user: User, db: Session) -> TokenResponse:
    user.last_login_at = datetime.utcnow()
    if user.role in STAFF_ROLES:
        # 客服上线后，把无人值班期间积压的 new 工单按创建时间从旧到新分配出去。
        assign_unassigned_tickets(db)
    db.commit()
    db.refresh(user)
    return TokenResponse(
        access_token=create_access_token(user), user=UserOut.model_validate(user)
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    employee_no = payload.employee_no.strip()
    if _too_many_failures(employee_no):
        raise HTTPException(status_code=429, detail="密码错误次数过多，请 5 分钟后再试")
    user = db.query(User).filter(User.employee_no == employee_no).first()
    if not user or not verify_password(payload.password, user.password_hash):
        _record_failure(employee_no)
        raise HTTPException(status_code=401, detail="工号或密码错误")
    if not user.enabled:
        raise HTTPException(status_code=403, detail="账号已停用，请联系管理员")
    _LOGIN_ATTEMPTS.pop(employee_no, None)
    return _sign_in(user, db)


@router.get("/showcase-accounts")
def showcase_accounts():
    """演示账号名单：登录页底部列出，也用于说明手机号。"""
    return {
        "enabled": _quick_login_enabled(),
        "accounts": [
            {
                "employee_no": item["employee_no"],
                "name": item["name"],
                "role": item["role"],
                "phone": item.get("phone"),
            }
            for item in QUICK_LOGIN_ACCOUNTS
        ],
    }


@router.post("/send-code")
def send_code(payload: SendCodeRequest, db: Session = Depends(get_db)):
    """手机号 + 验证码的第一步：给绑定的手机号发码。演示环境直接把码回给页面。"""
    phone = payload.phone.strip()
    user = db.query(User).filter(User.phone == phone).first()
    if not user or not user.enabled:
        raise HTTPException(status_code=404, detail="这个手机号没有绑定可用账号，请联系管理员")
    code = f"{secrets.randbelow(1000000):06d}"
    _SMS_CODES[phone] = (code, datetime.utcnow() + _SMS_TTL, 0)
    result: dict[str, object] = {"ok": True, "expires_in": int(_SMS_TTL.total_seconds())}
    if _sms_dev_mode():
        result["dev_code"] = code
    return result


@router.post("/login-phone", response_model=TokenResponse)
def login_phone(payload: PhoneLoginRequest, db: Session = Depends(get_db)):
    """手机号 + 验证码登录。验证码一次有效，错 5 次作废。"""
    phone = payload.phone.strip()
    record = _SMS_CODES.get(phone)
    if not record:
        raise HTTPException(status_code=400, detail="请先获取验证码")
    code, expires, tries = record
    if datetime.utcnow() > expires:
        _SMS_CODES.pop(phone, None)
        raise HTTPException(status_code=400, detail="验证码已过期，请重新获取")
    if tries >= _SMS_MAX_TRIES:
        _SMS_CODES.pop(phone, None)
        raise HTTPException(status_code=429, detail="验证码错误次数过多，请重新获取")
    if payload.code.strip() != code:
        _SMS_CODES[phone] = (code, expires, tries + 1)
        raise HTTPException(status_code=401, detail="验证码不正确")
    user = db.query(User).filter(User.phone == phone).first()
    if not user or not user.enabled:
        raise HTTPException(status_code=403, detail="账号不可用，请联系管理员")
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="这是顾客账号，进不了后台")
    _SMS_CODES.pop(phone, None)
    return _sign_in(user, db)


@router.post("/quick-login", response_model=TokenResponse)
def quick_login(payload: QuickLoginRequest, db: Session = Depends(get_db)):
    """快捷登录：只对「登录过一次」的账号有效。页面记名单，后端再核一遍。"""
    if not _quick_login_enabled():
        raise HTTPException(status_code=403, detail="快捷登录已关闭")
    employee_no = payload.employee_no.strip()
    user = db.query(User).filter(User.employee_no == employee_no).first()
    if not user or not user.enabled:
        raise HTTPException(status_code=403, detail="账号不可用")
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="这是顾客账号，进不了后台")
    if not user.last_login_at:
        raise HTTPException(status_code=403, detail="这个账号还没登录过，请先用账号登录")
    return _sign_in(user, db)


@router.post("/logout")
def logout(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """退出登录：把令牌版本 +1，这张令牌立刻作废，不只是前端删掉。"""
    user.token_version = int(user.token_version or 0) + 1
    db.commit()
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)


@router.post("/password")
def change_password(
    payload: PasswordChangeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """改自己的密码：要验证原密码；改完所有旧令牌失效，需要重新登录。"""
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="原密码不正确")
    if payload.old_password == payload.new_password:
        raise HTTPException(status_code=400, detail="新密码不能与原密码相同")
    user.password_hash = hash_password(payload.new_password)
    user.token_version = int(user.token_version or 0) + 1
    db.commit()
    return {"ok": True}


@router.patch("/status", response_model=UserOut)
def update_status(
    payload: UserStatusRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """客服/主管设置在线状态；上线时把积压的未分配工单按创建时间补分配。"""
    if user.role not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="只有工作人员可以设置在线状态")
    user.status = payload.status
    db.commit()
    if payload.status == "online":
        assign_unassigned_tickets(db)
        db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)
