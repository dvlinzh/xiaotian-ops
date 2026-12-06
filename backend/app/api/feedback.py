"""问题反馈：工作台会话 / 应用内提交的问题与建议，统一进开发者后台。

提交端只负责提交，不返回处理进度；管理端只给开发者看，一页装下列表与详情。
工单状态只有四种：pending 待处理 / in_progress 处理中 / resolved 已解决 / closed 已关闭。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ChatSession, FeedbackTicket, User
from ..security import require_roles

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

FEEDBACK_STATUSES = ("pending", "in_progress", "resolved", "closed")
STATUS_LABELS = {
    "pending": "待处理",
    "in_progress": "处理中",
    "resolved": "已解决",
    "closed": "已关闭",
}
SOURCE_LABELS = {"workbench": "工作台会话", "app": "应用内"}
CATEGORY_OPTIONS = (
    "答非所问",
    "信息有误",
    "流程不对",
    "语气不当",
    "功能异常",
    "数据不对",
    "界面问题",
    "建议",
    "其他",
)
EVENT_LABELS = {
    "start": "开始处理",
    "resolve": "标记已解决",
    "close": "关闭",
    "reopen": "重新打开",
}


class FeedbackSubmit(BaseModel):
    source: Literal["workbench", "app"]
    category: str = Field(min_length=1, max_length=30)
    description: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, max_length=100)
    conversation_no: str = Field(default="", max_length=20)
    page_path: str = Field(default="", max_length=200)
    page_label: str = Field(default="", max_length=60)
    context: dict = Field(default_factory=dict)


class FeedbackPatch(BaseModel):
    action: Literal["start", "resolve", "close", "reopen"]
    note: str = Field(default="", max_length=4000)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def _clean_messages(raw: object) -> list[dict]:
    """只留能用来复现问题的字段，最多 60 条；图片附件不进反馈库。"""
    if not isinstance(raw, list):
        return []
    messages: list[dict] = []
    for item in raw[-60:]:
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        messages.append(
            {
                "role": str(item.get("role") or "")[:20],
                "content": content[:2000],
                "actor_name": str(item.get("actor_name") or "")[:60],
                "created_at": str(item.get("created_at") or "")[:40],
            }
        )
    return messages


def _clean_context(raw: dict) -> dict:
    """上下文只收白名单字段，避免前端把整页 DOM 或附件塞进来。"""
    allowed = (
        "customer_name",
        "order_no",
        "product_name",
        "handling_mode",
        "conversation_no",
        "page_path",
        "page_label",
    )
    context = {
        key: str(raw.get(key) or "")[:200]
        for key in allowed
        if raw.get(key) not in (None, "")
    }
    messages = _clean_messages(raw.get("messages"))
    if messages:
        context["messages"] = messages
    context["message_count"] = len(messages)
    return context


def _summary(description: str) -> str:
    return " ".join(description.split())[:80]


def _ticket_out(ticket: FeedbackTicket, full: bool = False) -> dict:
    context = ticket.context if isinstance(ticket.context, dict) else {}
    events = ticket.events if isinstance(ticket.events, list) else []
    if full:
        context_out = context
        events_out = events
    else:
        context_out = {
            "customer_name": context.get("customer_name", ""),
            "order_no": context.get("order_no", ""),
            "page_path": context.get("page_path", ""),
            "page_label": context.get("page_label", ""),
            "message_count": int(context.get("message_count") or 0),
        }
        events_out = []
    return {
        "id": ticket.id,
        "feedback_no": ticket.feedback_no or f"FB-{ticket.id:04d}",
        "source": ticket.source,
        "source_label": SOURCE_LABELS.get(ticket.source, ticket.source),
        "category": ticket.category,
        "summary": ticket.summary or _summary(ticket.description),
        "description": ticket.description,
        "status": ticket.status,
        "status_label": STATUS_LABELS.get(ticket.status, ticket.status),
        "submitter": {
            "id": ticket.submitter_id,
            "name": ticket.submitter_name,
            "role": ticket.submitter_role,
        }
        if ticket.submitter_id
        else None,
        "session_id": ticket.session_id,
        "conversation_no": ticket.conversation_no,
        "page_path": ticket.page_path,
        "page_label": ticket.page_label,
        "context": context_out,
        "handler": {"id": ticket.handler_id, "name": ticket.handler_name}
        if ticket.handler_id
        else None,
        "resolution": ticket.resolution,
        "events": events_out,
        "created_at": _iso(ticket.created_at),
        "updated_at": _iso(ticket.updated_at),
        "resolved_at": _iso(ticket.resolved_at),
    }


def _get_ticket(db: Session, ticket_id: int) -> FeedbackTicket:
    ticket = db.get(FeedbackTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="反馈单不存在")
    return ticket


@router.post("", status_code=201)
def submit_feedback(
    payload: FeedbackSubmit,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor", "developer")),
):
    """所有员工都能提交；工作台来源必须是自己名下的会话。"""
    description = payload.description.strip()
    if not description:
        raise HTTPException(status_code=422, detail="问题不能为空")
    if payload.category not in CATEGORY_OPTIONS:
        raise HTTPException(status_code=422, detail="问题类型取值无效")

    session: ChatSession | None = None
    if payload.source == "workbench":
        if not payload.session_id:
            raise HTTPException(status_code=422, detail="工作台反馈必须带会话")
        session = db.get(ChatSession, payload.session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="会话不存在")
        if user.role == "agent" and session.owner_id != user.id:
            raise HTTPException(status_code=403, detail="只能反馈自己名下的会话")

    context = _clean_context(payload.context)
    conversation_no = (
        (session.conversation_no if session else "") or payload.conversation_no
    )
    if conversation_no:
        context["conversation_no"] = conversation_no
    if payload.source == "workbench" and session is not None:
        context["handling_mode"] = session.handling_mode or ""
        if session.request_summary:
            context.setdefault("request_summary", session.request_summary)

    now = datetime.utcnow()
    ticket = FeedbackTicket(
        source=payload.source,
        category=payload.category,
        summary=_summary(description),
        description=description,
        status="pending",
        submitter_id=user.id,
        submitter_name=user.name or user.email or "",
        submitter_role=user.role,
        session_id=session.session_id if session else None,
        conversation_no=conversation_no,
        page_path=payload.page_path,
        page_label=payload.page_label,
        context=context,
        events=[
            {
                "at": _iso(now),
                "actor": user.name or user.email or "",
                "action": "提交",
                "note": "",
            }
        ],
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.flush()
    ticket.feedback_no = f"FB-{ticket.id:04d}"
    db.commit()
    db.refresh(ticket)
    return {"ticket": _ticket_out(ticket, full=True)}


@router.get("/admin/tickets")
def list_feedback(
    status: str = "pending",
    source: str = "",
    q: str = "",
    limit: int = 200,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("developer")),
):
    """开发者后台的唯一列表：所有来源的反馈单都在这里。"""
    if status not in ("", *FEEDBACK_STATUSES):
        raise HTTPException(status_code=422, detail=f"status 取值无效：{status}")
    if source and source not in SOURCE_LABELS:
        raise HTTPException(status_code=422, detail=f"source 取值无效：{source}")

    tickets = (
        db.query(FeedbackTicket)
        .order_by(FeedbackTicket.created_at.desc(), FeedbackTicket.id.desc())
        .all()
    )
    if source:
        tickets = [ticket for ticket in tickets if ticket.source == source]

    keyword = q.strip().lower()
    if keyword:
        tickets = [
            ticket
            for ticket in tickets
            if keyword
            in " ".join(
                [
                    (ticket.feedback_no or "").lower(),
                    (ticket.summary or "").lower(),
                    (ticket.description or "").lower(),
                    (ticket.conversation_no or "").lower(),
                    (ticket.submitter_name or "").lower(),
                    (ticket.page_label or "").lower(),
                ]
            )
        ]

    counts = {
        "all": len(tickets),
        "pending": sum(1 for ticket in tickets if ticket.status == "pending"),
        "in_progress": sum(
            1 for ticket in tickets if ticket.status == "in_progress"
        ),
        "resolved": sum(1 for ticket in tickets if ticket.status == "resolved"),
        "closed": sum(1 for ticket in tickets if ticket.status == "closed"),
    }
    if status:
        tickets = [ticket for ticket in tickets if ticket.status == status]
    if limit > 0:
        tickets = tickets[: min(limit, 500)]

    return {
        "tickets": [_ticket_out(ticket) for ticket in tickets],
        "counts": counts,
        "categories": list(CATEGORY_OPTIONS),
        "sources": [
            {"value": key, "label": label} for key, label in SOURCE_LABELS.items()
        ],
    }


@router.get("/admin/tickets/{ticket_id}")
def feedback_detail(
    ticket_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("developer")),
):
    ticket = _get_ticket(db, ticket_id)
    return {"ticket": _ticket_out(ticket, full=True)}


@router.patch("/admin/tickets/{ticket_id}")
def patch_feedback(
    ticket_id: int,
    payload: FeedbackPatch,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("developer")),
):
    """开发者直接处理，不经过主管分派；每次动作写一条处理记录。"""
    ticket = _get_ticket(db, ticket_id)
    note = payload.note.strip()
    now = datetime.utcnow()

    if payload.action == "start":
        if ticket.status != "pending":
            raise HTTPException(status_code=409, detail="只有待处理的反馈能开始处理")
        ticket.status = "in_progress"
        ticket.handler_id = user.id
        ticket.handler_name = user.name or user.email or ""
    elif payload.action in ("resolve", "close"):
        if payload.action == "resolve" and ticket.status not in (
            "pending",
            "in_progress",
        ):
            raise HTTPException(status_code=409, detail="这张反馈已经结束")
        if payload.action == "close" and ticket.status == "closed":
            raise HTTPException(status_code=409, detail="这张反馈已经关闭")
        if not note:
            raise HTTPException(status_code=422, detail="请填写处理说明")
        ticket.status = "resolved" if payload.action == "resolve" else "closed"
        ticket.resolution = note
        ticket.resolved_at = now
        ticket.handler_id = user.id
        ticket.handler_name = user.name or user.email or ""
    elif payload.action == "reopen":
        if ticket.status not in ("resolved", "closed"):
            raise HTTPException(status_code=409, detail="只有已结束的反馈能重新打开")
        ticket.status = "pending"
        ticket.resolution = ""
        ticket.resolved_at = None

    event = {
        "at": _iso(now),
        "actor": user.name or user.email or "",
        "action": EVENT_LABELS[payload.action],
        "note": note,
    }
    ticket.events = [*(ticket.events or []), event]
    db.commit()
    db.refresh(ticket)
    return {"ticket": _ticket_out(ticket, full=True)}
