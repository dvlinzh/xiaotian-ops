from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from ..config import settings
from ..models import AgentTrace

logger = logging.getLogger(__name__)


def record_trace(
    db: Session,
    *,
    session_id: str,
    message_id: int | None,
    task_id: int | None,
    normalized_query: str,
    rewrite_level: str,
    scenario: str,
    confidence: float | None,
    lookup_result: dict,
    verify_result: dict,
    reply: str,
    reply_mode: str = "",
    reply_meta: dict | None = None,
    model: str | None = None,
    prompt_version: str = "",
) -> AgentTrace:
    trace = AgentTrace(
        session_id=session_id,
        message_id=message_id,
        task_id=task_id,
        normalized_query=normalized_query or "",
        rewrite_level=rewrite_level or "",
        scenario=scenario or "",
        confidence=confidence,
        lookup_result=lookup_result or {},
        verify_result=verify_result or {},
        reply=reply or "",
        reply_mode=reply_mode or "",
        reply_meta=reply_meta or {},
        model=model or settings.llm_model,
        prompt_version=prompt_version,
    )
    db.add(trace)
    # 每轮 trace 落库后重算观察信号；失败不阻断轨迹审计本身。
    try:
        from .signals import reevaluate_session

        reevaluate_session(db, session_id)
    except Exception:  # noqa: BLE001 - 信号评估失败不影响 trace 落库
        logger.exception("信号评估失败：session=%s", session_id)
    return trace


def list_traces(db: Session, session_id: str, limit: int = 100) -> list[AgentTrace]:
    return (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.created_at.asc(), AgentTrace.id.asc())
        .limit(limit)
        .all()
    )
