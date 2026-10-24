from __future__ import annotations

import uuid
from datetime import datetime
from functools import partial

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from ..models import ChatSession, ConversationMessage
from ..services import conversations as conversation_service
from .llm import chat_completion
from .nodes.lookup import lookup_node
from .nodes.resolve import resolve_node
from .nodes.respond import respond_node
from .nodes.rewrite import rewrite_node
from .nodes.screen import screen_node
from .nodes.understand import understand_node
from .nodes.verify import verify_node
from .rewrite import LEVEL_SKIPPED
from .state import ChatState


def build_graph(db: Session):
    graph = StateGraph(ChatState)
    graph.add_node("screen", partial(screen_node, db=db))
    graph.add_node("rewrite", partial(rewrite_node, db=db, complete=chat_completion))
    graph.add_node("understand", partial(understand_node, db=db, complete=chat_completion))
    graph.add_node("lookup", partial(lookup_node, db=db))
    graph.add_node("verify", partial(verify_node, db=db))
    graph.add_node("resolve", partial(resolve_node, db=db))
    graph.add_node("respond", partial(respond_node, db=db, complete=chat_completion))
    graph.add_edge(START, "screen")
    graph.add_edge("screen", "rewrite")
    graph.add_edge("rewrite", "understand")
    graph.add_edge("understand", "lookup")
    graph.add_edge("lookup", "verify")
    graph.add_edge("verify", "resolve")
    graph.add_edge("resolve", "respond")
    graph.add_edge("respond", END)
    return graph.compile()


def run_chat(db: Session, session_id: str | None, message: str) -> dict:
    session_id = session_id or f"S-{uuid.uuid4().hex[:10]}"
    session = db.get(ChatSession, session_id)
    if session is None:
        session = conversation_service.create_session(db, session_id)
    elif session.handling_mode == "closed":
        conversation_service.reopen(db, session)

    history_rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.created_at.asc())
        .all()
    )
    history = [{"role": row.role, "content": row.content} for row in history_rows]

    user_message = ConversationMessage(session_id=session_id, role="user", content=message)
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
            "ticket_status": None,
            "intent": session.intent,
            "mode": (session.state or {}).get("mode"),
            "blocked": False,
            "route": "human",
            "handoff": session.handling_mode == "waiting_human",
            "handling_mode": session.handling_mode,
            "message_id": user_message_id,
            "reply_message_id": None,
            "rewrite_level": LEVEL_SKIPPED,
            "rewrite_reason": "human_mode",
            "rewrite_text": message,
            "screening": {"action": "none"},
        }

    # 先把顾客消息提交，模型生成期间客服可以接管；接管后本轮 bot 消息丢弃。
    db.commit()

    graph = build_graph(db)
    initial: ChatState = {
        "session_id": session_id,
        "message": message,
        "history": history,
        "session_state": session.state or {},
    }
    result = graph.invoke(initial)
    reply = result.get("reply") or "抱歉，我这边没有理解，麻烦再说一遍。"
    session = db.get(ChatSession, session_id)

    guard = (
        db.query(ChatSession)
        .filter(ChatSession.session_id == session_id, ChatSession.handling_mode == "ai")
        .update({ChatSession.last_message_at: datetime.utcnow()}, synchronize_session=False)
    )
    reply_message_id = None
    handling_mode = session.handling_mode
    if guard:
        previous_state = session.state or {}
        new_state = result.get("session_state") or {}
        if previous_state.get("flow") and not new_state.get("flow"):
            new_state["flow"] = previous_state["flow"]
        if (
            result.get("intent") == "refund"
            and new_state.get("mode") in ("collecting", "awaiting_confirmation", "awaiting_evidence")
            and not new_state.get("flow")
        ):
            new_state["flow"] = "refund"
        session.state = new_state
        if result.get("handoff") or result.get("ticket_status") == "escalated":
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
        bot_message = ConversationMessage(session_id=session_id, role="bot", content=reply)
        db.add(bot_message)
        db.flush()
        reply_message_id = bot_message.id
        handling_mode = session.handling_mode
    else:
        db.refresh(session)
        handling_mode = session.handling_mode

    conversation_service.refresh_session(db, session, message)
    db.commit()
    return {
        "session_id": session_id,
        "reply": reply if reply_message_id else "",
        "ticket_id": result.get("ticket_id"),
        "ticket_status": result.get("ticket_status"),
        "intent": result.get("intent") or session.intent,
        "mode": result.get("mode"),
        "blocked": bool(result.get("blocked")),
        "route": result.get("route"),
        "handoff": handling_mode == "waiting_human",
        "handling_mode": handling_mode,
        "message_id": user_message_id,
        "reply_message_id": reply_message_id,
        "rewrite_level": result.get("rewrite_level"),
        "rewrite_reason": result.get("rewrite_reason"),
        "rewrite_text": result.get("rewrite_text"),
        "screening": result.get("screening") or {"action": "none"},
    }
