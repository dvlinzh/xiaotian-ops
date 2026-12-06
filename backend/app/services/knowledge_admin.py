"""知识库管理：上传 → 后台解析 → 未上架 → 上架/下架/删除，以及草稿与历史快照。

状态机（只有两态可见）：
  queued → parsing → draft（未上架）→ published（已发布）
                   ↘ failed（解析失败，可重新解析）
  published --下架--> draft（未上架，内容和版本不动，可再上架）
  published --更新--> draft（未上架的新版本，draft_of_id 指向在架版本）
  同一制度同一时间只允许一本在架：上架时若已有同编号的在架版本，会被挡下。
"""

from __future__ import annotations

import re
import shutil
import threading
import traceback
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import DATA_DIR
from ..db import SessionLocal
from ..models import KnowledgeAsset, KnowledgeDoc, KnowledgeRead, KnowledgeSnapshot, utcnow
from . import knowledge as knowledge_service
from . import knowledge_parse

UPLOAD_DIR = DATA_DIR / "knowledge_uploads"
ASSET_DIR = DATA_DIR / "knowledge_assets"

STATUS_LABELS = {
    "queued": "排队中",
    "parsing": "解析中",
    "draft": "未上架",
    "published": "已发布",
    "failed": "解析失败",
}

# 列表里待处理的排前面
STATUS_ORDER = {"parsing": 0, "queued": 1, "failed": 2, "draft": 3, "published": 4}


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ASSET_DIR.mkdir(parents=True, exist_ok=True)


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


# ---------- 上传 ----------


def detect_suffix(filename: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in knowledge_parse.SUPPORTED_SUFFIXES:
        raise ValueError("只支持 PDF、Word（.docx）、Markdown（.md）和文本（.txt）")
    return suffix


def save_upload(data: bytes, filename: str) -> Path:
    ensure_dirs()
    suffix = detect_suffix(filename)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    path = UPLOAD_DIR / f"{stamp}{suffix}"
    path.write_bytes(data)
    return path


def create_uploaded_doc(
    db: Session,
    *,
    path: Path,
    filename: str,
    title: str,
    doc_no: str,
    version: str,
    category: str,
    supplier: str,
    summary: str,
    effective_from: datetime | None,
    effective_to: datetime | None,
    user_id: int | None,
) -> KnowledgeDoc:
    doc = KnowledgeDoc(
        doc_no=doc_no.strip(),
        title=title.strip(),
        category=category,
        supplier=(supplier or "").strip(),
        version=version.strip() or "v1.0",
        status="queued",
        summary=(summary or "").strip(),
        content="",
        source_filename=filename,
        source_path=str(path),
        uploaded_by=user_id,
        effective_from=effective_from,
        effective_to=effective_to,
        sort_order=900,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def start_parse(doc_id: int) -> None:
    thread = threading.Thread(target=_parse_worker, args=(doc_id,), daemon=True)
    thread.start()


def _parse_worker(doc_id: int) -> None:
    db = SessionLocal()
    try:
        run_parse(db, doc_id)
    except Exception:  # noqa: BLE001 - 线程里任何异常都要落到 failed
        traceback.print_exc()
        try:
            doc = db.get(KnowledgeDoc, doc_id)
            if doc is not None:
                doc.status = "failed"
                doc.parse_error = "解析线程异常，请重试"
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
    finally:
        db.close()


def run_parse(db: Session, doc_id: int) -> None:
    doc = db.get(KnowledgeDoc, doc_id)
    if doc is None:
        return
    doc.status = "parsing"
    doc.parse_error = ""
    db.commit()

    try:
        source = Path(doc.source_path)
        if not source.exists():
            raise knowledge_parse.ParseError("原始文件已丢失，请重新上传")
        result = knowledge_parse.extract(source, source.suffix)
        markdown = knowledge_parse.clean(result.markdown)

        # 图片先落库，再把正文里的 asset://N 换成可访问地址
        _clear_assets(db, doc)
        if result.images:
            assets = _store_assets(db, doc, result.images)
            for index, asset in enumerate(assets):
                markdown = markdown.replace(f"asset://{index}", f"/api/knowledge-assets/{asset.id}")

        polished, _note = knowledge_parse.polish_with_llm(db, markdown, doc.title)
        polished = _strip_leftover_placeholders(polished)

        doc.content = polished.strip()
        if not doc.summary:
            doc.summary = _auto_summary(doc.content)
        doc.status = "draft"
        doc.updated_at = utcnow()
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        doc = db.get(KnowledgeDoc, doc_id)
        if doc is not None:
            doc.status = "failed"
            doc.parse_error = str(exc)[:800] or "解析失败"
            doc.updated_at = utcnow()
            db.commit()


def _strip_leftover_placeholders(text: str) -> str:
    return re.sub(r"!\[[^\]]*\]\(asset://\d+\)", "", text)


def _auto_summary(content: str) -> str:
    plain = re.sub(r"[#>*`|\-]", "", content)
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[:120]


# ---------- 图片 ----------


def _clear_assets(db: Session, doc: KnowledgeDoc) -> None:
    rows = db.query(KnowledgeAsset).filter(KnowledgeAsset.doc_id == doc.id).all()
    for row in rows:
        path = _asset_path(row)
        if path and path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        db.delete(row)
    db.commit()


def _asset_path(asset: KnowledgeAsset) -> Path | None:
    return ASSET_DIR / str(asset.doc_id) / f"{asset.id}{Path(asset.filename).suffix or '.png'}"


def _store_assets(db: Session, doc: KnowledgeDoc, images: list[knowledge_parse.ImageBlob]) -> list[KnowledgeAsset]:
    folder = ASSET_DIR / str(doc.id)
    folder.mkdir(parents=True, exist_ok=True)
    stored: list[KnowledgeAsset] = []
    for index, image in enumerate(images):
        asset = KnowledgeAsset(
            doc_id=doc.id,
            filename=f"image-{index + 1}{image.suffix}",
            mime=image.mime,
            size=len(image.data),
        )
        db.add(asset)
        db.flush()
        target = folder / f"{asset.id}{image.suffix}"
        target.write_bytes(image.data)
        stored.append(asset)
    db.commit()
    for asset in stored:
        db.refresh(asset)
    return stored


def asset_file(asset: KnowledgeAsset) -> Path | None:
    path = _asset_path(asset)
    return path if path and path.exists() else None


# ---------- 序列化 ----------


def serialize_admin_doc(db: Session, doc: KnowledgeDoc, *, with_content: bool = False) -> dict:
    base = knowledge_service.serialize_doc(doc, with_content=False)
    payload = {
        **base,
        "status": doc.status,
        "status_label": status_label(doc.status),
        "source_filename": doc.source_filename,
        "parse_error": doc.parse_error,
        "draft_of_id": doc.draft_of_id,
        "published_at": doc.published_at.isoformat() if doc.published_at else None,
        "archived_at": doc.archived_at.isoformat() if doc.archived_at else None,
    }
    if with_content:
        payload["content"] = doc.content
        payload["prev_version"] = doc.prev_version
        payload["prev_content"] = doc.prev_content
        rows = (
            db.query(KnowledgeAsset)
            .filter(KnowledgeAsset.doc_id == doc.id)
            .order_by(KnowledgeAsset.id.asc())
            .all()
        )
        payload["assets"] = [
            {"id": asset.id, "url": f"/api/knowledge-assets/{asset.id}", "filename": asset.filename}
            for asset in rows
        ]
    return payload


# ---------- 草稿 ----------


def find_draft(db: Session, doc: KnowledgeDoc) -> KnowledgeDoc | None:
    """一本书最多一个草稿；新上传的书自己就是草稿。"""
    if doc.status == "draft":
        return doc
    return (
        db.query(KnowledgeDoc)
        .filter(KnowledgeDoc.draft_of_id == doc.id, KnowledgeDoc.status == "draft")
        .order_by(KnowledgeDoc.id.desc())
        .first()
    )


def save_draft(
    db: Session,
    base: KnowledgeDoc,
    *,
    title: str,
    version: str,
    change_note: str,
    content: str,
    summary: str,
    effective_from: datetime | None,
    effective_to: datetime | None,
    supplier: str,
    category: str,
) -> KnowledgeDoc:
    version = (version or "").strip()
    change_note = (change_note or "").strip()
    if not version:
        raise ValueError("请填写新版本号")
    if len(change_note) < 5:
        raise ValueError("更改说明至少 5 个字")
    if not content.strip():
        raise ValueError("正文不能为空")

    target = find_draft(db, base)
    if target is None:
        target = KnowledgeDoc(
            doc_no=base.doc_no,
            status="draft",
            draft_of_id=base.id,
            sort_order=base.sort_order,
            published_at=None,
        )
        db.add(target)

    if base.status == "published":
        if version == base.version:
            raise ValueError("版本号必须和当前运行版本不同")
    target.title = title.strip() or base.title
    target.category = category or base.category
    target.supplier = (supplier or "").strip()
    target.version = version
    target.change_note = change_note
    target.content = content
    target.summary = summary.strip() or _auto_summary(content)
    target.effective_from = effective_from
    target.effective_to = effective_to
    target.doc_no = target.doc_no or base.doc_no
    target.updated_at = utcnow()
    if target.draft_of_id is None and base.status != "draft":
        target.draft_of_id = base.id
    db.commit()
    db.refresh(target)
    return target


# ---------- 发布 / 下架 / 删除 ----------


def _snapshot(db: Session, doc: KnowledgeDoc, reason: str) -> None:
    db.add(
        KnowledgeSnapshot(
            doc_id=doc.id,
            doc_no=doc.doc_no,
            title=doc.title,
            category=doc.category,
            supplier=doc.supplier,
            version=doc.version,
            summary=doc.summary,
            content=doc.content,
            change_note=doc.change_note,
            published_at=doc.published_at,
            reason=reason,
        )
    )


def _running_twin(db: Session, doc: KnowledgeDoc) -> KnowledgeDoc | None:
    """同一制度已经在架的另一本（编号优先，没编号就按同名）。"""
    filters = [KnowledgeDoc.id != doc.id, KnowledgeDoc.status == "published"]
    if doc.draft_of_id:
        # 更新流程里，被替换的在架版本不算冲突
        filters.append(KnowledgeDoc.id != doc.draft_of_id)
    query = db.query(KnowledgeDoc).filter(*filters)
    if doc.doc_no:
        return query.filter(KnowledgeDoc.doc_no == doc.doc_no).first()
    return query.filter(KnowledgeDoc.title == doc.title).first()


def _refresh_index(db: Session, doc: KnowledgeDoc | None = None) -> None:
    """制度上架/下架/删除后立即刷新切片，检索结果随之变化。

    索引失败不阻塞制度操作；下一次检索的 ensure_index 会补建。
    """
    try:
        from ..rag import index as rag_index
        from ..rag import settings as rag_settings

        if doc is not None and doc.status == "published" and doc.content.strip():
            rag_index.index_document(db, doc, rag_settings.load(db))
        rag_index.purge_stale(db)
    except Exception as exc:  # noqa: BLE001 - 索引失败不能回滚制度发布
        print(f"[rag] 制度 {getattr(doc, 'id', '-')} 索引刷新失败：{exc}")


def publish(db: Session, doc: KnowledgeDoc) -> KnowledgeDoc:
    if doc.status != "draft":
        raise ValueError("只有未上架的制度可以上架")
    if not doc.content.strip():
        raise ValueError("正文为空，不能上架")

    if doc.draft_of_id:
        old = db.get(KnowledgeDoc, doc.draft_of_id)
        if old is not None and old.status == "published":
            _snapshot(db, old, "update")
            # 旧版退回未上架，内容和版本都保留，随时可以再上架
            old.status = "draft"
            old.archived_at = utcnow()
            doc.prev_version = old.version
            doc.prev_content = old.content
            if not doc.doc_no:
                doc.doc_no = old.doc_no

    twin = _running_twin(db, doc)
    if twin is not None:
        raise ValueError(
            f"「{twin.title}」{twin.version} 已在架，同一制度不能两版同时上架；要回退请先下架在架版本"
        )

    doc.status = "published"
    doc.published_at = utcnow()
    doc.archived_at = None
    doc.updated_at = utcnow()
    # 新版本上线，所有人重新看到红点
    db.query(KnowledgeRead).filter(KnowledgeRead.doc_id == doc.id).delete()
    db.commit()
    db.refresh(doc)
    _refresh_index(db, doc)
    return doc


def offline(db: Session, doc: KnowledgeDoc) -> KnowledgeDoc:
    """下架：退回未上架，内容和版本保持不变。"""
    if doc.status == "draft":
        return doc
    _snapshot(db, doc, "offline")
    doc.status = "draft"
    doc.archived_at = utcnow()
    doc.updated_at = utcnow()
    db.commit()
    db.refresh(doc)
    _refresh_index(db)
    return doc


def delete_doc(db: Session, doc: KnowledgeDoc) -> None:
    _snapshot(db, doc, "delete")
    _clear_assets(db, doc)
    db.query(KnowledgeRead).filter(KnowledgeRead.doc_id == doc.id).delete()
    # 草稿跟着一起删，避免孤儿
    db.query(KnowledgeDoc).filter(KnowledgeDoc.draft_of_id == doc.id).delete()
    source = Path(doc.source_path) if doc.source_path else None
    doc_id = doc.id
    db.delete(doc)
    db.commit()
    try:
        from ..rag import index as rag_index

        rag_index.purge_document(db, doc_id)
    except Exception as exc:  # noqa: BLE001
        print(f"[rag] 删除制度 {doc_id} 的切片失败：{exc}")
    if source and source.exists():
        try:
            source.unlink()
        except OSError:
            pass


def clear_assets_dir(doc_id: int) -> None:
    folder = ASSET_DIR / str(doc_id)
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)


# ---------- 前台可见 / 回答可用 ----------


def is_answerable(doc: KnowledgeDoc, now: datetime | None = None) -> bool:
    """只有已发布且在有效期内的制度才能用于回答。"""
    if doc.status != "published":
        return False
    moment = now or datetime.now()
    if doc.effective_from and moment < doc.effective_from:
        return False
    if doc.effective_to and moment > doc.effective_to:
        return False
    return True


def supplier_options(db: Session) -> list[str]:
    rows = (
        db.query(KnowledgeDoc.supplier)
        .filter(KnowledgeDoc.supplier != "")
        .distinct()
        .all()
    )
    return sorted({row[0] for row in rows if row[0]})
