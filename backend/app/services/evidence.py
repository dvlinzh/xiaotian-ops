from __future__ import annotations

import re
import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from ..agent import persona
from ..config import settings
from ..models import Ticket

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


class EvidenceError(ValueError):
    """材料不符合要求（类型、大小），由 API 转成 400。"""


def _safe_name(filename: str) -> str:
    name = Path(filename or "evidence").name
    return re.sub(r"[^\w.\-一-鿿]", "_", name)[:120] or "evidence"


def save_evidence(
    db: Session,
    ticket: Ticket,
    *,
    filename: str,
    content_type: str | None,
    data: bytes,
) -> dict:
    """本地落盘 + 在工单上记一条材料；下载需要客服/主管登录（ADR-007）。"""
    mime = (content_type or "").lower()
    ext = ALLOWED_IMAGE_TYPES.get(mime)
    if ext is None:
        raise EvidenceError(persona.evidence_bad_type())
    if not data:
        raise EvidenceError(persona.evidence_empty())
    if len(data) > settings.evidence_max_bytes:
        raise EvidenceError(
            persona.evidence_too_large(settings.evidence_max_bytes // (1024 * 1024))
        )

    ticket_dir = Path(settings.evidence_dir) / ticket.ticket_no
    ticket_dir.mkdir(parents=True, exist_ok=True)
    file_id = uuid.uuid4().hex
    path = ticket_dir / f"{file_id}{ext}"
    path.write_bytes(data)
    storage_ref = f"{ticket.ticket_no}/{file_id}{ext}"
    item = {
        "file_id": file_id,
        "file_name": _safe_name(filename),
        "mime": mime,
        "size": len(data),
        "uploaded_at": datetime.utcnow().isoformat(),
        "storage_ref": storage_ref,
    }
    ticket.evidence_items = list(ticket.evidence_items or []) + [item]
    ticket.evidence_status = "provided"
    return item


def find_evidence(ticket: Ticket, file_id: str) -> dict | None:
    for item in ticket.evidence_items or []:
        if item.get("file_id") == file_id:
            return item
    return None


def resolve_evidence_path(storage_ref: str) -> Path:
    """把存储引用解析成绝对路径，并确认仍在 evidence 目录内（防目录穿越）。"""
    root = Path(settings.evidence_dir).resolve()
    path = (root / storage_ref).resolve()
    if root not in path.parents and path != root:
        raise EvidenceError("非法的材料路径")
    return path
