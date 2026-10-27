from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from ..models import ConversationTask, Ticket
from .settings import get_behavior_config
from .tickets import OPEN_STATUSES

SCENARIO_PRIORITY = {
    "complaint": 10,
    "A4": 20,
    "A5": 30,
    "A1": 40,
    "A2": 40,
    "A3": 40,
    "P2": 50,
    "P3": 55,
    "other": 60,
}
SUBSTANTIVE = {"complaint", "A4", "A5"}
PRESALE_SCENARIOS = ("P2", "P3")
OPEN_TASK_STATUSES = ("active", "queued", "waiting")

P3_HINTS = (
    "行程",
    "路线",
    "规划",
    "怎么安排",
    "几天",
    "一日游",
    "两日游",
    "三日游",
    "团建",
    "定制",
    "包车",
    "包场",
)
P2_HINTS = ("去哪", "好玩", "推荐", "酒店", "活动", "天气", "周末")
# 多诉求识别用更窄的售前线索：避免「周末去不了了，能退吗」被当成售前。
P2_MENTION_HINTS = ("去哪", "好玩", "推荐", "酒店", "活动", "天气", "旅游")
A4_MENTION_HINTS = (
    "退款",
    "退票",
    "退钱",
    "想退",
    "能退",
    "可退",
    "退订",
    "手续费",
    "退款规则",
    "退改",
    "去不了",
    "去不成",
    "不想去",
)
A5_MENTION_HINTS = ("改期", "改到", "换一天", "改签", "推迟", "换个日期", "改时间")
A2_MENTION_HINTS = ("退款到哪", "退款进度", "退款状态", "到账", "退到哪")
A1_MENTION_HINTS = ("查订单", "订单状态", "到哪了", "出票", "订单进度", "查到哪")
SWITCH_PHRASES = ("先看", "先聊", "先说", "先处理", "先帮我看看", "先帮我看")
# 这些词表示顾客在提新任务/新诉求，不应被售前待答问题截走。
NEW_TASK_HINTS = ("查", "订单", "改期", "退", "投诉", "人工")
# 顾客明确提了新诉求时，才中断待答任务；只回答手机号/订单号/日期不算。
NEW_INTENT_HINTS = (
    A4_MENTION_HINTS
    + A5_MENTION_HINTS
    + A1_MENTION_HINTS
    + A2_MENTION_HINTS
    + P2_MENTION_HINTS
    + P3_HINTS
    + ("投诉", "人工")
)


def scenario_for(
    intent: str,
    message: str,
    *,
    wants_human: bool = False,
    emotion: str = "",
    current_scenario: str | None = None,
    pending_question: dict | None = None,
    slot_updates: dict | None = None,
) -> str | None:
    text = message or ""
    if wants_human or emotion == "angry" or intent == "complaint":
        return "complaint"
    if (
        current_scenario
        and (pending_question or {}).get("slots")
        and not any(hint in text for hint in NEW_INTENT_HINTS)
    ):
        # 待答问题优先：顾客只回手机号、订单号、日期或「嗯嗯」时沿用原任务。
        return current_scenario
    if intent == "refund":
        return "A4"
    if intent == "change":
        return "A5"
    travel = (slot_updates or {}).get("travel") or {}
    if current_scenario in PRESALE_SCENARIOS and (
        travel or (pending_question or {}).get("slots")
    ):
        # 售前/行程待答期间，顾客的回答优先于模型给出的 query 等标签；
        # 但明确提新任务（查订单、改期、退款等）时不截走。
        if not any(hint in text for hint in NEW_TASK_HINTS):
            return current_scenario
    if intent == "query":
        if any(k in text for k in ("退款到哪", "退款进度", "退款状态", "到账")):
            return "A2"
        if any(k in text for k in ("能退", "可退", "扣多少", "手续费", "退款规则", "退款政策")):
            return "A3"
        if "订单" in text or any(k in text for k in A1_MENTION_HINTS):
            return "A1"
        # 只是「想问问」但没有任何订单线索：交给含糊澄清，不新建查单任务。
        return None
    if any(k in text for k in P3_HINTS):
        return "P3"
    if any(k in text for k in P2_HINTS):
        return "P2"
    if current_scenario in PRESALE_SCENARIOS and travel:
        return current_scenario
    return None


def priority_for(scenario: str) -> int:
    return SCENARIO_PRIORITY.get(scenario, 60)


def _mentioned_scenarios(message: str) -> list[str]:
    """识别一条消息里同时提到的任务场景（不含主场景推断）。"""
    text = message or ""
    found: list[str] = []

    def add(scenario: str) -> None:
        if scenario not in found:
            found.append(scenario)

    status_query = any(hint in text for hint in A2_MENTION_HINTS)
    if status_query:
        add("A2")
    elif any(hint in text for hint in A4_MENTION_HINTS):
        add("A4")
    if any(hint in text for hint in A5_MENTION_HINTS):
        add("A5")
    if not status_query and any(hint in text for hint in A1_MENTION_HINTS):
        add("A1")
    if any(hint in text for hint in P3_HINTS):
        add("P3")
    if any(hint in text for hint in P2_MENTION_HINTS):
        add("P2")
    return found


def _switch_scenario(message: str) -> str | None:
    """顾客明确说「先看 / 先处理」时，把对应场景提为主任务。"""
    text = message or ""
    for phrase in SWITCH_PHRASES:
        index = text.find(phrase)
        if index < 0:
            continue
        tail = text[index + len(phrase):]
        if any(hint in tail for hint in P3_HINTS):
            return "P3"
        if any(hint in tail for hint in P2_MENTION_HINTS):
            return "P2"
        if any(hint in tail for hint in A5_MENTION_HINTS):
            return "A5"
        if any(hint in tail for hint in A4_MENTION_HINTS):
            return "A4"
    return None


def scenario_candidates(
    intent: str,
    message: str,
    *,
    wants_human: bool = False,
    emotion: str = "",
    current_scenario: str | None = None,
    pending_question: dict | None = None,
    slot_updates: dict | None = None,
) -> tuple[list[str], str | None]:
    """返回本轮按处理顺序排列的场景候选，以及是否明确切换任务。"""
    primary = scenario_for(
        intent,
        message,
        wants_human=wants_human,
        emotion=emotion,
        current_scenario=current_scenario,
        pending_question=pending_question,
        slot_updates=slot_updates,
    )
    if wants_human or emotion == "angry" or intent == "complaint":
        return ([primary] if primary else []), None
    mentioned = _mentioned_scenarios(message)
    switch = _switch_scenario(message)
    ordered: list[str] = []
    if switch:
        ordered.append(switch)
        if primary and primary not in mentioned:
            mentioned.append(primary)
    elif primary:
        ordered.append(primary)
    for scenario in sorted(mentioned, key=priority_for):
        if scenario not in ordered:
            ordered.append(scenario)
    return ordered, switch


def _slots_for_scenario(scenario: str, session_slots: dict) -> dict:
    if scenario in SUBSTANTIVE:
        return dict(session_slots)
    if scenario in PRESALE_SCENARIOS:
        travel = session_slots.get("travel")
        return {"travel": dict(travel)} if travel else {}
    return {}


def list_open_tasks(db: Session, session_id: str) -> list[ConversationTask]:
    return (
        db.query(ConversationTask)
        .filter(
            ConversationTask.session_id == session_id,
            ConversationTask.status.in_(OPEN_TASK_STATUSES),
        )
        .order_by(ConversationTask.priority.asc(), ConversationTask.created_at.asc())
        .all()
    )


def task_for_scenario(db: Session, session_id: str, scenario: str) -> ConversationTask | None:
    return (
        db.query(ConversationTask)
        .filter(
            ConversationTask.session_id == session_id,
            ConversationTask.scenario == scenario,
            ConversationTask.status.in_(OPEN_TASK_STATUSES),
        )
        .order_by(ConversationTask.created_at.desc())
        .first()
    )


def create_task(
    db: Session,
    session_id: str,
    scenario: str,
    *,
    status: str = "active",
    stage: str = "collecting",
    slots: dict | None = None,
) -> ConversationTask:
    task = ConversationTask(
        session_id=session_id,
        scenario=scenario,
        status=status,
        priority=priority_for(scenario),
        slots=slots or {},
        stage=stage,
    )
    db.add(task)
    db.flush()
    return task


def merge_slots(task: ConversationTask, session_slots: dict) -> None:
    """把本轮提取的槽位并入任务；订单号去重，保留每单自己的手机号。"""
    slots = dict(task.slots or {})
    order_nos = list(dict.fromkeys((slots.get("order_nos") or []) + list(session_slots.get("order_nos") or [])))
    orders = [dict(item) for item in (slots.get("orders") or [])]

    phone = session_slots.get("phone")
    order_no = session_slots.get("order_no")
    if phone:
        slots["phone"] = phone
    if session_slots.get("reason"):
        slots["reason"] = session_slots["reason"]
    if order_no and order_no not in order_nos:
        order_nos.append(order_no)

    for item in session_slots.get("orders") or []:
        item_no = item.get("order_no")
        if not item_no:
            continue
        existing = next((current for current in orders if current.get("order_no") == item_no), None)
        if existing is None:
            orders.append(dict(item))
        elif item.get("phone"):
            existing["phone"] = item["phone"]

    for current_no in order_nos:
        existing = next((item for item in orders if item.get("order_no") == current_no), None)
        if existing is None:
            # 新订单暂时不知道手机号；quote 查到订单后会回填真实手机号。
            orders.append({"phone": None, "order_no": current_no})

    if order_no:
        slots["order_no"] = order_no
    slots["order_nos"] = order_nos
    slots["orders"] = orders
    if task.scenario in PRESALE_SCENARIOS:
        # 售前/行程槽位按任务保存；退款任务不接收 travel，售前也不继承退款槽位。
        travel = dict(slots.get("travel") or {})
        incoming = session_slots.get("travel")
        if isinstance(incoming, dict):
            for key, value in incoming.items():
                if value not in (None, "", []):
                    travel[key] = value
        if travel:
            slots["travel"] = travel
    elif task.scenario == "A5":
        incoming = session_slots.get("travel")
        if isinstance(incoming, dict) and incoming.get("date"):
            slots["date"] = incoming["date"]
    task.slots = slots


def plan_for_turn(
    db: Session,
    session_id: str,
    state: dict,
) -> tuple[
    ConversationTask | None,
    ConversationTask | None,
    list[dict],
    list[ConversationTask],
    list[dict],
    dict[int, dict],
]:
    """规则排事：识别 1–N 个任务，选本轮处理上限，并决定 active task。"""
    open_before = list_open_tasks(db, session_id)
    pending_task = next(
        (item for item in open_before if (item.pending_question or {}).get("slots")),
        None,
    )
    presale_task = pending_task or next(
        (item for item in open_before if item.scenario in PRESALE_SCENARIOS),
        None,
    )
    scenarios, switch = scenario_candidates(
        state.get("intent", "other"),
        state.get("message", ""),
        wants_human=bool(state.get("wants_human")),
        emotion=state.get("emotion", ""),
        current_scenario=presale_task.scenario if presale_task is not None else None,
        pending_question=presale_task.pending_question if presale_task is not None else None,
        slot_updates=state.get("slot_updates") or {},
    )
    if not scenarios:
        travel_updates = (state.get("slot_updates") or {}).get("travel") or {}
        if travel_updates:
            for candidate in PRESALE_SCENARIOS:
                if any(item.scenario == candidate for item in open_before):
                    scenarios = [candidate]
                    break
    if not scenarios:
        return (
            None,
            None,
            [serialize(task) for task in open_before],
            [],
            [],
            {},
        )

    session_state = dict(state.get("session_state") or {})
    session_slots = dict(session_state.get("slots") or {})
    previous_travels: dict[int, dict] = {}
    created: list[ConversationTask] = []
    for scenario in scenarios:
        task = task_for_scenario(db, session_id, scenario)
        if task is not None:
            previous_travels[task.id] = dict(((task.slots or {}).get("travel") or {}))
        if task is None:
            task = create_task(db, session_id, scenario, status="queued")
            previous_travels[task.id] = {}
        merge_slots(task, _slots_for_scenario(scenario, session_slots))
        created.append(task)

    primary = created[0]
    state["previous_travel"] = previous_travels.get(primary.id, {})

    open_tasks = list_open_tasks(db, session_id)
    for task in created:
        if task not in open_tasks:
            open_tasks.append(task)
    open_tasks.sort(
        key=lambda item: (item.priority, item.created_at or datetime.min, item.id or 0)
    )

    max_tasks = get_behavior_config(db)["max_tasks_per_turn"]
    selected = created[:max_tasks]
    if switch:
        # 明确切换：只处理顾客点名的那件事，其余保留在账本里。
        selected = selected[:1]

    substantive = [item for item in open_tasks if item.scenario in SUBSTANTIVE]
    if switch:
        active = primary
    elif primary.scenario in SUBSTANTIVE:
        active = primary
    elif substantive:
        active = substantive[0]
    else:
        active = primary

    for item in open_tasks:
        if item.status in ("done", "closed"):
            continue
        if item.id == active.id:
            item.status = "active"
        elif item.status != "waiting":
            item.status = "queued"
    primary.stage = session_state.get("mode") or primary.stage
    db.flush()
    priority_hint = [
        {
            "task_id": task.id,
            "scenario": task.scenario,
            "priority": task.priority,
            "selected": True,
        }
        for task in selected
    ]
    return (
        primary,
        active,
        [serialize(item) for item in open_tasks],
        selected,
        priority_hint,
        previous_travels,
    )


def sync_after_turn(
    db: Session,
    task: ConversationTask,
    *,
    state: dict,
    session_state: dict,
) -> None:
    if task is None:
        return
    merge_slots(task, session_state.get("slots") or {})
    task.stage = state.get("mode") or session_state.get("mode") or task.stage
    open_tickets = (
        db.query(Ticket)
        .filter(Ticket.task_id == task.id, Ticket.status.in_(OPEN_STATUSES))
        .count()
    )
    if open_tickets:
        task.status = "waiting"
    elif task.stage == "done":
        task.status = "done"
    elif task.status not in ("waiting", "done", "closed", "queued"):
        task.status = "active"
    if task.status in ("waiting", "done", "closed"):
        # 任务完成、关闭或转人工时清空问题契约；仅排队（queued）时保留。
        task.pending_question = {}
        session_state.pop("pending_question", None)


def link_ticket(ticket: Ticket, task: ConversationTask | None) -> None:
    if ticket is not None and task is not None:
        ticket.task_id = task.id


def serialize(task: ConversationTask) -> dict:
    return {
        "id": task.id,
        "scenario": task.scenario,
        "status": task.status,
        "priority": task.priority,
        "stage": task.stage,
    }
