from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..agent.graph import run_chat
from ..db import get_db
from ..models import ChatSession, ConversationMessage, Order, Ticket, User
from ..schemas import (
    AgentOut,
    ConversationAttentionOut,
    ConversationCloseIn,
    ConversationDetail,
    ConversationHandbackIn,
    ConversationListItem,
    ConversationMessageIn,
    ConversationMessageOut,
    ConversationReassignIn,
    ConversationSummaryOut,
    OrderCustomerIn,
    OrderRefundIn,
)
from ..security import require_roles
from ..services import conversations as svc
from ..services import orders as order_svc
from ..services import traces as trace_service
from ..services.tickets import not_eval_session

router = APIRouter(prefix="/api/conversations", tags=["conversations"])
agents_router = APIRouter(prefix="/api/agents", tags=["agents"])

logger = logging.getLogger(__name__)


def _get_session(db: Session, session_id: str) -> ChatSession:
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


def _ensure_access(session: ChatSession, user: User) -> None:
    if user.role in ("supervisor", "developer"):
        return
    if session.owner_id != user.id:
        raise HTTPException(status_code=403, detail="无权访问该会话")


def _ensure_takeover_access(db: Session, session: ChatSession, user: User) -> None:
    """客服接管自己的会话；若会话已被他人接管，返回 409 供前端刷新。"""
    if user.role in ("supervisor", "developer") or session.owner_id == user.id:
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


@router.get("/attention", response_model=ConversationAttentionOut)
def conversation_attention(
    scope: str = "mine",
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """导航角标：一处算好，一级图标 / 二级栏 / 二级导航都读这一份。"""
    return svc.attention_counts(db, user, scope=scope)


@agents_router.get("", response_model=list[AgentOut])
def list_agents(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """改派候选：在线客服 + 主管（客服也能把会话交给领导）。"""
    staff = (
        db.query(User)
        .filter(User.role.in_(("agent", "supervisor")), User.enabled.is_(True))
        .order_by(User.name.asc())
        .all()
    )
    result: list[AgentOut] = []
    for person in staff:
        count = (
            db.query(func.count(ChatSession.session_id))
            .filter(
                ChatSession.owner_id == person.id,
                ChatSession.handling_mode != "closed",
                not_eval_session(ChatSession.session_id),
            )
            .scalar()
            or 0
        )
        result.append(
            AgentOut(
                id=person.id,
                name=person.name,
                status=person.status,
                role=person.role,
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
    # 打开会话 = 看到消息：这个人的未读位置推到最新一条
    svc.mark_conversation_read(db, session.session_id, user.id)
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


@router.post("/{session_id}/agent-retry", response_model=ConversationDetail)
def agent_retry(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """重试这一轮：用最后一条顾客消息把 AI 重跑一次，不新增顾客消息。

    只在「AI 没回复顾客」时有意义；已经有回复、或会话已被人工接手时不重跑。
    """
    session = _get_session(db, session_id)
    _ensure_takeover_access(db, session, user)
    if session.handling_mode == "closed":
        raise HTTPException(status_code=409, detail="会话已关闭，不能重试")
    if session.handling_mode == "human":
        raise HTTPException(status_code=409, detail="会话已由人工接手，不能重试")
    last_user = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "user",
        )
        .order_by(ConversationMessage.id.desc())
        .first()
    )
    if last_user is None:
        raise HTTPException(status_code=409, detail="这条会话里还没有顾客消息")
    answered = (
        db.query(ConversationMessage.id)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "bot",
            ConversationMessage.id > last_user.id,
        )
        .first()
    )
    if answered is not None:
        raise HTTPException(status_code=409, detail="这一轮 AI 已经回复过了")
    try:
        run_chat(db, session_id, last_user.content, reuse_last_message=True)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 细节写日志，对坐席只给可读提示
        db.rollback()
        logger.exception("agent retry failed for session %s", session_id)
        raise HTTPException(status_code=502, detail="AI 这一轮还是没跑通，可以转人工") from exc
    db.refresh(session)
    return svc.conversation_detail(db, session)


@router.post("/{session_id}/reassign", response_model=ConversationDetail)
def reassign(
    session_id: str,
    payload: ConversationReassignIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    svc.reassign(db, session, user, payload.owner_id)
    _commit(db)
    return svc.conversation_detail(db, session)


def _session_order(
    db: Session, session: ChatSession, order_no: str
) -> Order:
    """只允许操作本次会话识别出的订单，避免借会话编号动别人的单。"""
    order = db.query(Order).filter(Order.order_no == order_no).first()
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session.session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    ticket = svc.latest_ticket(db, session.session_id)
    orders, _ = order_svc.related_orders(db, ticket, messages)
    if not any(item.id == order.id for item in orders):
        raise HTTPException(status_code=404, detail="该订单不在本次会话中")
    return order


@router.post("/{session_id}/orders/{order_no}/refund", response_model=ConversationDetail)
def refund_order(
    session_id: str,
    order_no: str,
    payload: OrderRefundIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    order = _session_order(db, session, order_no)
    order_svc.apply_refund(
        db,
        session,
        order,
        user,
        quantity=payload.quantity,
        refund_amount=payload.refund_amount,
        supplier_amount=payload.supplier_amount,
        note=payload.note,
        override=payload.override,
    )
    _commit(db)
    return svc.conversation_detail(db, session)


@router.patch("/{session_id}/orders/{order_no}/customer", response_model=ConversationDetail)
def update_order_customer(
    session_id: str,
    order_no: str,
    payload: OrderCustomerIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    session = _get_session(db, session_id)
    _ensure_access(session, user)
    order = _session_order(db, session, order_no)
    order_svc.update_customer(
        db,
        session,
        order,
        user,
        customer_name=payload.customer_name,
        customer_phone=payload.customer_phone,
        customer_id_no=payload.customer_id_no,
    )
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
    if not payload.content.strip() and not payload.attachments:
        raise HTTPException(status_code=400, detail="消息不能为空")
    message: ConversationMessage = svc.send_agent_message(
        db,
        session,
        user,
        payload.content,
        payload.client_message_id,
        payload.attachments,
    )
    _commit(db)
    return ConversationMessageOut.model_validate(
        {
            "id": message.id,
            "role": message.role,
            "content": message.content,
            "attachments": payload.attachments,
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
