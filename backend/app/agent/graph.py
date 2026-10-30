"""聊天入口：单一路径走新主链（``agent/core``），并负责落库与响应映射。

- 图：``safety → route → think ⇄ act → verify → respond``，另有追问与 ``handoff`` 出口；
- 本文件保留原 ``run_chat`` 入口与既有落库逻辑（消息、接管竞争、审计、摘要）；
- ``force_loop`` 仅保留形参兼容（演示器仍会传），不再切换旧 loop。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import ChatSession, ConversationMessage, ConversationTask
from ..services import conversations as conversation_service
from ..services import summaries, traces
from . import persona
from .core import prompts as core_prompts
from .core.graph import run_core
from .core.state import AgentState


def run_chat(
    db: Session,
    session_id: str | None,
    message: str,
    *,
    force_loop: bool = False,
    complete=None,
) -> dict:
    """执行一轮对话；``complete`` 用于测试 / 演示注入假模型。"""
    del force_loop  # 保留形参兼容（demo/runner 仍会传），新链单一路径。
    session_id = session_id or f"S-{uuid.uuid4().hex[:10]}"
    session = db.get(ChatSession, session_id)
    if session is None:
        session = conversation_service.create_session(db, session_id)
    else:
        # 顾客回流前先结算静默，再决定是否重开。
        conversation_service.mark_silent(db, [session])
        if session.handling_mode in ("closed", "silent"):
            conversation_service.reopen(db, session)

    history_rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.created_at.asc())
        .all()
    )
    history = [
        {"id": row.id, "role": row.role, "content": row.content} for row in history_rows
    ]

    user_message = ConversationMessage(
        session_id=session_id, role="user", content=message
    )
    db.add(user_message)
    db.flush()
    user_message_id = user_message.id
    session.last_message_at = datetime.utcnow()
    session.unread_for_agent = (session.unread_for_agent or 0) + 1
    conversation_service.refresh_session(db, session, message)

    if session.handling_mode in ("human", "waiting_human"):
        # 人工接管后 AI 停发；顾客消息只落库，由客服回复。
        db.commit()
        return {
            "session_id": session_id,
            "reply": "",
            "ticket_id": None,
            "ticket_ids": [],
            "ticket_status": None,
            "intent": session.intent,
            "mode": (session.state or {}).get("mode"),
            "blocked": False,
            "route": "human",
            "reply_mode": None,
            "handoff": session.handling_mode == "waiting_human",
            "handling_mode": session.handling_mode,
            "message_id": user_message_id,
            "reply_message_id": None,
            "rewrite_level": "skipped",
            "rewrite_reason": "human_mode",
            "rewrite_text": message,
            "screening": {"action": "none"},
            "verify_result": {},
        }

    # 先把顾客消息提交，模型生成期间客服可以接管；接管后本轮 bot 消息丢弃。
    db.commit()

    previous_state = dict(session.state or {})
    initial: AgentState = {
        "session_id": session_id,
        "message": message,
        "message_id": user_message_id,
        "history": history,
        "session_state": previous_state,
        "task_id": previous_state.get("task_id"),
        "act_count": 0,
        "verify_bounces": 0,
    }
    result = run_core(db, initial, complete=complete)
    reply = result.get("reply") or persona.fallback_retry()

    session = db.get(ChatSession, session_id)
    guard = (
        db.query(ChatSession)
        .filter(
            ChatSession.session_id == session_id,
            ChatSession.handling_mode == "ai",
        )
        .update(
            {ChatSession.last_message_at: datetime.utcnow()},
            synchronize_session=False,
        )
    )
    reply_message_id = None
    handling_mode = session.handling_mode
    if guard:
        new_state = dict(result.get("session_state") or {})
        new_state["mode"] = result.get("mode") or new_state.get("mode")
        for key in ("reopened", "reopened_at", "reopened_notice_owner_id"):
            if previous_state.get(key) is not None and key not in new_state:
                new_state[key] = previous_state[key]
        session.state = new_state
        if result.get("handoff"):
            session.handling_mode = "waiting_human"
            session.waiting_since = datetime.utcnow()
            conversation_service.add_event(
                db,
                session,
                None,
                "handoff",
                "ai",
                "waiting_human",
                result.get("handoff_reason") or "AI 转人工",
            )
        bot_message = ConversationMessage(
            session_id=session_id, role="bot", content=reply
        )
        db.add(bot_message)
        db.flush()
        reply_message_id = bot_message.id
        handling_mode = session.handling_mode

        try:
            traces.record_trace(
                db,
                session_id=session_id,
                message_id=user_message_id,
                task_id=result.get("task_id"),
                normalized_query=message,
                rewrite_level="skipped",
                scenario=result.get("scenario") or "",
                confidence=(result.get("route_assessment") or {}).get("confidence"),
                lookup_result={
                    "route": result.get("route"),
                    "think_decision": result.get("think_decision"),
                    "plan": result.get("plan") or {},
                    "tool_result": result.get("tool_result") or {},
                },
                verify_result=result.get("verify_result") or {},
                reply=reply,
                reply_mode=result.get("reply_mode") or "",
                reply_meta={
                    "handoff_reason": result.get("handoff_reason"),
                    "safety_action": result.get("safety_action"),
                },
                prompt_version=(
                    core_prompts.THINK_PROMPT_VERSION
                    + "/"
                    + core_prompts.RESPOND_PROMPT_VERSION
                ),
            )
        except Exception:  # noqa: BLE001 - 审计失败不阻断回复
            pass
        try:
            summaries.maybe_update_summaries(db, session_id, result.get("task_id"))
        except Exception:  # noqa: BLE001 - 摘要失败不阻断回复
            pass
    else:
        db.refresh(session)
        handling_mode = session.handling_mode

    conversation_service.refresh_session(db, session, message)
    db.commit()

    task = (
        db.get(ConversationTask, result.get("task_id"))
        if result.get("task_id")
        else None
    )
    return {
        "session_id": session_id,
        "reply": reply if reply_message_id else "",
        "ticket_id": None,
        "ticket_ids": [],
        "ticket_status": None,
        "intent": "query",
        "mode": task.stage if task is not None else result.get("mode"),
        "blocked": result.get("safety_action") == "block",
        "route": result.get("route"),
        "reply_mode": result.get("reply_mode"),
        "handoff": handling_mode == "waiting_human",
        "handoff_reason": result.get("handoff_reason"),
        "handling_mode": handling_mode,
        "task_id": result.get("task_id"),
        "active_task_id": result.get("active_task_id"),
        "primary_task_id": result.get("task_id"),
        "priority_hint": [],
        "scenario": result.get("scenario") or ("order_query" if task is not None else None),
        "confidence": (result.get("route_assessment") or {}).get("confidence"),
        "message_id": user_message_id,
        "reply_message_id": reply_message_id,
        "rewrite_level": "skipped",
        "rewrite_reason": "core",
        "rewrite_text": message,
        "screening": result.get("safety") or {"action": "none"},
        "verify_result": result.get("verify_result") or {},
        "think_decision": result.get("think_decision"),
        "tool_result": result.get("tool_result") or {},
    }
