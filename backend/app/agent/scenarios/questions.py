"""任务级 pending_question 的读写、追问上限与清空规则。"""

from __future__ import annotations

from datetime import datetime

MAX_ASKS = 2


def pending_for(task) -> dict:
    if task is None:
        return {}
    data = getattr(task, "pending_question", None) or {}
    return dict(data) if isinstance(data, dict) else {}


def asking_same(pending: dict, slots: list[str] | tuple[str, ...]) -> bool:
    return bool(set(pending.get("slots") or []) & set(slots or []))


def asked_twice(pending: dict, slots: list[str] | tuple[str, ...]) -> bool:
    """同一槽位已经问满两次：下一次必须停止追问。"""
    return asking_same(pending, slots) and int(pending.get("ask_count") or 0) >= MAX_ASKS


def ask(
    task,
    *,
    scenario: str,
    slots: list[str],
    missing: list[str],
    question: str,
    answer_type: str,
    now: datetime | None = None,
) -> dict:
    """写入/更新待答问题；同一槽位复问时 ask_count 加一（上限 MAX_ASKS）。"""
    current = pending_for(task)
    previous_missing = set(current.get("missing") or [])
    ask_count = 1
    if asking_same(current, slots) and set(missing) == previous_missing:
        # 只有缺失项没有减少时才算重复追问；顾客逐步回答时重新计数。
        ask_count = min(MAX_ASKS, int(current.get("ask_count") or 0) + 1)
    data = {
        "task_id": getattr(task, "id", None),
        "scenario": scenario,
        "slots": list(slots),
        "missing": list(missing),
        "question": question,
        "answer_type": answer_type,
        "asked_at": (now or datetime.utcnow()).isoformat() + "Z",
        "ask_count": ask_count,
    }
    if task is not None:
        task.pending_question = data
    return data


def clear(task) -> None:
    if task is not None:
        task.pending_question = {}


def sync_session(session_state: dict, task) -> dict:
    pending = pending_for(task)
    if pending.get("slots"):
        session_state["pending_question"] = pending
    else:
        session_state.pop("pending_question", None)
    return session_state
