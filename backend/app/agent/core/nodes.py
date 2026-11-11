"""新主链节点：safety / route / think / act / verify / respond / handoff。

职责边界（设计 03）：
- think 是唯一语义裁决者，只产出 plan / ask_intent / reply_intent / handoff；
- act 只执行工具、写事实本，不生成话术；
- verify 是纯代码事实核对，不调模型、不读对话；
- respond 只把 material_pack / ask_intent 组织成话，不读事实本；
- handoff 只打包任务本、事实本与卡点。
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime

from sqlalchemy.orm import Session

from ...config import settings
from ...models import ChatSession, ConversationTask, Order, Ticket, User
from ...services import conversation_state as cs
from .. import screening
from ..toolbox import ORDER_ANOMALY_CODES, call_tool, is_read_tool
from . import contracts, prompts
from .llm_config import NodeDisabled
from .sops import (
    ORDER_QUERY_STATUS_ENTRY_KEYS,
    SOPS,
    display_fields_prompt,
    get_sop,
    sop_for_tool,
    status_fields_for,
)
from .state import AgentState, THINK_ACTIONS

# 一轮内工具调用与 verify 打回上限（设计 03）。
MAX_ACT_CALLS = 5
MAX_VERIFY_BOUNCES = 2

# 订单号形状（进程内校验用）：字母数字与连字符，2-50 位。
ORDER_NO_RE = re.compile(r"[A-Za-z0-9-]{2,50}")
# 退款办理的确定性门禁：只认明确表达，模糊肯定（行/可以/嗯）不写确认。
APPLY_CONFIRM_WORDS = (
    "确认退款",
    "确认申请",
    "确认办理",
    "确认退",
    "确认要退",
    "同意退款",
    "同意申请",
    "同意退",
    "确定退款",
    "确定退",
    "申请退款",
    "办理退款",
    "退吧",
)
CANCEL_EXPLICIT_WORDS = (
    "取消退款",
    "确认撤回",
    "确认取消",
    "撤回申请",
    "取消申请",
    "取消这笔退款",
)
CANCEL_CONFIRM_ANSWER_WORDS = ("确认", "是的", "撤回", "取消")
# 换票引导：顾客选择（只作上下文，不作为退款前置）。
CHANGE_CHOICES = (
    "buy_new_first",
    "refund_first",
    "refund_only",
    "buy_only",
    "none",
)
# 售前槽位：同行人 → 产品适合人群；偏好 → 标签。
PRESALE_SLOT_KEYS = ("city", "people", "date", "companions", "budget", "preferences")
COMPANION_TO_SUITABLE = {
    "带娃": "亲子",
    "孩子": "亲子",
    "亲子": "亲子",
    "老人": "老人",
    "长辈": "老人",
    "情侣": "情侣",
    "朋友": "朋友",
}
# 候选确认的确定性门禁：先看否定，再看肯定；判断对象只有本轮顾客消息。
CANDIDATE_NEGATIVE_WORDS = (
    "都不是",
    "不是这个",
    "不是",
    "不对",
    "不要",
    "不好",
    "换一个",
    "换一批",
    "没有",
    "不记得",
    "取消",
)
CANDIDATE_POSITIVE_WORDS = (
    "对",
    "是",
    "嗯",
    "好",
    "就这个",
    "就它",
    "就要",
    "没错",
    "确认",
    "第一",
    "第二",
    "第三",
    "第一个",
    "第二个",
    "第三个",
)


# --- 公共小工具 ---


def _audit(db: Session, state: AgentState, event_type: str, **kwargs) -> None:
    cs.record_event(
        db,
        session_id=state["session_id"],
        task_id=kwargs.pop("task_id", None) or state.get("task_id"),
        type=event_type,
        **kwargs,
    )


def _messages(system: str, payload: dict) -> list[dict]:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def _load(db: Session, state: AgentState) -> cs.ConversationState:
    return cs.load_state(db, state["session_id"])


def _serialized_facts(loaded: cs.ConversationState) -> list[dict]:
    return [
        {
            "key": fact.key,
            "value": fact.value,
            "source_type": fact.source_type,
            "source_ref": fact.source_ref,
        }
        for fact in loaded.facts
    ]


def _fact_map(loaded: cs.ConversationState) -> dict:
    return {fact.key: fact.value for fact in loaded.facts}


def _task_by_id(db: Session, task_id: int | None) -> ConversationTask | None:
    return db.get(ConversationTask, task_id) if task_id else None


def _select_task(state: AgentState, loaded: cs.ConversationState) -> ConversationTask | None:
    """选中本轮要推进的任务：已选任务 → 带待答问题 → 最近的 active。"""
    current = state.get("task_id")
    if current:
        task = next((item for item in loaded.tasks if item.id == current), None)
        if task is not None:
            return task
    open_tasks = loaded.open_tasks()
    with_pending = [task for task in open_tasks if cs.pending_for(task)]
    if with_pending:
        return with_pending[-1]
    active = [task for task in open_tasks if task.status == "active"]
    if active:
        return active[-1]
    return open_tasks[-1] if open_tasks else None


def _recent_turns(state: AgentState, limit: int = 10) -> list[dict]:
    rows = state.get("history") or []
    return [
        {"role": str(row.get("role") or ""), "content": str(row.get("content") or "")}
        for row in rows[-limit:]
    ]


def _quote_in_dialogue(state: AgentState, quote: str) -> bool:
    """slot quote 必须出现在顾客原话或最近对话里。"""
    quote = (quote or "").strip()
    if not quote:
        return False
    if quote in str(state.get("message") or ""):
        return True
    return any(
        quote in str(row.get("content") or "")
        for row in (state.get("history") or [])[-8:]
    )


def _digits(value: object) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def _value_in_quote(value: object, quote: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if text in quote:
        return True
    digits = _digits(text)
    return bool(digits) and digits in _digits(quote)


def _candidates(facts: dict) -> list[dict]:
    data = facts.get("order.candidates")
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _is_candidate_value(facts: dict, value: object) -> bool:
    text = str(value or "").strip()
    return any(str(item.get("order_no")) == text for item in _candidates(facts))


def _session_state(state: AgentState, task: ConversationTask | None) -> dict:
    data = dict(state.get("session_state") or {})
    if task is not None:
        data["task_id"] = task.id
        data["mode"] = task.stage
    elif state.get("mode"):
        data["mode"] = state["mode"]
    return data


def _result(
    state: AgentState,
    task: ConversationTask | None,
    **updates,
) -> AgentState:
    merged: AgentState = {
        **state,
        "task_id": task.id if task is not None else state.get("task_id"),
        "active_task_id": task.id if task is not None else state.get("active_task_id"),
        "session_state": _session_state(state, task),
        "mode": task.stage if task is not None else state.get("mode"),
        "handoff": False,
    }
    merged.update(updates)
    if merged["handoff"]:
        merged["mode"] = merged.get("mode") or "handoff"
    return merged


def _think_handoff(
    state: AgentState,
    db: Session,
    task: ConversationTask | None,
    reason: str,
    detail: str = "",
) -> AgentState:
    if task is not None and task.status in cs.OPEN_TASK_STATUSES:
        cs.finish_task(db, task, status="closed", reason=reason)
    _audit(
        db,
        state,
        "think_decision",
        task_id=task.id if task is not None else None,
        payload={
            "action": "handoff",
            "reason": reason,
            "detail": detail,
            "validated": False,
        },
    )
    return _result(
        state,
        task,
        think_decision="handoff",
        handoff=True,
        handoff_reason=reason,
        reply_mode="handoff",
    )


# --- safety ---


def safety_node(state: AgentState, db: Session, complete) -> AgentState:
    """词表优先，语义补漏；只判 prohibited。"""
    message = str(state.get("message") or "")
    session_id = state["session_id"]
    hits = screening.wordlist_screen(message)
    if hits:
        hit = hits[0]
        screening.record_event(
            db,
            session_id,
            category=hit["category"],
            source="wordlist",
            action=screening.ACTION_BLOCKED,
            pattern_id=hit["pattern_id"],
            message=message,
        )
        assessment = {
            "safety_category": "prohibited",
            "safety_confidence": None,
            "reason": "",
            "source": "wordlist",
            "pattern_id": hit["pattern_id"],
        }
        return _result(
            state,
            _task_by_id(db, state.get("task_id")),
            safety_action="block",
            safety_assessment=assessment,
            safety={"action": "block", "category": hit["category"], **assessment},
        )

    payload = {
        "message": message,
        "recent_turns": _recent_turns(state, limit=4),
    }
    safety_prompt, _ = prompts.get_system_prompt(db, "safety")
    attempt_errors: list[str] = []
    decision = None
    for _attempt in (1, 2):
        try:
            text = complete(db, _messages(safety_prompt, payload))
            decision = contracts.parse_safety(text)
            if decision is not None:
                break
            attempt_errors.append("invalid_output")
        except NodeDisabled:
            screening.record_event(
                db,
                session_id,
                category="",
                source="model",
                action=screening.ACTION_SEMANTIC_DISABLED,
                message=message,
            )
            return _result(
                state,
                None,
                safety_action="pass",
                safety_assessment={},
                safety={"action": "pass", "source": "disabled"},
            )
        except Exception as exc:  # noqa: BLE001 - 统一重试一次后再降级
            attempt_errors.append(type(exc).__name__)
            decision = None
    if decision is None:
        # 仅两次都失败才写 unavailable 审计；重试成功不写（含尝试次数与错误类型）。
        error_type = attempt_errors[-1] if attempt_errors else "unknown"
        screening.record_event(
            db,
            session_id,
            category=error_type[:30],
            source="model",
            action=screening.ACTION_SEMANTIC_UNAVAILABLE,
            message=message,
        )
        _audit(
            db,
            state,
            "screening",
            payload={
                "action": screening.ACTION_SEMANTIC_UNAVAILABLE,
                "source": "model",
                "attempts": len(attempt_errors),
                "error_type": error_type,
            },
        )
        return _result(
            state,
            _task_by_id(db, state.get("task_id")),
            safety_action="error",
            safety_assessment={},
            safety={"action": "error", "source": "model"},
            handoff=True,
            handoff_reason=prompts.REASON_SEMANTIC_UNAVAILABLE,
        )

    assessment = {
        "safety_category": decision.category,
        "safety_confidence": decision.confidence,
        "reason": decision.reason,
        "source": "model",
    }
    if decision.category == "prohibited" and decision.confidence >= contracts.SAFETY_BLOCK_THRESHOLD:
        screening.record_event(
            db,
            session_id,
            category="prohibited",
            source="model",
            action=screening.ACTION_BLOCKED,
            confidence=decision.confidence,
            message=message,
        )
        return _result(
            state,
            _task_by_id(db, state.get("task_id")),
            safety_action="block",
            safety_assessment=assessment,
            safety={"action": "block", **assessment},
        )
    return _result(
        state,
        _task_by_id(db, state.get("task_id")),
        safety_action="pass",
        safety_assessment=assessment,
        safety={"action": "pass", **assessment},
    )


# --- route ---


def route_node(state: AgentState, db: Session, complete) -> AgentState:
    """按能力分流；本阶段一律输出 slow，模型判 fast 只记强制降级审计。"""
    session_id = state["session_id"]
    loaded = _load(db, state)
    open_tasks = [
        {
            "sop": task.sop,
            "status": task.status,
            "pending_question": cs.pending_for(task) or None,
        }
        for task in loaded.open_tasks()
    ]
    payload = {
        "message": str(state.get("message") or ""),
        "recent_turns": _recent_turns(state, limit=8),
        "open_tasks": open_tasks,
    }
    model_route: str | None = None
    confidence: float | None = None
    reason = ""
    risk_flags: list[str] = []
    doc_query = ""
    route_prompt, _ = prompts.get_system_prompt(db, "route")
    try:
        text = complete(db, _messages(route_prompt, payload))
        decision = contracts.parse_route(text)
        if decision is not None:
            model_route = decision.route
            confidence = decision.confidence
            reason = decision.reason
            risk_flags = decision.risk_flags
            doc_query = decision.doc_query
        else:
            reason = "invalid_output"
    except NodeDisabled:
        reason = "route_disabled"
    except Exception as exc:  # noqa: BLE001 - 快路径是可选优化，失败按 slow
        reason = f"route_error:{type(exc).__name__}"

    # 本阶段 fast 不接线：模型给 fast 也强制按 slow，只记审计供后续接入准备。
    forced_slow = model_route == "fast"
    assessment = {
        "confidence": confidence,
        "reason": reason,
        "risk_flags": risk_flags,
        "doc_query": doc_query,
        "forced_slow": forced_slow,
    }
    cs.record_event(
        db,
        session_id=session_id,
        task_id=state.get("task_id"),
        type="route_decision",
        summary=f"route=slow（模型：{model_route or 'unavailable'}）",
        payload={
            "route": "slow",
            "confidence": confidence,
            "reason": reason,
            "risk_flags": risk_flags,
            "doc_query": doc_query,
            "forced_slow": forced_slow,
        },
    )
    return _result(
        state, _task_by_id(db, state.get("task_id")), route="slow", route_assessment=assessment
    )


# --- think ---


def _resolve_tool_args(
    tool: str,
    raw_args: object,
    task: ConversationTask | None,
    facts: dict,
    message: str = "",
) -> dict:
    """把模型参数与任务槽位 / 事实本合并成工具参数；缺必填参数返回空。"""
    args = (
        {
            str(key): value
            for key, value in (raw_args or {}).items()
            if isinstance(key, str) and value not in (None, "")
        }
        if isinstance(raw_args, dict)
        else {}
    )
    slots = dict(task.slots or {}) if task is not None else {}
    fact_order_no = str(facts.get("order.order_no") or "").strip()
    order_no = str(
        args.get("order_no") or slots.get("order_no") or fact_order_no or ""
    ).strip()
    if tool == "get_order":
        if not order_no:
            return {}
        resolved = {"order_no": order_no}
        phone = args.get("phone")
        if phone:
            resolved["phone"] = str(phone)
        return resolved
    if tool == "list_orders":
        phone = args.get("phone") or slots.get("phone")
        if not phone:
            return {}
        return {"phone": str(phone)}
    if tool == "get_product":
        product_id = args.get("product_id") or facts.get("order.product_id")
        if product_id in (None, ""):
            return {}
        try:
            return {"product_id": int(product_id)}
        except (TypeError, ValueError):
            return {}
    if tool == "check_availability":
        product_id = (
            args.get("product_id")
            or facts.get("order.product_id")
            or slots.get("product_id")
        )
        date = args.get("date") or args.get("target_date")
        if product_id in (None, "") or date in (None, ""):
            return {}
        try:
            resolved_product_id = int(product_id)
        except (TypeError, ValueError):
            return {}
        return {"product_id": resolved_product_id, "date": str(date).strip()}
    if tool in (
        "quote_refund",
        "get_ticket_status",
        "create_refund_ticket",
        "cancel_refund_ticket",
    ):
        if not order_no:
            return {}
        resolved = {"order_no": order_no}
        if tool == "get_ticket_status" and args.get("ticket_no"):
            resolved["ticket_no"] = str(args["ticket_no"])
        if tool == "create_refund_ticket":
            confirmation = dict(getattr(task, "confirmation", None) or {})
            request_text = str(
                args.get("customer_request")
                or confirmation.get("text")
                or message
                or ""
            ).strip()
            if not request_text:
                return {}
            resolved["customer_request"] = request_text
            for source_key in ("evidence_notes", "evidence_text"):
                value = args.get(source_key)
                if value not in (None, ""):
                    resolved[source_key] = str(value)
            evidence_items = args.get("evidence_items")
            if isinstance(evidence_items, list) and evidence_items:
                resolved["evidence_items"] = evidence_items
            if not resolved.get("evidence_text"):
                fact_text = str(facts.get("refund.evidence_text") or "").strip()
                if fact_text:
                    resolved["evidence_text"] = fact_text
            if not resolved.get("evidence_items"):
                fact_files = facts.get("refund.evidence_files")
                if isinstance(fact_files, list) and fact_files:
                    resolved["evidence_items"] = fact_files
        if tool == "cancel_refund_ticket":
            ticket_no = args.get("ticket_no") or facts.get(
                "after_sales_ticket.ticket_no"
            ) or facts.get("refund_ticket.ticket_no")
            if ticket_no:
                resolved["ticket_no"] = str(ticket_no)
        return resolved
    if tool == "search_products":
        resolved = {}
        for key in ("city", "category", "max_price", "suitable_for", "tags", "limit"):
            value = args.get(key)
            if value in (None, "") and key == "city":
                value = slots.get("city")
            if value not in (None, ""):
                resolved[key] = value
        return resolved
    if tool == "search_knowledge":
        query = str(args.get("query") or "").strip()
        return {"query": query} if query else {}
    return {}


def _answers_pending(pending: dict, slot: str) -> bool:
    """顾客这轮给的槽位是否答上了 pending_question。"""
    if not pending:
        return False
    if pending.get("slot") == slot:
        return True
    # 候选确认问的是 candidate，顾客确认后落到的是 order_no。
    return pending.get("type") == "confirm_candidate" and slot == "order_no"


def _candidate_reply_kind(state: AgentState, facts: dict) -> str | None:
    """本轮消息对候选的确定性判定：reject / confirm / None。

    只做「肯定选择 / 否定」门禁，不替模型选候选；含否定词一律不确认。
    """
    message = str(state.get("message") or "")
    if any(word in message for word in CANDIDATE_NEGATIVE_WORDS):
        return "reject"
    if message.strip().isdigit():
        return "confirm"
    for item in _candidates(facts):
        order_no = str(item.get("order_no") or "")
        if order_no and order_no in message:
            return "confirm"
    if any(word in message for word in CANDIDATE_POSITIVE_WORDS):
        return "confirm"
    return None


def _candidate_batch(facts: dict, cursor: int, limit: int) -> tuple[list[dict], int]:
    """按总展示上限截取候选批次：cursor 记录已展示到第几笔。"""
    candidates = _candidates(facts)
    start = max(0, int(cursor or 0))
    stop = min(len(candidates), max(0, int(limit)))
    batch = candidates[start:stop] if start < stop else []
    return batch, start + len(batch)


def _value_in_current_message(state: AgentState, value: object) -> bool:
    """取值是否出现在本轮消息里（数字忽略非数字字符）。"""
    message = str(state.get("message") or "")
    text = str(value or "").strip()
    if not text:
        return False
    if text in message:
        return True
    digits = _digits(text)
    return bool(digits) and digits in _digits(message)


def _fact_reuse_quote(state: AgentState, order_no: str) -> str:
    """事实复用的来源引用：优先取历史对话里出现该订单号的原话片段。"""
    for row in reversed((state.get("history") or [])[-20:]):
        content = str(row.get("content") or "")
        if order_no and order_no in content:
            return content[:200]
    return order_no


def _auto_reuse_order_no(
    state: AgentState,
    task: ConversationTask | None,
    facts: dict,
    action: str,
    tool: str,
    raw: dict,
) -> dict | None:
    """跨轮复用：事实本已有订单号时，为需要订单号的工具 / 回复自动补 fact_reuse 槽位。"""
    if task is None:
        return None
    fact_order_no = str(facts.get("order.order_no") or "").strip()
    if not fact_order_no:
        return None
    existing = str((task.slots or {}).get("order_no") or "").strip()
    if existing and existing != fact_order_no:
        # 任务槽位里已有别的订单号：不覆盖，交给 verify 判断。
        return None
    if existing == fact_order_no and cs.slot_evidence_for(task, "order_no").get("quote"):
        return None
    need = False
    if action == "tool" and tool in (
        "get_order",
        "quote_refund",
        "get_ticket_status",
        "create_refund_ticket",
        "cancel_refund_ticket",
    ):
        need = True
    elif action == "reply":
        reply_raw = raw.get("reply_intent")
        if isinstance(reply_raw, dict):
            need = str(reply_raw.get("order_no") or "").strip() == fact_order_no
    if not need:
        return None
    quote = _fact_reuse_quote(state, fact_order_no)
    cs.bind_slot(
        task, slot="order_no", value=fact_order_no, quote=quote, source="fact_reuse"
    )
    return {
        "slot": "order_no",
        "value": fact_order_no,
        "quote": quote,
        "source": "fact_reuse",
    }


def _apply_confirmation_text(state: AgentState, text: str, words: tuple[str, ...]) -> str:
    """确认原话必须出现在本轮顾客消息里，且含明确确认词；不明确返回空。"""
    message = str(state.get("message") or "").strip()
    if not message:
        return ""
    if not any(word in message for word in words):
        return ""
    quoted = str(text or "").strip()
    if quoted and (quoted in message or message in quoted):
        return quoted
    return message


def _cancel_confirmation_text(
    state: AgentState, text: str, pending: dict
) -> str:
    """取消确认：明确取消词直接撤；pending 为 confirm_cancel 时接受「确认/是的」答复。"""
    message = str(state.get("message") or "").strip()
    if not message:
        return ""
    if any(word in message for word in CANCEL_EXPLICIT_WORDS):
        return message[:200]
    if pending.get("type") == "confirm_cancel" and any(
        word in message for word in CANCEL_CONFIRM_ANSWER_WORDS
    ):
        return message[:200]
    return ""


def _as_float(value: object) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item or "").strip()]
    text = str(value or "").strip()
    return [text] if text else []


def _apply_presale_updates(task: ConversationTask | None, updates: dict) -> None:
    """售前任务槽位：city/people/date/companions/budget/preferences 写入 task.slots。"""
    if task is None or task.sop != "presale_recommend":
        return
    slots = dict(task.slots or {})
    before = dict(slots)
    for key in PRESALE_SLOT_KEYS:
        value = updates.get(key)
        if value in (None, "", [], {}):
            continue
        if key == "people":
            number = _as_float(value)
            slots[key] = int(number) if number is not None else str(value).strip()
        elif key == "budget":
            number = _as_float(value)
            slots[key] = number if number is not None else str(value).strip()
        elif key in ("companions", "preferences"):
            slots[key] = value if isinstance(value, str) else "、".join(_as_list(value))
        else:
            slots[key] = str(value).strip()
    if slots != before:
        task.slots = slots


def _apply_change_updates(task: ConversationTask | None, updates: dict) -> None:
    """换票引导：change_target/change_choice 只写退款任务槽位（不建改期任务/工单）。"""
    if task is None or task.sop != "refund_apply":
        return
    slots = dict(task.slots or {})
    before = dict(slots)
    target = str(updates.get("change_target") or "").strip()
    choice = str(updates.get("change_choice") or "").strip()
    if target:
        slots["change_target"] = target[:200]
    if choice in CHANGE_CHOICES:
        slots["change_choice"] = choice
    if slots != before:
        task.slots = slots


def _apply_refund_task_updates(
    db: Session,
    state: AgentState,
    task: ConversationTask | None,
    updates: dict,
    pending: dict,
) -> dict:
    """把 think 给的办理确认/材料字段写入任务本（只写任务本，不写事实本）。"""
    if task is None or task.sop != "refund_apply":
        return pending
    confirmation = updates.get("confirmation")
    if isinstance(confirmation, dict) and confirmation.get("confirmed"):
        text = _apply_confirmation_text(
            state, str(confirmation.get("text") or ""), APPLY_CONFIRM_WORDS
        )
        if text:
            cs.record_confirmation(task, text=text)
            if pending.get("type") == "confirm_apply":
                cs.mark_pending_answered(
                    db, task, slot="apply_confirm", value=True, quote=text
                )
                pending = {}
            cs.touch_task(
                task, stage="submitting", next_step="提交退款申请", status="active"
            )
    cancel_confirmation = updates.get("cancel_confirmation")
    if isinstance(cancel_confirmation, dict) and cancel_confirmation.get("confirmed"):
        text = _cancel_confirmation_text(
            state, str(cancel_confirmation.get("text") or ""), pending
        )
        if text:
            cs.record_cancel_confirmation(task, text=text)
            if pending.get("type") == "confirm_cancel":
                cs.mark_pending_answered(
                    db, task, slot="cancel_confirm", value=True, quote=text
                )
                pending = {}
            cs.touch_task(
                task, stage="cancelling", next_step="撤回退款申请", status="active"
            )
    material_status = str(updates.get("material_status") or "").strip()
    if material_status in cs.MATERIAL_STATUSES:
        cs.set_material_status(task, material_status)
        if material_status == "provided" and pending.get("type") == "ask_material":
            cs.mark_pending_answered(
                db, task, slot="material", value="provided", quote=state.get("message") or ""
            )
            pending = {}
    statement = str(updates.get("customer_statement") or "").strip()
    if statement:
        cs.set_customer_statement(task, statement)
    return pending


def _has_existing_refund_ticket(
    db: Session, task: ConversationTask | None, facts: dict
) -> bool:
    """同订单是否已有退款工单（未关闭）：已有工单时进度/追问不再强制 confirm_apply。"""
    order_no = str(
        (task.slots or {}).get("order_no") if task is not None else ""
    ).strip() or str(facts.get("order.order_no") or "").strip()
    if not order_no:
        return False
    order = db.query(Order).filter(Order.order_no == order_no).first()
    if order is None:
        return False
    return (
        db.query(Ticket)
        .filter(
            Ticket.order_id == order.id,
            Ticket.intent == "refund",
            Ticket.status != "closed",
        )
        .first()
        is not None
    )


def _refund_confirm_hint(facts: dict) -> str:
    """报价后的确认问句提示：金额/手续费/退款去向来自已核事实，不编造。"""
    parts: list[str] = []
    amount = facts.get("refund.refundable_amount")
    fee = facts.get("refund.fee_amount")
    destination = (
        str(facts.get("refund.destination_text") or "").strip()
        or str(facts.get("refund.arrival_text") or "").strip()
    )
    if amount is not None:
        parts.append(f"可退金额 {amount} 元")
    if fee is not None:
        parts.append(f"手续费 {fee} 元")
    if destination:
        parts.append(f"退款去向：{destination}")
    prefix = "，".join(parts)
    if prefix:
        return f"{prefix}，确认帮您提交退款申请吗？"
    return "确认帮您提交退款申请吗？"


def _queue_snapshot(db: Session) -> dict:
    """转人工排队快照（08 §9.1）：等待会话数 / 在线客服数 / 位置 / 预计等待。"""
    waiting_count = (
        db.query(ChatSession)
        .filter(ChatSession.handling_mode == "waiting_human")
        .count()
    )
    online_agents = (
        db.query(User)
        .filter(User.role == "agent", User.status == "online")
        .count()
    )
    average_minutes = max(
        1, int(getattr(settings, "sla_first_response_minutes", 10) or 10)
    )
    data_available = waiting_count > 0 and online_agents > 0
    estimated = (
        math.ceil(waiting_count / max(online_agents, 1)) * average_minutes
        if data_available
        else None
    )
    return {
        "waiting_count": waiting_count,
        "online_agents": online_agents,
        "position": waiting_count,
        "estimated_wait_minutes": estimated,
        "average_handle_minutes": average_minutes,
        "data_available": data_available,
    }


def _merge_plan(old: object, model_plan: dict) -> dict:
    """合并模型给出的计划与本轮已执行进度：模型可修订 steps，已执行 done 保留。"""
    old = old if isinstance(old, dict) else {}
    steps = [str(item) for item in (model_plan.get("steps") or []) if str(item or "").strip()]
    try:
        current = int(model_plan.get("current") or 0)
    except (TypeError, ValueError):
        current = 0
    old_steps = [str(item) for item in (old.get("steps") or []) if str(item or "").strip()]
    done = [str(item) for item in (old.get("done") or []) if str(item or "").strip()]
    if steps != old_steps:
        done = done[:current]
    if not steps and old_steps:
        steps = old_steps
        try:
            current = int(old.get("current") or 0)
        except (TypeError, ValueError):
            current = 0
    return {"steps": steps, "current": max(0, min(current, len(steps))), "done": done}


def _turn_run_prompt(turn_run: dict) -> dict:
    """注入 think 的 turn_run：只放模型需要的理解/计划/观察/完成度。"""
    return {
        "understanding": turn_run.get("understanding"),
        "plan": turn_run.get("plan") or {"steps": [], "current": 0, "done": []},
        "observations": turn_run.get("observations") or [],
        "attempts": turn_run.get("attempts") or 0,
        "ready_to_reply": bool(turn_run.get("ready_to_reply")),
    }


def think_node(state: AgentState, db: Session, complete) -> AgentState:
    session_id = state["session_id"]
    loaded = _load(db, state)
    facts = _fact_map(loaded)
    task = _select_task(state, loaded)
    pending = cs.pending_for(task)
    tasks_payload = [cs.serialize_task(item) for item in loaded.open_tasks()]
    turn_run = contracts.normalize_turn_run(state.get("turn_run"))
    turn_run["attempts"] = max(turn_run["attempts"], int(state.get("act_count") or 0))
    base = _result(
        state,
        task,
        tasks=tasks_payload,
        facts=_serialized_facts(loaded),
        pending_question=pending,
        turn_run=turn_run,
    )
    base["handoff"] = False
    payload = {
        "message": str(state.get("message") or ""),
        "history": _recent_turns(state, limit=20),
        "tasks": tasks_payload,
        "selected_task_id": task.id if task is not None else None,
        "facts": [{"key": key, "value": value} for key, value in facts.items()],
        "pending_question": pending or None,
        "current_date": datetime.utcnow().strftime("%Y-%m-%d"),
        "previous_problems": state.get("problems") or [],
        "skills": [
            {
                "id": sop.id,
                "goal": sop.goal,
                "tools": list(sop.tools),
                "display": display_fields_prompt(sop),
                "status_field_map": {
                    status: list(fields)
                    for status, fields in (sop.status_field_map or {}).items()
                },
                "max_candidates": sop.max_candidates,
            }
            for sop in SOPS.values()
        ],
        "turn_run": _turn_run_prompt(turn_run),
    }
    decision = None
    think_prompt, _ = prompts.get_system_prompt(db, "think")
    for _attempt in range(2):
        try:
            text = complete(
                db,
                _messages(think_prompt, payload),
                response_format={"type": "json_object"},
            )
        except NodeDisabled:
            return _think_handoff(
                base, db, task, prompts.REASON_MODEL_UNAVAILABLE, "think 节点已停用"
            )
        except Exception as exc:  # noqa: BLE001 - think 失败直接转人工
            return _think_handoff(
                base,
                db,
                task,
                prompts.REASON_MODEL_UNAVAILABLE,
                f"think 调用失败：{type(exc).__name__}",
            )
        if contracts.extract_json(text) is None:
            # 只有「抽不出 JSON」才重试；合法 JSON 但语义不合契约直接转人工。
            continue
        decision = contracts.parse_think_decision(text)
        break
    if decision is None:
        return _think_handoff(
            base,
            db,
            task,
            prompts.REASON_INVALID_THINK,
            "think 输出不符合契约（understanding/thought/action/plan）",
        )
    return _apply_think(base, db, decision, task, pending, facts, turn_run)


def _apply_think(
    state: AgentState,
    db: Session,
    raw: dict,
    task: ConversationTask | None,
    pending: dict,
    facts: dict,
    turn_run: dict,
) -> AgentState:
    session_id = state["session_id"]
    action = raw["action"]
    understanding = raw["understanding"]
    thought = raw["thought"]
    model_plan = raw["plan"]
    ready = bool(raw["ready_to_reply"])
    plan_step = raw.get("plan_step") or {}
    tool = str(plan_step.get("tool") or "").strip()
    capabilities = list(understanding.get("capabilities_needed") or [])
    intent = understanding.get("intent")
    missing = list(understanding.get("missing") or [])
    plan = _merge_plan(turn_run.get("plan"), model_plan)
    turn_run["understanding"] = understanding
    turn_run["plan"] = plan
    turn_run["ready_to_reply"] = ready
    unknown_caps = [name for name in capabilities if name not in SOPS]
    if unknown_caps:
        return _think_handoff(
            state,
            db,
            task,
            prompts.REASON_UNSUPPORTED_SOP,
            f"未注册能力：{unknown_caps}",
        )

    def handoff(reason: str, detail: str) -> AgentState:
        audit = {
            "action": "handoff",
            "reason": reason,
            "detail": detail,
            "validated": False,
            "understanding": understanding,
            "thought": thought,
            "plan": plan,
            "observations": turn_run.get("observations") or [],
            "ready_to_reply": ready,
            "turn_run": turn_run,
        }
        _audit(
            db,
            state,
            "think_decision",
            task_id=task.id if task is not None else None,
            payload=audit,
        )
        if task is not None and task.status in cs.OPEN_TASK_STATUSES:
            cs.finish_task(db, task, status="closed", reason=reason)
        return _result(
            state,
            task,
            think_decision="handoff",
            handoff=True,
            handoff_reason=reason,
            reply_mode="handoff",
            understanding=understanding,
            thought=thought,
            plan=plan,
            turn_run=turn_run,
        )

    # 能力门禁：没有能力不得调工具；工具必须属于所选 skill。
    if action == "tool":
        if not capabilities:
            return handoff(
                prompts.REASON_INVALID_THINK,
                "capabilities_needed 为空却要求调工具",
            )
        if intent in ("greeting", "unknown"):
            return handoff(
                prompts.REASON_INVALID_THINK,
                f"意图 {intent} 却要求调工具",
            )
        if not tool or tool not in contracts.capabilities_tools(capabilities):
            return handoff(
                prompts.REASON_INVALID_THINK,
                f"越权工具：{tool!r}（capabilities={capabilities}）",
            )

    # 完成度门禁：ready=true + missing 为空 + 计划完成，缺一不可 reply。
    if action == "reply":
        if not ready:
            return handoff(prompts.REASON_INVALID_THINK, "ready_to_reply=false 却要求回复")
        if missing:
            return handoff(
                prompts.REASON_INVALID_THINK,
                f"missing 未清空却要求回复：{missing}",
            )
        if not contracts.plan_is_complete(plan):
            steps = list(plan.get("steps") or [])
            try:
                current = int(plan.get("current") or 0)
            except (TypeError, ValueError):
                current = 0
            remaining = steps[current:]
            presale_capable = "presale_recommend" in capabilities or (
                task is not None and task.sop == "presale_recommend"
            )
            # 售前只读：模型回复时主动跳过计划里的可选查询（如 check_availability），
            # 按修订计划放行；写流程仍严格执行计划。
            if not (
                presale_capable
                and remaining
                and all(is_read_tool(step) for step in remaining)
            ):
                return handoff(
                    prompts.REASON_INVALID_THINK,
                    f"计划未完成却要求回复：{plan.get('steps')}",
                )
            plan = {**plan, "current": len(steps)}
            turn_run["plan"] = plan

    # 报价后门禁：退款任务已报价、未确认、无工单时，reply 不得代替 confirm_apply 追问。
    forced_confirm_apply = False
    if action == "reply" and task is not None:
        reply_raw = raw.get("reply_intent")
        reply_raw = reply_raw if isinstance(reply_raw, dict) else {}
        confirmation = dict(getattr(task, "confirmation", None) or {})
        if (
            intent == "apply_refund"
            and task.sop == "refund_apply"
            and not confirmation.get("confirmed")
            and not task.ticket_ids
            and not str(facts.get("after_sales_ticket.ticket_no") or "").strip()
            and not _has_existing_refund_ticket(db, task, facts)
            and facts.get("refund.can_refund") is True
            and not reply_raw.get("anomaly")
        ):
            action = "ask"
            tool = ""
            forced_confirm_apply = True
            raw = {
                **raw,
                "action": "ask",
                "ask_intent": {
                    "type": "confirm_apply",
                    "slot": "apply_confirm",
                    "question_hint": _refund_confirm_hint(facts),
                },
                "task_updates": {
                    "stage": "confirming",
                    "next_step": "等待顾客确认退款",
                },
            }

    # 顾客否定当前候选：模型仍要 tool/reply 时由代码改成重列候选，不回详情。
    candidate_kind = (
        _candidate_reply_kind(state, facts)
        if pending.get("type") == "confirm_candidate"
        else None
    )
    rejected_candidate = (
        candidate_kind == "reject"
        and pending.get("type") == "confirm_candidate"
        and pending.get("slot") == "candidate"
    )
    if rejected_candidate and action in ("tool", "reply"):
        action = "ask"
        raw = {
            **raw,
            "action": "ask",
            "ask_intent": {"type": "confirm_candidate", "slot": "candidate"},
        }

    # 候选门禁：list_orders 后尚未确认订单号时，不允许直接 reply/tool 绕过确认；
    # 但顾客本轮明确从候选里选了订单号（即将 get_order）时放行。
    raw_order_no = ""
    for item in raw.get("slots") or []:
        if isinstance(item, dict) and item.get("slot") == "order_no":
            raw_order_no = str(item.get("value") or "").strip()
            break
    candidate_confirmed = (
        candidate_kind == "confirm"
        and raw_order_no
        and _is_candidate_value(facts, raw_order_no)
    )
    if (
        action in ("reply", "tool")
        and _candidates(facts)
        and not str(facts.get("order.order_no") or "").strip()
        and not candidate_confirmed
    ):
        action = "ask"
        raw = {
            **raw,
            "action": "ask",
            "ask_intent": {"type": "confirm_candidate", "slot": "candidate"},
        }

    ask = raw.get("ask_intent") if isinstance(raw.get("ask_intent"), dict) else {}
    ask_type = str(ask.get("type") or "").strip()
    ask_slot = str(ask.get("slot") or "").strip()
    if not ask_slot:
        # 模型偶尔只给 type：按追问类型补默认槽位，避免边界场景直接转人工。
        ask_slot = {
            "ask_need": "intent",
            "ask_identifier": "order_no",
            "confirm_candidate": "candidate",
            "confirm_detail": "order_no",
            "confirm_apply": "apply_confirm",
            "ask_material": "material",
            "confirm_cancel": "cancel_confirm",
        }.get(ask_type, "")
    if ask_type == "confirm_candidate":
        ask_slot = "candidate"
    elif ask_type == "ask_need":
        ask_slot = "intent"
    # 售前追问允许模型用 ask_city/ask_people 等语义类型，统一归到 ask_slot。
    if (
        ask_type.startswith("ask_")
        and ask_type not in cs.PENDING_TYPES
        and ask_slot in ("city", "people", "date", "companions", "budget", "preferences")
    ):
        ask_type = "ask_slot"
    if action == "ask":
        if ask_type not in cs.PENDING_TYPES or ask_slot not in cs.PENDING_SLOTS:
            return handoff(
                prompts.REASON_INVALID_THINK,
                f"非法追问：{ask_type}/{ask_slot}",
            )
        if (
            ask_type != "ask_need"
            and ask_slot != "intent"
            and not capabilities
            and not forced_confirm_apply
        ):
            return handoff(
                prompts.REASON_INVALID_THINK,
                f"追问 {ask_type}/{ask_slot} 缺少所需能力",
            )
    ask_need = action == "ask" and ask_type == "ask_need"

    # verify 打回项里的代码强制规则：不得原样再 reply。
    problem_codes = {
        str(item.get("code"))
        for item in (state.get("problems") or [])
        if isinstance(item, dict)
    }
    if action == "reply" and problem_codes & {
        "order_no_no_customer_source",
        "fact_missing",
    }:
        return handoff(prompts.REASON_INVALID_THINK, "verify 打回项禁止继续 reply")

    # 任务创建：意图清楚且需要能力才建；ask_need / 零能力不建任务。
    request_capability = bool(capabilities) and intent not in ("greeting", "unknown")
    if (
        task is None
        and not ask_need
        and request_capability
        and action in ("tool", "ask", "reply")
    ):
        target_sop = (
            SOPS.get("refund_apply")
            if "refund_apply" in capabilities
            else SOPS.get(capabilities[0]) or get_sop("order_query")
        )
        task = cs.create_task(
            db,
            session_id,
            target_sop.id,
            scenario=target_sop.id,
            goal=str(understanding.get("goal") or target_sop.goal),
            stage="cancelling" if intent == "cancel_refund" else "collecting",
            kind="refund" if target_sop.id == "refund_apply" else "",
        )
    if action == "tool" and task is None:
        return handoff(prompts.REASON_INVALID_THINK, "需要工具但没有可推进的任务")

    # slot 校验：quote 必须来自对话；候选确认必须是本轮的肯定选择。
    candidate_kind = (
        _candidate_reply_kind(state, facts)
        if pending.get("type") == "confirm_candidate"
        else None
    )
    validated: list[dict] = []
    dropped: list[dict] = []
    for item in raw.get("slots") or []:
        if not isinstance(item, dict):
            continue
        slot = str(item.get("slot") or "").strip()
        value = item.get("value")
        quote = str(item.get("quote") or "").strip()
        if slot not in ("order_no", "phone") or value in (None, "") or isinstance(value, (dict, list)):
            dropped.append({"slot": slot, "reason": "bad_slot"})
            continue
        if not _quote_in_dialogue(state, quote):
            dropped.append({"slot": slot, "reason": "quote_not_found", "quote": quote})
            continue
        if (
            slot == "order_no"
            and pending.get("type") == "confirm_candidate"
            and _is_candidate_value(facts, value)
        ):
            # 候选确认门禁：否定 / 不明确都不算确认，不得回详情。
            if candidate_kind == "confirm":
                source = "candidate"
            else:
                dropped.append(
                    {
                        "slot": slot,
                        "reason": (
                            "candidate_rejected"
                            if candidate_kind == "reject"
                            else "candidate_not_confirmed"
                        ),
                    }
                )
                continue
        elif not _value_in_quote(value, quote):
            dropped.append(
                {"slot": slot, "reason": "value_not_in_quote", "value": value}
            )
            continue
        elif (
            slot == "order_no"
            and str(value) == str(facts.get("order.order_no") or "")
            and not _value_in_current_message(state, value)
        ):
            # 订单号来自事实本、不在本轮消息里：跨轮复用。
            source = "fact_reuse"
        else:
            source = "customer"
        validated.append(
            {"slot": slot, "value": str(value), "quote": quote, "source": source}
        )

    answered_slot: str | None = None
    if task is not None:
        for item in validated:
            cs.bind_slot(
                task,
                slot=item["slot"],
                value=item["value"],
                quote=item["quote"],
                source=item["source"],
            )
            if _answers_pending(pending, item["slot"]):
                answered_slot = item["slot"]
        if answered_slot is not None:
            answered = next(item for item in validated if item["slot"] == answered_slot)
            cs.mark_pending_answered(
                db,
                task,
                slot=answered_slot,
                value=answered["value"],
                quote=answered["quote"],
            )
            pending = {}

    updates = raw.get("task_updates") if isinstance(raw.get("task_updates"), dict) else {}
    stage = str(updates.get("stage") or "").strip()
    next_step = str(updates.get("next_step") or "").strip()
    pending = _apply_refund_task_updates(db, state, task, updates, pending)
    _apply_change_updates(task, updates)
    _apply_presale_updates(task, updates)

    # 顾客否定当前候选：清掉库里的待确认，保留本轮 pending 的 cursor 供下一批接续。
    if rejected_candidate and task is not None:
        cs.clear_pending_question(task)

    # 跨轮复用：事实本已有订单号时自动补 fact_reuse 槽位（无需顾客重复提供）。
    reused_slot = _auto_reuse_order_no(state, task, facts, action, tool, raw)
    if reused_slot is not None:
        validated.append(reused_slot)

    resolved_args: dict = {}
    if action == "tool":
        # 退款写工具的前置：任务本确认状态必须已写（工具本身还会再校验）。
        if tool == "create_refund_ticket":
            confirmation = dict(getattr(task, "confirmation", None) or {})
            if not confirmation.get("confirmed"):
                return handoff(
                    prompts.REASON_INVALID_THINK, "顾客尚未明确确认退款，不得建单"
                )
        if tool == "cancel_refund_ticket":
            cancel_confirmation = dict(
                getattr(task, "cancel_confirmation", None) or {}
            )
            if not cancel_confirmation.get("confirmed"):
                return handoff(
                    prompts.REASON_INVALID_THINK, "顾客尚未确认撤回，不得撤销"
                )
        resolved_args = _resolve_tool_args(
            tool,
            plan_step.get("args"),
            task,
            facts,
            message=str(state.get("message") or ""),
        )
        if not resolved_args:
            return handoff(prompts.REASON_INVALID_THINK, f"工具参数不足：{tool}")

    decision: AgentState = {}
    if action == "tool":
        if int(state.get("act_count") or 0) >= MAX_ACT_CALLS:
            return handoff(prompts.REASON_TOOL_LOOP_LIMIT, "工具调用已达上限")
        assert task is not None
        default_stage = (
            "submitting"
            if tool == "create_refund_ticket"
            else "cancelling"
            if tool == "cancel_refund_ticket"
            else "looking_up"
        )
        cs.touch_task(
            task,
            stage=stage or default_stage,
            next_step=next_step or f"调用 {tool}",
            status="active",
        )
        decision = {
            "think_decision": "tool",
            "plan": plan,
            "plan_step": {"tool": tool, "args": resolved_args},
        }
    elif action == "ask":
        sop = get_sop(task.sop) if task is not None else None
        if ask_type == "ask_need":
            # 先问需求：不建订单任务、不写 pending_question、不推进任务。
            question_hint = str(ask.get("question_hint") or "").strip()
            decision = {
                "think_decision": "ask",
                "ask_intent": {
                    "type": "ask_need",
                    "slot": "intent",
                    "question_hint": question_hint or None,
                    "options": [],
                    "fixed_reply": None,
                },
            }
        else:
            question_hint = str(ask.get("question_hint") or "").strip()
            cursor = 0
            if pending and pending.get("type") == ask_type and pending.get("slot") == ask_slot:
                cursor = int(pending.get("cursor") or 0)
            options: list[dict] = []
            fixed_reply = ""
            if ask_type == "confirm_candidate":
                limit = sop.max_candidates if sop is not None else 15
                options, cursor = _candidate_batch(facts, cursor, limit)
                if not options:
                    # 候选展示量到上限或已翻完：改为引导顾客直接给订单号（固定提示，不交模型）。
                    ask_type, ask_slot = "ask_identifier", "order_no"
                    cursor = 0
                    if len(_candidates(facts)) >= limit:
                        fixed_reply = prompts.CANDIDATE_LIMIT_REPLY
            if task is not None:
                cs.set_pending_question(
                    db, task, type=ask_type, slot=ask_slot, cursor=cursor
                )
                cs.touch_task(
                    task,
                    stage=stage or "collecting",
                    next_step=next_step or f"等待顾客回答 {ask_slot}",
                    status="active",
                )
            decision = {
                "think_decision": "ask",
                "ask_intent": {
                    "type": ask_type,
                    "slot": ask_slot,
                    "question_hint": fixed_reply or question_hint,
                    "options": options,
                    "fixed_reply": fixed_reply or None,
                },
            }
    elif action == "reply":
        # reply_intent 契约：要么是异常码回复（无详情），要么带合法订单号与非空字段。
        reply_raw = raw.get("reply_intent") or {}
        fields = [
            str(field)
            for field in (reply_raw.get("fields") or [])
            if isinstance(field, str) and str(field).strip()
        ]
        anomaly = str(reply_raw.get("anomaly") or "").strip() or None
        order_no = str(reply_raw.get("order_no") or "").strip() or None
        sop = get_sop(task.sop) if task is not None else None
        if anomaly is not None:
            if anomaly not in ORDER_ANOMALY_CODES:
                return handoff(prompts.REASON_INVALID_THINK, f"非法异常码：{anomaly}")
            if fields or order_no:
                return handoff(
                    prompts.REASON_INVALID_THINK, "异常码回复不得带订单详情"
                )
        else:
            if not fields:
                return handoff(prompts.REASON_INVALID_THINK, "reply_intent.fields 为空")
            doc_fields = tuple(getattr(sop, "document_fields", ()) or ())
            narrative_only = not order_no and bool(fields) and all(
                field in doc_fields for field in fields
            )
            presale_task = (
                task is not None
                and not getattr(get_sop(task.sop), "requires_order", True)
            ) or intent == "presale"
            if not order_no and not narrative_only and not presale_task:
                return handoff(
                    prompts.REASON_INVALID_THINK, "reply_intent.order_no 缺失"
                )
            if order_no and not presale_task and not ORDER_NO_RE.fullmatch(order_no):
                return handoff(
                    prompts.REASON_INVALID_THINK, f"订单号形状非法：{order_no}"
                )
        reply_intent = {
            "order_no": order_no,
            "fields": fields,
            "anomaly": anomaly,
        }
        if task is not None:
            cs.clear_pending_question(task)
            cs.touch_task(
                task,
                stage=stage or "replying",
                next_step=next_step or "等待事实核对",
            )
        turn_run["ready_to_reply"] = True
        decision = {"think_decision": "reply", "reply_intent": reply_intent}
    else:  # handoff
        reason = raw.get("handoff_reason") or prompts.REASON_UNSUPPORTED_SOP
        if task is not None:
            cs.finish_task(db, task, status="closed", reason=reason)
        decision = {
            "think_decision": "handoff",
            "handoff": True,
            "handoff_reason": reason,
            "reply_mode": "handoff",
        }

    decision.update(
        {
            "understanding": understanding,
            "thought": thought,
            "plan": plan,
            "ready_to_reply": turn_run["ready_to_reply"],
            "turn_run": turn_run,
        }
    )
    _audit(
        db,
        state,
        "think_decision",
        task_id=task.id if task is not None else None,
        payload={
            "action": action,
            "intent": intent,
            "understanding": understanding,
            "thought": thought,
            "capabilities_needed": capabilities,
            "plan": plan,
            "plan_step_tool": tool or None,
            "observations": turn_run.get("observations") or [],
            "attempts": turn_run.get("attempts") or 0,
            "ready_to_reply": turn_run["ready_to_reply"],
            "slots": {item["slot"]: item["value"] for item in validated},
            "dropped_slots": dropped,
            "ask_type": decision.get("ask_intent", {}).get("type"),
            "reply_fields": decision.get("reply_intent", {}).get("fields"),
            "handoff_reason": decision.get("handoff_reason"),
            "forced_confirm_apply": forced_confirm_apply,
            "change_target": (dict(task.slots or {}).get("change_target") if task is not None else None),
            "change_choice": (dict(task.slots or {}).get("change_choice") if task is not None else None),
            "validated": action != "handoff",
            "turn_run": turn_run,
        },
    )
    return _result(state, task, **decision)


# --- act ---


def act_node(state: AgentState, db: Session) -> AgentState:
    """执行 think 指定的一个 plan_step：只写事实与 observation，不做决策。"""
    step = state.get("plan_step") if isinstance(state.get("plan_step"), dict) else {}
    tool = str(step.get("tool") or "")
    args = dict(step.get("args") or {})
    turn_run = contracts.normalize_turn_run(state.get("turn_run"))
    if not turn_run["plan"]["steps"] and isinstance(state.get("plan"), dict):
        # 兼容直接给 state["plan"] 的调用（节点单测 / 旧入口）。
        fallback = contracts.normalize_turn_run({"plan": state["plan"]})["plan"]
        if fallback["steps"]:
            turn_run["plan"] = fallback
    session_id = state["session_id"]
    task = _task_by_id(db, state.get("task_id"))
    if not tool:
        return _think_handoff(
            state, db, task, prompts.REASON_INVALID_THINK, "act 缺少 plan_step"
        )
    act_count = int(state.get("act_count") or 0) + 1
    _audit(
        db,
        state,
        "tool_call",
        task_id=task.id if task is not None else None,
        payload={"tool": tool, "args": args, "act_count": act_count},
    )
    try:
        result = call_tool(db, tool, task=task, session_id=session_id, **args)
    except Exception as exc:  # noqa: BLE001 - 工具异常一律转结构化 tool_error，不抛给图
        from ..toolbox import ToolError, ToolResult

        result = ToolResult(
            tool=tool,
            ok=False,
            error=ToolError(code="tool_error", message=f"工具异常：{type(exc).__name__}"),
        )
    facts_written: list[str] = []
    if result.ok:
        if tool == "list_orders":
            # 候选摘要只写订单号、产品名、状态，供追问渲染；候选详情不进事实本。
            value = [
                {
                    "order_no": str(item.get("order_no") or ""),
                    "product_name": str(item.get("product_name") or ""),
                    "status": str(item.get("status") or ""),
                }
                for item in (result.data or [])
                if isinstance(item, dict)
            ]
            cs.upsert_fact(
                db,
                session_id,
                "order.candidates",
                value,
                source_type="tool",
                source_ref=f"tool:list_orders:{args.get('phone') or ''}",
                task_id=task.id if task is not None else None,
            )
            facts_written.append("order.candidates")
        else:
            for fact in result.facts:
                cs.upsert_fact(
                    db,
                    session_id,
                    fact["key"],
                    fact["value"],
                    source_type=fact.get("source_type") or "tool",
                    source_ref=fact.get("source_ref") or f"tool:{tool}",
                    quote=fact.get("quote") or "",
                    task_id=task.id if task is not None else None,
                )
                facts_written.append(fact["key"])
        data = result.data
        if tool == "list_orders":
            summary = {"candidate_count": len(data or [])}
        elif isinstance(data, dict):
            summary = {
                key: data[key]
                for key in (
                    "order_no",
                    "product_id",
                    "can_refund",
                    "can_reschedule",
                    "target_date",
                    "date",
                    "available",
                    "remaining",
                    "price",
                    "page_url",
                    "ticket_no",
                    "status",
                )
                if key in data
            }
        else:
            summary = {}
        tool_result = {
            "tool": tool,
            "ok": True,
            "error": None,
            "anomaly": None,
            "data": summary,
            "facts": facts_written,
            "act_count": act_count,
        }
    else:
        error = result.error
        code = error.code if error is not None else "tool_error"
        anomaly = code if code in ORDER_ANOMALY_CODES else "tool_error"
        tool_result = {
            "tool": tool,
            "ok": False,
            "error": {"code": code, "message": error.message if error else ""},
            "anomaly": anomaly,
            "data": {},
            "facts": [],
            "act_count": act_count,
        }
    observation = {
        "step": act_count,
        "tool": tool,
        "args_summary": dict(args),
        "ok": tool_result["ok"],
        "anomaly": tool_result["anomaly"],
        "facts": facts_written,
        "summary": dict(tool_result["data"] or {})
        if tool_result["ok"]
        else {"error": (tool_result["error"] or {}).get("code")},
    }
    turn_run["observations"].append(observation)
    turn_run["attempts"] = len(turn_run["observations"])
    plan = turn_run.get("plan") or {"steps": [], "current": 0, "done": []}
    try:
        current = int(plan.get("current") or 0)
    except (TypeError, ValueError):
        current = 0
    plan["current"] = current + 1
    plan["done"] = list(plan.get("done") or []) + [tool]
    turn_run["plan"] = plan
    # 新观察回来后，完成度由下一次 think 重新判断。
    turn_run["ready_to_reply"] = False
    _audit(
        db,
        state,
        "tool_result",
        task_id=task.id if task is not None else None,
        before=str(args.get("order_no") or args.get("phone") or ""),
        summary=f"{tool}：{'成功' if tool_result['ok'] else tool_result['error']['code']}",
        payload={
            "tool": tool,
            "ok": tool_result["ok"],
            "error": tool_result["error"],
            "anomaly": tool_result["anomaly"],
            "facts": facts_written,
            "step": act_count,
            "plan": plan,
            "attempts": turn_run["attempts"],
        },
    )
    return _result(
        state,
        task,
        tool_result=tool_result,
        act_count=act_count,
        turn_run=turn_run,
        observations=turn_run["observations"],
        plan=plan,
    )


# --- verify ---

# SOP 注册项声明的命名核对项；新增 SOP 只声明 checks，不改 verify 代码。
# problems 每项固定四键 {code, check, expected, actual}，不给建议。
def _problem(code: str, check: str, expected, actual) -> dict:
    return {"code": code, "check": check, "expected": expected, "actual": actual}


def _check_order_identity(ctx: dict) -> list[dict]:
    order_no = ctx["order_no"]
    if not order_no:
        # 纯叙述类回复（只引用知识库 doc.answer）不需要订单号。
        fields = ctx["fields"]
        if fields and all(field in ctx["doc_fields"] for field in fields):
            return []
        return [
            _problem(
                "order_no_missing",
                "order_identity",
                "2-50 位字母数字与连字符",
                None,
            )
        ]
    if not ORDER_NO_RE.fullmatch(order_no):
        return [
            _problem(
                "order_no_invalid",
                "order_identity",
                "2-50 位字母数字与连字符",
                order_no,
            )
        ]
    problems = []
    slot_order_no = str(ctx["slots"].get("order_no") or "")
    if slot_order_no != order_no:
        problems.append(
            _problem(
                "order_no_not_in_slots",
                "order_identity",
                slot_order_no or None,
                order_no,
            )
        )
    fact_order_no = str(ctx["facts"].get("order.order_no") or "")
    if fact_order_no != order_no:
        problems.append(
            _problem(
                "order_no_fact_mismatch",
                "order_identity",
                fact_order_no or None,
                order_no,
            )
        )
    return problems


def _check_customer_source(ctx: dict) -> list[dict]:
    if not ctx["order_no"]:
        return []
    evidence = ctx["evidence"] or {}
    source = evidence.get("source")
    quote = evidence.get("quote") or ""
    ok = source in ("customer", "candidate", "fact_reuse") and bool(quote)
    if ok and source == "fact_reuse":
        # fact_reuse 还要求事实本确有同一订单号。
        ok = str(ctx["facts"].get("order.order_no") or "") == ctx["order_no"]
    if ok:
        return []
    return [
        _problem(
            "order_no_no_customer_source",
            "customer_source",
            "slot_evidence.order_no.source=customer|candidate|fact_reuse 且 quote 非空",
            {"source": source, "quote": quote},
        )
    ]


def _check_whitelist(ctx: dict) -> list[dict]:
    fields = ctx["fields"]
    if not fields:
        return [_problem("fields_empty", "whitelist", "非空完整事实键数组", fields)]
    allowed = tuple(ctx["allowed_base"]) + tuple(ctx["entry_all"])
    return [
        _problem("field_not_allowed", "whitelist", list(allowed), field)
        for field in fields
        if field not in allowed
    ]


def _check_status_fields(ctx: dict) -> list[dict]:
    return [
        _problem(
            "field_not_allowed_for_status",
            "status_fields",
            list(ctx["status_allowed"]),
            field,
        )
        for field in ctx["fields"]
        if field in ctx["entry_all"] and field not in ctx["status_allowed"]
    ]


def _check_fact_backed(ctx: dict) -> list[dict]:
    problems = []
    for field in ctx["fields"]:
        value = ctx["facts"].get(field)
        if value in (None, ""):
            problems.append(_problem("fact_missing", "fact_backed", field, value))
    return problems


VERIFY_CHECKS = {
    "order_identity": _check_order_identity,
    "customer_source": _check_customer_source,
    "whitelist": _check_whitelist,
    "status_fields": _check_status_fields,
    "fact_backed": _check_fact_backed,
}


def _build_material_pack(
    task: ConversationTask | None,
    order_no: str,
    fields: list[str],
    facts: dict,
    anomaly: str | None,
) -> dict:
    """按被引用字段组装素材包；facts 只放字段引用到的 key/value（字段即事实键）。"""
    pack_facts: dict = {}
    for field in fields:
        if field in facts:
            pack_facts[field] = facts[field]
    allowed: list[str] = []
    if anomaly is None:
        sop = get_sop(task.sop) if task is not None else None
        if sop is not None:
            status = str(facts.get("order.status") or "").strip()
            allowed = sorted(
                set(sop.allowed_fields) | set(status_fields_for(sop, status))
            )
    return {
        "reply_intent": {
            "order_no": order_no or None,
            "fields": list(fields),
        },
        "facts": pack_facts,
        "anomaly": anomaly,
        "task": (
            {"id": task.id, "sop": task.sop, "stage": task.stage}
            if task is not None
            else None
        ),
        "allowed_fields": allowed,
    }


def _verify_impl(state: AgentState, db: Session) -> AgentState:
    task = _task_by_id(db, state.get("task_id"))
    facts = _fact_map(_load(db, state))
    intent = state.get("reply_intent") or {}
    order_no = str(intent.get("order_no") or "").strip()
    anomaly = str(intent.get("anomaly") or "").strip() or None
    fields = [str(field) for field in (intent.get("fields") or [])]
    bounce_count = int(state.get("verify_bounces") or 0)
    sop = get_sop(task.sop) if task is not None else None
    checks_log: list[dict] = []
    problems: list[dict] = []

    # SOP 配置缺失：不猜着放行，直接转人工。
    if (
        sop is None
        or not sop.allowed_fields
        or not sop.status_field_map
    ):
        verify_result = {
            "passed": False,
            "checks": [],
            "problems": [],
            "bounce_count": bounce_count,
        }
        _audit(
            db,
            state,
            "verify",
            task_id=task.id if task is not None else None,
            summary="配置缺失：config_invalid",
            payload={**verify_result, "error": "config_invalid"},
        )
        return _result(
            state,
            task,
            verify_result=verify_result,
            verify_passed=False,
            problems=[],
            material_pack={},
            verify_bounces=bounce_count,
            handoff=True,
            handoff_reason="config_invalid",
        )

    material_pack: dict = {}
    if anomaly is not None:
        # 3.1 异常码短路：先查契约，合法异常直接产出空事实素材包。
        contract_ok = anomaly in ORDER_ANOMALY_CODES and not order_no and not fields
        checks_log.append(
            {"name": "anomaly", "ok": contract_ok, "detail": anomaly}
        )
        if contract_ok:
            material_pack = _build_material_pack(task, "", [], {}, anomaly)
        else:
            problems.append(
                _problem(
                    "anomaly_contract",
                    "anomaly",
                    "anomaly 仅与空 order_no/fields 同时出现",
                    {"order_no": order_no or None, "fields": fields, "anomaly": anomaly},
                )
            )
    else:
        status = str(facts.get("order.status") or "").strip()
        context = {
            "fields": fields,
            "order_no": order_no,
            "anomaly": anomaly,
            "facts": facts,
            "slots": dict(task.slots or {}) if task is not None else {},
            "evidence": cs.slot_evidence_for(task, "order_no"),
            "allowed_base": tuple(sop.allowed_fields),
            "entry_all": tuple(ORDER_QUERY_STATUS_ENTRY_KEYS),
            "doc_fields": tuple(getattr(sop, "document_fields", ()) or ()),
            "status_allowed": status_fields_for(sop, status),
        }
        for check_name in sop.checks:
            if not getattr(sop, "requires_order", True) and check_name in ("order_identity", "customer_source", "status_fields"):
                continue
            handler = VERIFY_CHECKS.get(check_name)
            if handler is None:
                problems.append(
                    _problem("unknown_check", check_name, "已定义的核对项", check_name)
                )
                checks_log.append(
                    {"name": check_name, "ok": False, "detail": "unknown_check"}
                )
                continue
            found = handler(context)
            checks_log.append(
                {
                    "name": check_name,
                    "ok": not found,
                    "detail": "" if not found else "、".join(item["code"] for item in found),
                }
            )
            problems.extend(found)
        if not problems:
            material_pack = _build_material_pack(
                task, order_no, fields, facts, anomaly
            )

    passed = not problems
    bounces = bounce_count if passed else bounce_count + 1
    verify_result = {
        "passed": passed,
        "checks": checks_log,
        "problems": problems,
        "bounce_count": bounces,
    }
    _audit(
        db,
        state,
        "verify",
        task_id=task.id if task is not None else None,
        summary=(
            "通过"
            if passed
            else "打回：" + "、".join(item["code"] for item in problems)
        ),
        payload={
            **verify_result,
            "order_no": order_no or None,
            "fields": fields,
            "anomaly": anomaly,
        },
    )
    updates: dict = {
        "verify_result": verify_result,
        "verify_passed": passed,
        "problems": problems,
        "material_pack": material_pack,
        "verify_bounces": bounces,
    }
    if not passed and bounces >= MAX_VERIFY_BOUNCES:
        updates = {
            **updates,
            "handoff": True,
            "handoff_reason": prompts.REASON_VERIFY_BOUNCE_LIMIT,
        }
    return _result(state, task, **updates)


def verify_node(state: AgentState, db: Session) -> AgentState:
    """纯代码核对；不调模型、不读对话；按 SOP 注册项的 checks 逐个执行。

    配置缺失与内部异常都不放行未核内容，直接转人工。
    """
    try:
        return _verify_impl(state, db)
    except Exception as exc:  # noqa: BLE001 - 内部异常不放行未核内容
        task = _task_by_id(db, state.get("task_id"))
        verify_result = {
            "passed": False,
            "checks": [],
            "problems": [],
            "bounce_count": int(state.get("verify_bounces") or 0),
        }
        try:
            _audit(
                db,
                state,
                "verify",
                task_id=task.id if task is not None else None,
                summary="内部异常：internal_verify_error",
                payload={**verify_result, "error": type(exc).__name__},
            )
        except Exception:  # noqa: BLE001 - 审计失败不影响转人工
            pass
        return _result(
            state,
            task,
            verify_result=verify_result,
            verify_passed=False,
            problems=[],
            material_pack={},
            handoff=True,
            handoff_reason="internal_verify_error",
        )


# --- respond ---


def _fallback_ask_reply(ask_intent: dict) -> str:
    slot = str(ask_intent.get("slot") or "")
    if slot == "intent":
        # ask_need 的问句由 respond 模型生成；这里只是模型不可用时的降级。
        return "您好，请问有什么可以帮您？"
    return prompts.ASK_FALLBACKS.get(slot) or prompts.FALLBACK_REPLY


def _format_candidates(ask_intent: dict) -> str:
    options = ask_intent.get("options") or []
    hint = str(ask_intent.get("question_hint") or "").strip() or "您要查的是哪一笔？"
    lines = [hint]
    for index, item in enumerate(options, start=1):
        parts = [f"{index}. 订单 {item.get('order_no') or '未知'}"]
        if item.get("product_name"):
            parts.append(str(item["product_name"]))
        if item.get("status"):
            parts.append(str(item["status"]))
        lines.append("｜".join(parts))
    return "\n".join(lines)


def _fallback_reply(material_pack: dict) -> str:
    anomaly = material_pack.get("anomaly")
    if anomaly:
        return prompts.ANOMALY_REPLIES.get(anomaly) or prompts.FALLBACK_REPLY
    facts = material_pack.get("facts") or {}
    intent = material_pack.get("reply_intent") or {}
    order_no = intent.get("order_no")
    parts: list[str] = []
    if order_no:
        parts.append(f"查到订单 {order_no}")
    if facts.get("order.status"):
        parts.append(f"当前状态是{facts['order.status']}")
    if facts.get("order.product_name"):
        parts.append(f"产品是{facts['order.product_name']}")
    if facts.get("order.travel_time"):
        parts.append(f"出行时间是{facts['order.travel_time']}")
    if facts.get("order.booked_at"):
        parts.append(f"下单时间是{facts['order.booked_at']}")
    if facts.get("order.paid_amount") is not None:
        parts.append(f"实付金额是{facts['order.paid_amount']}元")
    # 政策 / 进度字段：确定性降级句里逐项陈述已核事实（不新增、不推断）。
    for key in (
        "refund.can_refund",
        "refund.refundable_amount",
        "refund.fee_amount",
        "refund.arrival_text",
        "refund.destination_text",
        "product.available",
        "product.remaining",
        "product.target_date",
        "product.list_price",
        "product.page_url",
        "after_sales_ticket.kind_text",
        "after_sales_ticket.status_text",
        "refund_ticket.status_text",
    ):
        value = facts.get(key)
        if value not in (None, ""):
            parts.append(f"{key}={value}")
    if not parts:
        return prompts.FALLBACK_REPLY
    return "，".join(parts) + "。"


def _ask_reply(state: AgentState, db: Session, complete) -> str:
    ask_intent = state.get("ask_intent") or {}
    fixed = str(ask_intent.get("fixed_reply") or "").strip()
    if fixed:
        # 候选展示量到上限等固定引导：代码直接给，不交模型编。
        return fixed
    if ask_intent.get("options"):
        # 候选列表是工具给的标识与白名单字段；固定格式渲染，模型不改写。
        return _format_candidates(ask_intent)
    task = _task_by_id(db, state.get("task_id"))
    payload = {
        "message": str(state.get("message") or ""),
        "recent_turns": _recent_turns(state, limit=8),
        "ask_intent": {
            "type": ask_intent.get("type"),
            "slot": ask_intent.get("slot"),
            "question_hint": ask_intent.get("question_hint"),
        },
        "known_slots": dict(task.slots or {}) if task is not None else {},
    }
    try:
        # ASK/HANDOFF 是 think 节点管辖的从属提示词，没有独立版本行，固定用代码常量。
        text = complete(db, _messages(prompts.ASK_SYSTEM, payload))
        reply = str(text or "").strip()
        if reply:
            return reply
    except NodeDisabled:
        pass
    except Exception:  # noqa: BLE001 - 追问降级为固定句
        pass
    return _fallback_ask_reply(ask_intent)


def _material_reply(state: AgentState, db: Session, complete) -> str:
    material_pack = state.get("material_pack") or {}
    payload = {
        "message": str(state.get("message") or ""),
        "recent_turns": _recent_turns(state, limit=8),
        "material_pack": material_pack,
    }
    try:
        respond_prompt, _ = prompts.get_system_prompt(db, "respond")
        text = complete(
            db,
            _messages(respond_prompt, payload),
        )
        reply = str(text or "").strip()
        if reply:
            return reply
    except NodeDisabled:
        pass
    except Exception:  # noqa: BLE001 - 模型失败降级为最小事实句
        pass
    return _fallback_reply(material_pack)


def _ensure_presale_links(reply: str, facts: dict) -> str:
    """售前回复兜底：模型漏写链接/价格时，按候选事实补齐，不编造。"""
    if "http" in reply:
        return reply
    candidates = facts.get("product.candidates") or []
    lines = []
    for item in candidates[:3]:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("page_url") or "").strip()
        if not name or not url:
            continue
        price = item.get("list_price")
        suffix = f"，{price:g} 元" if isinstance(price, (int, float)) else ""
        lines.append(f"- {name}{suffix}，链接：{url}")
    if not lines:
        return reply
    return reply + "\n\n产品链接：\n" + "\n".join(lines)


def respond_node(state: AgentState, db: Session, complete) -> AgentState:
    task = _task_by_id(db, state.get("task_id"))
    if state.get("safety_action") == "block":
        reply, mode = prompts.BLOCK_REPLY, "block"
    elif state.get("think_decision") == "ask":
        reply, mode = _ask_reply(state, db, complete), "ask"
    else:
        reply, mode = _material_reply(state, db, complete), "reply"
        if task is not None and task.sop == "presale_recommend":
            reply = _ensure_presale_links(reply, _fact_map(_load(db, state)))
    if (
        mode == "reply"
        and task is not None
        and task.status in cs.OPEN_TASK_STATUSES
    ):
        # 只有 verify 通过、最终回复发出后任务才收口；verify 打回时任务保持未结，
        # 后续 think 还能读到 slots / slot_evidence。
        cs.finish_task(db, task, status="done", reason="已回复")
    _audit(
        db,
        state,
        "respond",
        task_id=task.id if task is not None else None,
        summary=f"回复模式：{mode}",
        payload={"mode": mode},
    )
    return _result(state, task, reply=reply, reply_mode=mode)


# --- handoff ---


def handoff_node(
    state: AgentState, db: Session, complete=None
) -> AgentState:
    session_id = state["session_id"]
    reason = str(state.get("handoff_reason") or "unsupported").strip()
    task = _task_by_id(db, state.get("task_id"))
    if task is not None and task.status in cs.OPEN_TASK_STATUSES:
        cs.finish_task(db, task, status="closed", reason=reason)
    all_tasks = cs.load_state(db, session_id, include_finished=True)
    queue_snapshot = _queue_snapshot(db)
    packet = {
        "reason": reason,
        "blocker": reason,
        "queue_snapshot": queue_snapshot,
        "task": cs.serialize_task(task) if task is not None else None,
        "tasks": [cs.serialize_task(item) for item in all_tasks.tasks],
        "facts": {fact.key: fact.value for fact in all_tasks.facts},
    }
    cs.record_event(
        db,
        session_id=session_id,
        task_id=task.id if task is not None else None,
        type="handoff",
        before="ai",
        after="waiting_human",
        summary=reason,
        payload=packet,
    )
    if reason == prompts.REASON_SEMANTIC_UNAVAILABLE:
        # 语义不可用是安全兜底：保留最简固定句。
        reply = prompts.SAFETY_ERROR_REPLY
    else:
        reply = _handoff_reply(state, db, packet, complete)
    return _result(
        state,
        task,
        handoff=True,
        handoff_packet=packet,
        reply=reply,
        reply_mode="handoff",
    )


def _handoff_reply(
    state: AgentState, db: Session, packet: dict, complete
) -> str:
    """转人工话术交 respond 生成；模型失败才用最简中性降级句。"""
    if complete is None:
        return prompts.HANDOFF_FALLBACK_REPLY
    facts = packet.get("facts") or {}
    payload = {
        "message": str(state.get("message") or ""),
        "recent_turns": _recent_turns(state, limit=6),
        "handoff": {
            "reason": packet.get("reason"),
            "blocker": packet.get("blocker"),
            "queue_snapshot": packet.get("queue_snapshot") or {},
        },
        "facts": {
            key: facts[key]
            for key in ("order.order_no", "refund.can_refund")
            if key in facts
        },
    }
    try:
        # ASK/HANDOFF 是 think 节点管辖的从属提示词，没有独立版本行，固定用代码常量。
        text = complete(db, _messages(prompts.HANDOFF_SYSTEM, payload))
        reply = str(text or "").strip()
        if reply:
            return reply
    except NodeDisabled:
        pass
    except Exception:  # noqa: BLE001 - 转人工话术降级为最简句
        pass
    return prompts.HANDOFF_FALLBACK_REPLY


# --- 条件边 ---


def safety_route(state: AgentState) -> str:
    action = state.get("safety_action")
    if action == "block":
        return "respond"
    if action == "error":
        return "handoff"
    return "route"


def think_route(state: AgentState) -> str:
    decision = state.get("think_decision")
    if decision == "tool":
        return "act"
    if decision == "ask":
        return "respond"
    if decision == "reply":
        return "verify"
    return "handoff"


def verify_route(state: AgentState) -> str:
    if state.get("verify_passed"):
        return "respond"
    # config_invalid / internal_verify_error / verify_bounce_limit 都已在节点内置 handoff。
    if state.get("handoff"):
        return "handoff"
    if int(state.get("verify_bounces") or 0) >= MAX_VERIFY_BOUNCES:
        return "handoff"
    return "think"
