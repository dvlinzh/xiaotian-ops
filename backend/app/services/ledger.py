"""承诺账本：由系统动作写入，模型只读。

账本挂在 ConversationTask.commitment_ledger 上，保存报价快照、待答问题、
下一步、申请编号、交接状态、人工承诺与上一轮告知摘要。原话仍存
conversation_messages，账本只存内容要点，不存 bot 措辞。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import ConversationTask

MAX_RECENT_FACTS = 5
MAX_HUMAN_COMMITMENTS = 20
MAX_RECENT_BOT_LINES = 3
MAX_RECENT_OPENINGS = 3


def get(task: ConversationTask | None) -> dict:
    if task is None:
        return {}
    return dict(task.commitment_ledger or {})


def merge(task: ConversationTask | None, **fields) -> dict:
    if task is None:
        return {}
    ledger = get(task)
    for key, value in fields.items():
        if value is None:
            continue
        ledger[key] = value
    task.commitment_ledger = ledger
    return ledger


def for_state(db: Session, state: dict) -> ConversationTask | None:
    task_id = state.get("task_id")
    return db.get(ConversationTask, task_id) if task_id else None


def record_quote(
    task: ConversationTask | None,
    *,
    order_no: str,
    paid_amount: float,
    refundable_amount: float,
    policy_text: str = "",
    rule_snapshot_id: int | None = None,
) -> dict:
    snapshot = {
        "order_no": order_no,
        "paid_amount": round(float(paid_amount), 2),
        "refundable_amount": round(float(refundable_amount), 2),
        "policy_text": policy_text,
        "rule_snapshot_id": rule_snapshot_id,
    }
    known = dict((get(task).get("known_slots") or {}))
    known["order_no"] = order_no
    return merge(
        task,
        quote_snapshot=snapshot,
        known_slots=known,
        next_action="await_confirmation",
    )


def record_ticket(
    task: ConversationTask | None,
    *,
    ticket_no: str,
    status: str,
) -> dict:
    return merge(
        task,
        ticket_no=ticket_no,
        ticket_status=status,
        next_action="waiting_supplier",
    )


def record_handoff(
    task: ConversationTask | None,
    *,
    status: str = "waiting_human",
    reason: str = "",
) -> dict:
    return merge(
        task,
        handoff_status=status,
        handoff_reason=reason,
        next_action="waiting_human",
    )


def record_asked(
    task: ConversationTask | None,
    *,
    question: str,
    slots: list[str] | None = None,
) -> dict:
    ledger = get(task)
    asked = [dict(item) for item in (ledger.get("asked_questions") or [])]
    target = next((item for item in asked if item.get("question") == question), None)
    if target is None:
        asked.append({"question": question, "slots": list(slots or []), "count": 1})
    else:
        target["count"] = int(target.get("count") or 0) + 1
    return merge(
        task,
        asked_questions=asked,
        pending_question={
            "question": question,
            "slots": list(slots or []),
            "asked_count": next(
                item["count"] for item in asked if item.get("question") == question
            ),
        },
        next_action="ask_customer",
    )


def clear_pending_question(task: ConversationTask | None) -> dict:
    if task is None:
        return {}
    ledger = get(task)
    ledger.pop("pending_question", None)
    task.commitment_ledger = ledger
    return ledger


def record_facts(task: ConversationTask | None, facts: dict) -> dict:
    ledger = get(task)
    recent = [dict(item) for item in (ledger.get("recent_facts") or [])]
    for key, value in (facts or {}).items():
        if value in (None, "", [], {}):
            continue
        entry = {"field": key, "value": value}
        recent = [item for item in recent if item.get("field") != key]
        recent.append(entry)
    return merge(task, recent_facts=recent[-MAX_RECENT_FACTS:])


def record_last_turn(
    task: ConversationTask | None,
    *,
    told: str = "",
    waiting_for: str = "",
    next_step: str = "",
) -> dict:
    if not (told or waiting_for or next_step):
        return get(task)
    return merge(
        task,
        last_bot_turn_summary={
            "told": told,
            "waiting_for": waiting_for,
            "next_step": next_step,
        },
    )


def record_human_commitments(
    task: ConversationTask | None,
    commitments: list[str],
) -> dict:
    items = [str(item).strip() for item in commitments if str(item).strip()]
    if not items:
        return get(task)
    ledger = get(task)
    existing = [str(item) for item in (ledger.get("human_commitments") or [])]
    for item in items:
        if item not in existing:
            existing.append(item)
    return merge(task, human_commitments=existing[-MAX_HUMAN_COMMITMENTS:])


def record_bot_line(task: ConversationTask | None, line: str) -> dict:
    """记录最近 bot 原话，供复读检测；只保留最近 3 条。"""
    text = (line or "").strip()
    if not text:
        return get(task)
    lines = [str(item) for item in (get(task).get("recent_bot_lines") or [])]
    lines.append(text)
    return merge(task, recent_bot_lines=lines[-MAX_RECENT_BOT_LINES:])


def record_confirmed(task: ConversationTask | None, facts: dict) -> dict:
    """写入已确认事实；模型据此避免重复确认。"""
    if not facts:
        return get(task)
    confirmed = dict((get(task).get("confirmed_facts") or {}))
    for key, value in facts.items():
        if value not in (None, "", [], {}):
            confirmed[key] = value
    return merge(task, confirmed_facts=confirmed)


def record_opening(task: ConversationTask | None, reply: str) -> dict:
    """记录回复开头（前 8 字），用于避免连续同开头。"""
    text = (reply or "").strip()
    if not text:
        return get(task)
    openings = [str(item) for item in (get(task).get("recent_openings") or [])]
    openings.append(text[:8])
    return merge(task, recent_openings=openings[-MAX_RECENT_OPENINGS:])


def record_known_slots(task: ConversationTask | None, slots: dict) -> dict:
    if not slots:
        return get(task)
    known = dict((get(task).get("known_slots") or {}))
    for key in ("phone", "order_no"):
        value = slots.get(key)
        if value:
            known[key] = value
    return merge(task, known_slots=known)


def prompt_lines(ledger: dict) -> list[str]:
    """把账本压缩成模型可读的几行；不含 bot 原句。"""
    ledger = ledger or {}
    lines: list[str] = []
    snapshot = ledger.get("quote_snapshot") or {}
    if snapshot:
        parts = [f"订单 {snapshot.get('order_no')}"]
        if snapshot.get("paid_amount") is not None:
            parts.append(f"实付 ¥{snapshot['paid_amount']}")
        if snapshot.get("refundable_amount") is not None:
            parts.append(f"可退 ¥{snapshot['refundable_amount']}")
        if snapshot.get("policy_text"):
            parts.append(f"规则原文：{snapshot['policy_text']}")
        lines.append("报价快照：" + "；".join(parts))
    last_turn = ledger.get("last_bot_turn_summary") or {}
    if last_turn:
        told = last_turn.get("told") or "无"
        waiting = last_turn.get("waiting_for") or "无"
        step = last_turn.get("next_step") or "无"
        lines.append(f"上一轮已告知：{told}；正在等：{waiting}；下一步：{step}")
    pending = ledger.get("pending_question") or {}
    if pending.get("question"):
        lines.append(
            f"待答问题：{pending['question']}"
            f"（已问 {pending.get('asked_count') or 1} 次；"
            f"槽位：{'、'.join(pending.get('slots') or []) or '无'}）"
        )
    if ledger.get("ticket_no"):
        lines.append(f"申请编号：{ledger['ticket_no']}（状态：{ledger.get('ticket_status') or '未知'}）")
    if ledger.get("handoff_status"):
        reason = ledger.get("handoff_reason") or ""
        lines.append(f"交接状态：{ledger['handoff_status']}；原因：{reason or '无'}")
    commitments = ledger.get("human_commitments") or []
    if commitments:
        lines.append("人工已承诺：" + "；".join(commitments))
    confirmed = ledger.get("confirmed_facts") or {}
    if confirmed:
        lines.append(
            "已确认（不要重复确认）："
            + "；".join(f"{key}={value}" for key, value in confirmed.items())
        )
    return lines
