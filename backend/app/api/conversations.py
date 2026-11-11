from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ChatSession, ConversationMessage, User
from ..schemas import (
    AgentOut,
    ConversationCloseIn,
    ConversationDetail,
    ConversationHandbackIn,
    ConversationListItem,
    ConversationMessageIn,
    ConversationMessageOut,
    ConversationReassignIn,
    ConversationSummaryOut,
)
from ..security import require_roles
from ..services import conversations as svc
from ..services import traces as trace_service
from ..services.tickets import not_eval_session

router = APIRouter(prefix="/api/conversations", tags=["conversations"])
agents_router = APIRouter(prefix="/api/agents", tags=["agents"])


def _get_session(db: Session, session_id: str) -> ChatSession:
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


def _ensure_access(session: ChatSession, user: User) -> None:
    if user.role == "supervisor":
        return
    if session.owner_id != user.id:
        raise HTTPException(status_code=403, detail="无权访问该会话")


def _ensure_takeover_access(db: Session, session: ChatSession, user: User) -> None:
    """客服接管自己的会话；若会话已被他人接管，返回 409 供前端刷新。"""
    if user.role == "supervisor" or session.owner_id == user.id:
        return
    if session.owner_id is None:
        return
    owner = db.get(User, session.owner_id) if session.owner_id else None
    if session.handling_mode == "human" and owner is not None:
        raise HTTPException(status_code=409, detail=f"已被 {owner.name} 接管")
    raise HTTPException(status_code=403, detail="无权访问该会话")


def _commit(db: Session) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


@router.get("/{session_id}/traces")
def conversation_traces(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    return [
        {
            "id": trace.id,
            "message_id": trace.message_id,
            "task_id": trace.task_id,
            "normalized_query": trace.normalized_query,
            "rewrite_level": trace.rewrite_level,
            "scenario": trace.scenario,
            "confidence": trace.confidence,
            "lookup_result": trace.lookup_result,
            "verify_result": trace.verify_result,
            "reply": trace.reply,
            "reply_mode": trace.reply_mode,
            "reply_meta": trace.reply_meta,
            "model": trace.model,
            "prompt_version": trace.prompt_version,
            "created_at": trace.created_at,
        }
        for trace in trace_service.list_traces(db, session_id)
    ]


@router.get("/summary", response_model=ConversationSummaryOut)
def conversation_summary(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    return svc.summary(db)


@agents_router.get("", response_model=list[AgentOut])
def list_agents(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    agents = db.query(User).filter(User.role == "agent").order_by(User.name.asc()).all()
    result: list[AgentOut] = []
    for agent in agents:
        count = (
            db.query(func.count(ChatSession.session_id))
            .filter(
                ChatSession.owner_id == agent.id,
                ChatSession.handling_mode != "closed",
                not_eval_session(ChatSession.session_id),
            )
            .scalar()
            or 0
        )
        result.append(
            AgentOut(
                id=agent.id,
                name=agent.name,
                status=agent.status,
                open_conversations=int(count),
            )
        )
    return result


@router.get("", response_model=list[ConversationListItem])
def list_conversations(
    scope: str = "mine",
    status: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    return svc.list_conversations(db, user, scope=scope, status=status)


@router.get("/{session_id}", response_model=ConversationDetail)
def conversation_detail(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    if user.role == "agent" and session.owner_id == user.id and session.unread_for_agent:
        session.unread_for_agent = 0
        _commit(db)
    return svc.conversation_detail(db, session)


@router.post("/{session_id}/takeover", response_model=ConversationDetail)
def takeover(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_takeover_access(db, session, user)
    svc.takeover(db, session, user)
    _commit(db)
    return svc.conversation_detail(db, session)


@router.post("/{session_id}/handback", response_model=ConversationDetail)
def handback(
    session_id: str,
    payload: ConversationHandbackIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    svc.handback(
        db,
        session,
        user,
        reason=payload.reason if payload else "",
        commitments=payload.commitments if payload else [],
    )
    _commit(db)
    return svc.conversation_detail(db, session)


@router.post("/{session_id}/reassign", response_model=ConversationDetail)
def reassign(
    session_id: str,
    payload: ConversationReassignIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    session = _get_session(db, session_id)
    svc.reassign(db, session, user, payload.owner_id)
    _commit(db)
    return svc.conversation_detail(db, session)


@router.post("/{session_id}/messages", response_model=ConversationMessageOut)
def send_message(
    session_id: str,
    payload: ConversationMessageIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    if session.owner_id != user.id:
        raise HTTPException(status_code=403, detail="只有当前会话 owner 可以发送消息，请先接管")
    if session.handling_mode != "human":
        raise HTTPException(status_code=409, detail="请先接管会话再发送消息")
    message: ConversationMessage = svc.send_agent_message(
        db,
        session,
        user,
        payload.content,
        payload.client_message_id,
    )
    _commit(db)
    return ConversationMessageOut.model_validate(
        {
            "id": message.id,
            "role": message.role,
            "content": message.content,
            "actor_id": message.actor_id,
            "actor_name": user.name,
            "client_message_id": message.client_message_id,
            "created_at": message.created_at,
        }
    )


@router.post("/{session_id}/close", response_model=ConversationDetail)
def close(
    session_id: str,
    payload: ConversationCloseIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    svc.close(db, session, user, payload.reason, payload.conclusion)
    _commit(db)
    return svc.conversation_detail(db, session)
