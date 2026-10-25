from __future__ import annotations

from sqlalchemy.orm import Session

from ....models import ConversationTask
from ...scenarios.base import ScenarioTurn
from ...scenarios.registry import card_for
from ...state import ChatState
from . import collect, confirm, evidence, handoff, open as open_handler, quote
from .context import ResolveContext


def resolve_node(state: ChatState, db: Session) -> ChatState:
    session_state = dict(state.get("session_state") or {})
    slots = dict(session_state.get("slots") or {})
    ctx = ResolveContext(
        db=db,
        state=state,
        session_state=session_state,
        slots=slots,
        message=state["message"],
    )

    # ---- 筛查低置信二次命中：转人工（有单即建，无单先收集） ------------
    if state.get("screening_handoff"):
        return handoff.handle_screening(ctx)

    # ---- 上一轮低置信转人工等待联系方式：拿到即建单 --------------------
    if session_state.get("pending_screening_handoff"):
        result = handoff.handle_pending_screening(ctx)
        if result is not None:
            return result

    if state.get("screening_stop") and not state.get("screening_handoff"):
        # 低置信澄清轮：reply 已在 rewrite 节点定好，直达 respond。
        return state

    if state.get("blocked") and state.get("reply"):
        return handoff.handle_blocked(ctx)

    pending_result = handoff.handle_pending_human(ctx)
    if pending_result is not None:
        return pending_result

    intent = state.get("intent", "other")

    # ---- 投诉 / 情绪升级：立即转人工 -----------------------
    if intent == "complaint" or state.get("emotion") == "angry":
        return handoff.handle_human_request(ctx)

    # ---- 明确要人：按真人接待继续，不向顾客宣布转接 ---------
    if state.get("wants_human"):
        return handoff.handle_persona_human(ctx)

    mode = state.get("mode") or session_state.get("mode", "collecting")

    # ---- 等待顾客确认退款 ---------------------------------------------
    if mode == "awaiting_confirmation":
        result = confirm.handle_confirmation(ctx)
        if result is not None:
            return result
        mode = "collecting"

    # ---- 等待顾客补充材料 ---------------------------------------------
    if mode == "awaiting_evidence":
        return evidence.handle_evidence(ctx)

    # ---- 场景卡分派：查单/改期/售前/行程走各自适配器 ---------
    card = card_for(state.get("scenario"))
    if card is not None and card.resolve is not None:
        task_id = state.get("task_id")
        task = db.get(ConversationTask, task_id) if task_id else None
        card.resolve(
            ScenarioTurn(
                db=db,
                state=state,
                task=task,
                session_state=session_state,
                slots=slots,
                message=state["message"],
            )
        )
        return state

    # ---- 非退款意图：改期/查单走固定话术，开放表达交给模型，含糊先澄清 ----
    if intent != "refund":
        return open_handler.handle_non_refund(ctx)

    # ---- 退款主流程 ----------------------------------------------------
    if state.get("missing"):
        return collect.handle_missing(ctx)

    if state.get("lookup_error") == "not_found":
        return collect.handle_not_found(ctx)

    if state.get("lookup_error") == "no_rule":
        return handoff.handle_no_rule(ctx)

    return quote.handle_quote(ctx)
