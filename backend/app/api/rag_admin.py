"""检索调试与切片管理接口（管理员）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import KnowledgeDoc, RagChunk, RagJob, User
from ..rag import index as rag_index
from ..rag import retrieval
from ..rag import settings as rag_settings
from ..security import get_current_user

router = APIRouter(prefix="/api/knowledge/admin/rag", tags=["knowledge-rag"])


def _doc_or_404(db: Session, doc_id: int) -> KnowledgeDoc:
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="制度不存在")
    return doc


def _published_doc_or_400(db: Session, doc_id: int) -> KnowledgeDoc:
    doc = _doc_or_404(db, doc_id)
    if doc.status != "published":
        raise HTTPException(status_code=400, detail="只有已发布的制度可以试跑切片")
    return doc


@router.get("/overview")
def overview(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    cfg = rag_settings.load(db)
    index_versions = rag_settings.list_index_versions(db)
    docs = [rag_index.serialize_doc(db, doc) for doc in rag_index.published_docs(db)]
    jobs = [rag_index.serialize_job(job) for job in rag_index.recent_jobs(db, limit=12)]
    total_chunks = sum(doc["chunk_count"] for doc in docs)
    return {
        "settings": rag_settings.serialize(cfg),
        "meta": rag_settings.meta(db),
        "defaults": dict(rag_settings.DEFAULTS),
        "index_versions": index_versions,
        "docs": docs,
        "jobs": jobs,
        "stats": {
            "published_docs": len(docs),
            "indexed_chunks": total_chunks,
            "missing_docs": sum(1 for doc in docs if not doc["fresh"]),
            "avg_chunk_len": round(
                sum(doc["avg_len"] for doc in docs) / len(docs)
            )
            if docs
            else 0,
        },
        "embedding": rag_settings.EMBEDDING_INFO,
    }


@router.post("/preview")
def preview(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        doc_id = int(payload.get("doc_id") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="请选择制度") from exc
    doc = _published_doc_or_400(db, doc_id)
    cfg = rag_settings.load(db)
    chunk_payload = payload.get("chunk") if isinstance(payload.get("chunk"), dict) else {}
    if chunk_payload:
        try:
            cfg = rag_settings.merge_chunk_config(cfg, chunk_payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = rag_index.create_job(
        db, kind="preview", cfg=cfg, doc=doc, user_id=user.id
    )
    rag_index.start_job(job.id, bind=db.get_bind())
    return {"job": rag_index.serialize_job(job)}


@router.get("/jobs/{job_id}")
def job_detail(
    job_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    job = db.get(RagJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return _job_payload(db, job)


def _job_payload(db: Session, job: RagJob) -> dict:
    doc = db.get(KnowledgeDoc, job.doc_id) if job.doc_id else None
    return {
        "job": rag_index.serialize_job(job),
        "chunks": rag_index.job_chunks(db, job),
        "docs": rag_index.job_docs(db, job),
        "doc": {
            "id": doc.id,
            "title": doc.title,
            "doc_no": doc.doc_no,
            "version": doc.version,
            "content": doc.content,
        }
        if doc is not None
        else None,
    }


@router.get("/preview/latest")
def latest_preview(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """这份制度最近一次试运行的结果；刷新、关页、重启后都能接着看。"""
    job = (
        db.query(RagJob)
        .filter(RagJob.kind == "preview", RagJob.doc_id == doc_id)
        .order_by(RagJob.id.desc())
        .first()
    )
    if job is None:
        return {"job": None, "chunks": [], "docs": [], "doc": None}
    return _job_payload(db, job)


@router.get("/docs/{doc_id}/chunks")
def doc_chunks(
    doc_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    doc = _doc_or_404(db, doc_id)
    rows = (
        db.query(RagChunk)
        .filter(
            RagChunk.doc_id == doc.id,
            RagChunk.index_version_id == rag_settings.active_index_id(db),
        )
        .order_by(RagChunk.chunk_no.asc())
        .all()
    )
    return {
        "doc": {
            "id": doc.id,
            "title": doc.title,
            "doc_no": doc.doc_no,
            "version": doc.version,
            "status": doc.status,
            "content": doc.content,
        },
        "chunks": [rag_index.serialize_chunk(row) for row in rows],
        "fresh": bool(rows) and all(row.doc_version == doc.version for row in rows),
    }


@router.post("/search")
def search(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = str(payload.get("query") or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入要检索的问题")
    return retrieval.search(
        db,
        query,
        keyword_top_n=payload.get("keyword_top_n"),
        semantic_top_n=payload.get("semantic_top_n"),
        final_top_k=payload.get("final_top_k"),
        semantic_engine=payload.get("semantic_engine"),
    )


# ---------------------------------------------------------------------------
# 检索参数版本：草稿 / 在线 / 历史
# ---------------------------------------------------------------------------


@router.get("/settings/versions")
def retrieval_versions(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return rag_settings.list_retrieval_versions(db)


@router.post("/settings/draft")
def save_retrieval_draft(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """保存检索参数草稿：唯一草稿覆盖写，不改变线上效果。"""
    try:
        draft = rag_settings.save_retrieval_draft(
            db,
            payload,
            user_name=user.name or "",
            note=str(payload.get("note") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"draft": draft}


@router.get("/chunk-versions")
def chunk_versions(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return rag_settings.list_chunk_versions(db)


@router.post("/chunk-versions/draft")
def save_chunk_draft(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """存切片草稿：只写草稿，不动线上参数，也不重建索引。"""
    try:
        draft = rag_settings.save_chunk_draft(
            db,
            payload,
            user_name=user.name or "",
            note=str(payload.get("note") or ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"draft": draft}


@router.get("/index-versions")
def index_versions(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return rag_settings.list_index_versions(db)
