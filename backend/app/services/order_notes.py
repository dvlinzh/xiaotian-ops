"""订单备注：顾客备注可追加、商家可见；客服备注仅内部可见、可逐条软删。"""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Order, OrderNote, User


def _payload(note: OrderNote) -> dict:
    return {
        "id": note.id,
        "kind": note.kind,
        "content": note.content,
        "author_name": note.author_name or "系统",
        "internal": bool(note.internal),
        "created_at": note.created_at,
        "deleted_at": note.deleted_at,
        "can_delete": note.kind == "agent" and note.deleted_at is None,
    }


def list_notes(db: Session, order: Order) -> list[dict]:
    notes = (
        db.query(OrderNote)
        .filter(
            OrderNote.order_id == order.id,
            OrderNote.deleted_at.is_(None),
        )
        .order_by(OrderNote.created_at.asc(), OrderNote.id.asc())
        .all()
    )
    return [_payload(note) for note in notes]


def add_note(
    db: Session,
    order: Order,
    actor: User,
    *,
    kind: str,
    content: str,
) -> OrderNote:
    kind = (kind or "").strip()
    if kind not in ("customer", "agent"):
        raise HTTPException(status_code=400, detail="备注类型只能是顾客备注或客服备注")
    text = (content or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="备注内容不能为空")
    if len(text) > 500:
        raise HTTPException(status_code=400, detail="备注最多 500 字")
    note = OrderNote(
        order_id=order.id,
        kind=kind,
        content=text,
        author_id=actor.id,
        author_name=actor.name,
        internal=kind == "agent",
        created_at=datetime.utcnow(),
    )
    db.add(note)
    db.flush()
    return note


def delete_note(
    db: Session,
    order: Order,
    actor: User,
    note_id: int,
) -> None:
    note = (
        db.query(OrderNote)
        .filter(OrderNote.id == note_id, OrderNote.order_id == order.id)
        .first()
    )
    if note is None:
        raise HTTPException(status_code=404, detail="备注不存在")
    if note.kind != "agent":
        raise HTTPException(status_code=400, detail="顾客备注只能追加，不能删除")
    if note.deleted_at is not None:
        return
    note.deleted_at = datetime.utcnow()
    note.deleted_by_id = actor.id
