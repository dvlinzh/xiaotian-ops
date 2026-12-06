from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import KnowledgeAsset, KnowledgeDoc, KnowledgeRead, User
from ..security import get_current_user
from ..services import knowledge as knowledge_service
from ..services import knowledge_admin as admin_service

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])
# 制度图片走不带权限的静态地址：<img> 带不了 Authorization 头，正文里直接引用。
assets_router = APIRouter(prefix="/api/knowledge-assets", tags=["knowledge-assets"])


@assets_router.get("/{asset_id}")
def get_asset(asset_id: int, db: Session = Depends(get_db)):
    asset = db.get(KnowledgeAsset, asset_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="图片不存在")
    path = admin_service.asset_file(asset)
    if path is None:
        raise HTTPException(status_code=404, detail="图片文件已丢失")
    return FileResponse(path, media_type=asset.mime)


def _read_versions(db: Session, user_id: int) -> dict[int, str]:
    rows = db.query(KnowledgeRead).filter(KnowledgeRead.user_id == user_id).all()
    return {row.doc_id: row.version for row in rows}


@router.get("/docs")
def list_docs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """书架：只出已发布的当前版本，不带正文。"""
    docs = (
        db.query(KnowledgeDoc)
        .filter(KnowledgeDoc.status == "published")
        .order_by(KnowledgeDoc.sort_order.asc(), KnowledgeDoc.id.asc())
        .all()
    )
    reads = _read_versions(db, user.id)
    # 谁有管理权限，前端才知道要不要在第一格显示「新增」
    import json

    try:
        permissions = json.loads(user.permissions or "{}")
    except ValueError:
        permissions = {}
    return {
        "categories": knowledge_service.CATEGORIES,
        "can_manage": "knowledge_admin" in permissions,
        "docs": [
            knowledge_service.serialize_doc(doc, read_version=reads.get(doc.id))
            for doc in docs
        ],
    }


@router.get("/docs/{doc_id}")
def doc_detail(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """单本制度：正文 + 与上一版的差异。"""
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None or doc.status != "published":
        raise HTTPException(status_code=404, detail="制度不存在或尚未发布")
    reads = _read_versions(db, user.id)
    return {
        "doc": knowledge_service.serialize_doc(
            doc,
            read_version=reads.get(doc.id),
            with_content=True,
        )
    }


@router.post("/docs/{doc_id}/read")
def mark_read(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """记下这个人看过当前版本；版本再变时红点会重新出现。"""
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None or doc.status != "published":
        raise HTTPException(status_code=404, detail="制度不存在或尚未发布")
    row = (
        db.query(KnowledgeRead)
        .filter(KnowledgeRead.user_id == user.id, KnowledgeRead.doc_id == doc.id)
        .first()
    )
    if row is None:
        row = KnowledgeRead(user_id=user.id, doc_id=doc.id, version=doc.version)
        db.add(row)
    else:
        row.version = doc.version
    db.commit()
    return {"ok": True, "doc_id": doc.id, "version": doc.version}
