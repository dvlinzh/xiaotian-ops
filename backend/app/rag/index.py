"""索引构建与重建任务。"""

from __future__ import annotations

import threading
import traceback
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from ..db import engine
from ..models import KnowledgeDoc, RagChunk, RagChunkPreview, RagJob
from . import settings as rag_settings
from .chunking import ChunkDraft, chunk_document
from .embedding import embed_many

STATUS_LABELS = {
    "queued": "排队中",
    "running": "进行中",
    "succeeded": "已完成",
    "failed": "失败",
}
KIND_LABELS = {"preview": "试跑切片", "rebuild": "重建索引"}


def _now() -> datetime:
    return datetime.now()


def published_docs(db: Session) -> list[KnowledgeDoc]:
    return (
        db.query(KnowledgeDoc)
        .filter(KnowledgeDoc.status == "published")
        .order_by(KnowledgeDoc.sort_order.asc(), KnowledgeDoc.id.asc())
        .all()
    )


def fresh_chunk_count(
    db: Session, doc: KnowledgeDoc, index_version_id: int | None = None
) -> int:
    version_id = index_version_id or rag_settings.active_index_id(db)
    return (
        db.query(func.count(RagChunk.id))
        .filter(
            RagChunk.doc_id == doc.id,
            RagChunk.doc_version == doc.version,
            RagChunk.index_version_id == version_id,
        )
        .scalar()
        or 0
    )


def _write_chunks(
    db: Session,
    doc: KnowledgeDoc,
    drafts: list[ChunkDraft],
    vectors: list[list[float]],
    embedding_kind: str,
    index_version_id: int,
) -> int:
    # 只替换这一版索引里的这份制度，其他版本原样保留。
    db.query(RagChunk).filter(
        RagChunk.doc_id == doc.id,
        RagChunk.index_version_id == index_version_id,
    ).delete()
    for draft, vector in zip(drafts, vectors):
        db.add(
            RagChunk(
                doc_id=doc.id,
                index_version_id=index_version_id,
                doc_version=doc.version,
                chunk_no=draft.chunk_no,
                section_path=draft.section_path,
                text=draft.text,
                char_len=draft.char_len,
                kind=draft.kind,
                meta=draft.meta,
                embedding=vector,
                embedding_kind=embedding_kind,
                indexed_at=_now(),
            )
        )
    return len(drafts)


def index_document(
    db: Session,
    doc: KnowledgeDoc,
    cfg: dict,
    index_version_id: int | None = None,
) -> int:
    version_id = index_version_id or rag_settings.active_index_id(db)
    drafts = chunk_document(doc, cfg)
    vectors, kind = embed_many(
        [f"{draft.section_path}\n{draft.section_path}\n{draft.text}" for draft in drafts]
    )
    count = _write_chunks(db, doc, drafts, vectors, kind, version_id)
    db.commit()
    return count


def purge_document(db: Session, doc_id: int) -> None:
    db.query(RagChunk).filter(RagChunk.doc_id == doc_id).delete()
    db.commit()


def purge_stale(db: Session, index_version_id: int | None = None) -> int:
    """删掉这一版索引里已下架、已删除或版本对不上的切片。"""
    version_id = index_version_id or rag_settings.active_index_id(db)
    live = {doc.id: doc.version for doc in published_docs(db)}
    removed = 0
    rows = (
        db.query(RagChunk)
        .filter(RagChunk.index_version_id == version_id)
        .all()
    )
    for row in rows:
        version = live.get(row.doc_id)
        if version is None or version != row.doc_version:
            db.delete(row)
            removed += 1
    if removed:
        db.commit()
    return removed


def ensure_index(db: Session, cfg: dict | None = None) -> int:
    """演示库第一次检索时自动补索引；在线版本已有新鲜切片就跳过。"""
    config = cfg or rag_settings.load(db)
    version_id = rag_settings.active_index_id(db)
    built = 0
    for doc in published_docs(db):
        if fresh_chunk_count(db, doc, version_id):
            continue
        built += index_document(db, doc, config, version_id)
    return built


def _stamp(job: RagJob, stage: str, progress: int, detail: str = "") -> None:
    job.stage = stage
    job.progress = max(0, min(100, progress))
    log = list(job.stage_log or [])
    log.append({"stage": stage, "at": _now().isoformat(timespec="seconds"), "detail": detail})
    job.stage_log = log[-20:]


def create_job(
    db: Session,
    *,
    kind: str,
    cfg: dict,
    doc: KnowledgeDoc | None = None,
    user_id: int | None = None,
    index_version_id: int | None = None,
    publish_on_success: bool = False,
) -> RagJob:
    if kind not in {"preview", "rebuild"}:
        raise ValueError("任务类型不合法")
    job = RagJob(
        kind=kind,
        doc_id=doc.id if doc is not None else None,
        doc_title=doc.title if doc is not None else "全部已发布制度",
        doc_version=doc.version if doc is not None else "",
        status="queued",
        index_version_id=index_version_id,
        publish_on_success=publish_on_success,
        stage="排队中",
        progress=0,
        total_docs=1 if doc is not None else len(published_docs(db)),
        settings=rag_settings.chunk_config(cfg),
        stage_log=[{"stage": "排队中", "at": _now().isoformat(timespec="seconds"), "detail": ""}],
        created_by=user_id,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def execute_job(db: Session, job_id: int) -> None:
    job = db.get(RagJob, job_id)
    if job is None or job.status not in {"queued", "running"}:
        return
    job.status = "running"
    job.started_at = job.started_at or _now()
    _stamp(job, "读取制度", 5, job.doc_title)
    db.commit()

    cfg = dict(rag_settings.DEFAULTS)
    cfg.update(job.settings or {})
    try:
        if job.kind == "preview":
            doc = db.get(KnowledgeDoc, job.doc_id) if job.doc_id else None
            if doc is None:
                raise ValueError("制度不存在或已删除")
            if doc.status != "published":
                raise ValueError("只有已发布的制度可以试跑切片")
            drafts = chunk_document(doc, cfg)
            _stamp(job, "切分", 35, f"{len(drafts)} 段")
            db.commit()
            vectors, _kind = embed_many(
                [f"{draft.section_path}\n{draft.text}" for draft in drafts]
            )
            _stamp(job, "向量化", 70, f"{len(vectors)} 段")
            db.commit()
            db.query(RagChunkPreview).filter(RagChunkPreview.job_id == job.id).delete()
            for draft in drafts:
                db.add(
                    RagChunkPreview(
                        job_id=job.id,
                        chunk_no=draft.chunk_no,
                        section_path=draft.section_path,
                        text=draft.text,
                        char_len=draft.char_len,
                        kind=draft.kind,
                        meta=draft.meta,
                    )
                )
            job.chunk_count = len(drafts)
            job.done_docs = 1
            _stamp(job, "写入任务结果", 95, f"{len(drafts)} 段")
            job.status = "succeeded"
            job.progress = 100
            _stamp(job, "已完成", 100, "")
            job.finished_at = _now()
            db.commit()
            return

        docs = (
            [db.get(KnowledgeDoc, job.doc_id)]
            if job.doc_id
            else published_docs(db)
        )
        docs = [doc for doc in docs if doc is not None and doc.status == "published"]
        job.total_docs = len(docs)
        if not docs:
            raise ValueError("没有可重建的已发布制度")
        target_index_version_id = job.index_version_id or rag_settings.active_index_id(db)
        job.index_version_id = target_index_version_id
        total_chunks = 0
        for index, doc in enumerate(docs, start=1):
            _stamp(job, "读取制度", 10 + int(70 * (index - 1) / len(docs)), doc.title)
            db.commit()
            drafts = chunk_document(doc, cfg)
            _stamp(
                job,
                "切分",
                10 + int(70 * ((index - 1) + 0.35) / len(docs)),
                f"{doc.title}：{len(drafts)} 段",
            )
            db.commit()
            vectors, kind = embed_many(
                [f"{draft.section_path}\n{draft.text}" for draft in drafts]
            )
            _stamp(
                job,
                "向量化",
                10 + int(70 * ((index - 1) + 0.7) / len(docs)),
                f"{doc.title}：{len(vectors)} 段",
            )
            db.commit()
            count = _write_chunks(
                db, doc, drafts, vectors, kind, target_index_version_id
            )
            total_chunks += count
            job.chunk_count = total_chunks
            job.done_docs = index
            _stamp(
                job,
                "写入索引",
                10 + int(80 * index / len(docs)),
                f"{doc.title} {doc.version}：{count} 段",
            )
            db.commit()

        removed = purge_stale(db, target_index_version_id)
        _stamp(job, "清理失效切片", 95, f"移除 {removed} 段")
        if job.publish_on_success:
            rag_settings.publish_index_version(db, target_index_version_id)
            _stamp(job, "切换在线索引", 98, f"索引 v{target_index_version_id}")
        job.status = "succeeded"
        job.progress = 100
        _stamp(job, "已完成", 100, f"{len(docs)} 份制度，{total_chunks} 段")
        job.finished_at = _now()
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 失败原因要回到任务上
        db.rollback()
        job = db.get(RagJob, job_id)
        if job is not None:
            job.status = "failed"
            job.error = (str(exc) or type(exc).__name__)[:800]
            _stamp(job, "失败", job.progress or 0, job.error)
            job.finished_at = _now()
            db.commit()
        traceback.print_exc()


def _worker(job_id: int, bind) -> None:
    session = sessionmaker(bind=bind or engine, autoflush=False, expire_on_commit=False)()
    try:
        execute_job(session, job_id)
    finally:
        session.close()


def start_job(job_id: int, bind=None) -> None:
    thread = threading.Thread(target=_worker, args=(job_id, bind), daemon=True)
    thread.start()


def serialize_chunk(row: RagChunk | RagChunkPreview) -> dict:
    return {
        "id": getattr(row, "id", None),
        "chunk_no": row.chunk_no,
        "section_path": row.section_path,
        "text": row.text,
        "char_len": row.char_len,
        "kind": row.kind,
        "meta": row.meta or {},
    }


def serialize_job(job: RagJob) -> dict:
    return {
        "id": job.id,
        "kind": job.kind,
        "kind_label": KIND_LABELS.get(job.kind, job.kind),
        "doc_id": job.doc_id,
        "doc_title": job.doc_title,
        "doc_version": job.doc_version,
        "status": job.status,
        "status_label": STATUS_LABELS.get(job.status, job.status),
        "index_version_id": job.index_version_id,
        "publish_on_success": bool(job.publish_on_success),
        "stage": job.stage,
        "progress": job.progress,
        "total_docs": job.total_docs,
        "done_docs": job.done_docs,
        "chunk_count": job.chunk_count,
        "error": job.error,
        "settings": job.settings or {},
        "settings_text": rag_settings.describe_chunk_config({**rag_settings.DEFAULTS, **(job.settings or {})}),
        "stage_log": job.stage_log or [],
        "created_at": job.created_at.isoformat(timespec="seconds") if job.created_at else None,
        "started_at": job.started_at.isoformat(timespec="seconds") if job.started_at else None,
        "finished_at": job.finished_at.isoformat(timespec="seconds") if job.finished_at else None,
    }


def serialize_doc(
    db: Session, doc: KnowledgeDoc, index_version_id: int | None = None
) -> dict:
    version_id = index_version_id or rag_settings.active_index_id(db)
    chunks = (
        db.query(RagChunk)
        .filter(
            RagChunk.doc_id == doc.id,
            RagChunk.doc_version == doc.version,
            RagChunk.index_version_id == version_id,
        )
        .order_by(RagChunk.chunk_no.asc())
        .all()
    )
    lengths = [row.char_len for row in chunks]
    indexed_at = max((row.indexed_at for row in chunks), default=None)
    return {
        "id": doc.id,
        "doc_no": doc.doc_no,
        "title": doc.title,
        "version": doc.version,
        "category": doc.category,
        "supplier": doc.supplier or "",
        "summary": doc.summary,
        "chunk_count": len(chunks),
        "avg_len": round(sum(lengths) / len(lengths)) if lengths else 0,
        "min_len": min(lengths) if lengths else 0,
        "max_len": max(lengths) if lengths else 0,
        "indexed_at": indexed_at.isoformat(timespec="seconds") if indexed_at else None,
        "fresh": bool(chunks),
        "updated_at": doc.updated_at.isoformat(timespec="seconds") if doc.updated_at else None,
    }


def job_chunks(db: Session, job: RagJob) -> list[dict]:
    if job.kind == "preview":
        rows = (
            db.query(RagChunkPreview)
            .filter(RagChunkPreview.job_id == job.id)
            .order_by(RagChunkPreview.chunk_no.asc())
            .all()
        )
        return [serialize_chunk(row) for row in rows]
    if job.doc_id:
        doc = db.get(KnowledgeDoc, job.doc_id)
        if doc is None:
            return []
        rows = (
            db.query(RagChunk)
            .filter(
                RagChunk.doc_id == doc.id,
                RagChunk.doc_version == doc.version,
                RagChunk.index_version_id == (job.index_version_id or rag_settings.active_index_id(db)),
            )
            .order_by(RagChunk.chunk_no.asc())
            .all()
        )
        return [serialize_chunk(row) for row in rows]
    return []


def job_docs(db: Session, job: RagJob) -> list[dict]:
    version_id = job.index_version_id or rag_settings.active_index_id(db)
    if job.doc_id:
        doc = db.get(KnowledgeDoc, job.doc_id)
        return [serialize_doc(db, doc, version_id)] if doc is not None else []
    return [serialize_doc(db, doc, version_id) for doc in published_docs(db)]


def recent_jobs(db: Session, limit: int = 10) -> list[RagJob]:
    return (
        db.query(RagJob)
        .order_by(RagJob.created_at.desc(), RagJob.id.desc())
        .limit(limit)
        .all()
    )
