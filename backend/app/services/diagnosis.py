"""会话问题诊断工单：生成、自动派发、类型归档。

一条命中问题标签的会话对应一张工单；工单只增不删，标签在待处理时随会话刷新。
派发只在在线客服之间按待处理量做均衡；没有在线客服时先挂着，等有人上线再补派。
"""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import AgentTrace, ChatSession, ConversationMessage, DiagnosisTicket, User
from .problem_tags import TAGS, evaluate_problem_tags
from .tickets import is_eval_session, not_eval_session

GROUP_ORDER = {"quality": 0, "experience": 1, "system": 2}
TAG_GROUP = {tag["key"]: tag["group"] for tag in TAGS}


def ticket_no(ticket: DiagnosisTicket) -> str:
    return f"PG-{ticket.id:04d}"


def primary_kind(tags: list[str]) -> str:
    groups = [TAG_GROUP.get(key, "quality") for key in tags]
    if not groups:
        return "quality"
    return min(groups, key=lambda group: GROUP_ORDER.get(group, 9))


def _online_agents(db: Session) -> list[User]:
    return (
        db.query(User)
        .filter(User.role == "agent", User.status == "online")
        .order_by(User.id)
        .all()
    )


def _pending_counts(db: Session) -> dict[int, int]:
    rows = (
        db.query(DiagnosisTicket.assignee_id, func.count(DiagnosisTicket.id))
        .filter(DiagnosisTicket.status == "pending")
        .group_by(DiagnosisTicket.assignee_id)
        .all()
    )
    return {int(assignee_id): int(count) for assignee_id, count in rows if assignee_id}


def sync_ticket_for_session(
    db: Session,
    session: ChatSession,
    *,
    assign: bool = True,
) -> DiagnosisTicket | None:
    """按会话当前信号创建/刷新一张诊断工单；不 commit，交给调用方控制事务。"""
    if is_eval_session(session.session_id):
        return None
    tags = evaluate_problem_tags(session)
    if not tags:
        return None
    ticket = (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.session_id == session.session_id)
        .first()
    )
    if ticket is None:
        ticket = DiagnosisTicket(
            session_id=session.session_id,
            status="pending",
            kind=primary_kind(tags),
            problem_tags=list(tags),
        )
        db.add(ticket)
        db.flush()
    elif ticket.status == "pending":
        # 只刷新待处理工单；已处理/已忽略保留当时快照，方便倒查。
        ticket.problem_tags = list(tags)
        ticket.kind = primary_kind(tags)

    # 旧数据没有原始派单人：把当前派单人补成默认，之后改派不再覆盖。
    if ticket.original_assignee_id is None and ticket.assignee_id is not None:
        ticket.original_assignee_id = ticket.assignee_id

    if assign and ticket.status == "pending" and ticket.assignee_id is None:
        agents = _online_agents(db)
        if agents:
            counts = _pending_counts(db)
            agent = min(agents, key=lambda item: (counts.get(item.id, 0), item.id))
            ticket.assignee_id = agent.id
            ticket.original_assignee_id = agent.id
    return ticket


def sync_tickets(db: Session) -> int:
    """把还没有工单的问题会话补成待处理工单，返回新建条数。"""
    sessions = (
        db.query(ChatSession)
        .filter(not_eval_session(ChatSession.session_id))
        .all()
    )
    # 老会话可能还没算过信号；这里补一次，后面全部走同一套标签映射。
    from .signals import evaluate_signals

    for session in sessions:
        if session.signal_keys is None:
            session.signal_keys = evaluate_signals(db, session)
    db.flush()

    before = db.query(DiagnosisTicket).count()
    for session in sessions:
        sync_ticket_for_session(db, session, assign=False)
    db.flush()

    # 统一给还没派人的待处理工单按当前待处理量均衡派发，避免逐条估算造成堆积。
    tickets = (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.status == "pending", DiagnosisTicket.assignee_id.is_(None))
        .order_by(DiagnosisTicket.created_at.asc(), DiagnosisTicket.id.asc())
        .all()
    )
    agents = _online_agents(db)
    counts = _pending_counts(db)
    for ticket in tickets:
        if not agents:
            break
        agent = min(agents, key=lambda item: (counts.get(item.id, 0), item.id))
        ticket.assignee_id = agent.id
        if ticket.original_assignee_id is None:
            ticket.original_assignee_id = agent.id
        counts[agent.id] = counts.get(agent.id, 0) + 1

    db.commit()
    return max(0, db.query(DiagnosisTicket).count() - before)


def agent_options(db: Session) -> list[dict]:
    """改派下拉用：在线/离线客服 + 各自待处理工单数。"""
    counts = _pending_counts(db)
    agents = db.query(User).filter(User.role == "agent").order_by(User.id).all()
    return [
        {
            "id": agent.id,
            "name": agent.name,
            "status": agent.status or "offline",
            "pending": counts.get(agent.id, 0),
        }
        for agent in agents
    ]
