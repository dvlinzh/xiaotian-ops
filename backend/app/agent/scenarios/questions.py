"""任务级 pending_question 的读写、追问上限与清空规则。

实现已收敛到 ``services.conversation_state``；这里保留旧图使用的函数名，
行为不变，避免新旧两套追问计数各写一份。
"""

from __future__ import annotations

from datetime import datetime

from ...services import conversation_state

MAX_ASKS = conversation_state.MAX_ASKS


def pending_for(task) -> dict:
    return conversation_state.pending_for(task)


def asking_same(pending: dict, slots: list[str] | tuple[str, ...]) -> bool:
    return conversation_state.asking_same(pending, slots)


def asked_twice(pending: dict, slots: list[str] | tuple[str, ...]) -> bool:
    """同一槽位已经问满两次：下一次必须停止追问。"""
    return conversation_state.asked_twice(pending, slots)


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
    return conversation_state.ask_pending_question(
        task,
        scenario=scenario,
        slots=slots,
        missing=missing,
        question=question,
        answer_type=answer_type,
        now=now,
    )


def clear(task) -> None:
    conversation_state.clear_pending_question(task)


def sync_session(session_state: dict, task) -> dict:
    return conversation_state.sync_session_pending(session_state, task)
