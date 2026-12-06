from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, utcnow
from ..permissions import clean_permissions, defaults_for, is_admin
from ..schemas import PermissionsRequest, UserCreateRequest, UserOut, UserPatchRequest
from ..security import get_current_user, hash_password, require_roles
from ..services.settings import get_setting, set_setting

router = APIRouter(prefix="/api/users", tags=["users"])

EMPLOYEE_NO_RE = re.compile(r"^\d{7}$")
PHONE_RE = re.compile(r"^1\d{10}$")
ROLE_LABELS = {"developer": "开发者", "supervisor": "管理员", "agent": "客服"}
ROLE_KEYS = ("agent", "supervisor", "developer")
ROLE_PERMISSIONS_KEY = "role_permissions"


def _role_permissions_map(db: Session) -> dict[str, dict[str, str]]:
    """三个角色的默认权限：库里改过就用库里的，没改过用代码默认值。"""
    raw = get_setting(db, ROLE_PERMISSIONS_KEY)
    stored: dict = {}
    if raw:
        try:
            stored = json.loads(raw) or {}
        except ValueError:
            stored = {}
    out: dict[str, dict[str, str]] = {}
    for role in ROLE_KEYS:
        if role in stored:
            out[role] = clean_permissions(stored[role], role)
        else:
            out[role] = defaults_for(role)
    return out


def _role_permissions(db: Session, role: str) -> dict[str, str]:
    return _role_permissions_map(db)[role]


def _clean_employee_no(raw: str) -> str:
    employee_no = (raw or "").strip()
    if not EMPLOYEE_NO_RE.match(employee_no):
        raise HTTPException(status_code=400, detail="工号是 7 位数字")
    return employee_no


def _active_developers(db: Session, exclude_id: int | None = None) -> int:
    query = db.query(User).filter(User.role == "developer", User.enabled.is_(True))
    if exclude_id is not None:
        query = query.filter(User.id != exclude_id)
    return query.count()


def _perms_of(user: User) -> dict[str, str]:
    try:
        return json.loads(user.permissions or "{}") or {}
    except ValueError:
        return {}


def _assert_admin_remains(db: Session, detail: str) -> None:
    """全局兜底：这次改动落库后，系统里必须还剩至少一个能改权限的启用账号。

    以前的保护只盯着「自己所在角色」：自己关自己挡得住，逐人关别人、按角色
    批量改、停用账号都挡不住。而改权限这件事本身需要权限——一旦能改权限的
    人归零，谁也救不回来，只能去改数据库。所以放在 commit 前算总账。
    """
    db.flush()
    # 批量 update 走 synchronize_session=False，identity map 里是旧值；全部过期重读。
    db.expire_all()
    holders = [
        user
        for user in db.query(User).filter(User.enabled.is_(True)).all()
        if is_admin(_perms_of(user))
    ]
    if not holders:
        db.rollback()
        raise HTTPException(status_code=400, detail=detail)


@router.get("", response_model=list[UserOut])
def list_users(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    # 开发者、主管在前，客服在后，同角色按建号顺序。
    role_order = case(
        {"developer": 0, "supervisor": 1, "agent": 2}, value=User.role, else_=3
    )
    rows = db.query(User).order_by(role_order, User.id).all()
    return [UserOut.model_validate(row) for row in rows]


@router.post("", response_model=UserOut)
def create_user(
    payload: UserCreateRequest,
    db: Session = Depends(get_db),
    me: User = Depends(require_roles("supervisor")),
):
    if payload.role == "developer" and me.role != "developer":
        raise HTTPException(status_code=403, detail="只有开发者能新建开发者账号")
    employee_no = _clean_employee_no(payload.employee_no)
    if db.query(User).filter(User.employee_no == employee_no).first() is not None:
        raise HTTPException(status_code=409, detail="这个工号已经有账号了")
    phone = (payload.phone or "").strip() or None
    if phone is not None:
        if not PHONE_RE.match(phone):
            raise HTTPException(status_code=400, detail="手机号是 11 位数字")
        if db.query(User).filter(User.phone == phone).first() is not None:
            raise HTTPException(status_code=409, detail="这个手机号已经绑了别的账号")
    user = User(
        email=f"{employee_no}@staff.local",
        employee_no=employee_no,
        phone=phone,
        name=payload.name.strip(),
        role=payload.role,
        status="offline",
        hired_at=utcnow(),
        password_hash=hash_password(payload.password),
        enabled=True,
        token_version=0,
        permissions=json.dumps(_role_permissions(db, payload.role), ensure_ascii=False),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.get("/role-permissions", response_model=dict[str, dict[str, str]])
def get_role_permissions(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """三个角色当前的默认权限，前端用来渲染「按角色」的配置页。"""
    return _role_permissions_map(db)


@router.put("/role-permissions/{role}")
def update_role_permissions(
    role: str,
    payload: PermissionsRequest,
    db: Session = Depends(get_db),
    me: User = Depends(require_roles("supervisor")),
):
    """按角色改权限：存为角色默认值，并同步到这个角色下的每个人。"""
    if role not in ROLE_KEYS:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role == "developer" and me.role != "developer":
        raise HTTPException(status_code=403, detail="开发者角色只有开发者本人能改")
    cleaned = clean_permissions(payload.permissions, role)
    data = _role_permissions_map(db)
    data[role] = cleaned
    set_setting(
        db,
        ROLE_PERMISSIONS_KEY,
        json.dumps({key: data[key] for key in ROLE_KEYS}, ensure_ascii=False),
        me,
    )
    updated = (
        db.query(User)
        .filter(User.role == role)
        .update(
            {User.permissions: json.dumps(cleaned, ensure_ascii=False)},
            synchronize_session=False,
        )
    )
    _assert_admin_remains(
        db,
        "改完这个角色就没人能编辑「账号与权限」了，换个账号保留这个权限再试",
    )
    db.commit()
    return {"role": role, "updated": updated, "permissions": cleaned}


@router.patch("/{user_id}/permissions", response_model=UserOut)
def set_permissions(
    user_id: int,
    payload: PermissionsRequest,
    db: Session = Depends(get_db),
    me: User = Depends(require_roles("supervisor")),
):
    """给某个人配三级权限。开发者账号只有开发者本人能调。"""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")
    if user.role == "developer" and me.role != "developer":
        raise HTTPException(status_code=403, detail="开发者账号只有开发者本人能改")
    # 自己的权限不能自己调，否则主管能给自己补上原本没有的功能，等于越权。
    if user.id == me.id and me.role != "developer":
        raise HTTPException(
            status_code=400, detail="不能修改自己的权限，找另一位管理员帮你调"
        )
    cleaned = clean_permissions(payload.permissions, user.role)
    user.permissions = json.dumps(cleaned, ensure_ascii=False)
    _assert_admin_remains(
        db,
        "这是最后一个能编辑「账号与权限」的账号，关掉之后就没人能再进这个页面了",
    )
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
def patch_user(
    user_id: int,
    payload: UserPatchRequest,
    db: Session = Depends(get_db),
    me: User = Depends(require_roles("supervisor")),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="账号不存在")

    # 开发者账号是最后一道门：主管能看，但不能改、不能停、不能重置。
    if user.role == "developer" and me.role != "developer":
        raise HTTPException(status_code=403, detail="开发者账号只有开发者本人能改")
    if payload.role == "developer" and me.role != "developer":
        raise HTTPException(status_code=403, detail="不能把账号改成开发者")

    if payload.name is not None:
        user.name = payload.name.strip()

    if payload.role is not None and payload.role != user.role:
        if user.id == me.id:
            raise HTTPException(status_code=400, detail="不能修改自己的角色")
        # 开发者是最后一道后门：留一个，兜住所有角色门禁的意外。
        if user.role == "developer" and _active_developers(db, exclude_id=user.id) == 0:
            raise HTTPException(status_code=400, detail="至少要保留一个启用的开发者账号")
        user.role = payload.role
        # 换角色就换新角色的默认权限。旧角色那套权限不能跟着人一起降级或升级，
        # 不然「主管变客服」会留下一个带 admin 权限的客服账号。
        user.permissions = json.dumps(
            _role_permissions(db, payload.role), ensure_ascii=False
        )

    if payload.enabled is not None and payload.enabled != user.enabled:
        if user.id == me.id:
            raise HTTPException(status_code=400, detail="不能停用自己的账号")
        if not payload.enabled and user.role == "developer":
            if _active_developers(db, exclude_id=user.id) == 0:
                raise HTTPException(
                    status_code=400, detail="至少要保留一个启用的开发者账号"
                )
        user.enabled = payload.enabled
        # 停用或重新启用都换一次令牌版本，手里握着的旧令牌立刻作废。
        user.token_version = int(user.token_version or 0) + 1

    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
        user.token_version = int(user.token_version or 0) + 1

    _assert_admin_remains(
        db,
        "这么改完就没人能编辑「账号与权限」了，先给另一个账号留上这个权限再试",
    )
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)
