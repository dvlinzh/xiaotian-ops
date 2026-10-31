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
from ..models import AgentTrace, ChatSession, ConversationMessage
from ..schemas import (
    ChatPollOut,
    ChatRequest,
    ChatResponse,
    EvidenceUploadResponse,
    MessageOut,
)
from ..services import conversations as conversation_service
from ..services.evidence import EvidenceError, save_evidence
from ..services.tickets import transition_ticket

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/chat", tags=["chat"])

# 演示会话（含场景前缀）天然允许调试接口，无需环境开关。
DEMO_SESSION_PREFIX = "S-demo-run-"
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
def chat(payload: ChatRequest, db: Session = Depends(get_db)):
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
):
    """调试轨迹：演示会话始终可查；普通会话需 DEBUG_CONSOLE 开启。

    返回 ``{enabled, turns, reason?}``；turns 按时间倒序（最新在前），最多 ``limit`` 轮。
    """
    is_demo = session_id.startswith(DEMO_SESSION_PREFIX)
    enabled = is_demo or bool(getattr(settings, "debug_console", False))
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


@router.post("/{session_id}/evidence", response_model=EvidenceUploadResponse)
async def upload_evidence(
    session_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """顾客发证明材料图片：本地落盘、记到工单并在消息流里留痕。"""
    session = db.get(ChatSession, session_id)
    if session is not None and session.handling_mode == "closed":
        raise HTTPException(
            status_code=409, detail=persona.session_closed()
        )
    ticket = conversation_service.latest_open_ticket(db, session_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=persona.evidence_no_ticket())
    data = await file.read(settings.evidence_max_bytes + 1)
    if len(data) > settings.evidence_max_bytes:
        raise HTTPException(
            status_code=400,
            detail=persona.evidence_too_large(settings.evidence_max_bytes // (1024 * 1024)),
        )
    try:
        item = save_evidence(
            db,
            ticket,
            filename=file.filename or "evidence",
            content_type=file.content_type,
            data=data,
        )
    except EvidenceError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.add(
        ConversationMessage(
            session_id=session_id, role="user", content=f"[图片：{item['file_name']}]"
        )
    )
    ai_mode = session is not None and session.handling_mode == "ai"
    if ticket.status == "evidence_needed":
        # 状态机：evidence_needed → in_review（材料补齐）；是否升级由人工决定。
        transition_ticket(db, ticket, "evidence_provided", None, note="顾客已上传证明材料")
        reply = persona.evidence_received()
    else:
        reply = persona.evidence_recorded()
    if ai_mode:
        db.add(ConversationMessage(session_id=session_id, role="bot", content=reply))
    else:
        reply = ""
    if session is not None:
        session.last_message_at = datetime.utcnow()
        if ai_mode:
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
        ticket_id=ticket.id,
        file_id=item["file_id"],
        evidence_status=ticket.evidence_status,
        reply=reply,
    )
