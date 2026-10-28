"""演示器运行器：创建/重置演示会话、逐步执行场景与断言。"""

from __future__ import annotations

import uuid

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..agent.graph import run_chat
from ..models import (
    AgentEvent,
    AgentTrace,
    ChatSession,
    ConversationEvent,
    ConversationFact,
    ConversationMessage,
    ConversationSummary,
    ConversationTask,
    ScreeningEvent,
    Ticket,
    TicketEvent,
    TicketSupplement,
)
from ..services import conversation_state
from .scenarios import CATEGORY_LABELS, SCENARIOS, Scenario, Turn

RUN_PREFIX = "S-demo-run-"


def _prefix(scenario_id: str) -> str:
    return f"{RUN_PREFIX}{scenario_id}-"


def _scenario(scenario_id: str) -> Scenario:
    scenario = SCENARIOS.get(scenario_id)
    if scenario is None:
        raise KeyError(f"未知场景：{scenario_id}")
    return scenario


def _cleanup_sessions(db: Session, sessions: list[str]) -> None:
    if not sessions:
        return
    tasks = (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id.in_(sessions))
        .all()
    )
    task_ids = [task.id for task in tasks]
    ticket_filter = Ticket.session_id.in_(sessions)
    if task_ids:
        ticket_filter = or_(ticket_filter, Ticket.task_id.in_(task_ids))
    tickets = db.query(Ticket).filter(ticket_filter).all()
    ticket_ids = [ticket.id for ticket in tickets]
    if ticket_ids:
        db.query(TicketEvent).filter(
            TicketEvent.ticket_id.in_(ticket_ids)
        ).delete(synchronize_session=False)
        db.query(TicketSupplement).filter(
            TicketSupplement.ticket_id.in_(ticket_ids)
        ).delete(synchronize_session=False)
        db.query(Ticket).filter(Ticket.id.in_(ticket_ids)).delete(
            synchronize_session=False
        )
    for model in (
        AgentEvent,
        ConversationEvent,
        ScreeningEvent,
        ConversationMessage,
        ConversationSummary,
        AgentTrace,
        ConversationFact,
    ):
        db.query(model).filter(model.session_id.in_(sessions)).delete(
            synchronize_session=False
        )
    db.query(ConversationTask).filter(
        ConversationTask.session_id.in_(sessions)
    ).delete(synchronize_session=False)
    db.query(ChatSession).filter(ChatSession.session_id.in_(sessions)).delete(
        synchronize_session=False
    )
    db.flush()


def reset_run(db: Session, scenario_id: str) -> dict:
    """清理该场景此前的演示数据，创建新的演示会话。"""
    scenario = _scenario(scenario_id)
    prefix = _prefix(scenario_id)
    sessions = [
        row.session_id
        for row in db.query(ChatSession)
        .filter(ChatSession.session_id.like(f"{prefix}%"))
        .all()
    ]
    _cleanup_sessions(db, sessions)
    session_id = f"{prefix}{uuid.uuid4().hex[:8]}"
    db.add(
        ChatSession(
            session_id=session_id,
            state={"demo": {"scenario_id": scenario_id}},
            handling_mode="ai",
        )
    )
    db.commit()
    return {"session_id": session_id, "scenario": serialize_scenario(scenario)}


def _latest_task(db: Session, session_id: str, result: dict) -> ConversationTask | None:
    task_id = result.get("task_id")
    if task_id:
        task = db.get(ConversationTask, task_id)
        if task is not None:
            return task
    return (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.created_at.desc(), ConversationTask.id.desc())
        .first()
    )


def _session_tickets(
    db: Session, session_id: str, task: ConversationTask | None
) -> list[Ticket]:
    ticket_ids = [int(item) for item in ((task.ticket_ids if task else []) or [])]
    if ticket_ids:
        query = db.query(Ticket).filter(
            or_(Ticket.session_id == session_id, Ticket.id.in_(ticket_ids))
        )
    else:
        query = db.query(Ticket).filter(Ticket.session_id == session_id)
    return query.order_by(Ticket.created_at.desc(), Ticket.id.desc()).all()


def _latest_ticket(db: Session, session_id: str, result: dict) -> Ticket | None:
    ticket_id = result.get("ticket_id")
    if ticket_id:
        ticket = db.get(Ticket, ticket_id)
        if ticket is not None:
            return ticket
    task = _latest_task(db, session_id, result)
    tickets = _session_tickets(db, session_id, task)
    return tickets[0] if tickets else None


def _event_since(db: Session, session_id: str, since_id: int) -> list[AgentEvent]:
    return (
        db.query(AgentEvent)
        .filter(AgentEvent.session_id == session_id, AgentEvent.id > since_id)
        .order_by(AgentEvent.id.asc())
        .all()
    )


def _task_data(task: ConversationTask | None) -> dict:
    if task is None:
        return {}
    return conversation_state.serialize_task(task)


def _ticket_data(ticket: Ticket | None) -> dict:
    if ticket is None:
        return {}
    from ..agent.toolbox import STATUS_LABELS

    return {
        "id": ticket.id,
        "ticket_no": ticket.ticket_no,
        "status": ticket.status,
        "status_label": STATUS_LABELS.get(ticket.status, ticket.status),
        "priority": ticket.priority,
        "execution_status": ticket.execution_status,
        "refundable_amount": round(float(ticket.refundable_amount or 0), 2),
        "task_id": ticket.task_id,
    }


def _event_data(event: AgentEvent) -> dict:
    return {
        "id": event.id,
        "type": event.type,
        "task_id": event.task_id,
        "ticket_id": event.ticket_id,
        "before": event.before,
        "after": event.after,
        "summary": event.summary,
        "payload": event.payload or {},
        "created_at": event.created_at.isoformat() if event.created_at else "",
    }


def _evaluate(
    db: Session,
    session_id: str,
    turn: Turn,
    result: dict,
    since_id: int,
) -> list[dict]:
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    events = _event_since(db, session_id, since_id)
    tool_calls = [
        str((event.payload or {}).get("tool") or "")
        for event in events
        if event.type == "tool_call"
    ]
    missing = [tool for tool in turn.expect_tools if tool not in tool_calls]
    if turn.expect_tools:
        check(
            "expected_tools",
            not missing,
            f"缺少工具：{'、'.join(missing)}" if missing else "、".join(tool_calls),
        )
    for group in turn.expect_tool_groups:
        hit = [tool for tool in group if tool in tool_calls]
        check(
            "expected_tool_group",
            bool(hit),
            f"{'、'.join(group)} 至少一个" + (f"；命中：{'、'.join(hit)}" if hit else ""),
        )

    task = _latest_task(db, session_id, result)
    task_data = _task_data(task)
    if turn.expect_task_status:
        check(
            "task_status",
            task is not None and task.status == turn.expect_task_status,
            f"期望 {turn.expect_task_status}，实际 {task.status if task else '无任务'}",
        )
    if turn.expect_pending_slot:
        slots = list((task.pending_question or {}).get("slots") or []) if task else []
        check(
            "pending_question",
            turn.expect_pending_slot in slots,
            f"待答槽位：{'、'.join(slots) or '无'}",
        )

    state = conversation_state.load_state(db, session_id)
    fact_keys = {fact["key"] for fact in state.to_dict()["facts"]}
    missing_facts = [key for key in turn.expect_facts if key not in fact_keys]
    if turn.expect_facts:
        check(
            "facts",
            not missing_facts,
            f"缺少事实：{'、'.join(missing_facts)}" if missing_facts else "事实齐全",
        )

    ticket = _latest_ticket(db, session_id, result)
    if turn.expect_ticket is not None:
        check(
            "ticket",
            (ticket is not None) == turn.expect_ticket,
            f"工单：{ticket.ticket_no if ticket else '无'}",
        )

    if turn.expect_handoff is not None:
        check(
            "handoff",
            bool(result.get("handoff")) == turn.expect_handoff,
            f"handoff={result.get('handoff')}",
        )

    reply = result.get("reply") or ""
    for text in turn.reply_contains:
        check("reply_contains", text in reply, f"回复应包含「{text}」")
    if turn.reply_contains_any:
        check(
            "reply_contains_any",
            any(text in reply for text in turn.reply_contains_any),
            f"回复应包含其一：{'、'.join(turn.reply_contains_any)}",
        )
    for text in turn.reply_excludes:
        check("reply_excludes", text not in reply, f"回复不应包含「{text}」")

    event_types = {event.type for event in events}
    missing_events = [
        event_type for event_type in turn.workbench_events if event_type not in event_types
    ]
    if turn.workbench_events:
        check(
            "workbench_events",
            not missing_events,
            f"缺少事件：{'、'.join(missing_events)}"
            if missing_events
            else "、".join(sorted(event_types)),
        )

    return checks


def run_step(
    db: Session, scenario_id: str, session_id: str, index: int
) -> dict:
    scenario = _scenario(scenario_id)
    if not session_id.startswith(_prefix(scenario_id)):
        raise ValueError("演示会话与场景不匹配，请重新开始")
    session = db.get(ChatSession, session_id)
    if session is None:
        raise KeyError("演示会话不存在，请重新开始")
    if index < 0 or index >= len(scenario.turns):
        raise ValueError("场景已结束")
    answered = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "user",
        )
        .count()
    )
    if index != answered:
        raise ValueError("请按顺序执行场景，不要跳步")

    since_id = (
        db.query(AgentEvent.id)
        .filter(AgentEvent.session_id == session_id)
        .order_by(AgentEvent.id.desc())
        .first()
    )
    since = int(since_id[0]) if since_id else 0

    turn = scenario.turns[index]
    try:
        result = run_chat(db, session_id, turn.message, force_loop=True)
    except Exception as exc:  # noqa: BLE001 - 演示器把失败展示在当前步骤
        db.rollback()
        return {
            "scenario_id": scenario_id,
            "session_id": session_id,
            "index": index,
            "message": turn.message,
            "reply": "",
            "error": str(exc),
            "checks": [{"name": "run", "ok": False, "detail": str(exc)}],
            "ok": False,
            "done": False,
        }

    checks = _evaluate(db, session_id, turn, result, since)
    ok = all(check["ok"] for check in checks)
    done = index + 1 >= len(scenario.turns)
    if done:
        session = db.get(ChatSession, session_id)
        task = _latest_task(db, session_id, result)
        tickets = _session_tickets(db, session_id, task)
        no_execution = all(
            ticket.execution_status != "executed" for ticket in tickets
        )
        checks.append(
            {
                "name": "bot_no_money_operation",
                "ok": no_execution,
                "detail": "bot 未执行资金操作",
            }
        )
        ok = all(check["ok"] for check in checks)
        if ok:
            checks.append(
                {
                    "name": "handling_mode",
                    "ok": True,
                    "detail": f"会话状态：{session.handling_mode if session else 'ai'}",
                }
            )

    snapshot = demo_state(db, scenario_id, session_id)
    snapshot.update(
        {
            "index": index,
            "message": turn.message,
            "reply": result.get("reply") or "",
            "handoff": bool(result.get("handoff")),
            "handling_mode": result.get("handling_mode"),
            "checks": checks,
            "ok": ok,
            "done": done,
            "turn": {
                "message": turn.message,
                "expect_tools": list(turn.expect_tools),
                "workbench_events": list(turn.workbench_events),
            },
        }
    )
    return snapshot


def demo_state(db: Session, scenario_id: str, session_id: str) -> dict:
    _scenario(scenario_id)
    if not session_id.startswith(_prefix(scenario_id)):
        raise ValueError("演示会话与场景不匹配")
    session = db.get(ChatSession, session_id)
    if session is None:
        raise KeyError("演示会话不存在")
    task = (
        db.query(ConversationTask)
        .filter(ConversationTask.session_id == session_id)
        .order_by(ConversationTask.created_at.desc(), ConversationTask.id.desc())
        .first()
    )
    tickets = _session_tickets(db, session_id, task)
    ticket = tickets[0] if tickets else None
    state = conversation_state.load_state(db, session_id)
    events = (
        db.query(AgentEvent)
        .filter(AgentEvent.session_id == session_id)
        .order_by(AgentEvent.id.asc())
        .limit(200)
        .all()
    )
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    return {
        "session_id": session_id,
        "handling_mode": session.handling_mode,
        "messages": [
            {"id": row.id, "role": row.role, "content": row.content}
            for row in messages
        ],
        "task": _task_data(task),
        "facts": state.to_dict()["facts"],
        "tickets": [_ticket_data(ticket)] if ticket else [],
        "events": [_event_data(event) for event in events],
        "workbench": {
            "stage": task.stage if task else "",
            "status": task.status if task else "",
            "pending_question": (task.pending_question or {}) if task else {},
            "ticket_status": ticket.status if ticket else "",
        },
    }


def serialize_scenario(scenario: Scenario) -> dict:
    return {
        "id": scenario.id,
        "title": scenario.title,
        "category": scenario.category,
        "category_label": CATEGORY_LABELS.get(scenario.category, scenario.category),
        "goal": scenario.goal,
        "seed": scenario.seed,
        "turns": [
            {
                "message": turn.message,
                "expect_tools": list(turn.expect_tools),
                "expect_tool_groups": [list(group) for group in turn.expect_tool_groups],
                "expect_ticket": turn.expect_ticket,
                "expect_handoff": turn.expect_handoff,
                "expect_task_status": turn.expect_task_status,
                "expect_facts": list(turn.expect_facts),
                "expect_pending_slot": turn.expect_pending_slot,
                "workbench_events": list(turn.workbench_events),
            }
            for turn in scenario.turns
        ],
        "workbench": list(scenario.workbench),
        "final_assertions": list(scenario.final_assertions),
    }


def list_scenarios() -> list[dict]:
    return [serialize_scenario(scenario) for scenario in SCENARIOS.values()]
