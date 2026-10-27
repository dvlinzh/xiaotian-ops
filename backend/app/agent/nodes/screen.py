from __future__ import annotations

from sqlalchemy.orm import Session

from .. import screening
from ..state import ChatState
from ..text import is_unclear_input


def finish_screen_block(state: ChatState) -> None:
    state["blocked"] = True
    state["reply"] = screening.BLOCK_REPLY
    state["mode"] = "done"
    state["route"] = "deterministic"
    state["session_state"] = {"mode": "done"}
    state["screening_stop"] = True


def screen_node(state: ChatState, db: Session) -> ChatState:
    state["unclear_input"] = is_unclear_input(state["message"])
    # 词表筛查（第一层）：命中即拦，审计留痕，不调用模型。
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
        state["screening"] = {
            "action": "blocked",
            "category": hits[0]["category"],
            "source": "wordlist",
            "pattern_id": hits[0]["pattern_id"],
        }
        finish_screen_block(state)
    return state
