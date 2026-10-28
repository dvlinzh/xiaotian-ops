from __future__ import annotations

import uuid
from datetime import datetime
from functools import partial

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from ..models import ChatSession, ConversationMessage, ConversationTask, Ticket
from ..services import conversations as conversation_service
from ..services import summaries, tasks as task_service, traces
from ..services.tickets import add_event
from .llm import chat_completion
from . import persona
from .nodes.coverage import coverage_node, coverage_route
from .nodes.lookup import lookup_node
from .nodes.plan import plan_node
from .nodes.resolve import resolve_node
from .nodes.respond import respond_node
from .nodes.rewrite import rewrite_node
from .nodes.screen import screen_node
from .nodes.secondary import secondary_node
from .nodes.understand import understand_node
from .nodes.verify import verify_node
from .rewrite import LEVEL_SKIPPED
from .state import ChatState


def build_graph(db: Session):
    graph = StateGraph(ChatState)
    graph.add_node("screen", partial(screen_node, db=db))
    graph.add_node("rewrite", partial(rewrite_node, db=db, complete=chat_completion))
    graph.add_node("understand", partial(understand_node, db=db, complete=chat_completion))
    graph.add_node("plan", partial(plan_node, db=db))
    graph.add_node("lookup", partial(lookup_node, db=db))
    graph.add_node("verify", partial(verify_node, db=db))
    graph.add_node("resolve", partial(resolve_node, db=db))
    graph.add_node("secondary", partial(secondary_node, db=db))
    graph.add_node("coverage", partial(coverage_node, db=db))
    graph.add_node("respond", partial(respond_node, db=db, complete=chat_completion))
    graph.add_edge(START, "screen")
    graph.add_edge("screen", "rewrite")
    graph.add_edge("rewrite", "understand")
    graph.add_edge("understand", "plan")
    graph.add_edge("plan", "lookup")
    graph.add_edge("lookup", "verify")
    graph.add_edge("verify", "resolve")
    graph.add_edge("resolve", "secondary")
    graph.add_edge("secondary", "coverage")
    graph.add_conditional_edges(
        "coverage", coverage_route, {"resolve": "resolve", "respond": "respond"}
    )
    graph.add_edge("respond", END)
    return graph.compile()


def run_chat(
    db: Session,
    session_id: str | None,
    message: str,
    *,
    force_loop: bool = False,
) -> dict:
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

    from ..config import settings

    if settings.agent_loop_v2 or force_loop:
        from .loop.graph import run_loop_chat

        return run_loop_chat(
            db, session_id, message, history, user_message_id
        )

    graph = build_graph(db)
    initial: ChatState = {
        "session_id": session_id,
        "message": message,
        "history": history,
        "session_state": session.state or {},
    }
    result = graph.invoke(initial)
    reply = result.get("reply") or persona.fallback_retry()
    if result.get("ticket_reused") and result.get("ticket_id"):
        reused = db.get(Ticket, result["ticket_id"])
        if reused is not None:
            reply = persona.reused_ticket(reused.status)
            result["reply"] = reply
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
        if previous_state.get("reopened"):
            # set_session 每轮重建 state；重开标记保留到后续轮次，供上下文使用。
            new_state["reopened"] = previous_state["reopened"]
            new_state["reopened_at"] = previous_state.get("reopened_at")
            if previous_state.get("reopened_notice_owner_id"):
                new_state["reopened_notice_owner_id"] = previous_state[
                    "reopened_notice_owner_id"
                ]
        if previous_state.get("flow") and not new_state.get("flow"):
            new_state["flow"] = previous_state["flow"]
        if (
            previous_state.get("pending_human_request")
            and not result.get("pending_human_resolved")
            and not result.get("pending_human_cleared")
            and not new_state.get("pending_human_request")
        ):
            new_state["pending_human_request"] = previous_state["pending_human_request"]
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
            ticket = db.get(Ticket, result["ticket_id"]) if result.get("ticket_id") else None
            if ticket is not None:
                add_event(
                    db,
                    ticket,
                    None,
                    "conversation_handoff",
                    ticket.status,
                    ticket.status,
                    result.get("handoff_reason") or "AI 转人工",
                )
        bot_message = ConversationMessage(session_id=session_id, role="bot", content=reply)
        db.add(bot_message)
        db.flush()
        reply_message_id = bot_message.id
        handling_mode = session.handling_mode

        task_id = result.get("task_id") or new_state.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        if task is not None and result.get("task_id"):
            try:
                task_service.sync_after_turn(
                    db,
                    task,
                    state=result,
                    session_state=new_state,
                )
            except Exception:  # noqa: BLE001 - 账本同步失败不阻断回复
                pass
        for context in (result.get("task_contexts") or [])[1:]:
            extra_task_id = context.get("task_id")
            extra_task = db.get(ConversationTask, extra_task_id) if extra_task_id else None
            if extra_task is None:
                continue
            try:
                task_service.sync_after_turn(
                    db,
                    extra_task,
                    state={"mode": context.get("mode")},
                    session_state={"slots": dict(context.get("slots") or {})},
                )
            except Exception:  # noqa: BLE001 - 次任务同步失败不阻断回复
                pass
        try:
            traces.record_trace(
                db,
                session_id=session_id,
                message_id=user_message_id,
                task_id=task_id,
                normalized_query=result.get("normalized_query") or message,
                rewrite_level=result.get("rewrite_level") or "",
                scenario=result.get("scenario") or "",
                confidence=result.get("confidence"),
                lookup_result=_lookup_result(result),
                verify_result=result.get("verification") or {},
                reply=reply,
                reply_mode=result.get("reply_mode") or "",
                reply_meta=result.get("reply_meta") or {},
            )
        except Exception:  # noqa: BLE001 - 审计失败不阻断回复
            pass
        try:
            summaries.maybe_update_summaries(db, session_id, task_id)
        except Exception:  # noqa: BLE001 - 摘要失败不阻断回复
            pass
    else:
        db.refresh(session)
        handling_mode = session.handling_mode

    conversation_service.refresh_session(db, session, message)
    db.commit()
    ticket_ids = result.get("ticket_ids") or (
        [result["ticket_id"]] if result.get("ticket_id") else []
    )
    return {
        "session_id": session_id,
        "reply": reply if reply_message_id else "",
        "ticket_id": result.get("ticket_id"),
        "ticket_ids": ticket_ids,
        "ticket_status": result.get("ticket_status"),
        "intent": result.get("intent") or session.intent,
        "mode": result.get("mode"),
        "blocked": bool(result.get("blocked")),
        "route": result.get("route"),
        "reply_mode": result.get("reply_mode"),
        "reply_meta": result.get("reply_meta") or {},
        "handoff": handling_mode == "waiting_human",
        "handoff_reason": result.get("handoff_reason"),
        "handling_mode": handling_mode,
        "task_id": result.get("task_id"),
        "active_task_id": result.get("active_task_id"),
        "primary_task_id": result.get("primary_task_id"),
        "priority_hint": result.get("priority_hint"),
        "scenario": result.get("scenario"),
        "confidence": result.get("confidence"),
        "message_id": user_message_id,
        "reply_message_id": reply_message_id,
        "rewrite_level": result.get("rewrite_level"),
        "rewrite_reason": result.get("rewrite_reason"),
        "rewrite_text": result.get("rewrite_text"),
        "screening": result.get("screening") or {"action": "none"},
    }


def _lookup_result(result: ChatState) -> dict:
    return {
        "order_id": result.get("order_id"),
        "rule_id": result.get("rule_id"),
        "quote": result.get("quote"),
        "missing": result.get("missing") or [],
        "lookup_error": result.get("lookup_error"),
    }
