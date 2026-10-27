from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import ConversationMessage, ConversationSummary, ConversationTask, Ticket
from . import tasks as task_service

SUMMARY_THRESHOLD = 10
SUMMARY_STEP = 5


def latest_summary(
    db: Session,
    session_id: str,
    scope: str = "session",
    task_id: int | None = None,
) -> ConversationSummary | None:
    query = db.query(ConversationSummary).filter(
        ConversationSummary.session_id == session_id,
        ConversationSummary.scope == scope,
    )
    if task_id is not None:
        query = query.filter(ConversationSummary.task_id == task_id)
    return query.order_by(ConversationSummary.id.desc()).first()


def maybe_update_summaries(db: Session, session_id: str, task_id: int | None = None) -> None:
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    if len(messages) <= SUMMARY_THRESHOLD:
        return

    latest = latest_summary(db, session_id, "session")
    if latest is not None:
        new_count = sum(1 for item in messages if item.id > latest.message_id_end)
        if new_count < SUMMARY_STEP:
            return

    start = messages[0].id
    end = messages[-1].id
    _upsert(
        db,
        session_id,
        "session",
        None,
        _session_content(db, session_id, messages),
        start,
        end,
    )
    if task_id is not None:
        task = db.get(ConversationTask, task_id)
        if task is not None:
            _upsert(
                db,
                session_id,
                "task",
                task_id,
                _task_content(db, task, messages),
                start,
                end,
            )
    db.flush()


def _upsert(
    db: Session,
    session_id: str,
    scope: str,
    task_id: int | None,
    content: str,
    start: int,
    end: int,
) -> None:
    query = db.query(ConversationSummary).filter(
        ConversationSummary.session_id == session_id,
        ConversationSummary.scope == scope,
    )
    if task_id is None:
        query = query.filter(ConversationSummary.task_id.is_(None))
    else:
        query = query.filter(ConversationSummary.task_id == task_id)
    existing = query.order_by(ConversationSummary.id.desc()).first()
    if existing is None:
        db.add(
            ConversationSummary(
                session_id=session_id,
                scope=scope,
                task_id=task_id,
                content=content,
                message_id_start=start,
                message_id_end=end,
            )
        )
        return
    existing.content = content
    existing.message_id_start = start
    existing.message_id_end = end


def _session_content(db: Session, session_id: str, messages: list[ConversationMessage]) -> str:
    lines = ["会话摘要"]
    open_tasks = task_service.list_open_tasks(db, session_id)
    if open_tasks:
        lines.append(
            "任务："
            + "；".join(
                f"{task.scenario} {task.status}/{task.stage} "
                f"订单 {','.join((task.slots or {}).get('order_nos') or []) or '-'}"
                for task in open_tasks
            )
        )
        for task in open_tasks:
            last_turn = (task.commitment_ledger or {}).get("last_bot_turn_summary") or {}
            if last_turn:
                lines.append(
                    "上一轮已告知："
                    f"{last_turn.get('told') or '无'}；"
                    f"正在等：{last_turn.get('waiting_for') or '无'}；"
                    f"下一步：{last_turn.get('next_step') or '无'}"
                )
    lines.append("最近对话：" + _recent(messages))
    return "\n".join(lines)


def _task_content(
    db: Session,
    task: ConversationTask,
    messages: list[ConversationMessage],
) -> str:
    tickets = (
        db.query(Ticket)
        .filter(Ticket.task_id == task.id)
        .order_by(Ticket.id.asc())
        .all()
    )
    ticket_text = "、".join(ticket.ticket_no for ticket in tickets) or "无"
    slots = task.slots or {}
    lines = [
        f"任务摘要：{task.scenario} {task.status}/{task.stage}",
        f"手机号：{slots.get('phone') or '-'}",
        f"订单：{','.join(slots.get('order_nos') or []) or '-'}",
        f"工单：{ticket_text}",
    ]
    last_turn = (task.commitment_ledger or {}).get("last_bot_turn_summary") or {}
    if last_turn:
        lines.append(
            "上一轮已告知："
            f"{last_turn.get('told') or '无'}；"
            f"正在等：{last_turn.get('waiting_for') or '无'}；"
            f"下一步：{last_turn.get('next_step') or '无'}"
        )
    lines.append("最近对话：" + _recent(messages))
    return "\n".join(lines)


def _recent(messages: list[ConversationMessage], limit: int = 12) -> str:
    # 中性摘要只写顾客原话要点；bot / 客服措辞不进入摘要。
    customer_messages = [item for item in messages if item.role == "user"][-limit:]
    parts = []
    for message in customer_messages:
        content = (message.content or "").replace("\n", " ")
        parts.append(f"顾客：{content[:80]}")
    return " / ".join(parts)
