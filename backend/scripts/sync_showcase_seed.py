"""把 seed 里已改好的演示台词同步到现有 app.db，只动演示会话。

- 4 段工作台会话：重建消息与时间线，恢复 seed 的 handling_mode。
- 14 段示例会话：只替换顾客台词，保留消息 ID、机器人回复和轨迹。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from app.db import SessionLocal
from app.models import ChatSession, ConversationMessage, Ticket, User
from app.seed import SHOWCASE_CONVERSATIONS, progress_summary_for
from app.seed_problem_examples import SAMPLE_SESSIONS

SHOWCASE_SPECS = (
    ("S-showcase-1040", "1000002", "human", "C-1001", 3),
    ("S-showcase-1041", "1000002", "waiting_human", "C-1002", 6),
    ("S-showcase-1042", "1000003", "waiting_human", "C-1003", 9),
    ("S-showcase-1039", "1000002", "ai", "C-1004", 12),
)

TICKET_REQUESTS = {
    "S-showcase-1040": "明天10点的动物园票去不了了，能退吗",
    "S-showcase-1041": "临时有事去不了，博物馆的票能退吗",
}


def sync_showcase_sessions(db, now: datetime) -> int:
    changed = 0
    for session_id, employee_no, mode, conversation_no, minutes_ago in SHOWCASE_SPECS:
        session = (
            db.query(ChatSession)
            .filter(ChatSession.session_id == session_id)
            .first()
        )
        if session is None:
            print(f"skip {session_id}: 不在库里")
            continue
        ticket = db.query(Ticket).filter(Ticket.session_id == session_id).first()
        messages = SHOWCASE_CONVERSATIONS[session_id]
        owner = db.query(User).filter(User.employee_no == employee_no).first()
        last_message_at = now - timedelta(minutes=minutes_ago)
        started_at = last_message_at - timedelta(
            seconds=sum(gap for _, _, gap in messages)
        )
        session.handling_mode = mode
        session.owner_id = owner.id if owner else None
        session.conversation_no = conversation_no
        session.state = {"mode": "done"}
        session.assigned_at = started_at - timedelta(minutes=6)
        session.last_message_at = last_message_at
        session.waiting_since = last_message_at if mode == "waiting_human" else None
        session.unread_for_agent = 1 if mode == "waiting_human" else 0
        session.created_at = started_at - timedelta(minutes=8)
        if ticket is not None:
            if session_id in TICKET_REQUESTS:
                ticket.customer_request = TICKET_REQUESTS[session_id]
            session.intent = ticket.intent
            session.request_summary = ticket.customer_request[:200]
            session.progress_summary = progress_summary_for(session, ticket)
        db.query(ConversationMessage).filter(
            ConversationMessage.session_id == session_id
        ).delete(synchronize_session=False)
        message_at = started_at
        for role, content, gap in messages:
            message_at += timedelta(seconds=gap)
            db.add(
                ConversationMessage(
                    session_id=session_id,
                    role=role,
                    content=content,
                    created_at=message_at,
                )
            )
        changed += 1
        print(f"updated {session_id} ({len(messages)} 条)")
    return changed


def sync_sample_sessions(db) -> int:
    changed = 0
    for item in SAMPLE_SESSIONS:
        session = (
            db.query(ChatSession)
            .filter(ChatSession.conversation_no == item["no"])
            .first()
        )
        if session is None:
            print(f"skip {item['no']}: 不在库里")
            continue
        rows = (
            db.query(ConversationMessage)
            .filter(ConversationMessage.session_id == session.session_id)
            .order_by(ConversationMessage.id)
            .all()
        )
        if len(rows) != len(item["messages"]):
            print(f"skip {item['no']}: 消息数 {len(rows)} != {len(item['messages'])}")
            continue
        touched = 0
        for row, (role, content, _gap) in zip(rows, item["messages"]):
            if row.role == "user" and role == "user" and row.content != content:
                row.content = content
                touched += 1
        if touched:
            changed += touched
            print(f"updated {item['no']}: {touched} 条顾客台词")
    return changed


def main() -> int:
    now = datetime.utcnow()
    db = SessionLocal()
    try:
        showcase_count = sync_showcase_sessions(db, now)
        sample_count = sync_sample_sessions(db)
        db.commit()
        print(f"done: {showcase_count} 段工作台会话, {sample_count} 条示例台词")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
