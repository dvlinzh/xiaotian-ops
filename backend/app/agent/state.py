from __future__ import annotations

from typing import TypedDict


class ChatState(TypedDict, total=False):
    """七节点图（screen → rewrite → understand → lookup → verify → resolve → respond）之间传递的状态。

    会话级持久化字段（slots / mode / pending / flow / screening 标记）存放在 ``session_state``，
    由 ``run_chat`` 写入 ``chat_sessions.state``；节点只读写本轮的 ``ChatState``。
    """

    session_id: str
    message: str
    history: list[dict]
    session_state: dict

    # rewrite：语言重写与语义筛查（ADR-010）
    normalized_query: str
    rewrite_level: str
    rewrite_reason: str
    rewrite_text: str
    semantic_screen: dict
    screening: dict
    screening_stop: bool
    screening_handoff: bool
    screening_flag: dict

    # understand：意图与槽位
    intent: str
    phone: str | None
    order_no: str | None
    reason: str
    wants_human: bool
    emotion: str
    mode: str

    # lookup：后台查询结果
    order_id: int | None
    rule_id: int | None
    quote: dict | None
    missing: list[str]
    lookup_error: str

    # verify：三项核验与证据绑定
    verification: dict
    blocked: bool

    # resolve：决定
    ticket_id: int | None
    ticket_status: str | None
    ticket_reused: bool
    pending_human_resolved: bool
    pending_human_cleared: bool
    handoff: bool
    handoff_reason: str
    clarify_count: int

    # respond：回复与路由（deterministic / llm / template）
    reply: str
    route: str
