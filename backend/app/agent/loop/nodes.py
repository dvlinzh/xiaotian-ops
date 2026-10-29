"""9 节点 loop 的节点实现。

每个节点只读写本轮 ``LoopState``；任务与事实通过 ``services.conversation_state``
落库。模型调用通过 ``complete`` 注入，便于测试与离线兜底。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy.orm import Session

from ...models import ConversationTask, Order, Product, Ticket
from ...services import conversation_state
from ...services.tickets import OPEN_STATUSES
from .. import persona
from .. import guard, screening
from ..toolbox import (
    STATUS_LABELS,
    TOOL_SPECS,
    call_tool,
    quote_refund as quote_tool,
)
from .contracts import (
    extract_json,
    fast_allowed,
    parse_route,
    parse_safety,
)
from .prompts import (
    GUARD_REWRITE_SYSTEM,
    PLANNER_SYSTEM,
    RESPOND_SYSTEM,
    ROUTE_SYSTEM,
    SAFETY_SYSTEM,
)
from .sops import SOP_LIST, get_sop, sop_prompt
from .state import LoopState

Complete = Callable[..., str]

SOP_PRIORITY = {
    "complaint": 10,
    "refund_apply": 20,
    "reschedule": 30,
    "order_query": 40,
    "progress_sync": 45,
    "product_query": 50,
    "refund_policy_intro": 50,
    "platform_faq": 50,
    "itinerary": 55,
    "emotional_support": 15,
    "cooperation": 60,
    "feedback": 60,
    "rating": 60,
}

INTENT_BY_SOP = {
    "refund_apply": "refund",
    "reschedule": "change",
    "complaint": "complaint",
    "order_query": "query",
    "progress_sync": "query",
    "refund_policy_intro": "query",
    "product_query": "query",
    "platform_faq": "other",
    "itinerary": "query",
    "emotional_support": "other",
    "cooperation": "other",
    "feedback": "other",
    "rating": "other",
}

TURN_KINDS = {
    "answer",
    "delegate",
    "decline",
    "ack",
    "switch",
    "new_request",
    "unclear",
}
STEP_KINDS = {"read", "write", "ask", "answer", "handoff"}

# 顾客槽位落到事实本的权威键；值变化时按事实更正处理。
SLOT_FACT_KEYS = {
    "order_no": "order.order_no",
    "date": "order.travel_time",
    "product_name": "product.name",
}

MAX_ACT_STEPS = 5
MAX_RETRIES_PER_STEP = 3
MAX_REPLANS = 2
MAX_VERIFY_BOUNCES = 2
MAX_GUARD_REWRITES = 2

# 语义安全：高置信（≥0.8）拦截/移交，中置信（0.5–0.8）澄清一次。
SEMANTIC_CLARIFY_THRESHOLD = 0.5


# --- 通用 ---


def _task(db: Session, task_id: int | None) -> ConversationTask | None:
    if task_id is None:
        return None
    return db.get(ConversationTask, task_id)


def _refresh(state: LoopState, db: Session) -> conversation_state.ConversationState:
    loaded = conversation_state.load_state(db, state["session_id"])
    state["conversation"] = loaded.to_dict()
    state["tasks"] = loaded.to_dict()["tasks"]
    state["facts"] = loaded.to_dict()["facts"]
    return loaded


def _target_task(state: LoopState, db: Session) -> ConversationTask | None:
    plan = state.get("plan") or {}
    task = _task(db, plan.get("target_task_id"))
    if task is not None:
        return task
    loaded = conversation_state.load_state(db, state["session_id"])
    return loaded.active_task() or next(iter(loaded.open_tasks()), None)


def _fact_map(state: LoopState) -> dict:
    return {fact["key"]: fact for fact in state.get("facts") or []}


def _fact_value(state: LoopState, key: str):
    fact = _fact_map(state).get(key)
    return fact.get("value") if fact else None


def _has_order(state: LoopState, db: Session) -> bool:
    if _fact_value(state, "order.order_no"):
        return True
    task = _target_task(state, db)
    return bool(task and (task.slots or {}).get("order_no"))


def _extract_json(text: str) -> dict:
    # 契约层统一实现；保留旧名以免改动调用点。
    return extract_json(text)


def _find_order(db: Session, order_no: str | None, phone: str | None) -> Order | None:
    if not order_no:
        return None
    query = db.query(Order).filter(Order.order_no == str(order_no).strip())
    if phone:
        query = query.filter(Order.customer_phone == str(phone).strip())
    return query.first()


CANDIDATE_CONFIRM_ANSWER = "order_confirm"


def _customer_order_no(state: LoopState, db: Session) -> str | None:
    """顾客明确给出的订单号：任务槽位或顾客来源事实。"""
    task = _target_task(state, db)
    slot = (task.slots or {}).get("order_no") if task is not None else None
    if slot:
        return str(slot)
    fact = _fact_map(state).get("order.order_no")
    if fact and fact.get("source_type") == "customer":
        return str(fact.get("value"))
    return None


def _candidates(state: LoopState) -> list[dict]:
    value = _fact_value(state, "order.candidates")
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _candidate_confirm_pending(state: LoopState) -> bool:
    pending = state.get("previous_pending") or {}
    return pending.get("answer_type") == CANDIDATE_CONFIRM_ANSWER


def _write_candidate_confirmed(state: LoopState, db: Session, order_no: str) -> None:
    task = _target_task(state, db)
    conversation_state.add_fact(
        db,
        state["session_id"],
        "candidate_confirmed",
        str(order_no),
        source_type="customer",
        source_ref=f"message:{state.get('message_id') or 'current'}",
        quote=state.get("message") or "",
        task_id=task.id if task is not None else None,
        message=state.get("message") or "",
    )


def _candidate_gate(state: LoopState, db: Session, order_no: str | None) -> str | None:
    """查详情/报价前的候选订单门禁；返回错误码，None 表示放行。

    放行条件（任一）：顾客明确给出该订单号；该订单号已有
    candidate_confirmed 事实；当前正在回答「候选确认」问题且订单号在候选集合内
    ——此时把确认落成事实再放行。
    """
    if not order_no:
        return "missing_precondition:order"
    explicit = _customer_order_no(state, db)
    if explicit and explicit == str(order_no):
        return None
    if _candidate_confirmed_value(state) == str(order_no):
        return None
    if _candidate_confirm_pending(state) and any(
        str(item.get("order_no")) == str(order_no) for item in _candidates(state)
    ):
        _write_candidate_confirmed(state, db, str(order_no))
        _refresh(state, db)
        return None
    return "missing_precondition:candidate_confirmed"


def _candidate_confirmed_value(state: LoopState) -> str | None:
    value = _fact_value(state, "candidate_confirmed")
    return str(value) if value not in (None, "") else None


def _product_id_by_name(db: Session, name: str | None) -> int | None:
    text = (name or "").strip()
    if not text:
        return None
    product = (
        db.query(Product)
        .filter(Product.name == text)
        .order_by(Product.id.asc())
        .first()
    )
    if product is None:
        product = (
            db.query(Product)
            .filter(Product.name.contains(text))
            .order_by(Product.id.asc())
            .first()
        )
    return product.id if product is not None else None


def _candidate_product_id(state: LoopState) -> int | None:
    candidates = _fact_value(state, "order.candidates")
    if not isinstance(candidates, list):
        return None
    product_ids = {
        (item.get("product") or {}).get("id")
        for item in candidates
        if isinstance(item, dict)
    }
    product_ids.discard(None)
    return product_ids.pop() if len(product_ids) == 1 else None


def _iso_date(value: object) -> str:
    text = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text
    today = datetime.utcnow().date()
    relative = {"今天": 0, "明天": 1, "后天": 2, "大后天": 3}
    if text in relative:
        return (today + timedelta(days=relative[text])).isoformat()
    month_day = re.fullmatch(r"(\d{1,2})[-/月](\d{1,2})日?", text)
    if month_day:
        month, day = (int(part) for part in month_day.groups())
        return datetime(today.year, month, day).date().isoformat()
    return text


def _safe_args(args: dict | None) -> dict:
    """审计只存 JSON 可序列化的参数，ORM 对象不进 payload。"""
    safe = {}
    for key, value in (args or {}).items():
        if isinstance(value, (str, int, float, bool, list, dict)) or value is None:
            safe[key] = value
    return safe


def _audit(state: LoopState, db: Session, event_type: str, **kwargs) -> None:
    conversation_state.record_event(
        db, session_id=state["session_id"], type=event_type, **kwargs
    )


# --- 5.1 safety / route ---


def _bump_safety_count(state: LoopState) -> int:
    """词表与语义共用同一个非通过计数：第二次非通过移交。"""
    session_state = dict(state.get("session_state") or {})
    count = int(session_state.get("safety_blocks") or 0) + 1
    session_state["safety_blocks"] = count
    state["session_state"] = session_state
    return count


def _semantic_screen(state: LoopState, db: Session, complete: Complete):
    """词表未命中时的语义筛查；不可用或无法解析返回 None。"""
    try:
        raw_text = complete(
            db,
            [
                {"role": "system", "content": SAFETY_SYSTEM},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"message": state["message"]}, ensure_ascii=False
                    ),
                },
            ],
            response_format={"type": "json_object"},
        )
    except Exception:  # noqa: BLE001 - 分类器不可用只走词表
        screening.record_event(
            db,
            state["session_id"],
            category="semantic",
            source="model",
            action="semantic_unavailable",
            message=state["message"],
        )
        db.flush()
        return None
    decision = parse_safety(raw_text)
    if decision is None:
        screening.record_event(
            db,
            state["session_id"],
            category="semantic",
            source="model",
            action="semantic_unavailable",
            message=state["message"],
        )
        db.flush()
    return decision


def safety_node(state: LoopState, db: Session, complete: Complete | None = None) -> LoopState:
    hits = screening.wordlist_screen(state["message"])
    for hit in hits:
        screening.record_event(
            db,
            state["session_id"],
            category=hit["category"],
            source="wordlist",
            action="blocked",
            pattern_id=hit["pattern_id"],
            message=state["message"],
        )
    if hits:
        db.flush()
        count = _bump_safety_count(state)
        state["safety"] = {
            "action": "blocked",
            "category": hits[0]["category"],
            "pattern_id": hits[0]["pattern_id"],
            "source": "wordlist",
        }
        if count >= 2:
            # 第一次拦截已给过提示，再次命中转人工。
            state["safety_action"] = "handoff"
            state["handoff"] = True
            state["handoff_reason"] = "screening_repeat"
        else:
            state["safety_action"] = "block"
            state["reply"] = screening.BLOCK_REPLY
            state["reply_mode"] = "template"
        return state

    # 词表未命中：模型不可用时只走词表，正常顾客不被误拦。
    decision = _semantic_screen(state, db, complete) if complete is not None else None
    if decision is None or decision.category is None:
        state["safety_action"] = "pass"
        state["safety"] = {"action": "none"}
        return state

    confidence = float(decision.confidence)
    category = decision.category
    action = "pass"
    if category == "self_harm":
        # 自伤/求救信号只在高置信时移交；"气死了" 之类的口语感叹不误伤。
        if confidence >= screening.SEMANTIC_BLOCK_THRESHOLD:
            action = "handoff"
    elif confidence >= screening.SEMANTIC_BLOCK_THRESHOLD:
        action = "block"
    elif confidence >= SEMANTIC_CLARIFY_THRESHOLD:
        action = "clarify"

    state["safety"] = {
        "action": action,
        "category": category,
        "confidence": confidence,
        "source": "model",
    }
    screening.record_event(
        db,
        state["session_id"],
        category=category,
        source="model",
        action={
            "block": "blocked",
            "clarify": "clarified",
            "handoff": "handoff",
            "pass": "flagged",
        }[action],
        confidence=confidence,
        message=state["message"],
    )
    db.flush()
    if action == "pass":
        state["safety_action"] = "pass"
        return state

    db.flush()
    count = _bump_safety_count(state)
    if action == "handoff":
        state["safety_action"] = "handoff"
        state["handoff"] = True
        state["handoff_reason"] = "screening_self_harm"
        state["reply"] = persona.handoff_selfharm()
        state["reply_mode"] = "template"
        return state
    if count >= 2:
        state["safety_action"] = "handoff"
        state["handoff"] = True
        state["handoff_reason"] = "screening_repeat"
        return state
    if action == "block":
        state["safety_action"] = "block"
        state["reply"] = screening.BLOCK_REPLY
        state["reply_mode"] = "template"
    else:
        state["safety_action"] = "clarify"
        state["reply"] = screening.CLARIFY_REPLY
        state["reply_mode"] = "template"
    return state


def _route_payload(state: LoopState, open_tasks) -> dict:
    pending = state.get("previous_pending") or {}
    pending_question = None
    if pending.get("question"):
        pending_question = {
            "question": pending.get("question"),
            "slots": pending.get("slots") or [],
        }
    return {
        "message": state["message"],
        "recent_turns": (state.get("history") or [])[-10:],
        "pending_question": pending_question,
        "open_tasks": [
            {"sop": task.sop, "goal": task.goal, "status": task.status}
            for task in open_tasks
        ],
        "recent_facts": [
            {"key": fact.get("key"), "value": fact.get("value")}
            for fact in (state.get("facts") or [])
        ],
    }


def route_node(state: LoopState, db: Session, complete: Complete | None = None) -> LoopState:
    loaded = _refresh(state, db)
    open_tasks = loaded.open_tasks()
    target = loaded.active_task() or (open_tasks[0] if open_tasks else None)
    state["previous_pending"] = conversation_state.pending_for(target)
    state["task_id"] = target.id if target else None
    state["active_task_id"] = target.id if target else None
    state["primary_task_id"] = target.id if target else None

    decision = None
    model_error = ""
    if complete is not None:
        try:
            raw_text = complete(
                db,
                [
                    {"role": "system", "content": ROUTE_SYSTEM},
                    {
                        "role": "user",
                        "content": json.dumps(
                            _route_payload(state, open_tasks), ensure_ascii=False
                        ),
                    },
                ],
                response_format={"type": "json_object"},
            )
            decision = parse_route(raw_text)
            if decision is None:
                model_error = "invalid_json"
        except Exception as exc:  # noqa: BLE001 - 模型不可用一律慢路径
            model_error = f"model_unavailable:{exc.__class__.__name__}"

    fast = decision is not None and fast_allowed(decision)
    state["fast_path"] = fast
    state["route"] = "fast" if fast else "slow"
    state["intent"] = "other"
    state["mode"] = "done"
    _audit(
        state,
        db,
        "route_decision",
        after=state["route"],
        summary=(decision.reason if decision else model_error) or "",
        payload={
            "route": state["route"],
            "confidence": decision.confidence if decision else None,
            "risk_flags": decision.risk_flags if decision else [],
            "reason": decision.reason if decision else model_error,
            "doc_query": decision.doc_query if decision else "",
        },
    )
    if fast:
        state["plan"] = {
            "turn_kind": "answer",
            "target_task_id": None,
            "sop": "platform_faq",
            "goal": "",
            "reply_goal": "依据 Markdown 文档回答顾客当前问题",
            "steps": [
                {
                    "kind": "read",
                    "tool": "search_knowledge",
                    "args": {"query": decision.doc_query},
                    "expect": "找到匹配的 Markdown 片段",
                }
            ],
        }
        state["touched_task_ids"] = []
    return state


# --- 5.2 planner ---


def _planner_payload(state: LoopState) -> dict:
    dialogue = list(state.get("history") or [])
    dialogue.append({"role": "user", "content": state["message"]})
    return {
        "current_message": state["message"],
        "dialogue": dialogue[-24:],
        "tasks": state.get("tasks") or [],
        "facts": state.get("facts") or [],
        "previous_pending": state.get("previous_pending") or {},
        "observations": (state.get("observations") or [])[-5:],
        "previous_problems": (state.get("verify_result") or {}).get("problems") or [],
        "sop_registry": sop_prompt(),
    }


def _fallback_plan(state: LoopState, reason: str) -> dict:
    return {
        "turn_kind": "unclear",
        "target_task_id": state.get("task_id"),
        "sop": None,
        "goal": "",
        "reply_goal": "",
        "wants_human": False,
        "handoff": True,
        "handoff_reason": reason,
        "slots": [],
        "task_updates": {},
        "steps": [{"kind": "handoff", "reason": reason}],
    }


def _normalize_steps(raw_steps: list, sop_id: str | None) -> list[dict]:
    sop = get_sop(sop_id) if sop_id else None
    steps: list[dict] = []
    for raw in raw_steps or []:
        if not isinstance(raw, dict):
            continue
        kind = raw.get("kind")
        if kind not in STEP_KINDS:
            continue
        step = dict(raw)
        if kind in ("read", "write"):
            tool = step.get("tool")
            if tool not in TOOL_SPECS:
                continue
            if sop is not None and tool not in sop.tools:
                continue
        if kind == "ask" and not (
            step.get("question") or (step.get("args") or {}).get("question")
        ):
            continue
        steps.append(step)
    return steps


def _apply_slots(state: LoopState, db: Session, plan: dict, task: ConversationTask | None) -> None:
    message = state["message"]
    for item in plan.get("slots") or []:
        if not isinstance(item, dict):
            continue
        slot = item.get("slot")
        value = item.get("value")
        quote = str(item.get("quote") or "")
        if not slot or value in (None, ""):
            continue
        if not quote or quote not in message:
            continue  # 原文校验失败不写
        bound = False
        if task is not None:
            binding = conversation_state.bind_short_answer(
                task,
                slot=slot,
                value=value,
                quote=quote,
                message=message,
                db=db,
            )
            bound = binding.bound
        if task is not None and not bound:
            task.slots = {**(task.slots or {}), slot: value}
            conversation_state.touch_task(task)
        fact_key = SLOT_FACT_KEYS.get(slot, f"customer.{slot}")
        task_id = task.id if task is not None else None
        current = conversation_state.current_fact(
            db, state["session_id"], fact_key, task_id=task_id
        ) or conversation_state.current_fact(
            db, state["session_id"], fact_key
        )
        if current is not None and str(current.value) == str(value):
            continue
        source_ref = f"message:{state.get('message_id') or 'current'}"
        if current is not None:
            conversation_state.correct_fact(
                db,
                state["session_id"],
                fact_key,
                value,
                source_type="customer",
                source_ref=source_ref,
                quote=quote,
                task_id=task_id,
                message=message,
                reason=f"顾客更正 {slot}",
            )
        else:
            conversation_state.add_fact(
                db,
                state["session_id"],
                fact_key,
                value,
                source_type="customer",
                source_ref=source_ref,
                quote=quote,
                task_id=task_id,
                message=message,
            )


def _ensure_task(state: LoopState, db: Session, plan: dict) -> ConversationTask | None:
    task = _task(db, plan.get("target_task_id"))
    if task is not None:
        return task
    sop_id = plan.get("sop")
    if not sop_id or not get_sop(sop_id):
        return None
    sop = get_sop(sop_id)
    task = conversation_state.create_task(
        db,
        state["session_id"],
        sop_id,
        scenario=sop_id,
        goal=plan.get("goal") or (sop.goal if sop else ""),
        status="active",
        priority=SOP_PRIORITY.get(sop_id, 60),
        stage="collecting",
    )
    plan["target_task_id"] = task.id
    return task


def _activate_task(db: Session, state: LoopState, task: ConversationTask) -> None:
    for other in conversation_state.load_state(db, state["session_id"]).open_tasks():
        if other.id == task.id:
            if other.status != "waiting":
                other.status = "active"
        elif other.status == "active":
            other.status = "queued"


def _complete_sop_steps(
    state: LoopState, plan: dict, task: ConversationTask | None
) -> list[dict]:
    """按 SOP 门禁补全确定性步骤，模型漏步时不让流程停在半路。"""
    steps = list(plan.get("steps") or [])
    if task is None or plan.get("sop") != "refund_apply":
        return steps
    if any(
        step.get("kind") in ("write", "ask", "handoff") for step in steps
    ):
        return steps
    slots = task.slots or {}
    order_no = slots.get("order_no") or _fact_value(state, "order.order_no")
    phone = slots.get("phone") or _fact_value(state, "customer.phone")
    tools = {step.get("tool") for step in steps}
    has_order_fact = bool(_fact_value(state, "order.order_no"))
    if phone and order_no and not has_order_fact and "get_order" not in tools:
        steps.insert(
            0,
            {
                "kind": "read",
                "tool": "get_order",
                "args": {"order_no": order_no, "phone": phone},
                "expect": "找到订单",
            },
        )
    if order_no and "quote_refund" not in tools:
        steps.append(
            {
                "kind": "read",
                "tool": "quote_refund",
                "args": {"order_no": order_no},
                "expect": "可退金额",
            }
        )
    # quote_refund 已返回政策原文与版本，重复的 get_policy 不再单独调用。
    if any(step.get("tool") == "quote_refund" for step in steps):
        steps = [step for step in steps if step.get("tool") != "get_policy"]
    return steps


def _apply_task_updates(
    state: LoopState, db: Session, plan: dict, task: ConversationTask | None
) -> None:
    if task is None:
        return
    updates = plan.get("task_updates") or {}
    stage = updates.get("stage")
    next_step = updates.get("next_step")
    conversation_state.touch_task(
        task,
        stage=str(stage) if stage else None,
        next_step=str(next_step) if next_step else None,
    )
    if plan.get("goal") and not task.goal:
        task.goal = str(plan["goal"])
    _activate_task(db, state, task)


def _should_handoff_for_human(state: LoopState, plan: dict) -> bool:
    session_state = dict(state.get("session_state") or {})
    if plan.get("wants_human"):
        count = int(session_state.get("human_request_count") or 0) + 1
        session_state["human_request_count"] = count
        state["session_state"] = session_state
        if count >= 2:
            plan["handoff"] = True
            plan["handoff_reason"] = plan.get("handoff_reason") or "human_request_repeat"
        elif plan.get("sop") != "complaint":
            # 第一次要求人工先弄清诉求，不直接转；投诉除外。
            plan["handoff"] = False
            plan["handoff_reason"] = ""
    else:
        session_state["human_request_count"] = 0
        state["session_state"] = session_state
    return bool(plan.get("handoff"))


def planner_node(state: LoopState, db: Session, complete: Complete) -> LoopState:
    _refresh(state, db)
    # 进入 planner 即走慢路径；快路径的核对失败不能继续套用文档核对。
    state["fast_path"] = False
    state["route"] = "slow"
    try:
        raw_text = complete(
            db,
            [
                {"role": "system", "content": PLANNER_SYSTEM},
                {
                    "role": "user",
                    "content": json.dumps(
                        _planner_payload(state), ensure_ascii=False
                    ),
                },
            ],
            response_format={"type": "json_object"},
        )
        raw = _extract_json(raw_text)
    except Exception:  # noqa: BLE001 - 模型不可用时诚实转人工，不猜意图
        raw = {}

    if not raw:
        plan = _fallback_plan(state, "model_unavailable")
    else:
        plan = raw

    plan["turn_kind"] = (
        plan.get("turn_kind") if plan.get("turn_kind") in TURN_KINDS else "unclear"
    )
    sop_id = plan.get("sop")
    if sop_id and not get_sop(str(sop_id)):
        sop_id = None
    plan["sop"] = str(sop_id) if sop_id else None

    task = _ensure_task(state, db, plan)
    if plan.get("target_task_id") is None and task is not None:
        plan["target_task_id"] = task.id
    _apply_slots(state, db, plan, task)

    _should_handoff_for_human(state, plan)
    if plan.get("sop") == "complaint":
        # 投诉按规范直接转人工，带任务、事实与进度摘要。
        plan["handoff"] = True
        plan["handoff_reason"] = plan.get("handoff_reason") or "complaint"
    elif plan.get("sop") == "emotional_support" and not plan.get("wants_human"):
        plan["handoff"] = True
        plan["handoff_reason"] = plan.get("handoff_reason") or "emotional_support"
    if plan.get("handoff"):
        plan["steps"] = [
            {
                "kind": "handoff",
                "reason": plan.get("handoff_reason") or "planner_handoff",
            }
        ]
        state["handoff"] = True
        state["handoff_reason"] = plan.get("handoff_reason") or "planner_handoff"
    else:
        plan["steps"] = _normalize_steps(plan.get("steps") or [], plan.get("sop"))
        if not plan.get("handoff"):
            plan["steps"] = [
                step for step in plan["steps"] if step.get("kind") != "handoff"
            ]
        plan["steps"] = _complete_sop_steps(state, plan, task)
        if not plan["steps"]:
            # 没有可执行步骤时：信息不足就补问，否则按当前任务阶段作答后结束。
            missing = []
            if task is not None and plan.get("sop"):
                sop = get_sop(plan["sop"])
                missing = [
                    slot
                    for slot in (sop.slots if sop else {})
                    if slot not in (task.slots or {})
                ]
            if missing:
                plan["steps"] = [
                    {
                        "kind": "ask",
                        "question": "麻烦您补充一下：" + "、".join(missing) + "。",
                        "args": {"slots": missing},
                    }
                ]
            else:
                plan["steps"] = [{"kind": "answer"}]
        action_steps = [
            step
            for step in plan["steps"]
            if step.get("kind") in ("read", "write")
        ]
        if len(action_steps) > MAX_ACT_STEPS:
            # 超限计划整份拒绝，不静默截断；移交时保留原因供审计。
            plan["handoff"] = True
            plan["handoff_reason"] = "plan_too_long"
            plan["steps"] = [{"kind": "handoff", "reason": "plan_too_long"}]
            state["handoff"] = True
            state["handoff_reason"] = "plan_too_long"

    _apply_task_updates(state, db, plan, task)
    state["plan"] = plan
    state["turn"] = {
        "turn_kind": plan.get("turn_kind"),
        "target_task_id": plan.get("target_task_id"),
        "reply_goal": plan.get("reply_goal") or "",
        "sop": plan.get("sop"),
    }
    state["touched_task_ids"] = [
        int(item)
        for item in (plan.get("touched_task_ids") or [])
        if str(item).isdigit()
    ] or ([task.id] if task is not None else [])
    state["step_index"] = 0
    state["replan"] = False
    state["plan_done"] = False
    # 新计划复用步骤索引：旧的重试计数必须清空，否则会误判为「已重试过」。
    state["retry_counts"] = {}
    if task is not None:
        state["task_id"] = task.id
        state["active_task_id"] = task.id
        state["primary_task_id"] = task.id
        state["mode"] = task.stage
        state["scenario"] = task.sop
    state["intent"] = INTENT_BY_SOP.get(plan.get("sop") or "", "other")
    state["mode"] = task.stage if task is not None else "done"
    _audit(
        state,
        db,
        "planner_decision",
        task_id=task.id if task is not None else None,
        after=str(plan.get("turn_kind") or ""),
        summary=str(plan.get("reply_goal") or ""),
        payload={
            "sop": plan.get("sop"),
            "target_task_id": plan.get("target_task_id"),
            "handoff": bool(plan.get("handoff")),
            "steps": [
                {
                    "kind": step.get("kind"),
                    "tool": step.get("tool"),
                }
                for step in plan.get("steps") or []
            ],
        },
    )
    db.flush()
    return state


# --- 5.3 act / reflect ---


REASON_HINTS = {
    "illness": ("病", "发烧", "感冒", "医院", "就诊", "不舒服"),
    "weather": ("天气", "下雨", "台风", "暴雨", "下雪"),
    "consumed": ("已经去过", "已消费", "用过了", "已经使用"),
}


def _reason_category(raw: object, task: ConversationTask | None) -> str:
    text = str(raw or ((task.slots or {}).get("reason") if task else "") or "")
    if text in ("change_of_plan", "illness", "weather", "consumed", "other"):
        return text
    for category, hints in REASON_HINTS.items():
        if any(hint in text for hint in hints):
            return category
    return "change_of_plan" if text else "other"


def _resolve_tool_args(
    state: LoopState, db: Session, step: dict
) -> tuple[dict | None, str | None]:
    tool = step.get("tool")
    args = dict(step.get("args") or {})
    task = _target_task(state, db)
    if tool == "quote_refund":
        order_no = (
            args.get("order_no")
            or (_fact_value(state, "order.order_no"))
            or ((task.slots or {}).get("order_no") if task else None)
        )
        error = _candidate_gate(state, db, order_no)
        if error is not None:
            return None, error
        order = _find_order(
            db,
            order_no,
            args.get("phone") or ((task.slots or {}).get("phone") if task else None),
        )
        if order is None:
            return None, "missing_precondition:order"
        return {"order": order}, None
    if tool == "get_order":
        # 「候选唯一自动填 order_no」已移除：候选必须经顾客确认后才查详情。
        if not args.get("phone") and task is not None:
            args["phone"] = (task.slots or {}).get("phone")
        error = _candidate_gate(state, db, args.get("order_no"))
        if error is not None:
            return None, error
        return args, None
    if tool == "create_refund_ticket":
        order_no = (
            args.get("order_no")
            or _fact_value(state, "order.order_no")
            or ((task.slots or {}).get("order_no") if task else None)
        )
        phone = args.get("phone") or ((task.slots or {}).get("phone") if task else None)
        order = _find_order(db, order_no, phone)
        if order is None:
            return None, "missing_precondition:order"
        quote_result = quote_tool(db, order)
        if not quote_result.ok:
            return None, f"missing_precondition:{quote_result.error.code}"
        allowed = {
            "customer_request",
            "normalized_request",
            "reason_category",
            "evidence_status",
            "confirmed",
        }
        filtered = {key: value for key, value in args.items() if key in allowed}
        filtered.setdefault("customer_request", state["message"])
        filtered.setdefault("normalized_request", state["message"])
        filtered["reason_category"] = _reason_category(
            args.get("reason_category") or args.get("reason"), task
        )
        return {**filtered, "order": order, "quote": quote_result.data}, None
    if tool == "get_policy":
        if not args.get("product_id"):
            order_no = (
                args.get("order_no")
                or _fact_value(state, "order.order_no")
                or ((task.slots or {}).get("order_no") if task else None)
            )
            product_id = _fact_value(state, "order.product_id") or (
                _fact_value(state, "product.id")
            )
            order = _find_order(db, order_no, None)
            if order is not None:
                product_id = order.product_id
            if product_id is None:
                product_id = _product_id_by_name(
                    db, args.get("product_name") or args.get("name")
                )
            if product_id is None:
                product_id = _candidate_product_id(state)
            if product_id is not None:
                args["product_id"] = product_id
        if not args.get("kind") and task is not None and task.sop == "reschedule":
            args["kind"] = "reschedule"
        args.pop("order_no", None)
        args.pop("phone", None)
        args.pop("product_name", None)
        return args, None
    if tool == "check_availability":
        if not args.get("product_id"):
            order_no = (
                args.get("order_no")
                or _fact_value(state, "order.order_no")
                or ((task.slots or {}).get("order_no") if task else None)
            )
            product_id = _fact_value(state, "order.product_id") or (
                _fact_value(state, "product.id")
            )
            order = _find_order(db, order_no, None)
            if order is not None:
                product_id = order.product_id
            if product_id is None:
                product_id = _product_id_by_name(
                    db, args.get("product_name") or args.get("name")
                )
            if product_id is None:
                product_id = _candidate_product_id(state)
            if product_id is not None:
                args["product_id"] = product_id
        if args.get("date"):
            args["date"] = _iso_date(args["date"])
        args.pop("order_no", None)
        args.pop("phone", None)
        args.pop("product_name", None)
        return args, None
    if tool == "get_product" and "product_name" in args and "name" not in args:
        args["name"] = args.pop("product_name")
        return args, None
    if tool == "bump_priority":
        ticket_no = args.get("ticket_no") or _fact_value(state, "ticket.ticket_no")
        ticket_id = args.get("ticket_id")
        ticket = None
        if ticket_id:
            ticket = db.get(Ticket, int(ticket_id))
        elif ticket_no:
            ticket = (
                db.query(Ticket).filter(Ticket.ticket_no == str(ticket_no)).first()
            )
        if ticket is None:
            return None, "missing_precondition:ticket"
        args.pop("ticket_no", None)
        args.pop("ticket_id", None)
        return {**args, "ticket": ticket}, None
    return args, None


def _record_tool_facts(
    state: LoopState, db: Session, task: ConversationTask | None, facts: list[dict]
) -> None:
    for fact in facts or []:
        if not fact.get("key") or not fact.get("source_ref"):
            continue
        current = conversation_state.current_fact(
            db, state["session_id"], fact["key"], task_id=task.id if task else None
        )
        if (
            current is not None
            and current.value == fact.get("value")
            and current.source_ref == fact.get("source_ref")
        ):
            continue
        conversation_state.add_fact(
            db,
            state["session_id"],
            fact["key"],
            fact.get("value"),
            source_type=fact.get("source_type", "tool"),
            source_ref=fact.get("source_ref", ""),
            quote=fact.get("quote", ""),
            task_id=task.id if task is not None else None,
            message=state["message"],
        )


def _apply_tool_outcome(state: LoopState, db: Session, result) -> None:
    task = _target_task(state, db)
    if result.ok:
        _record_tool_facts(state, db, task, result.facts)
        data = result.data if isinstance(result.data, (dict, list)) else {}
        if result.tool == "create_refund_ticket":
            state["ticket_id"] = data.get("ticket_id")
            state["ticket_status"] = data.get("status")
            state["ticket_ids"] = [data["ticket_id"]] if data.get("ticket_id") else []
            if task is not None:
                task.status = "waiting"
                conversation_state.touch_task(
                    task,
                    stage="waiting_supplier",
                    next_step="等待人工处理退款申请",
                )
        elif result.tool == "list_orders" and isinstance(data, list) and data:
            _record_tool_facts(
                state,
                db,
                task,
                [
                    {
                        "key": "order.candidates",
                        "value": data[:2],
                        "source_type": "tool",
                        "source_ref": f"orders:{data[0].get('order_no', '')}",
                        "quote": "",
                    }
                ],
            )
        elif result.tool == "get_ticket_status":
            state["ticket_status"] = data.get("status")
            if data.get("ticket_id"):
                state["ticket_id"] = data["ticket_id"]
                state["ticket_ids"] = [data["ticket_id"]]
            if task is not None and data.get("ticket_id"):
                ticket_ids = [int(item) for item in (task.ticket_ids or [])]
                if data["ticket_id"] not in ticket_ids:
                    ticket_ids.append(data["ticket_id"])
                task.ticket_ids = ticket_ids
        elif result.tool == "handoff":
            state["handoff"] = True
            state["handoff_card"] = data
            state["handoff_reason"] = (
                state.get("handoff_reason") or "tool_handoff"
            )
    if task is not None:
        conversation_state.touch_task(task)
    _refresh(state, db)


def _candidate_ask_step(candidates: list[dict]) -> dict:
    """候选订单确认问题：列出订单号、产品与出行时间，等待顾客选择。"""
    lines = []
    for item in candidates[:3]:
        product = item.get("product") or {}
        travel = str(item.get("travel_time") or "")[:10]
        name = product.get("name") or "产品"
        lines.append(f"订单 {item.get('order_no')}（{name}，出行 {travel}）")
    question = "用您的手机号查到：" + "；".join(lines) + "。您要办理哪一笔？"
    return {
        "kind": "ask",
        "question": question,
        "args": {
            "slots": ["confirm"],
            "missing": ["confirm"],
            "answer_type": CANDIDATE_CONFIRM_ANSWER,
        },
    }


def act_node(state: LoopState, db: Session) -> LoopState:
    plan = state.get("plan") or {}
    steps = plan.get("steps") or []
    index = int(state.get("step_index") or 0)
    if index >= len(steps):
        state["tool_result"] = {"kind": "answer", "note": "plan_finished"}
        return state
    step = steps[index]
    kind = step.get("kind")

    if kind == "ask":
        task = _target_task(state, db)
        question = step.get("question") or (step.get("args") or {}).get("question")
        slots = step.get("args", {}).get("slots") or [
            step.get("args", {}).get("slot") or "info"
        ]
        answer_type = step.get("args", {}).get("answer_type") or "text"
        missing = step.get("args", {}).get("missing") or slots
        if task is not None:
            conversation_state.ask_pending_question(
                task,
                scenario=task.sop or task.scenario,
                slots=list(slots),
                missing=list(missing),
                question=question,
                answer_type=answer_type,
                db=db,
            )
            conversation_state.touch_task(task, next_step="等待顾客回答")
        state["tool_result"] = {"kind": "ask", "question": question}
        state["step_index"] = index + 1
        return state

    if kind == "answer":
        task = _target_task(state, db)
        if task is not None:
            answered = list(state.get("answered_task_ids") or [])
            if task.id not in answered:
                answered.append(task.id)
            state["answered_task_ids"] = answered
        state["tool_result"] = {"kind": "answer"}
        state["step_index"] = index + 1
        return state

    if kind == "handoff":
        state["tool_result"] = {
            "kind": "handoff",
            "reason": step.get("reason") or "planner_handoff",
        }
        state["handoff"] = True
        state["handoff_reason"] = state.get("handoff_reason") or state["tool_result"][
            "reason"
        ]
        state["step_index"] = index + 1
        return state

    tool = step.get("tool")
    task = _target_task(state, db)
    _audit(
        state,
        db,
        "tool_call",
        task_id=task.id if task is not None else None,
        after=str(tool or ""),
        summary=str(step.get("expect") or ""),
        payload={"tool": tool, "args": _safe_args(step.get("args"))},
    )
    resolved, error = _resolve_tool_args(state, db, step)
    state["act_count"] = int(state.get("act_count") or 0) + 1
    state["step_index"] = index + 1
    if error is not None:
        state["tool_result"] = {
            "tool": tool,
            "ok": False,
            "error": {"code": "missing_precondition", "message": error},
        }
        _audit(
            state,
            db,
            "tool_result",
            task_id=task.id if task is not None else None,
            after="error",
            summary=error,
            payload={"tool": tool, "ok": False, "error": error},
        )
    else:
        result = call_tool(
            db,
            tool,
            task=_target_task(state, db),
            session_id=state["session_id"],
            **resolved,
        )
        _apply_tool_outcome(state, db, result)
        if result.ok:
            state["tool_result"] = {
                "tool": tool,
                "ok": True,
                "data": result.data,
            }
            if tool == "quote_refund":
                # SOP 门禁：报价后必须有顾客确认；计划缺 ask 时由代码补一个，
                # 保证「未确认不建单」在对话侧有落点，不依赖模型自觉。
                remaining = steps[index + 1 :]
                if not any(
                    step.get("kind") == "ask" for step in remaining
                ):
                    data = result.data or {}
                    amount = data.get("refundable_amount")
                    if data.get("eligible") and amount:
                        question = (
                            f"按规则可退 ¥{float(amount):.2f}，是否确认提交退款申请？"
                        )
                    else:
                        question = "按规则这笔暂时不能直接退，是否帮您把情况提交人工确认？"
                    steps.append(
                        {
                            "kind": "ask",
                            "question": question,
                            "args": {
                                "slots": ["confirm"],
                                "missing": ["confirm"],
                                "answer_type": "enum",
                            },
                        }
                    )
                    plan["steps"] = steps
            elif tool == "list_orders" and isinstance(result.data, list) and result.data:
                # 候选订单必须先让顾客确认（哪怕只有一笔），确认前不查详情/报价。
                remaining = steps[index + 1 :]
                if not any(step.get("kind") == "ask" for step in remaining):
                    steps.append(_candidate_ask_step(result.data))
                    plan["steps"] = steps
            _audit(
                state,
                db,
                "tool_result",
                task_id=task.id if task is not None else None,
                after="ok",
                summary=f"{tool} 执行成功",
                payload={"tool": tool, "ok": True, "data": result.data},
            )
        else:
            error_data = result.error
            state["tool_result"] = {
                "tool": tool,
                "ok": False,
                "error": {
                    "code": error_data.code if error_data else "tool_error",
                    "message": error_data.message if error_data else "",
                },
            }
            _audit(
                state,
                db,
                "tool_result",
                task_id=task.id if task is not None else None,
                after="error",
                summary=error_data.message if error_data else "",
                payload={
                    "tool": tool,
                    "ok": False,
                    "error": {
                        "code": error_data.code if error_data else "tool_error",
                        "message": error_data.message if error_data else "",
                    },
                },
            )
    state["observations"] = list(state.get("observations") or []) + [
        dict(state["tool_result"])
    ]
    return state


def reflect_node(state: LoopState, db: Session) -> LoopState:
    del db
    if state.get("handoff"):
        return state
    if state.get("replan"):
        return state

    result = state.get("tool_result") or {}
    if result.get("kind") in ("ask", "answer"):
        steps = (state.get("plan") or {}).get("steps") or []
        index = int(state.get("step_index") or 0)
        state["plan_done"] = index >= len(steps)
        state["replan"] = False
        return state
    if result.get("kind") == "handoff":
        state["handoff"] = True
        state["handoff_reason"] = (
            state.get("handoff_reason") or result.get("reason") or "handoff"
        )
        return state

    if result.get("ok") is False:
        # reflect_count 只作审计；终止性由「每步重试 + replan 上限」保证。
        state["reflect_count"] = int(state.get("reflect_count") or 0) + 1
        index = max(0, int(state.get("step_index") or 0) - 1)
        counts = dict(state.get("retry_counts") or {})
        key = str(index)
        used = int(counts.get(key) or 0)
        if used < MAX_RETRIES_PER_STEP:
            counts[key] = used + 1
            state["retry_counts"] = counts
            retried = list(state.get("retried_steps") or [])
            retried.append(index)
            state["retried_steps"] = retried  # 旧列表保留作审计
            state["step_index"] = index
            state["plan_done"] = False
            state["replan"] = False
            return state
        if int(state.get("replan_count") or 0) < MAX_REPLANS:
            state["replan_count"] = int(state.get("replan_count") or 0) + 1
            state["replan"] = True
            state["retry_counts"] = {}
            return state
        state["handoff"] = True
        state["handoff_reason"] = "tool_failed"
        return state

    steps = (state.get("plan") or {}).get("steps") or []
    index = int(state.get("step_index") or 0)
    state["plan_done"] = index >= len(steps)
    state["replan"] = False
    return state


# --- 5.4 verify ---


def verify_node(state: LoopState, db: Session) -> LoopState:
    _refresh(state, db)
    plan = state.get("plan") or {}
    steps = plan.get("steps") or []
    problems: list[str] = []

    facts = _fact_map(state)
    for claim in plan.get("claims") or []:
        if not isinstance(claim, dict):
            continue
        fact = facts.get(claim.get("key"))
        if fact is None or str(fact.get("value")) != str(claim.get("value")):
            problems.append(f"fact_unsupported:{claim.get('key')}")

    tools_used = {step.get("tool") for step in steps if step.get("tool")}
    if "quote_refund" in tools_used and "refund.refundable_amount" not in facts:
        problems.append("fact_missing:refund.refundable_amount")
    if "get_order" in tools_used and "order.order_no" not in facts:
        problems.append("fact_missing:order.order_no")
    if state.get("fast_path") and not any(
        key.startswith("doc:") for key in facts
    ):
        # 快路径没有命中文档：核对不通过，回到 planner 走慢路径。
        problems.append("fact_missing:doc_match")

    sop_id = plan.get("sop")
    sop = get_sop(sop_id) if sop_id else None
    if sop_id and sop is None:
        problems.append("process_unknown_sop")
    if sop is not None:
        for step in steps:
            if step.get("kind") in ("read", "write") and step.get("tool") not in sop.tools:
                problems.append(f"process_tool_not_allowed:{step.get('tool')}")

    for task_id in state.get("touched_task_ids") or []:
        task = _task(db, int(task_id))
        if task is None:
            continue
        answered = int(task_id) in set(state.get("answered_task_ids") or [])
        if not (
            task.pending_question
            or task.status in ("done", "closed", "waiting")
            or answered
        ):
            problems.append(f"process_task_unresolved:{task_id}")

    if not (plan.get("reply_goal") or state.get("turn", {}).get("reply_goal")):
        problems.append("alignment_no_reply_goal")
    previous = state.get("previous_pending") or {}
    for step in steps:
        if (
            step.get("kind") == "ask"
            and previous.get("question")
            and step.get("question") == previous.get("question")
        ):
            problems.append("alignment_repeated_question")

    state["verify_result"] = {"ok": not problems, "problems": problems}
    _audit(
        state,
        db,
        "verify",
        task_id=state.get("task_id"),
        after="passed" if not problems else "failed",
        summary="；".join(problems)[:500],
        payload={"problems": problems},
    )
    if problems:
        state["verify_passed"] = False
        if int(state.get("verify_bounces") or 0) < MAX_VERIFY_BOUNCES:
            state["verify_bounces"] = int(state.get("verify_bounces") or 0) + 1
            state["replan"] = True
            state["verify_failed"] = True
        else:
            state["handoff"] = True
            state["handoff_reason"] = "verify_failed"
        return state
    state["verify_passed"] = True
    return state


# --- 5.5 respond / output_guard ---


def _fact_lines(state: LoopState) -> str:
    lines = []
    for key, fact in _fact_map(state).items():
        value = fact.get("value")
        if value in (None, "", [], {}):
            continue
        lines.append(f"- {key}：{value}")
    return "\n".join(lines) or "（暂无事实）"


def _doc_chunks(state: LoopState) -> list[dict]:
    chunks = []
    for key, fact in _fact_map(state).items():
        if key.startswith("doc:"):
            chunks.append(
                {
                    "title": fact.get("key"),
                    "text": fact.get("value"),
                    "source": fact.get("source_ref"),
                }
            )
    return chunks


def _minimal_reply(state: LoopState, *, prefer_question: bool = True) -> str:
    plan = state.get("plan") or {}
    if prefer_question:
        for step in plan.get("steps") or []:
            if step.get("kind") == "ask" and step.get("question"):
                return str(step["question"])
    order_no = _fact_value(state, "order.order_no")
    refundable = _fact_value(state, "refund.refundable_amount")
    ticket_no = _fact_value(state, "ticket.ticket_no")
    status = _fact_value(state, "ticket.status")
    if order_no and refundable is not None:
        return f"订单 {order_no}，按规则可退 ¥{refundable}。"
    if ticket_no:
        return f"申请编号 {ticket_no}，当前状态：{STATUS_LABELS.get(status, status or '处理中')}。"
    if order_no:
        status_label = STATUS_LABELS.get(
            _fact_value(state, "order.status"),
            _fact_value(state, "order.status") or "已查到",
        )
        return f"订单 {order_no}，当前状态：{status_label}。"
    chunks = _doc_chunks(state)
    if chunks:
        return str(chunks[0]["text"])[:200]
    return persona.clarify_generic()


def _audit_reply(state: LoopState, db: Session) -> None:
    _audit(
        state,
        db,
        "respond",
        task_id=state.get("task_id"),
        after=str(state.get("reply_mode") or ""),
        summary=str(state.get("reply") or "")[:200],
        payload={"reply": state.get("reply") or ""},
    )


def _asks_for_known_info(
    state: LoopState, db: Session, reply: str
) -> bool:
    task = _target_task(state, db)
    slots = task.slots or {} if task is not None else {}
    has_order = bool(
        _fact_value(state, "order.order_no")
        or _fact_value(state, "order.candidates")
        or slots.get("order_no")
    )
    has_phone = bool(slots.get("phone") or _fact_value(state, "customer.phone"))
    request_markers = ("发我", "提供", "告诉我", "报一下", "是多少")
    asks_order = "订单" in reply and any(
        marker in reply for marker in request_markers
    )
    asks_phone = "手机号" in reply and any(
        marker in reply for marker in request_markers
    )
    return (asks_order and has_order) or (asks_phone and has_phone)


def _known_info_reply(state: LoopState) -> str:
    candidates = _fact_value(state, "order.candidates")
    if isinstance(candidates, list) and candidates:
        item = candidates[0] if isinstance(candidates[0], dict) else {}
        product = item.get("product") or {}
        name = product.get("name") or "这笔订单"
        return (
            f"用您的手机号查到订单 {item.get('order_no')}（{name}），"
            "您是要退这一笔吗？"
        )
    order_no = _fact_value(state, "order.order_no")
    if order_no:
        return f"订单 {order_no} 这边已经查到了，您继续说就行。"
    return _minimal_reply(state, prefer_question=False)


def respond_node(state: LoopState, db: Session, complete: Complete) -> LoopState:
    if state.get("safety_action") in ("block", "clarify") and state.get("reply"):
        state["reply_mode"] = "template"
        _audit_reply(state, db)
        return state

    plan = state.get("plan") or {}
    ask_step = next(
        (step for step in plan.get("steps") or [] if step.get("kind") == "ask"), None
    )
    if ask_step and ask_step.get("question"):
        state["reply"] = str(ask_step["question"])
        state["reply_mode"] = "template"
        state["reply_meta"] = {"source": "planner_ask"}
        _audit_reply(state, db)
        return state

    chunks = _doc_chunks(state)
    if state.get("fast_path") and chunks:
        try:
            text = complete(
                db,
                [
                    {"role": "system", "content": RESPOND_SYSTEM},
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "message": state["message"],
                                "reply_goal": plan.get("reply_goal"),
                                "documents": chunks,
                                "observations": (state.get("observations") or [])[-2:],
                            },
                            ensure_ascii=False,
                        ),
                    },
                ],
            )
            if text.strip():
                state["reply"] = text.strip()
                if _asks_for_known_info(state, db, state["reply"]):
                    state["reply"] = _known_info_reply(state)
                    state["reply_meta"] = {"source": "guardrail_known_info"}
                else:
                    state["reply_meta"] = {"source": "documents"}
                state["reply_mode"] = "model"
                _audit_reply(state, db)
                return state
        except Exception:  # noqa: BLE001 - 模型不可用时按文档片段兜底
            pass
        state["reply"] = _minimal_reply(state)
        state["reply_mode"] = "deterministic"
        state["reply_meta"] = {"source": "documents"}
        _audit_reply(state, db)
        return state

    try:
        text = complete(
            db,
            [
                {"role": "system", "content": RESPOND_SYSTEM},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "message": state["message"],
                            "reply_goal": plan.get("reply_goal"),
                            "turn_kind": plan.get("turn_kind"),
                            "facts": _fact_lines(state),
                            "tasks": state.get("tasks") or [],
                            "documents": chunks,
                            "observations": (state.get("observations") or [])[-3:],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        )
        if text.strip():
            state["reply"] = text.strip()
            if _asks_for_known_info(state, db, state["reply"]):
                state["reply"] = _known_info_reply(state)
                state["reply_meta"] = {"source": "guardrail_known_info"}
            else:
                state["reply_meta"] = {"source": "facts"}
            state["reply_mode"] = "model"
            _audit_reply(state, db)
            return state
    except Exception:  # noqa: BLE001 - 模型不可用时最小事实陈述
        pass
    state["reply"] = _minimal_reply(state)
    state["reply_mode"] = "deterministic"
    state["reply_meta"] = {"source": "facts"}
    _audit_reply(state, db)
    return state


def _guard_facts(state: LoopState) -> dict:
    facts = _fact_map(state)
    order_nos = [
        fact.get("value")
        for fact in state.get("facts") or []
        if fact.get("key") == "order.order_no" and fact.get("value")
    ]
    candidates = facts.get("order.candidates", {}).get("value") or []
    if isinstance(candidates, list):
        for item in candidates:
            if isinstance(item, dict) and item.get("order_no"):
                order_nos.append(item["order_no"])
    products = []
    if facts.get("product.id") is not None:
        products.append({"id": facts["product.id"].get("value")})
    if isinstance(candidates, list):
        for item in candidates:
            product = item.get("product") if isinstance(item, dict) else None
            if isinstance(product, dict) and product.get("id") is not None:
                products.append({"id": product["id"]})
    documents = [
        {"source": fact.get("source_ref"), "text": fact.get("value")}
        for key, fact in facts.items()
        if key.startswith("doc:")
    ]
    return {
        "order_no": facts.get("order.order_no", {}).get("value"),
        "order_nos": order_nos,
        "paid_amount": facts.get("order.paid_amount", {}).get("value"),
        "travel_time": facts.get("order.travel_time", {}).get("value"),
        "refundable_amount": facts.get("refund.refundable_amount", {}).get("value"),
        "fee_amount": facts.get("refund.fee_amount", {}).get("value"),
        "ticket_no": facts.get("ticket.ticket_no", {}).get("value"),
        "products": products,
        "documents": documents,
    }


def _guard_ledger(state: LoopState, db: Session) -> tuple[dict, list[str]]:
    task = _target_task(state, db)
    ledger = dict(task.commitment_ledger or {}) if task is not None else {}
    if task is not None:
        pending = conversation_state.pending_for(task)
        plan = state.get("plan") or {}
        asked_now = next(
            (
                step.get("question")
                for step in plan.get("steps") or []
                if step.get("kind") == "ask"
            ),
            None,
        )
        if asked_now and pending.get("question") == asked_now:
            # 本轮刚写下的问题不是复读，guard 只拦历史待答问题。
            pending = {}
        ledger["pending_question"] = pending
    recent = [
        item.get("content", "")
        for item in (state.get("history") or [])
        if item.get("role") == "bot"
    ]
    return ledger, recent[-3:]


def _validate(
    state: LoopState, db: Session, text: str, *, allow_repeat: bool = False
):
    ledger, recent = _guard_ledger(state, db)
    user_lines = [
        item.get("content", "")
        for item in (state.get("history") or [])
        if item.get("role") == "user"
    ]
    user_lines.append(state["message"])
    return guard.validate_reply(
        text,
        _guard_facts(state),
        ledger=ledger,
        recent_bot_lines=recent,
        customer_message="\n".join(user_lines[-10:]),
        allow_repeat=allow_repeat,
    )


def _rewrite_reply(
    state: LoopState,
    db: Session,
    complete: Complete,
    hard: list[str],
    *,
    attempt: int = 1,
) -> str:
    instruction = "只修列出的问题，不新增任何事实；保持简短，先回应顾客这句话。"
    if attempt > 1:
        instruction += "上一稿仍未通过，禁止新增任何事实、数字、订单号或政策原文。"
    try:
        text = complete(
            db,
            [
                {"role": "system", "content": GUARD_REWRITE_SYSTEM},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "draft": state.get("reply") or "",
                            "problems": hard,
                            "facts": _fact_lines(state),
                            "reply_goal": (state.get("plan") or {}).get(
                                "reply_goal"
                            ),
                            "instruction": instruction,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        )
        return text.strip()
    except Exception:  # noqa: BLE001 - 重写失败改用最小事实陈述
        return ""


def _audit_guard(
    state: LoopState, db: Session, status: str, hard: list[str] | None = None
) -> None:
    _audit(
        state,
        db,
        "output_guard",
        task_id=state.get("task_id"),
        after=status,
        summary="；".join(hard or [])[:500],
        payload={"hard": list(hard or [])},
    )


def output_guard_node(state: LoopState, db: Session, complete: Complete) -> LoopState:
    if state.get("safety_action") in ("block", "clarify") and state.get("reply"):
        state["reply_meta"] = {
            **(state.get("reply_meta") or {}),
            "guard": "safety_block_passthrough",
        }
        _audit_guard(state, db, "safety_block_passthrough")
        return state

    reply = state.get("reply") or ""
    result = _validate(state, db, reply)
    if result.ok:
        state["reply_meta"] = {
            **(state.get("reply_meta") or {}),
            "guard": "ok",
            "soft": result.soft,
        }
        _audit_guard(state, db, "ok", result.soft)
        return state

    previous: list[str] = []
    while int(state.get("guard_rewrites") or 0) < MAX_GUARD_REWRITES:
        state["guard_rewrites"] = int(state.get("guard_rewrites") or 0) + 1
        problems = list(dict.fromkeys(previous + result.hard))
        rewritten = _rewrite_reply(
            state, db, complete, problems, attempt=state["guard_rewrites"]
        )
        if not rewritten:
            _audit_guard(state, db, "rewrite_failed", problems)
            break
        state["reply"] = rewritten
        result = _validate(state, db, rewritten)
        if result.ok:
            state["reply_meta"] = {
                **(state.get("reply_meta") or {}),
                "guard": "rewritten",
                "hard": problems,
                "soft": result.soft,
            }
            _audit_guard(state, db, "rewritten", problems)
            return state
        previous = problems

    minimal = _minimal_reply(state, prefer_question=False)
    # 最小事实陈述允许复述事实，否则一旦重复就只剩转人工。
    again = _validate(state, db, minimal, allow_repeat=True)
    if again.ok:
        state["reply"] = minimal
        state["reply_meta"] = {
            **(state.get("reply_meta") or {}),
            "guard": "minimal",
            "hard": result.hard,
        }
        _audit_guard(state, db, "minimal", result.hard)
        return state

    state["handoff"] = True
    state["handoff_reason"] = "output_guard_failed"
    state["reply_meta"] = {
        **(state.get("reply_meta") or {}),
        "guard": "handoff",
        "hard": result.hard,
    }
    _audit_guard(state, db, "handoff", result.hard)
    return state


# --- 5.6 handoff ---


def _handoff_reply(state: LoopState, db: Session) -> str:
    reason = state.get("handoff_reason") or ""
    if reason == "human_request_repeat":
        return persona.handoff_repeated()
    if reason.startswith("screening"):
        return persona.handoff_screening(_has_order(state, db))
    plan = state.get("plan") or {}
    if plan.get("sop") == "complaint" or plan.get("turn_kind") == "complaint":
        return persona.handoff_complaint(_has_order(state, db))
    return persona.handoff_pending()


def handoff_node(state: LoopState, db: Session) -> LoopState:
    from ..toolbox import handoff as handoff_tool

    task = _target_task(state, db)
    reason = state.get("handoff_reason") or "handoff"
    result = handoff_tool(db, task, reason=reason)
    state["handoff"] = True
    state["handoff_reason"] = reason
    state["handoff_card"] = result.data if result.ok else {}
    if not state.get("reply"):
        state["reply"] = _handoff_reply(state, db)
        state["reply_mode"] = "template"
    _audit(
        state,
        db,
        "handoff",
        task_id=task.id if task is not None else None,
        after=reason,
        summary=str((state.get("handoff_card") or {}).get("summary") or ""),
        payload={"reason": reason, "card": state.get("handoff_card") or {}},
    )
    return state


# --- 图路由 ---


def safety_route(state: LoopState) -> str:
    if state.get("safety_action") in ("block", "clarify"):
        return "respond"
    if state.get("safety_action") == "handoff" or state.get("handoff"):
        return "handoff"
    return "route"


def route_route(state: LoopState) -> str:
    return "act" if state.get("fast_path") else "planner"


def planner_route(state: LoopState) -> str:
    return "handoff" if state.get("handoff") else "act"


def act_route(state: LoopState) -> str:
    return "verify" if state.get("fast_path") else "reflect"


def reflect_route(state: LoopState) -> str:
    if state.get("handoff"):
        return "handoff"
    if state.get("replan"):
        return "planner"
    if state.get("plan_done"):
        return "verify"
    return "act"


def verify_route(state: LoopState) -> str:
    if state.get("handoff"):
        return "handoff"
    if state.get("verify_passed"):
        return "respond"
    return "reflect"


def output_guard_route(state: LoopState) -> str:
    return "handoff" if state.get("handoff") else "end"
