"""配置快照（发布版本）：配置快照的存取、删除与回滚。

快照 = 发布时存下的一份运行时配置；回滚 = 按快照把配置还原回去。
只主管可发布与回滚（与权限约定一致：客服不能改配置、不能发布）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ReleaseSnapshot, User
from ..security import require_roles
from ..services.releases import capture, current_content, restore

router = APIRouter(prefix="/api/admin/releases", tags=["releases"])


class SnapshotCreate(BaseModel):
    name: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=2000)


def _out(snapshot: ReleaseSnapshot) -> dict:
    return {
        "id": snapshot.id,
        "version": snapshot.version,
        "name": snapshot.name,
        "note": snapshot.note,
        "rollback_of": snapshot.rollback_of,
        "created_by_name": snapshot.created_by_name,
        "created_at": snapshot.created_at.isoformat() if snapshot.created_at else "",
        "settings_count": len((snapshot.content or {}).get("app_settings") or {}),
        "nodes_count": len((snapshot.content or {}).get("llm_nodes") or {}),
    }


@router.get("")
def list_snapshots(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """快照列表，按创建时间倒序。"""
    rows = db.query(ReleaseSnapshot).order_by(ReleaseSnapshot.id.desc()).all()
    return {"snapshots": [_out(row) for row in rows]}


@router.get("/current")
def current_config(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """当前生效的运行时配置（存快照时会被存下来的那份）。"""
    return {"content": current_content(db)}


@router.post("")
def create_snapshot(
    payload: SnapshotCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """发布：把当前配置存一份快照。"""
    snapshot = capture(db, name=payload.name, note=payload.note, user=user)
    db.commit()
    db.refresh(snapshot)
    return {"snapshot": _out(snapshot)}


@router.get("/{snapshot_id}")
def get_snapshot(
    snapshot_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """快照详情，含存下来的配置内容。"""
    snapshot = db.get(ReleaseSnapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="快照不存在")
    return {"snapshot": {**_out(snapshot), "content": snapshot.content or {}}}


@router.delete("/{snapshot_id}")
def delete_snapshot(
    snapshot_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """删一份快照：版本号不复用；别的快照不再指向被删的这版。"""
    snapshot = db.get(ReleaseSnapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="快照不存在")
    db.query(ReleaseSnapshot).filter(ReleaseSnapshot.rollback_of == snapshot_id).update(
        {"rollback_of": None}
    )
    db.delete(snapshot)
    db.commit()
    return {"deleted": 1}


@router.post("/{snapshot_id}/rollback")
def rollback_snapshot(
    snapshot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """回滚：按快照还原配置；回滚前自动给当前状态存一份，可再回滚。"""
    snapshot = db.get(ReleaseSnapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="快照不存在")
    result = restore(db, snapshot, user)
    return {"rollback": result}
