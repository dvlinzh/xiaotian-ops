from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import KnowledgeDoc, User
from ..security import get_current_user
from ..services import knowledge as knowledge_service
from ..services import knowledge_admin as admin

router = APIRouter(prefix="/api/knowledge/admin", tags=["knowledge-admin"])


def _parse_date(value: str | None) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise HTTPException(status_code=400, detail=f"日期格式不对：{text}")


def _get_doc(db: Session, doc_id: int) -> KnowledgeDoc:
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="制度不存在")
    return doc


@router.get("/overview")
def overview(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    docs = db.query(KnowledgeDoc).order_by(KnowledgeDoc.sort_order.asc(), KnowledgeDoc.id.asc()).all()
    ordered = sorted(docs, key=lambda item: (admin.STATUS_ORDER.get(item.status, 9), item.sort_order, item.id))
    counts: dict[str, int] = {}
    for doc in docs:
        counts[doc.status] = counts.get(doc.status, 0) + 1

    # 草稿要标出它对应哪本在跑的版本
    by_id = {doc.id: doc for doc in docs}
    payload = []
    for doc in ordered:
        item = admin.serialize_admin_doc(db, doc)
        if doc.draft_of_id and doc.draft_of_id in by_id:
            item["draft_of_title"] = by_id[doc.draft_of_id].title
            item["draft_of_version"] = by_id[doc.draft_of_id].version
        has_draft = any(other.draft_of_id == doc.id and other.status == "draft" for other in docs)
        item["has_draft"] = has_draft
        payload.append(item)

    return {
        "categories": knowledge_service.CATEGORIES,
        "status_labels": admin.STATUS_LABELS,
        "counts": counts,
        "docs": payload,
        "suppliers": admin.supplier_options(db),
    }


@router.get("/docs/{doc_id}")
def doc_detail(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = _get_doc(db, doc_id)
    data = admin.serialize_admin_doc(db, doc, with_content=True)
    draft = admin.find_draft(db, doc)
    data["draft"] = (
        admin.serialize_admin_doc(db, draft, with_content=True)
        if draft is not None and draft.id != doc.id
        else None
    )
    if doc.draft_of_id:
        base = db.get(KnowledgeDoc, doc.draft_of_id)
        if base is not None:
            data["base"] = admin.serialize_admin_doc(db, base, with_content=True)
    return {"doc": data}


@router.post("/upload")
async def upload(
    file: UploadFile = File(...),
    title: str = Form(...),
    doc_no: str = Form(""),
    version: str = Form("v1.0"),
    category: str = Form("general"),
    supplier: str = Form(""),
    summary: str = Form(""),
    effective_from: str = Form(""),
    effective_to: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not (title or "").strip():
        raise HTTPException(status_code=400, detail="请填写制度名称")
    valid_categories = {item["key"] for item in knowledge_service.CATEGORIES}
    if category not in valid_categories:
        raise HTTPException(status_code=400, detail="品类不合法")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件是空的")
    if len(data) > 30 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件超过 30MB")

    try:
        path = admin.save_upload(data, file.filename or "upload.txt")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        doc = admin.create_uploaded_doc(
            db,
            path=path,
            filename=file.filename or path.name,
            title=title,
            doc_no=doc_no,
            version=version,
            category=category,
            supplier=supplier,
            summary=summary,
            effective_from=_parse_date(effective_from),
            effective_to=_parse_date(effective_to),
            user_id=user.id,
        )
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    admin.start_parse(doc.id)
    return {"doc": admin.serialize_admin_doc(db, doc)}


@router.post("/docs/{doc_id}/reparse")
def reparse(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = _get_doc(db, doc_id)
    if doc.status not in {"failed", "draft", "queued"}:
        raise HTTPException(status_code=400, detail="已发布的制度不能重新解析")
    doc.status = "queued"
    doc.parse_error = ""
    db.commit()
    admin.start_parse(doc.id)
    return {"doc": admin.serialize_admin_doc(db, doc)}


@router.post("/docs/{doc_id}/draft")
def save_draft(
    doc_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    base = _get_doc(db, doc_id)
    try:
        draft = admin.save_draft(
            db,
            base,
            title=str(payload.get("title") or base.title),
            version=str(payload.get("version") or ""),
            change_note=str(payload.get("change_note") or ""),
            content=str(payload.get("content") or ""),
            summary=str(payload.get("summary") or ""),
            effective_from=_parse_date(payload.get("effective_from")),
            effective_to=_parse_date(payload.get("effective_to")),
            supplier=str(payload.get("supplier") if payload.get("supplier") is not None else base.supplier),
            category=str(payload.get("category") or base.category),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"doc": admin.serialize_admin_doc(db, draft, with_content=True)}


@router.post("/docs/{doc_id}/publish")
def publish(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = _get_doc(db, doc_id)
    try:
        doc = admin.publish(db, doc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"doc": admin.serialize_admin_doc(db, doc)}


@router.post("/docs/{doc_id}/offline")
def take_offline(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = _get_doc(db, doc_id)
    if doc.status != "published":
        raise HTTPException(status_code=400, detail="只有已发布的制度可以下架")
    doc = admin.offline(db, doc)
    return {"doc": admin.serialize_admin_doc(db, doc)}


@router.delete("/docs/{doc_id}")
def delete_doc(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = _get_doc(db, doc_id)
    admin.clear_assets_dir(doc.id)
    admin.delete_doc(db, doc)
    return {"ok": True}
