from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..agent.graph import run_chat
from ..agent.llm import ModelNotConfigured
from ..config import settings
from ..db import get_db
from ..models import ChatSession, ConversationMessage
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


@router.post("", response_model=ChatResponse)
def chat(payload: ChatRequest, db: Session = Depends(get_db)):
    try:
        result = run_chat(db, payload.session_id, payload.message)
        return ChatResponse(**result)
    except ModelNotConfigured as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception:  # noqa: BLE001 - 细节写日志，对顾客只给可读提示
        db.rollback()
        logger.exception("chat failed for session %s", payload.session_id)
        raise HTTPException(
            status_code=500, detail="抱歉，对话暂时不可用，麻烦稍后再试一次。"
        )


@router.get("/{session_id}", response_model=ChatPollOut)
def history(
    session_id: str,
    after_id: int | None = None,
    db: Session = Depends(get_db),
):
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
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
            status_code=409, detail="本次对话已结束，请先发送文字消息重新开启会话"
        )
    ticket = conversation_service.latest_open_ticket(db, session_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="当前会话还没有待补材料的工单，请先完成退款申请")
    data = await file.read(settings.evidence_max_bytes + 1)
    if len(data) > settings.evidence_max_bytes:
        raise HTTPException(
            status_code=400,
            detail=(
                "图片太大了，请控制在 "
                f"{settings.evidence_max_bytes // (1024 * 1024)}MB 以内"
            ),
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
        reply = (
            "收到，材料我这边已经收到，会连同您的情况说明一起交给供应商/领导，"
            "他们会尽快帮您处理。"
        )
    else:
        reply = "收到，材料已经记在工单里了，工作人员核对时会一起看。"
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
        raise HTTPException(status_code=500, detail="材料保存失败，请稍后再试") from exc
    return EvidenceUploadResponse(
        ok=True,
        ticket_id=ticket.id,
        file_id=item["file_id"],
        evidence_status=ticket.evidence_status,
        reply=reply,
    )
