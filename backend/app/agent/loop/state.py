"""9 节点 loop 的图状态。

会话持久化状态在 ``conversation_state``（tasks + facts），节点只读写本轮的
``LoopState``；runner 负责在轮次结束时落库。
"""

from __future__ import annotations

from typing import TypedDict


class LoopState(TypedDict, total=False):
    session_id: str
    message: str
    message_id: int | None
    history: list[dict]
    session_state: dict

    # route 载入的会话状态
    conversation: dict
    tasks: list[dict]
    facts: list[dict]
    previous_pending: dict

    # safety
    safety: dict
    safety_action: str  # pass / block / clarify / handoff

    # route
    route: str  # fast / slow
    fast_path: bool
    plan: dict

    # planner / act / reflect
    turn: dict
    step_index: int
    observations: list[dict]
    tool_result: dict
    act_count: int
    reflect_count: int
    replan_count: int
    retried_steps: list[int]
    retry_counts: dict[str, int]
    touched_task_ids: list[int]
    replan: bool
    plan_done: bool
    answered_task_ids: list[int]

    # verify
    verify_result: dict
    verify_passed: bool
    verify_bounces: int

    # respond / output_guard
    reply: str
    reply_mode: str
    reply_meta: dict
    guard_rewrites: int

    # handoff
    handoff: bool
    handoff_reason: str
    handoff_card: dict

    # 收尾与返回
    intent: str
    mode: str
    scenario: str
    task_id: int | None
    active_task_id: int | None
    primary_task_id: int | None
    ticket_id: int | None
    ticket_ids: list[int]
    ticket_status: str | None
    error: str
