"""会话回复方统计：这个会话到底是谁在回（AI / 人工 / 两者都有）。

会话历史与问题诊断的列表都要回答「谁回复的、哪个客服回复的」，
口径只在这里维护：bot 消息算 AI，agent 消息算人工，名字取 users.name。
"""

from __future__ import annotations

from typing import Iterable

BOT = "bot"
AGENT = "agent"

REPLY_MODES = ("none", "ai", "human", "mixed")


def reply_summary(
    entries: Iterable[tuple[str, int | None]],
    names: dict[int, str],
) -> dict:
    """按时间顺序过一遍 (role, actor_id)，算出回复方与参与的人工客服。

    entries 只关心 bot / agent 两种角色的消息，其它角色会被忽略；
    顺序按消息 id 升序，最后一条即「最后回复」。
    """
    bot_count = 0
    human_count = 0
    human_names: list[str] = []
    last_role = ""
    last_name = ""

    for role, actor_id in entries:
        if role == BOT:
            bot_count += 1
            last_role = "bot"
            last_name = ""
        elif role == AGENT:
            human_count += 1
            name = names.get(actor_id) if actor_id else ""
            if name and name not in human_names:
                human_names.append(name)
            last_role = "human"
            last_name = name or ""

    if bot_count and human_count:
        mode = "mixed"
    elif bot_count:
        mode = "ai"
    elif human_count:
        mode = "human"
    else:
        mode = "none"

    return {
        "reply_mode": mode,
        "bot_reply_count": bot_count,
        "human_reply_count": human_count,
        "human_reply_names": human_names,
        "last_reply_role": last_role,
        "last_reply_name": last_name,
    }


def empty_summary() -> dict:
    """没有消息时的空口径，保证前端拿到的字段永远齐全。"""
    return reply_summary((), {})
