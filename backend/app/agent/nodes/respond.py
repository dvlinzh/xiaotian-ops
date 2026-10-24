from __future__ import annotations

from sqlalchemy.orm import Session

from ..llm import ModelNotConfigured, chat_completion
from ..prompts import FALLBACK_OPEN_REPLY, respond_system
from ..state import ChatState


def respond_node(
    state: ChatState,
    db: Session,
    complete=chat_completion,
) -> ChatState:
    if state.get("reply"):
        state["route"] = state.get("route") or "deterministic"
        return state
    # 混合路由的开放表达分支：LLM 措辞受事实白名单约束，失败回落模板。
    try:
        reply = complete(
            db,
            [
                {"role": "system", "content": respond_system()},
                {"role": "user", "content": state["message"]},
            ],
            temperature=0.5,
        )
        state["reply"] = (reply or "").strip() or FALLBACK_OPEN_REPLY
        state["route"] = "llm"
    except ModelNotConfigured:
        state["reply"] = FALLBACK_OPEN_REPLY
        state["route"] = "template"
    except Exception:  # noqa: BLE001 - 模型失败回落模板
        state["reply"] = FALLBACK_OPEN_REPLY
        state["route"] = "template"
    return state
