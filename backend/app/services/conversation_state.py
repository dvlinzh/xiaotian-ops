"""会话状态：一份状态、两段（tasks 与 facts），同库持久化。

本模块只服务新主链（``agent/core``）：

- ``tasks`` 是工作状态：任务本一行一个任务，同一会话允许多个未结任务并存；
  ``stage`` 由 ``think`` 维护，``slots`` / ``slot_evidence`` / ``pending_question``
  也由 ``think`` 写入，其他任务不被牵连。
- ``facts`` 是事实本：只由 ``act`` 写工具事实；按 ``(session_id, key)`` 覆盖，
  不做版本链；每次覆盖写一条 ``agent_events(type="fact_overwrite")`` 审计。
  任务 ``done`` 后事实保留，跨任务复用（例如退款复用 ``order.order_no``）。

节点只通过本模块读写状态，不直接拼 SQL；``load_state`` 每次从 SQLite 读取，
保证跨轮、跨进程一致。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import AgentEvent, ConversationFact, ConversationTask, utcnow

TASK_STATUSES = ("active", "queued", "waiting", "paused", "done", "closed")
# 未结任务：仍在推进、排队、等顾客回答或暂停待恢复；done/closed 不再进入上下文。
OPEN_TASK_STATUSES = ("active", "queued", "waiting", "paused")

FACT_SOURCE_TYPES = (
    "tool",
    "customer",
    "document",
    "rule",
    "platform",
    "ticket",
    "system",
)

# pending_question 契约（设计 06）：字段固定，不塞其他键。
PENDING_TYPES = (
    "ask_identifier",
    "confirm_candidate",
    "confirm_detail",
    "ask_need",
    "confirm_apply",
    "ask_material",
    "confirm_cancel",
    "ask_slot",
)
PENDING_SLOTS = (
    "order_no",
    "phone",
    "candidate",
    "intent",
    "apply_confirm",
    "material",
    "cancel_confirm",
    "city",
    "people",
    "date",
    "companions",
    "budget",
    "preferences",
)
# 退款办理任务字段（设计 06 §2.1 / 08 §5）。
MATERIAL_STATUSES = ("none", "uploaded", "extracted", "provided", "missing")
TASK_KINDS = ("refund", "")

# agent_events 类型白名单：节点只能写这里列出的事件。
AUDIT_EVENT_TYPES = frozenset(
    {
        "route_decision",
        "fast_retrieval",
        "fast_guard",
        "screening",
        "think_decision",
        "tool_call",
        "tool_result",
        "verify",
        "respond",
        "handoff",
        "fact_overwrite",
        "pending_question_set",
        "pending_question_answered",
        "task_update",
    }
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
        matches = self.facts_for(key, task_id=task_id)
        return matches[-1] if matches else None

    def fact_map(self) -> dict:
        """事实本按 key 的当前值；同 key 只有一行（唯一索引）。"""
        return {fact.key: fact.value for fact in self.facts}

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


# --- 任务本 ---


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
    slot_evidence: dict | None = None,
    kind: str = "",
    material_status: str = "none",
) -> ConversationTask:
    if status not in TASK_STATUSES:
        raise ValueError(f"未知任务状态：{status}")
    if kind not in TASK_KINDS:
        raise ValueError(f"未知任务类型：{kind}")
    if material_status not in MATERIAL_STATUSES:
        raise ValueError(f"未知材料状态：{material_status}")
    task = ConversationTask(
        session_id=session_id,
        scenario=scenario,
        sop=sop,
        goal=goal,
        status=status,
        stage=stage,
        priority=priority,
        slots=dict(slots or {}),
        slot_evidence=dict(slot_evidence or {}),
        kind=kind,
        material_status=material_status,
        confirmation={},
        cancel_confirmation={},
        customer_statement="",
    )
    db.add(task)
    db.flush()
    return task


def _confirmation(text: str, at: datetime | None = None) -> dict:
    text = str(text or "").strip()
    if not text:
        raise ValueError("确认原话不能为空")
    return {"confirmed": True, "text": text, "at": (at or utcnow()).isoformat()}


def record_confirmation(
    task: ConversationTask, *, text: str, at: datetime | None = None
) -> dict:
    """顾客明确确认办理：只写任务本（原话+时间），不写事实本。"""
    task.confirmation = _confirmation(text, at)
    return task.confirmation


def record_cancel_confirmation(
    task: ConversationTask, *, text: str, at: datetime | None = None
) -> dict:
    """顾客明确确认撤回：只写任务本（原话+时间）。"""
    task.cancel_confirmation = _confirmation(text, at)
    return task.cancel_confirmation


def set_material_status(task: ConversationTask, status: str) -> str:
    if status not in MATERIAL_STATUSES:
        raise ValueError(f"未知材料状态：{status}")
    task.material_status = status
    return status


def set_customer_statement(task: ConversationTask, text: str) -> str:
    """顾客口述：只作陈述，不能替代关键证据。"""
    task.customer_statement = str(text or "").strip()
    return task.customer_statement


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


def finish_task(
    db: Session,
    task: ConversationTask,
    *,
    status: str = "done",
    reason: str = "",
) -> ConversationTask:
    """任务收口：置 done/closed、清空待答、保留事实本。"""
    if status not in ("done", "closed"):
        raise ValueError(f"未知收口状态：{status}")
    clear_pending_question(task)
    task.status = status
    task.status_reason = reason
    task.next_step = ""
    task.last_touched_at = utcnow()
    record_event(
        db,
        session_id=task.session_id,
        type="task_update",
        task_id=task.id,
        after=status,
        summary=reason or f"任务{status}",
        payload={"status": status, "reason": reason},
    )
    return task


# --- pending_question：type / slot / asked_count / cursor ---


def pending_for(task: ConversationTask | None) -> dict:
    if task is None:
        return {}
    data = getattr(task, "pending_question", None) or {}
    return dict(data) if isinstance(data, dict) else {}


def set_pending_question(
    db: Session | None,
    task: ConversationTask,
    *,
    type: str,
    slot: str,
    cursor: int = 0,
) -> dict:
    """在追问发出前写入待答问题；同一问题复问时 asked_count 加一。"""
    if type not in PENDING_TYPES:
        raise ValueError(f"未知待答问题类型：{type}")
    if slot not in PENDING_SLOTS:
        raise ValueError(f"未知待答槽位：{slot}")
    current = pending_for(task)
    same = current.get("type") == type and current.get("slot") == slot
    asked_count = int(current.get("asked_count") or 0) + 1 if same else 1
    data = {
        "type": type,
        "slot": slot,
        "asked_count": asked_count,
        "cursor": int(cursor or 0),
    }
    task.pending_question = data
    if db is not None:
        record_event(
            db,
            session_id=task.session_id,
            type="pending_question_set",
            task_id=task.id,
            after=f"{type}:{slot}",
            summary=f"追问 {slot}",
            payload=dict(data),
        )
    return data


def clear_pending_question(task: ConversationTask | None) -> None:
    if task is not None:
        task.pending_question = {}


def mark_pending_answered(
    db: Session,
    task: ConversationTask,
    *,
    slot: str,
    value: object,
    quote: str = "",
) -> None:
    record_event(
        db,
        session_id=task.session_id,
        type="pending_question_answered",
        task_id=task.id,
        after=f"{slot}={value}"[:200],
        summary=f"顾客回答了 {slot}",
        payload={"slot": slot, "value": value, "quote": quote},
    )
    clear_pending_question(task)


# --- slots 与 slot_evidence（顾客来源） ---


def bind_slot(
    task: ConversationTask,
    *,
    slot: str,
    value: object,
    quote: str,
    source: str,
) -> None:
    """写槽位并单独记录来源：source 取 customer / candidate / fact_reuse。"""
    if source not in ("customer", "candidate", "fact_reuse"):
        raise ValueError(f"未知槽位来源：{source}")
    task.slots = {**(task.slots or {}), slot: value}
    evidence = dict(task.slot_evidence or {})
    evidence[slot] = {"quote": quote, "source": source}
    task.slot_evidence = evidence


def slot_evidence_for(task: ConversationTask | None, slot: str) -> dict:
    if task is None:
        return {}
    data = getattr(task, "slot_evidence", None) or {}
    return dict(data.get(slot) or {})


# --- 事实本：按 key 覆盖 + 覆盖审计 ---


def _same_fact(fact: ConversationFact, *, value: object, source_type: str, source_ref: str) -> bool:
    return (
        fact.value == value
        and fact.source_type == source_type
        and fact.source_ref == source_ref
    )


def _validate_fact_source(
    *,
    source_type: str,
    source_ref: str,
    quote: str,
    message: str | None,
) -> None:
    if source_type not in FACT_SOURCE_TYPES:
        raise ValueError(f"未知事实来源类型：{source_type}")
    if not source_ref:
        raise ValueError("事实必须带来源引用（订单号、文档路径或工具调用 id）")
    if source_type == "customer":
        if not quote:
            raise ValueError("顾客事实必须带原文片段")
        if not message or quote not in message:
            raise ValueError("顾客事实的原文片段必须出现在顾客原话中")


def upsert_fact(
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
    """按 (session_id, key) 覆盖写事实；覆盖时把旧值 / 新值写 agent_events。"""
    if not key:
        raise ValueError("事实必须带键名")
    _validate_fact_source(
        source_type=source_type,
        source_ref=source_ref,
        quote=quote,
        message=message,
    )
    existing = (
        db.query(ConversationFact)
        .filter(
            ConversationFact.session_id == session_id,
            ConversationFact.key == key,
        )
        .first()
    )
    if existing is None:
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
    if _same_fact(existing, value=value, source_type=source_type, source_ref=source_ref):
        # 值没变时仍允许把跨任务复用的同一事实挂到当前任务上，不写覆盖审计。
        if task_id is not None and existing.task_id != task_id:
            existing.task_id = task_id
            db.flush()
        return existing
    old_value = existing.value
    existing.value = value
    existing.source_type = source_type
    existing.source_ref = source_ref
    existing.quote = quote
    if task_id is not None:
        existing.task_id = task_id
    existing.status = "active"
    db.flush()
    record_event(
        db,
        session_id=session_id,
        type="fact_overwrite",
        task_id=task_id,
        before=str(old_value)[:200],
        after=str(value)[:200],
        summary=f"{key} 由 {old_value} 覆盖为 {value}"[:200],
        payload={
            "key": key,
            "old_value": old_value,
            "new_value": value,
            "source_type": source_type,
            "source_ref": source_ref,
            "task_id": task_id,
        },
    )
    return existing


# 兼容旧调用名：新语义就是覆盖写。
add_fact = upsert_fact


# --- 审计事件：agent_events ---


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


# --- 序列化（工作台 / 演示只读） ---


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
        "slot_evidence": dict(task.slot_evidence or {}),
        "pending_question": dict(task.pending_question or {}),
        "kind": task.kind,
        "confirmation": dict(task.confirmation or {}),
        "cancel_confirmation": dict(task.cancel_confirmation or {}),
        "material_status": task.material_status,
        "customer_statement": task.customer_statement,
        "plan": list(task.plan or []),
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
        "created_at": fact.created_at.isoformat() if fact.created_at else None,
    }
