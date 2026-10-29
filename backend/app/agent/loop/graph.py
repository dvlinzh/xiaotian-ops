"""9 节点 loop 的图与聊天入口（feature flag 开启时由 run_chat 调用）。"""

from __future__ import annotations

from datetime import datetime
from functools import partial

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from ...models import ChatSession, ConversationMessage
from ...services import conversations as conversation_service
from ...services import summaries, traces
from .. import persona
from . import nodes
from .llm_config import NODE_IDS, complete_for
from .state import LoopState


def _node_completes(complete):
    """测试注入的 complete 原样传给所有节点；否则按节点读取配置。"""
    if complete is not None:
        return {node_id: complete for node_id in NODE_IDS}
    return {
        node_id: partial(complete_for, node_id=node_id) for node_id in NODE_IDS
    }


def build_loop_graph(db: Session, complete=None):
    completes = _node_completes(complete)
    graph = StateGraph(LoopState)
    graph.add_node(
        "safety", partial(nodes.safety_node, db=db, complete=completes["safety"])
    )
    graph.add_node(
        "route", partial(nodes.route_node, db=db, complete=completes["route"])
    )
    graph.add_node(
        "planner", partial(nodes.planner_node, db=db, complete=completes["planner"])
    )
    graph.add_node("act", partial(nodes.act_node, db=db))
    graph.add_node("reflect", partial(nodes.reflect_node, db=db))
    graph.add_node("verify", partial(nodes.verify_node, db=db))
    graph.add_node(
        "respond", partial(nodes.respond_node, db=db, complete=completes["respond"])
    )
    graph.add_node(
        "output_guard",
        partial(nodes.output_guard_node, db=db, complete=completes["output_guard"]),
    )
    graph.add_node("handoff", partial(nodes.handoff_node, db=db))

    graph.add_edge(START, "safety")
    graph.add_conditional_edges(
        "safety",
        nodes.safety_route,
        {"respond": "respond", "handoff": "handoff", "route": "route"},
    )
    graph.add_conditional_edges(
        "route", nodes.route_route, {"act": "act", "planner": "planner"}
    )
    graph.add_conditional_edges(
        "planner", nodes.planner_route, {"handoff": "handoff", "act": "act"}
    )
    graph.add_conditional_edges(
        "act", nodes.act_route, {"verify": "verify", "reflect": "reflect"}
    )
    graph.add_conditional_edges(
        "reflect",
        nodes.reflect_route,
        {"handoff": "handoff", "planner": "planner", "verify": "verify", "act": "act"},
    )
    graph.add_conditional_edges(
        "verify",
        nodes.verify_route,
        {"handoff": "handoff", "respond": "respond", "reflect": "reflect"},
    )
    graph.add_edge("respond", "output_guard")
    graph.add_conditional_edges(
        "output_guard",
        nodes.output_guard_route,
        {"handoff": "handoff", "end": END},
    )
    graph.add_edge("handoff", END)
    return graph.compile()


def run_loop_chat(
    db: Session,
    session_id: str,
    message: str,
    history: list[dict],
    user_message_id: int,
    *,
    complete=None,
) -> dict:
    """执行一轮 9 节点 loop，并复用旧入口的落库、接管竞争与审计收尾。"""
    session = db.get(ChatSession, session_id)
    initial: LoopState = {
        "session_id": session_id,
        "message": message,
        "message_id": user_message_id,
        "history": history,
        "session_state": dict(session.state or {}) if session is not None else {},
        "step_index": 0,
        "observations": [],
        "act_count": 0,
        "reflect_count": 0,
        "replan_count": 0,
        "verify_bounces": 0,
        "guard_rewrites": 0,
        "touched_task_ids": [],
        "retried_steps": [],
        "retry_counts": {},
    }
    result = build_loop_graph(db, complete=complete).invoke(initial)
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
                confidence=None,
                lookup_result={
                    "route": result.get("route"),
                    "observations": (result.get("observations") or [])[-5:],
                },
                verify_result=result.get("verify_result") or {},
                reply=reply,
                reply_mode=result.get("reply_mode") or "",
                reply_meta=result.get("reply_meta") or {},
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

    ticket_ids = list(result.get("ticket_ids") or [])
    return {
        "session_id": session_id,
        "reply": reply if reply_message_id else "",
        "ticket_id": result.get("ticket_id"),
        "ticket_ids": ticket_ids,
        "ticket_status": result.get("ticket_status"),
        "intent": result.get("intent") or session.intent,
        "mode": result.get("mode"),
        "blocked": result.get("safety_action") == "block",
        "route": result.get("route"),
        "reply_mode": result.get("reply_mode"),
        "reply_meta": result.get("reply_meta") or {},
        "handoff": handling_mode == "waiting_human",
        "handoff_reason": result.get("handoff_reason"),
        "handoff_card": result.get("handoff_card") or {},
        "handling_mode": handling_mode,
        "task_id": result.get("task_id"),
        "active_task_id": result.get("active_task_id"),
        "primary_task_id": result.get("primary_task_id"),
        "priority_hint": [],
        "scenario": result.get("scenario"),
        "confidence": None,
        "message_id": user_message_id,
        "reply_message_id": reply_message_id,
        "rewrite_level": "skipped",
        "rewrite_reason": "loop_v2",
        "rewrite_text": message,
        "screening": result.get("safety") or {"action": "none"},
        "verify_result": result.get("verify_result") or {},
    }
