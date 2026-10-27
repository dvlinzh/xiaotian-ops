from __future__ import annotations

from sqlalchemy.orm import Session

from .. import persona
from ..state import ChatState

SAFETY_REPLY = persona.coverage_safety()


def coverage_node(state: ChatState, db: Session) -> ChatState:
    """回复合成前核对本轮任务是否有处置结果；缺失先回任务循环补一次，仍缺则安全说明。"""
    if state.get("blocked") or state.get("screening_stop"):
        return state
    contexts = state.get("task_contexts") or []
    if contexts:
        missing = []
        for index, context in enumerate(contexts):
            if index == 0:
                covered = bool(
                    state.get("reply")
                    or state.get("ticket_id")
                    or state.get("route") == "llm"
                )
            else:
                covered = bool(context.get("reply") or context.get("ticket_ids"))
            if not covered:
                missing.append(
                    {
                        "task_id": context.get("task_id"),
                        "scenario": context.get("scenario"),
                    }
                )
        if not missing:
            state["coverage"] = {"status": "covered", "tasks": len(contexts)}
            return state
        if not state.get("coverage_retried"):
            state["coverage_retried"] = True
            state["coverage"] = {"status": "retry", "missing": missing}
            return state
        state["coverage"] = {"status": "missing", "missing": missing}
        state["reply"] = SAFETY_REPLY
        state["mode"] = "done"
        state["route"] = "deterministic"
        state["handoff_reason"] = state.get("handoff_reason") or "任务缺少处置结果"
        return state

    task_id = state.get("task_id")
    if not task_id:
        state["coverage"] = {"status": "no_task"}
        return state
    covered = bool(state.get("reply") or state.get("ticket_id") or state.get("route") == "llm")
    if covered:
        state["coverage"] = {"status": "covered", "task_id": task_id}
        return state
    if not state.get("coverage_retried"):
        # 第一次发现缺处置结果：回任务循环补充，不直接合成回复。
        state["coverage_retried"] = True
        state["coverage"] = {"status": "retry", "task_id": task_id}
        return state
    # 补过一次仍无法补齐：转人工/安全说明，不静默丢弃。
    state["coverage"] = {"status": "missing", "task_id": task_id}
    state["reply"] = SAFETY_REPLY
    state["mode"] = "done"
    state["route"] = "deterministic"
    state["handoff_reason"] = state.get("handoff_reason") or "任务缺少处置结果"
    return state


def coverage_route(state: ChatState) -> str:
    if (state.get("coverage") or {}).get("status") == "retry":
        return "resolve"
    return "respond"
