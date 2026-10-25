from __future__ import annotations

from sqlalchemy.orm import Session

from .. import screening
from ..llm import chat_completion
from ..rewrite import LEVEL_SKIPPED, run_rewrite
from ..state import ChatState
from .screen import finish_screen_block


def rewrite_node(
    state: ChatState,
    db: Session,
    complete=chat_completion,
) -> ChatState:
    if state.get("blocked"):
        return state
    session_state = dict(state.get("session_state") or {})
    mode = session_state.get("mode", "collecting")
    if mode in ("awaiting_confirmation", "awaiting_evidence"):
        # 确认与材料阶段不调模型（Eng Review A1）：短答句不重写。
        state["normalized_query"] = state["message"]
        state["rewrite_level"] = LEVEL_SKIPPED
        state["rewrite_reason"] = f"mode:{mode}"
        state["rewrite_text"] = ""
        state["screening"] = {"action": "none"}
        return state
    result = run_rewrite(
        db,
        state["message"],
        state.get("history") or [],
        session_state.get("slots") or {},
        complete,
    )
    state["normalized_query"] = result["normalized_query"]
    state["rewrite_level"] = result["level"]
    state["rewrite_reason"] = result["reason"]
    state["rewrite_text"] = result["text"]
    if result.get("semantic_unavailable"):
        screening.record_event(
            db,
            state["session_id"],
            category="semantic",
            source="model",
            action="semantic_unavailable",
            message=state["message"],
        )
    semantic = result.get("semantic")
    state["semantic_screen"] = semantic or {}
    if semantic:
        confidence = float(semantic.get("confidence") or 0.0)
        category = semantic.get("category") or ""
        if confidence >= screening.SEMANTIC_BLOCK_THRESHOLD:
            screening.record_event(
                db,
                state["session_id"],
                category=category,
                source="model",
                action="blocked",
                confidence=confidence,
                message=state["message"],
            )
            state["screening"] = {
                "action": "blocked",
                "category": category,
                "source": "model",
                "confidence": confidence,
            }
            finish_screen_block(state)
        else:
            already_asked = session_state.get("screening_clarify_asked") or session_state.get(
                "pending_screening_handoff"
            )
            if already_asked:
                # 同会话再次低置信（或已在收集联系方式）→ 转人工（Q22/Q30）。
                screening.record_event(
                    db,
                    state["session_id"],
                    category=category,
                    source="model",
                    action="handoff",
                    confidence=confidence,
                    message=state["message"],
                )
                flag = {"category": category, "confidence": confidence}
                state["screening"] = {"action": "handoff", **flag}
                state["screening_handoff"] = True
                state["screening_flag"] = flag
                state["handoff_reason"] = (
                    f"疑似敏感内容（{category}，置信度 {confidence:.2f}）"
                )
            else:
                screening.record_event(
                    db,
                    state["session_id"],
                    category=category,
                    source="model",
                    action="clarified",
                    confidence=confidence,
                    message=state["message"],
                )
                state["screening"] = {
                    "action": "clarified",
                    "category": category,
                    "source": "model",
                    "confidence": confidence,
                }
                state["screening_flag"] = {
                    "category": category,
                    "confidence": confidence,
                }
                state["reply"] = screening.CLARIFY_REPLY
                state["route"] = "deterministic"
                state["mode"] = "collecting"
                note = f"疑似敏感内容（{category}，置信度 {confidence:.2f}）"
                state["handoff_reason"] = note
                session_state["screening_clarify_asked"] = True
                session_state["pending_screening_handoff"] = True
                session_state["screening_flag"] = state["screening_flag"]
                session_state["handoff_reason"] = note
                state["session_state"] = session_state
                state["screening_stop"] = True
    else:
        state["screening"] = {"action": "none"}
    return state
