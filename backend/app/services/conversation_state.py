"""会话状态：一份状态、两段（tasks 与 facts），同库持久化。

- ``tasks`` 是工作状态：做到哪一步、等谁回答、下一步、关联工单、优先级与 ETA；
  一行一个任务，同一会话允许多个未结任务并存。
- ``facts`` 是事实与证据：键、值、来源类型、来源引用、原文片段与状态；
  只追加，更正时写新事实并把旧事实标记 ``superseded``（更正流程见后续任务）。

节点只通过本模块读写状态，不直接拼 SQL；``load_state`` 每次从 SQLite 读取，
保证跨轮、跨进程一致。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import (
    AgentEvent,
    ConversationFact,
    ConversationTask,
    Ticket,
    utcnow,
)

TASK_STATUSES = ("active", "queued", "waiting", "paused", "done", "closed")
# 未结任务：仍在推进、排队、等顾客回答或暂停待恢复；done/closed 不再进入上下文。
OPEN_TASK_STATUSES = ("active", "queued", "waiting", "paused")

FACT_STATUSES = ("active", "superseded")
FACT_SOURCE_TYPES = ("tool", "customer", "document", "rule", "ticket", "system")

# 关键事实：更正后必须让基于旧值的报价与草稿失效，并让任务回到核验步骤。
KEY_FACT_KEYS = frozenset(
    {
        "refund.quote",
        "refund.refundable_amount",
        "refund.fee_rate",
        "ticket.order_no",
    }
)
KEY_FACT_PREFIXES = ("order.",)
STAGE_REVERIFY = "reverify"

# 新 loop 的审计事件类型；旧 conversation_events / ticket_events 继续保留。
AUDIT_EVENT_TYPES = frozenset(
    {
        "route_decision",
        "planner_decision",
        "tool_call",
        "tool_result",
        "verify",
        "respond",
        "output_guard",
        "handoff",
        "fact_correction",
        "ticket_invalidated",
        "ticket_needs_review",
        "pending_question_set",
        "pending_question_answered",
        "pending_question_reasked",
    }
)

# 同一槽位最多追问两次：首次提问与一次确认；仍无答案时由调用方停止追问。
MAX_ASKS = 2

PHONE_RE = re.compile(r"1[3-9]\d{9}")
ORDER_NO_RE = re.compile(r"[A-Za-z0-9-]{3,30}")
NUMBER_RE = re.compile(r"\d+")
BUDGET_RE = re.compile(r"\d+(?:\.\d+)?元?")
DATE_RE = re.compile(
    r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}日|今天|明天|后天|这?周末"
)


@dataclass
class ConversationState:
    """会话状态快照：任务本 + 事实本。"""

    session_id: str
    tasks: list[ConversationTask] = field(default_factory=list)
    facts: list[ConversationFact] = field(default_factory=list)

    def task(self, task_id: int | None) -> ConversationTask | None:
        if task_id is None:
            return None
        return next((item for item in self.tasks if item.id == task_id), None)

    def active_task(self) -> ConversationTask | None:
        return next((item for item in self.tasks if item.status == "active"), None)

    def open_tasks(self) -> list[ConversationTask]:
        return [item for item in self.tasks if item.status in OPEN_TASK_STATUSES]

    def facts_for(
        self, key: str | None = None, *, task_id: int | None = None
    ) -> list[ConversationFact]:
        return [
            fact
            for fact in self.facts
            if (key is None or fact.key == key)
            and (task_id is None or fact.task_id == task_id)
        ]

    def fact(self, key: str, *, task_id: int | None = None) -> ConversationFact | None:
        """返回某键最新的一条 active 事实（facts 按写入顺序加载）。"""
        matches = self.facts_for(key, task_id=task_id)
        return matches[-1] if matches else None

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "tasks": [serialize_task(item) for item in self.tasks],
            "facts": [serialize_fact(item) for item in self.facts],
        }


def load_state(
    db: Session,
    session_id: str,
    *,
    include_finished: bool = False,
    include_superseded: bool = False,
) -> ConversationState:
    """从 SQLite 读取会话状态；默认只带未结任务与 active 事实。"""
    task_query = db.query(ConversationTask).filter(
        ConversationTask.session_id == session_id
    )
    if not include_finished:
        task_query = task_query.filter(
            ConversationTask.status.in_(OPEN_TASK_STATUSES)
        )
    tasks = task_query.order_by(
        ConversationTask.priority.asc(),
        ConversationTask.created_at.asc(),
        ConversationTask.id.asc(),
    ).all()

    fact_query = db.query(ConversationFact).filter(
        ConversationFact.session_id == session_id
    )
    if not include_superseded:
        fact_query = fact_query.filter(ConversationFact.status == "active")
    facts = fact_query.order_by(
        ConversationFact.created_at.asc(), ConversationFact.id.asc()
    ).all()

    return ConversationState(session_id=session_id, tasks=list(tasks), facts=list(facts))


def create_task(
    db: Session,
    session_id: str,
    sop: str,
    *,
    scenario: str = "other",
    goal: str = "",
    status: str = "active",
    stage: str = "collecting",
    priority: int = 60,
    slots: dict | None = None,
    plan: list | None = None,
) -> ConversationTask:
    if status not in TASK_STATUSES:
        raise ValueError(f"未知任务状态：{status}")
    task = ConversationTask(
        session_id=session_id,
        scenario=scenario,
        sop=sop,
        goal=goal,
        status=status,
        stage=stage,
        priority=priority,
        slots=dict(slots or {}),
        plan=list(plan or []),
    )
    db.add(task)
    db.flush()
    return task


def touch_task(
    task: ConversationTask,
    *,
    stage: str | None = None,
    next_step: str | None = None,
    status: str | None = None,
    at: datetime | None = None,
) -> ConversationTask:
    """标记任务本轮被触达，并按需推进阶段、下一步或终态。"""
    if status is not None:
        if status not in TASK_STATUSES:
            raise ValueError(f"未知任务状态：{status}")
        task.status = status
    if stage is not None:
        task.stage = stage
    if next_step is not None:
        task.next_step = next_step
    task.last_touched_at = at or utcnow()
    return task


# --- pending_question：任务级问题契约与短答案绑定 ---


def pending_for(task: ConversationTask | None) -> dict:
    if task is None:
        return {}
    data = getattr(task, "pending_question", None) or {}
    return dict(data) if isinstance(data, dict) else {}


def asking_same(pending: dict, slots: list[str] | tuple[str, ...]) -> bool:
    return bool(set(pending.get("slots") or []) & set(slots or []))


def asked_twice(pending: dict, slots: list[str] | tuple[str, ...]) -> bool:
    """同一槽位已经问满两次：下一次必须停止追问。"""
    return asking_same(pending, slots) and int(pending.get("ask_count") or 0) >= MAX_ASKS


def pending_exhausted(task: ConversationTask | None) -> bool:
    pending = pending_for(task)
    return asked_twice(pending, pending.get("slots") or [])


def ask_pending_question(
    task: ConversationTask | None,
    *,
    scenario: str,
    slots: list[str],
    missing: list[str],
    question: str,
    answer_type: str,
    now: datetime | None = None,
    db: Session | None = None,
) -> dict:
    """写入/更新待答问题；同一槽位复问时 ask_count 加一（上限 MAX_ASKS）。"""
    current = pending_for(task)
    previous_missing = set(current.get("missing") or [])
    reasked = bool(current) and asking_same(current, slots) and set(missing) == previous_missing
    ask_count = 1
    if reasked:
        # 只有缺失项没有减少时才算重复追问；顾客逐步回答时重新计数。
        ask_count = min(MAX_ASKS, int(current.get("ask_count") or 0) + 1)
    data = {
        "task_id": getattr(task, "id", None),
        "scenario": scenario,
        "slots": list(slots),
        "missing": list(missing),
        "question": question,
        "answer_type": answer_type,
        "asked_at": (now or utcnow()).isoformat() + "Z",
        "ask_count": ask_count,
    }
    if task is not None:
        task.pending_question = data
        if db is not None:
            record_event(
                db,
                session_id=task.session_id,
                type=(
                    "pending_question_reasked" if reasked else "pending_question_set"
                ),
                task_id=task.id,
                before=(current.get("question") or "")[:200],
                after=question[:200],
                summary=question,
                payload={
                    "slots": list(slots),
                    "missing": list(missing),
                    "answer_type": answer_type,
                    "ask_count": ask_count,
                },
            )
    return data


def clear_pending_question(task: ConversationTask | None) -> None:
    if task is not None:
        task.pending_question = {}


def sync_session_pending(session_state: dict, task: ConversationTask | None) -> dict:
    """session.state 只缓存当前 active task 的待答问题。"""
    pending = pending_for(task)
    if pending.get("slots"):
        session_state["pending_question"] = pending
    else:
        session_state.pop("pending_question", None)
    return session_state


@dataclass
class AnswerBinding:
    bound: bool
    slot: str | None = None
    value: object = None
    reason: str = ""


def _matches_answer_type(value: object, answer_type: str) -> bool:
    text = str(value).strip()
    if not text:
        return False
    kind = (answer_type or "text").lower()
    if kind == "phone":
        return bool(PHONE_RE.fullmatch(re.sub(r"[\s-]", "", text)))
    if kind in ("order_no", "order"):
        return bool(ORDER_NO_RE.fullmatch(text))
    if kind in ("number", "people", "headcount", "count"):
        return bool(NUMBER_RE.fullmatch(text))
    if kind == "budget":
        return bool(BUDGET_RE.fullmatch(text))
    if kind == "date":
        return bool(DATE_RE.fullmatch(text))
    # city/text/enum 与复合类型（city+people 等）：非空即可。
    return True


def bind_short_answer(
    task: ConversationTask,
    *,
    value: object,
    quote: str,
    message: str,
    slot: str | None = None,
    expected_type: str | None = None,
    db: Session | None = None,
) -> AnswerBinding:
    """把一句短回答绑定到 pending_question 的槽位。

    模型只提议值；这里校验任务、槽位、原文片段与答案类型，通过后才写入槽位。
    """
    pending = pending_for(task)
    if not pending or not pending.get("slots"):
        return AnswerBinding(False, reason="no_pending_question")
    if pending.get("task_id") not in (None, task.id):
        return AnswerBinding(False, reason="task_mismatch")
    slots = list(pending.get("slots") or [])
    missing = list(pending.get("missing") or slots)
    target = slot or pending.get("slot") or (slots[0] if slots else None)
    if not target or (target not in slots and target not in missing):
        return AnswerBinding(False, reason="slot_not_pending")
    if not quote:
        return AnswerBinding(False, reason="missing_quote")
    if quote not in (message or ""):
        return AnswerBinding(False, reason="quote_not_found")
    answer_type = expected_type or pending.get("answer_type") or "text"
    if not _matches_answer_type(value, answer_type):
        return AnswerBinding(False, reason="type_mismatch")

    remaining = [item for item in slots if item != target]
    if db is not None:
        record_event(
            db,
            session_id=task.session_id,
            type="pending_question_answered",
            task_id=task.id,
            before=(pending.get("question") or "")[:200],
            after=f"{target}={value}"[:200],
            summary=f"顾客回答了 {target}",
            payload={
                "slot": target,
                "value": value,
                "quote": quote,
                "remaining": remaining,
            },
        )

    task.slots = {**(task.slots or {}), target: value}
    if remaining:
        task.pending_question = {
            **pending,
            "slots": remaining,
            "missing": [item for item in missing if item != target],
        }
    else:
        task.pending_question = {}
    return AnswerBinding(True, slot=target, value=value)


# --- 拒绝处理：关闭或暂停任务，清除待答，记录原因 ---

REJECT_ACTIONS = ("close", "pause")


def reject_task(
    task: ConversationTask,
    *,
    action: str,
    reason: str,
    at: datetime | None = None,
) -> ConversationTask:
    """顾客明确拒绝当前任务：关闭或暂停，清除待答并记录原因。"""
    if action not in REJECT_ACTIONS:
        raise ValueError(f"未知拒绝处置：{action}")
    if not reason:
        raise ValueError("拒绝必须记录原因")
    task.status = "closed" if action == "close" else "paused"
    if action == "close":
        task.stage = "closed"
    task.next_step = ""
    task.status_reason = reason
    task.pending_question = {}
    task.last_touched_at = at or utcnow()
    return task


# --- 审计事件：新 loop 独立命名空间，可按会话与类型查询 ---


def record_event(
    db: Session,
    *,
    session_id: str,
    type: str,
    task_id: int | None = None,
    ticket_id: int | None = None,
    before: str = "",
    after: str = "",
    summary: str = "",
    payload: dict | None = None,
) -> AgentEvent:
    if not session_id:
        raise ValueError("审计事件必须带会话 id")
    if type not in AUDIT_EVENT_TYPES:
        raise ValueError(f"未知审计事件类型：{type}")
    event = AgentEvent(
        session_id=session_id,
        task_id=task_id,
        ticket_id=ticket_id,
        type=type,
        before=before,
        after=after,
        summary=summary,
        payload=dict(payload or {}),
    )
    db.add(event)
    db.flush()
    return event


def list_events(
    db: Session,
    session_id: str,
    *,
    type: str | None = None,
    task_id: int | None = None,
    limit: int = 100,
) -> list[AgentEvent]:
    query = db.query(AgentEvent).filter(AgentEvent.session_id == session_id)
    if type is not None:
        query = query.filter(AgentEvent.type == type)
    if task_id is not None:
        query = query.filter(AgentEvent.task_id == task_id)
    return (
        query.order_by(AgentEvent.created_at.asc(), AgentEvent.id.asc())
        .limit(limit)
        .all()
    )


def add_fact(
    db: Session,
    session_id: str,
    key: str,
    value: object,
    *,
    source_type: str,
    source_ref: str,
    quote: str = "",
    task_id: int | None = None,
    message: str | None = None,
) -> ConversationFact:
    """追加一条 active 事实；没有来源的事实不得写入。

    顾客陈述类事实必须带原文片段，且片段确实出现在顾客原话中。
    """
    if source_type not in FACT_SOURCE_TYPES:
        raise ValueError(f"未知事实来源类型：{source_type}")
    if not source_ref:
        raise ValueError("事实必须带来源引用（订单号、文档路径或工具调用 id）")
    if not key:
        raise ValueError("事实必须带键名")
    if source_type == "customer":
        if not quote:
            raise ValueError("顾客事实必须带原文片段")
        if not message or quote not in message:
            raise ValueError("顾客事实的原文片段必须出现在顾客原话中")
    fact = ConversationFact(
        session_id=session_id,
        task_id=task_id,
        key=key,
        value=value,
        source_type=source_type,
        source_ref=source_ref,
        quote=quote,
        status="active",
    )
    db.add(fact)
    db.flush()
    return fact


def current_fact(
    db: Session,
    session_id: str,
    key: str,
    *,
    task_id: int | None = None,
) -> ConversationFact | None:
    """返回某键最新的一条 active 事实。"""
    query = db.query(ConversationFact).filter(
        ConversationFact.session_id == session_id,
        ConversationFact.key == key,
        ConversationFact.status == "active",
    )
    if task_id is not None:
        query = query.filter(ConversationFact.task_id == task_id)
    return query.order_by(ConversationFact.id.desc()).first()


def correct_fact(
    db: Session,
    session_id: str,
    key: str,
    value: object,
    *,
    source_type: str,
    source_ref: str,
    reason: str,
    quote: str = "",
    task_id: int | None = None,
    message: str | None = None,
) -> ConversationFact:
    """写一条新 active 事实，并把旧事实标 superseded；旧事实保留。"""
    if not reason:
        raise ValueError("事实更正必须记录原因")
    previous = current_fact(db, session_id, key, task_id=task_id)
    fact = add_fact(
        db,
        session_id,
        key,
        value,
        source_type=source_type,
        source_ref=source_ref,
        quote=quote,
        task_id=task_id,
        message=message,
    )
    fact.correction_reason = reason
    if previous is not None:
        fact.supersedes_id = previous.id
        previous.status = "superseded"
        previous.superseded_by_id = fact.id
        db.flush()
        record_event(
            db,
            session_id=session_id,
            type="fact_correction",
            task_id=task_id,
            before=str(previous.value)[:200],
            after=str(value)[:200],
            summary=reason,
            payload={
                "fact_key": key,
                "old_value": previous.value,
                "new_value": value,
                "reason": reason,
                "fact_id": fact.id,
                "supersedes_id": previous.id,
            },
        )
        if task_id is not None:
            task = db.get(ConversationTask, task_id)
            invalidate_quote_and_rewind(
                task,
                key=key,
                old_value=previous.value,
                new_value=value,
                reason=reason,
                fact_id=fact.id,
            )
            invalidate_task_tickets(
                db, task, key=key, reason=reason, fact_id=fact.id
            )
    return fact


def is_key_fact(key: str) -> bool:
    return key in KEY_FACT_KEYS or key.startswith(KEY_FACT_PREFIXES)


def invalidate_quote_and_rewind(
    task: ConversationTask | None,
    *,
    key: str,
    old_value: object,
    new_value: object,
    reason: str,
    fact_id: int | None = None,
    at: datetime | None = None,
) -> bool:
    """关键事实更正后：旧报价标记失效、待答作废、任务回到重新核验。"""
    if task is None or not is_key_fact(key):
        return False
    if task.status in ("done", "closed"):
        return False
    moment = at or utcnow()
    ledger = dict(task.commitment_ledger or {})
    snapshot = ledger.get("quote_snapshot")
    if snapshot:
        history = [dict(item) for item in (ledger.get("invalidated_quotes") or [])]
        history.append(
            {
                **snapshot,
                "fact_key": key,
                "old_value": old_value,
                "new_value": new_value,
                "invalidated_reason": reason,
                "invalidated_by_fact_id": fact_id,
                "invalidated_at": moment.isoformat() + "Z",
            }
        )
        ledger["invalidated_quotes"] = history
        ledger.pop("quote_snapshot", None)
    ledger.pop("pending_question", None)
    ledger["next_action"] = "reverify"
    task.commitment_ledger = ledger
    task.stage = STAGE_REVERIFY
    task.next_step = "重新核验并重新报价"
    task.pending_question = {}
    if task.status != "active":
        task.status = "active"
    task.last_touched_at = moment
    return True


def invalidate_task_tickets(
    db: Session,
    task: ConversationTask | None,
    *,
    key: str,
    reason: str,
    fact_id: int | None = None,
) -> list[Ticket]:
    """关键事实更正后：未结工单失效不可执行；已退款工单转复核。"""
    if task is None or not is_key_fact(key):
        return []
    from .tickets import OPEN_STATUSES, add_event

    tickets = db.query(Ticket).filter(Ticket.task_id == task.id).all()
    known_ids = {ticket.id for ticket in tickets}
    extra_ids = [
        int(ticket_id)
        for ticket_id in (task.ticket_ids or [])
        if int(ticket_id) not in known_ids
    ]
    if extra_ids:
        tickets.extend(db.query(Ticket).filter(Ticket.id.in_(extra_ids)).all())

    changed: list[Ticket] = []
    for ticket in tickets:
        before = ticket.status
        if before == "refunded":
            # 已退款不自动作废，转人工/主管复核。
            ticket.status = "needs_review"
            action = "needs_review"
        elif before in OPEN_STATUSES:
            ticket.status = "invalidated"
            ticket.execution_status = "blocked"
            # 清空占用，失效工单不参与同订单去重。
            ticket.open_order_id = None
            action = "invalidate"
        else:
            continue
        ticket.updated_at = utcnow()
        add_event(
            db,
            ticket,
            None,
            action,
            before,
            ticket.status,
            f"关键事实更正（事实 {fact_id if fact_id is not None else '无'}）：{reason}",
        )
        record_event(
            db,
            session_id=task.session_id,
            type=(
                "ticket_invalidated"
                if action == "invalidate"
                else "ticket_needs_review"
            ),
            task_id=task.id,
            ticket_id=ticket.id,
            before=before,
            after=ticket.status,
            summary=f"工单 {ticket.ticket_no} 由 {before} 变为 {ticket.status}：{reason}",
            payload={
                "ticket_no": ticket.ticket_no,
                "reason": reason,
                "fact_id": fact_id,
            },
        )
        changed.append(ticket)

    if changed:
        ticket_ids = [int(ticket_id) for ticket_id in (task.ticket_ids or [])]
        for ticket in changed:
            if ticket.id not in ticket_ids:
                ticket_ids.append(ticket.id)
        task.ticket_ids = ticket_ids
        db.flush()
    return changed


def serialize_task(task: ConversationTask) -> dict:
    return {
        "id": task.id,
        "sop": task.sop,
        "scenario": task.scenario,
        "goal": task.goal,
        "status": task.status,
        "stage": task.stage,
        "next_step": task.next_step,
        "slots": dict(task.slots or {}),
        "plan": list(task.plan or []),
        "pending_question": dict(task.pending_question or {}),
        "ticket_ids": list(task.ticket_ids or []),
        "eta": task.eta,
        "status_reason": task.status_reason,
        "priority": task.priority,
        "last_touched_at": (
            task.last_touched_at.isoformat() if task.last_touched_at else None
        ),
    }


def serialize_fact(fact: ConversationFact) -> dict:
    return {
        "id": fact.id,
        "task_id": fact.task_id,
        "key": fact.key,
        "value": fact.value,
        "source_type": fact.source_type,
        "source_ref": fact.source_ref,
        "quote": fact.quote,
        "status": fact.status,
        "supersedes_id": fact.supersedes_id,
        "superseded_by_id": fact.superseded_by_id,
        "correction_reason": fact.correction_reason,
        "created_at": fact.created_at.isoformat() if fact.created_at else None,
    }
