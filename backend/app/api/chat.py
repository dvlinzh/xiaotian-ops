from __future__ import annotations

import logging
import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..agent import persona
from ..agent.graph import run_chat
from ..agent.llm import ModelNotConfigured
from ..config import settings
from ..db import get_db
from ..models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    ConversationTask,
    User,
)
from ..schemas import (
    ChatPollOut,
    ChatRequest,
    ChatResponse,
    EvidenceUploadResponse,
    MessageOut,
)
from ..services import conversation_state
from ..services import conversations as conversation_service
from ..services import evidence as evidence_service
from ..services.conversation_state import OPEN_TASK_STATUSES
from ..services.evidence import EvidenceError
from ..services.tickets import OPEN_STATUSES, transition_ticket
from ..security import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])

# 过程展示（对话轨迹）默认常驻；DEBUG_CONSOLE=0 统一关闭。
DEBUG_DEFAULT_LIMIT = 10
DEBUG_MAX_LIMIT = 50
_PHONE_RE = re.compile(r"1[3-9]\d{9}")
_SENSITIVE_KEYS = frozenset({"api_key", "authorization", "password", "token", "secret"})


def _sanitize(value: object, depth: int = 0) -> object:
    """递归脱敏：手机号打码、密钥类字段抹掉；不返回 API Key 与完整隐私数据。"""
    if depth > 12:
        return "…"
    if isinstance(value, str):
        return _PHONE_RE.sub(
            lambda match: match.group(0)[:3] + "****" + match.group(0)[-4:], value
        )
    if isinstance(value, dict):
        cleaned: dict = {}
        for key, item in value.items():
            if str(key).lower() in _SENSITIVE_KEYS:
                cleaned[key] = "***"
            else:
                cleaned[key] = _sanitize(item, depth + 1)
        return cleaned
    if isinstance(value, list):
        return [_sanitize(item, depth + 1) for item in value]
    return value


def _debug_turns(db: Session, session_id: str, limit: int) -> list[dict]:
    rows = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.created_at.desc(), AgentTrace.id.desc())
        .limit(200)
        .all()
    )
    turns: list[dict] = []
    for row in rows:
        payload = (row.reply_meta or {}).get("debug")
        if not isinstance(payload, dict) or not payload:
            continue
        turn = dict(payload)
        turn.setdefault(
            "created_at",
            row.created_at.isoformat() if row.created_at else None,
        )
        turns.append(_sanitize(turn))
        if len(turns) >= limit:
            break
    return turns


@router.post("", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    try:
        result = run_chat(db, payload.session_id, payload.message)
        return ChatResponse(**result)
    except ModelNotConfigured as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail=persona.api_error()) from exc
    except Exception:  # noqa: BLE001 - 细节写日志，对顾客只给可读提示
        db.rollback()
        logger.exception("chat failed for session %s", payload.session_id)
        raise HTTPException(
            status_code=500, detail=persona.api_error()
        )


@router.get("/{session_id}/debug")
def debug_trace(
    session_id: str,
    limit: int = DEBUG_DEFAULT_LIMIT,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """过程轨迹：默认对所有会话开放；DEBUG_CONSOLE=0 时整体关闭。

    返回 ``{enabled, turns, reason?}``；turns 按时间倒序（最新在前），最多 ``limit`` 轮。
    """
    enabled = bool(getattr(settings, "debug_console", True))
    if not enabled:
        return {"enabled": False, "turns": [], "reason": "debug_disabled"}
    if db.get(ChatSession, session_id) is None:
        return {"enabled": True, "turns": [], "reason": "session_not_found"}
    try:
        turns_limit = max(1, min(int(limit or DEBUG_DEFAULT_LIMIT), DEBUG_MAX_LIMIT))
    except (TypeError, ValueError):
        turns_limit = DEBUG_DEFAULT_LIMIT
    return {"enabled": True, "turns": _debug_turns(db, session_id, turns_limit)}


@router.get("/{session_id}", response_model=ChatPollOut)
def history(
    session_id: str,
    after_id: int | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=persona.session_missing())
    query = db.query(ConversationMessage).filter(
        ConversationMessage.session_id == session_id
    )
    if after_id is not None:
        query = query.filter(ConversationMessage.id > after_id)
    rows = query.order_by(ConversationMessage.id.asc()).all()
    return ChatPollOut(
        messages=[MessageOut.model_validate(row) for row in rows],
        handling_mode=session.handling_mode,
        reply=None,
    )


def _refund_task(db: Session, session_id: str) -> ConversationTask | None:
    """当前会话的退款办理任务：上传材料要写它的 material_status。"""
    tasks = (
        db.query(ConversationTask)
        .filter(
            ConversationTask.session_id == session_id,
            ConversationTask.status.in_(OPEN_TASK_STATUSES),
        )
        .order_by(ConversationTask.created_at.desc(), ConversationTask.id.desc())
        .all()
    )
    for task in tasks:
        if task.sop == "refund_apply" or task.kind == "refund":
            return task
    return None


def _record_staged_facts(
    db: Session, session_id: str, task: ConversationTask | None, item: dict
) -> None:
    """把已暂存材料的文字与文件引用写进事实本，供建单校验与对客确认。"""
    session = db.get(ChatSession, session_id)
    items = evidence_service.staged_items(session)
    texts = [str(row.get("evidence_text") or "").strip() for row in items]
    refs = [str(row.get("storage_ref") or "") for row in items if row.get("storage_ref")]
    source_ref = f"evidence:{item['file_id']}"
    task_id = task.id if task is not None else None
    conversation_state.upsert_fact(
        db,
        session_id,
        "refund.evidence_text",
        "\n".join(text for text in texts if text),
        source_type="document",
        source_ref=source_ref,
        task_id=task_id,
    )
    conversation_state.upsert_fact(
        db,
        session_id,
        "refund.evidence_files",
        refs,
        source_type="document",
        source_ref=source_ref,
        task_id=task_id,
    )


@router.post("/{session_id}/evidence", response_model=EvidenceUploadResponse)
async def upload_evidence(
    session_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """顾客发证明材料：视觉模型转文字；建单前按 session 暂存，建单时再绑定工单。"""
    session = db.get(ChatSession, session_id)
    ticket = conversation_service.latest_open_ticket(db, session_id)
    if session is None and ticket is None:
        raise HTTPException(status_code=404, detail=persona.session_missing())
    if session is not None and session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail=persona.session_closed())
    data = await file.read(settings.evidence_max_bytes + 1)
    if len(data) > settings.evidence_max_bytes:
        raise HTTPException(
            status_code=400,
            detail=persona.evidence_too_large(settings.evidence_max_bytes // (1024 * 1024)),
        )
    try:
        item = evidence_service.store_evidence(
            filename=file.filename or "evidence",
            content_type=file.content_type,
            data=data,
            ticket_no=ticket.ticket_no if ticket is not None else "",
            session_id=session_id,
        )
    except EvidenceError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    extraction = evidence_service.extract_evidence(db, item)
    item["evidence_text"] = extraction.text
    item["extraction_status"] = extraction.status
    task = _refund_task(db, session_id)
    staged = ticket is None
    if staged:
        evidence_service.stage_evidence(session, item)
        material_status = "extracted" if extraction.ok else "uploaded"
        if task is not None:
            task.material_status = material_status
        if extraction.ok:
            _record_staged_facts(db, session_id, task, item)
    else:
        # 工单已存在（客服要求补材料）：材料挂原工单，沿用旧流程。
        ticket.evidence_items = list(ticket.evidence_items or []) + [
            evidence_service.evidence_ref(item)
        ]
        material_status = ticket.evidence_status
        if extraction.ok:
            text = f"材料文字：{extraction.text}"
            ticket.evidence_notes = (
                f"{ticket.evidence_notes}\n{text}" if ticket.evidence_notes else text
            )
            ticket.evidence_status = "provided"
            material_status = "provided"
        elif extraction.status == "unavailable":
            # 模型不可用不阻塞人工核对：文件先归档，文字由人工看。
            ticket.evidence_status = "provided"
            material_status = "provided"
        if ticket.status == "evidence_needed" and material_status == "provided":
            transition_ticket(db, ticket, "evidence_provided", None, note="顾客已上传证明材料")
    if extraction.ok:
        message = (
            persona.evidence_extracted(extraction.text)
            if staged
            else persona.evidence_recorded()
        )
    elif extraction.status == "unclear":
        message = persona.evidence_blurry()
    else:
        message = persona.evidence_received()

    db.add(
        ConversationMessage(
            session_id=session_id, role="user", content=f"[图片：{item['file_name']}]"
        )
    )
    ai_mode = session is not None and session.handling_mode == "ai"
    if ai_mode:
        db.add(ConversationMessage(session_id=session_id, role="bot", content=message))
    else:
        message = ""
    if session is not None:
        session.last_message_at = datetime.utcnow()
        if ai_mode and not staged:
            # 材料已通过上传接口收到，会话状态同步结束，避免下一条消息再次触发升级。
            state = dict(session.state or {})
            state["mode"] = "done"
            state.pop("pending", None)
            session.state = state
        conversation_service.refresh_session(db, session)
    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("evidence upload commit failed for session %s", session_id)
        raise HTTPException(status_code=500, detail=persona.evidence_save_failed()) from exc
    return EvidenceUploadResponse(
        ok=True,
        staged=staged,
        ticket_id=ticket.id if ticket is not None else None,
        file_id=item["file_id"],
        file_name=item["file_name"],
        mime=item["mime"],
        size=item["size"],
        evidence_text=extraction.text,
        material_status=material_status,
        needs_confirm=extraction.ok,
        retry_required=extraction.retryable,
        message=message,
        evidence_status=(ticket.evidence_status if ticket is not None else material_status),
        reply=message,
    )
