"""新主链（safety → route → think ⇄ act → verify → respond / handoff）的图状态。

会话持久化状态在 ``services.conversation_state``（tasks + facts）；节点只读写本轮
的 ``AgentState``，持久化由节点直接落库、由 ``agent/graph.py:run_chat`` 统一提交。
"""

from __future__ import annotations

from typing import TypedDict

# think 唯一允许的四种裁决，代码校验，模型不能自造。
THINK_ACTIONS = ("tool", "ask", "reply", "handoff")


class AgentState(TypedDict, total=False):
    # 本轮输入
    session_id: str
    message: str
    message_id: int | None
    history: list[dict]
    session_state: dict

    # 读到的会话状态（由 think 载入并回写）
    tasks: list[dict]
    facts: list[dict]
    pending_question: dict

    # safety
    safety_action: str  # pass / block / error
    safety_assessment: dict
    safety: dict  # 兼容 run_chat 返回字段

    # route
    route: str  # 本变更恒为 slow
    route_assessment: dict

    # think
    think_decision: str  # tool / ask / reply / handoff
    plan: dict  # {"tool": str, "args": dict}
    ask_intent: dict  # {type, slot, question_hint, options}
    reply_intent: dict  # {order_no, fields, anomaly}
    handoff_reason: str

    # act
    tool_result: dict  # {tool, ok, error, anomaly, data}
    act_count: int

    # verify
    problems: list[dict]
    material_pack: dict
    verify_passed: bool
    verify_bounces: int
    verify_result: dict

    # respond / handoff
    reply: str
    reply_mode: str  # reply / ask / block
    handoff: bool
    handoff_packet: dict

    # 收尾与返回
    intent: str
    mode: str
    scenario: str
    task_id: int | None
    active_task_id: int | None
    error: str
