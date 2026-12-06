from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User
from .permissions import EDIT, level_of

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: User) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": str(user.id),
        "role": user.role,
        "ver": int(user.token_version or 0),
        "exp": expires,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已失效，请重新登录"
        ) from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    payload = decode_access_token(credentials.credentials)
    user = db.get(User, int(payload.get("sub", 0)))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在")
    if not user.enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="账号已停用，请联系管理员"
        )
    # 改密码 / 停用 / 退出登录都会让版本号 +1，旧令牌在这里被挡住。
    if int(payload.get("ver", 0)) != int(user.token_version or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已失效，请重新登录"
        )
    return user


def require_roles(*roles: str):
    """角色白名单。开发者是最高权限，任何角色门禁都直接放行。"""

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role == "developer":
            return user
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="没有权限")
        return user

    return dependency


def permissions_of(user: User) -> dict[str, str]:
    """账号身上的权限表；历史上存的是 JSON 字符串，两种形态都认。"""
    raw = user.permissions
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def require_feature(feature: str):
    """功能权限门禁：只放行「编辑」档，和权限页上的开关是同一套。

    这是给动作型权限用的（如「加入评测集」）：它没有页面，
    靠路径前缀拦不住，只能在接口里判。
    开发者照例放行，与 require_roles 保持一致。
    """

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role == "developer":
            return user
        if level_of(permissions_of(user), feature) != EDIT:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="没有这个操作权限"
            )
        return user

    return dependency
