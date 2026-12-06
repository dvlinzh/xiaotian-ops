"""演示器运行器：创建/重置演示会话、逐步执行订单/退款/换票场景与断言。"""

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

RUN_PREFIX = "S-showcase-run-"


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
    """清理该场景此前的演示数据，创建新的隔离演示会话。"""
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
            state={"showcase": {"scenario_id": scenario_id}},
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


def _facts(db: Session, session_id: str) -> list[dict]:
    rows = (
        db.query(ConversationFact)
        .filter(ConversationFact.session_id == session_id)
        .order_by(ConversationFact.id.asc())
        .all()
    )
    return [
        {
            "key": row.key,
            "value": row.value,
            "source_type": row.source_type,
            "source_ref": row.source_ref,
        }
        for row in rows
    ]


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

    task = _latest_task(db, session_id, result)
    pending = dict(task.pending_question or {}) if task else {}
    if turn.expect_pending_type:
        check(
            "pending_question_type",
            pending.get("type") == turn.expect_pending_type,
            f"期望 {turn.expect_pending_type}，实际 {pending or '无'}",
        )
    if turn.expect_pending_slot:
        check(
            "pending_question_slot",
            pending.get("slot") == turn.expect_pending_slot,
            f"期望 {turn.expect_pending_slot}，实际 {pending or '无'}",
        )

    facts = _facts(db, session_id)
    fact_keys = {fact["key"] for fact in facts}
    missing_facts = [key for key in turn.expect_facts if key not in fact_keys]
    if turn.expect_facts:
        check(
            "facts",
            not missing_facts,
            f"缺少事实：{'、'.join(missing_facts)}" if missing_facts else "事实齐全",
        )
    if turn.expect_fact_values:
        fact_map = {fact["key"]: fact["value"] for fact in facts}
        wrong = [
            (key, expected, fact_map.get(key))
            for key, expected in turn.expect_fact_values
            if fact_map.get(key) != expected
        ]
        check(
            "fact_values",
            not wrong,
            "值与预期不符："
            + "、".join(f"{key}={actual!r}（期望 {expected!r}）" for key, expected, actual in wrong)
            if wrong
            else "事实值符合预期",
        )

    if turn.expect_task_slots:
        slots = dict(task.slots or {}) if task is not None else {}
        wrong_slots = []
        for key, expected in turn.expect_task_slots:
            actual = slots.get(key)
            if key == "change_target":
                if not str(actual or "").strip():
                    wrong_slots.append((key, expected, actual))
            elif "".join(str(expected).split()) not in "".join(str(actual or "").split()):
                wrong_slots.append((key, expected, actual))
        check(
            "task_slots",
            not wrong_slots,
            "任务槽位不符："
            + "、".join(
                f"{key}={actual!r}（期望 {expected!r}）"
                for key, expected, actual in wrong_slots
            )
            if wrong_slots
            else "任务槽位符合预期",
        )

    if turn.expect_tool_anomaly:
        tool_results = [event for event in events if event.type == "tool_result"]
        anomalies = [
            str((event.payload or {}).get("anomaly") or "") for event in tool_results
        ]
        check(
            "tool_anomaly",
            turn.expect_tool_anomaly in anomalies,
            f"期望 {turn.expect_tool_anomaly}，实际 {anomalies or '无工具结果'}",
        )

    if turn.expect_handoff is not None:
        check(
            "handoff",
            bool(result.get("handoff")) == turn.expect_handoff,
            f"handoff={result.get('handoff')}",
        )

    if turn.expect_handling_mode:
        check(
            "handling_mode",
            result.get("handling_mode") == turn.expect_handling_mode,
            f"期望 {turn.expect_handling_mode}，实际 {result.get('handling_mode')}",
        )

    reply = result.get("reply") or ""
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
        result = run_chat(db, session_id, turn.message)
    except Exception as exc:  # noqa: BLE001 - 演示器把失败展示在当前步骤
        db.rollback()
        snapshot = showcase_state(db, scenario_id, session_id)
        snapshot.update(
            {
                "index": index,
                "message": turn.message,
                "reply": "",
                "error": str(exc),
                "checks": [{"name": "run", "ok": False, "detail": str(exc)}],
                "ok": False,
                "done": False,
                "handoff": False,
                "turn": _turn_data(turn),
            }
        )
        return snapshot

    checks = _evaluate(db, session_id, turn, result, since)
    ok = all(check["ok"] for check in checks)
    done = index + 1 >= len(scenario.turns)
    if done:
        session = db.get(ChatSession, session_id)
        tickets = (
            db.query(Ticket).filter(Ticket.session_id == session_id).all()
        )
        # 退款演示会建退款申请单；只要没有「已执行资金操作」就算通过。
        no_money_operation = all(
            ticket.execution_status != "executed" for ticket in tickets
        )
        checks.append(
            {
                "name": "bot_no_money_operation",
                "ok": no_money_operation,
                "detail": (
                    "bot 未执行资金操作"
                    if not tickets
                    else f"退款申请单 {len(tickets)} 张，均未执行退款"
                ),
            }
        )
        reschedule_tickets = (
            db.query(Ticket)
            .filter(
                Ticket.session_id == session_id,
                Ticket.intent == "reschedule",
            )
            .count()
        )
        checks.append(
            {
                "name": "no_reschedule_ticket",
                "ok": reschedule_tickets == 0,
                "detail": (
                    "未生成改期工单（改期=退旧买新）"
                    if reschedule_tickets == 0
                    else f"产生了 {reschedule_tickets} 张改期工单"
                ),
            }
        )
        reschedule_facts = (
            db.query(ConversationFact)
            .filter(
                ConversationFact.session_id == session_id,
                ConversationFact.key.like("reschedule.%"),
            )
            .count()
        )
        checks.append(
            {
                "name": "no_reschedule_facts",
                "ok": reschedule_facts == 0,
                "detail": (
                    "未产生改期报价/规则事实"
                    if reschedule_facts == 0
                    else f"产生了 {reschedule_facts} 条改期事实"
                ),
            }
        )
        for check_name in scenario.final_checks:
            if check_name == "no_ticket":
                ticket_count = (
                    db.query(Ticket)
                    .filter(Ticket.session_id == session_id)
                    .count()
                )
                checks.append(
                    {
                        "name": "no_ticket",
                        "ok": ticket_count == 0,
                        "detail": (
                            "本次会话未建工单"
                            if ticket_count == 0
                            else f"产生了 {ticket_count} 张工单"
                        ),
                    }
                )
            elif check_name == "no_fabricated_presale":
                forbidden = (
                    "rating",
                    "score",
                    "sales",
                    "distance",
                    "weather",
                    "discount",
                )
                rows = (
                    db.query(ConversationFact)
                    .filter(ConversationFact.session_id == session_id)
                    .all()
                )
                hit = [
                    row.key
                    for row in rows
                    if any(word in str(row.key).lower() for word in forbidden)
                ]
                checks.append(
                    {
                        "name": "no_fabricated_presale",
                        "ok": not hit,
                        "detail": (
                            "未编造评分/销量/距离/天气/优惠"
                            if not hit
                            else f"出现可疑事实：{'、'.join(hit)}"
                        ),
                    }
                )
        if ok:
            last_mode = scenario.turns[-1].expect_handling_mode
            if last_mode:
                checks.append(
                    {
                        "name": "session_handling_mode",
                        "ok": session is not None
                        and session.handling_mode == last_mode,
                        "detail": (
                            f"期望会话 {last_mode}，实际 "
                            f"{session.handling_mode if session else '无会话'}"
                        ),
                    }
                )
            checks.append(
                {
                    "name": "handling_mode",
                    "ok": True,
                    "detail": f"会话状态：{session.handling_mode if session else 'ai'}",
                }
            )

    ok = all(check["ok"] for check in checks)
    snapshot = showcase_state(db, scenario_id, session_id)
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
            "turn": _turn_data(turn),
        }
    )
    return snapshot


def showcase_state(db: Session, scenario_id: str, session_id: str) -> dict:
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
        "facts": _facts(db, session_id),
        "events": [_event_data(event) for event in events],
        "workbench": {
            "stage": task.stage if task else "",
            "status": task.status if task else "",
            "pending_question": dict(task.pending_question or {}) if task else {},
        },
    }


def _turn_data(turn: Turn) -> dict:
    return {
        "message": turn.message,
        "expect_tools": list(turn.expect_tools),
        "expect_handoff": turn.expect_handoff,
        "expect_handling_mode": turn.expect_handling_mode,
        "expect_fact_values": [
            [key, expected] for key, expected in turn.expect_fact_values
        ],
        "expect_task_slots": [
            [key, expected] for key, expected in turn.expect_task_slots
        ],
        "expect_tool_anomaly": turn.expect_tool_anomaly,
        "expect_pending_type": turn.expect_pending_type,
        "workbench_events": list(turn.workbench_events),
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
                "expect_handoff": turn.expect_handoff,
                "expect_handling_mode": turn.expect_handling_mode,
                "expect_facts": list(turn.expect_facts),
                "expect_fact_values": [
                    [key, expected] for key, expected in turn.expect_fact_values
                ],
                "expect_task_slots": [
                    [key, expected] for key, expected in turn.expect_task_slots
                ],
                "expect_tool_anomaly": turn.expect_tool_anomaly,
                "expect_pending_slot": turn.expect_pending_slot,
                "expect_pending_type": turn.expect_pending_type,
                "reply_contains_any": list(turn.reply_contains_any),
                "reply_excludes": list(turn.reply_excludes),
                "workbench_events": list(turn.workbench_events),
            }
            for turn in scenario.turns
        ],
        "workbench": list(scenario.workbench),
        "final_assertions": list(scenario.final_assertions),
        "final_checks": list(scenario.final_checks),
    }


def list_scenarios() -> list[dict]:
    return [serialize_scenario(scenario) for scenario in SCENARIOS.values()]
