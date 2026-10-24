from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from ..models import ChatSession, ConversationMessage, Order, RefundRule, Ticket, User
from ..services import conversations as conversation_service
from ..services.rules import RefundQuote, quote_refund
from ..services.tickets import add_event, create_ticket, transition_ticket, verify_snapshot
from . import screening
from .llm import ModelNotConfigured, chat_completion
from .rewrite import LEVEL_SKIPPED, extract_intent_slots, run_rewrite
from .state import ChatState
from .tools import build_ticket_content, get_order, get_refund_rule, handoff, reason_label

OPEN_ENDED_KEYWORDS = (
    "推荐",
    "好玩",
    "怎么样",
    "建议",
    "附近",
    "吃什么",
    "攻略",
    "介绍",
    "周末去哪",
    "天气",
    "聊聊",
)

FALLBACK_OPEN_REPLY = (
    "这个问题我这边主要帮您处理退款相关的事情。您可以继续告诉我退款诉求，"
    "或者回复「人工」，我帮您转给领导。"
)
HANDOFF_TARGET = "供应商/领导"


def _rule_snapshot(rule: RefundRule) -> dict:
    return {
        "id": rule.id,
        "version": rule.version,
        "policy_text": rule.policy_text,
        "source": rule.source,
        "refund_window_hours": rule.refund_window_hours,
        "fee_rate": float(rule.fee_rate or 0),
        "evidence_required": bool(rule.evidence_required),
        "evidence_types": list(rule.evidence_types or []),
    }


@dataclass(frozen=True)
class TicketCreation:
    ticket: Ticket
    created: bool


def _fallback_understand(message: str) -> dict:
    result = extract_intent_slots(message)
    if result["intent"] in (None, "cancel"):
        result["intent"] = "other"
    result["reason"] = result["reason"] or "other"
    result["wants_human"] = bool(result["wants_human"])
    result["emotion"] = result["emotion"] or "calm"
    return result


def _parse_json(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _understand(db: Session, state: ChatState) -> dict:
    # 意图识别读改写后的规范句（ADR-010）；原话仍作为兜底与槽位来源。
    message = state.get("normalized_query") or state["message"]
    history = state.get("history", [])
    system = (
        "你是客服对话理解器，只输出 JSON，不要回复顾客。JSON 字段："
        '{"intent":"refund|change|query|complaint|other",'
        '"phone":string|null,"order_no":string|null,'
        '"reason":"change_of_plan|illness|weather|consumed|other",'
        '"wants_human":boolean,"emotion":"calm|upset|angry"}。'
        "退款意图用 refund；改期用 change；查订单/进度用 query；投诉或明确要人用 complaint。"
        "多条诉求同时出现时，只要包含退款就优先 refund。"
        "只提取顾客明确说过的信息，不要编造手机号或订单号。"
    )
    messages = [{"role": "system", "content": system}]
    for item in history[-10:]:
        messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": message})
    fallback = _fallback_understand(message)
    try:
        raw = chat_completion(
            db, messages, temperature=0, response_format={"type": "json_object"}
        )
        parsed = _parse_json(raw) or {}
    except Exception:  # 模型未配置或调用失败：语言理解回落到关键词规则，不阻断确定性退款流程
        parsed = fallback
    if not parsed:
        parsed = fallback
    result = {
        "intent": parsed.get("intent") or fallback["intent"],
        "phone": (str(parsed.get("phone")).strip() if parsed.get("phone") else fallback["phone"]),
        "order_no": (str(parsed.get("order_no")).strip() if parsed.get("order_no") else fallback["order_no"]),
        "reason": parsed.get("reason") or fallback["reason"],
        "wants_human": bool(parsed.get("wants_human", fallback["wants_human"])),
        "emotion": parsed.get("emotion") or fallback["emotion"],
    }
    return result


def _is_open_ended(message: str) -> bool:
    return any(keyword in message for keyword in OPEN_ENDED_KEYWORDS)


def _get_supervisor(db: Session) -> User | None:
    return db.query(User).filter(User.role == "supervisor").first()


def _maybe_judge(db: Session, ticket: Ticket) -> None:
    """Jev 判断模型默认关闭；启用时只写 judge_status，不影响 blocked 与批准门禁。"""
    try:
        from .judge import judge_enabled, judge_summary

        if judge_enabled():
            judge_summary(db, ticket)
    except Exception:  # noqa: BLE001 - judge 故障不阻断工单
        ticket.judge_status = "judge_unavailable"


def _create_handoff_ticket(
    db: Session,
    order: Order,
    request: str,
    normalized: str,
    reason: str,
    session_id: str,
    note: str,
    *,
    intent: str = "complaint",
) -> TicketCreation:
    ticket = handoff(db, order, request, normalized, reason, session_id, note, intent=intent)
    if not getattr(ticket, "_created_this_call", True):
        return TicketCreation(ticket, False)
    supervisor = _get_supervisor(db)
    if ticket.assignee_id is None and supervisor is not None:
        ticket.assignee_id = supervisor.id
        ticket.assigned_at = datetime.utcnow()
        add_event(
            db, ticket, None, "assign", ticket.status, ticket.status, f"转主管：{supervisor.name}"
        )
    _maybe_judge(db, ticket)
    return TicketCreation(ticket, True)


def _create_refund_ticket(
    db: Session,
    order: Order,
    rule: RefundRule,
    quote,
    request: str,
    normalized: str,
    reason: str,
    session_id: str,
    status: str,
    evidence_status: str,
    note: str = "",
) -> TicketCreation:
    summary, facts, handoff = build_ticket_content(
        order, quote, reason, request, normalized, evidence_status, note
    )
    # bot 建单统一 new 起步，再经状态机到目标状态（缺口 #9）。
    ticket = create_ticket(
        db,
        order,
        rule,
        quote,
        request,
        normalized,
        reason,
        session_id=session_id,
        summary=summary,
        key_facts=facts,
        evidence_status=evidence_status,
        status="new",
        intent="refund",
        handoff_summary=handoff,
    )
    if not getattr(ticket, "_created_this_call", True):
        return TicketCreation(ticket, False)
    if status == "evidence_needed":
        transition_ticket(db, ticket, "bot_request_evidence", None)
    elif status == "escalated":
        transition_ticket(db, ticket, "bot_escalate", None)
    _maybe_judge(db, ticket)
    return TicketCreation(ticket, True)


def _finish_reused_ticket(
    state: ChatState,
    ticket: Ticket,
    slots: dict,
    note: str,
) -> ChatState:
    if ticket.status == "escalated":
        reply = "这个订单已有升级工单在人工处理，本次补充已记录在原工单。"
    elif ticket.status == "evidence_needed":
        reply = "这个订单已有待补材料的工单，本次补充已记录在原工单。"
    elif ticket.status == "refund_pending":
        reply = "这个订单已进入退款处理，本次补充已记录在原工单。"
    else:
        reply = "这个订单已有处理中的工单，本次补充已记录在原工单。"
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["pending_human_resolved"] = True
    explicit_human = bool(
        state.get("wants_human")
        or state.get("intent") == "complaint"
        or state.get("emotion") == "angry"
    )
    state["handoff"] = explicit_human or ticket.status in {
        "escalated",
        "evidence_needed",
    }
    state["handoff_reason"] = note if state["handoff"] else ""
    state["reply"] = reply
    state["mode"] = "done"
    state["route"] = "deterministic"
    state["session_state"] = {"mode": "done", "slots": slots}
    return state


def _merge_slots(state: ChatState) -> None:
    session_state = dict(state.get("session_state") or {})
    slots = dict(session_state.get("slots") or {})
    for key in ("phone", "order_no", "reason"):
        if state.get(key):  # type: ignore[literal-required]
            slots[key] = state[key]  # type: ignore[literal-required]
    session_state["slots"] = slots
    if state.get("intent") == "refund":
        session_state["flow"] = "refund"
    elif (
        session_state.get("flow") == "refund"
        and state.get("intent") in ("other",)
        and not state.get("wants_human")
    ):
        # 退款流程中的槽位补答通常不带退款关键词，继承会话里的退款意图。
        state["intent"] = "refund"
    state["session_state"] = session_state
    state["mode"] = session_state.get("mode", "collecting")


def build_graph(db: Session):
    def _finish_screen_block(state: ChatState) -> None:
        state["blocked"] = True
        state["reply"] = screening.BLOCK_REPLY
        state["mode"] = "done"
        state["route"] = "deterministic"
        state["session_state"] = {"mode": "done"}
        state["screening_stop"] = True

    def screen_node(state: ChatState) -> ChatState:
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
            _finish_screen_block(state)
        return state

    def rewrite_node(state: ChatState) -> ChatState:
        if state.get("blocked"):
            return state
        session_state = dict(state.get("session_state") or {})
        mode = session_state.get("mode", "collecting")
        if mode in ("awaiting_confirmation", "awaiting_evidence"):
            # 确认与材料阶段不调模型（Eng Review A1）：短答句不重写。
            state["normalized_query"] = state["message"]
            state["rewrite_level"] = LEVEL_SKIPPED
            state["rewrite_reason"] = f"mode:{mode}"
            state["rewrite_text"] = ""
            state["screening"] = {"action": "none"}
            return state
        result = run_rewrite(
            db,
            state["message"],
            state.get("history") or [],
            session_state.get("slots") or {},
            chat_completion,
        )
        state["normalized_query"] = result["normalized_query"]
        state["rewrite_level"] = result["level"]
        state["rewrite_reason"] = result["reason"]
        state["rewrite_text"] = result["text"]
        if result.get("semantic_unavailable"):
            screening.record_event(
                db,
                state["session_id"],
                category="semantic",
                source="model",
                action="semantic_unavailable",
                message=state["message"],
            )
        semantic = result.get("semantic")
        state["semantic_screen"] = semantic or {}
        if semantic:
            confidence = float(semantic.get("confidence") or 0.0)
            category = semantic.get("category") or ""
            if confidence >= screening.SEMANTIC_BLOCK_THRESHOLD:
                screening.record_event(
                    db,
                    state["session_id"],
                    category=category,
                    source="model",
                    action="blocked",
                    confidence=confidence,
                    message=state["message"],
                )
                state["screening"] = {
                    "action": "blocked",
                    "category": category,
                    "source": "model",
                    "confidence": confidence,
                }
                _finish_screen_block(state)
            else:
                already_asked = session_state.get("screening_clarify_asked") or session_state.get(
                    "pending_screening_handoff"
                )
                if already_asked:
                    # 同会话再次低置信（或已在收集联系方式）→ 转人工（Q22/Q30）。
                    screening.record_event(
                        db,
                        state["session_id"],
                        category=category,
                        source="model",
                        action="handoff",
                        confidence=confidence,
                        message=state["message"],
                    )
                    flag = {"category": category, "confidence": confidence}
                    state["screening"] = {"action": "handoff", **flag}
                    state["screening_handoff"] = True
                    state["screening_flag"] = flag
                    state["handoff_reason"] = (
                        f"疑似敏感内容（{category}，置信度 {confidence:.2f}）"
                    )
                else:
                    screening.record_event(
                        db,
                        state["session_id"],
                        category=category,
                        source="model",
                        action="clarified",
                        confidence=confidence,
                        message=state["message"],
                    )
                    state["screening"] = {
                        "action": "clarified",
                        "category": category,
                        "source": "model",
                        "confidence": confidence,
                    }
                    state["reply"] = screening.CLARIFY_REPLY
                    state["route"] = "deterministic"
                    state["mode"] = "collecting"
                    session_state["screening_clarify_asked"] = True
                    state["session_state"] = session_state
                    state["screening_stop"] = True
        else:
            state["screening"] = {"action": "none"}
        return state

    def understand_node(state: ChatState) -> ChatState:
        if state.get("blocked") or state.get("screening_stop"):
            return state
        session_state = dict(state.get("session_state") or {})
        mode = session_state.get("mode", "collecting")
        if mode in ("awaiting_confirmation", "awaiting_evidence"):
            # 确认与材料阶段不调模型；只做关键词槽位抽取，支持中途改单。
            extracted = extract_intent_slots(state["message"])
            extracted_intent = extracted.get("intent")
            if extracted_intent:
                state["intent"] = str(extracted_intent)
            if extracted.get("wants_human") is not None:
                state["wants_human"] = bool(extracted["wants_human"])
            if extracted.get("emotion"):
                state["emotion"] = str(extracted["emotion"])
            slots = dict(session_state.get("slots") or {})
            for key in ("phone", "order_no"):
                if extracted.get(key):
                    state[key] = extracted[key]  # type: ignore[literal-required]
                    slots[key] = extracted[key]
            explicit_reason = extracted.get("reason")
            if mode == "awaiting_confirmation" and explicit_reason:
                state["reason"] = explicit_reason
                slots["reason"] = explicit_reason
                pending = session_state.get("pending") or {}
                if pending and explicit_reason != pending.get("reason"):
                    session_state.pop("pending", None)
                    session_state["mode"] = "collecting"
                    mode = "collecting"
            session_state["slots"] = slots
            state["intent"] = state.get("intent") or session_state.get("flow", "refund")
            state["mode"] = mode
            state["session_state"] = session_state
            return state
        state.update(_understand(db, state))
        _merge_slots(state)
        return state

    def lookup_node(state: ChatState) -> ChatState:
        if state.get("blocked") or state.get("screening_stop"):
            return state
        if state.get("mode") == "awaiting_evidence":
            return state
        if state.get("intent") != "refund":
            return state
        session_state = state.get("session_state") or {}
        slots = session_state.get("slots") or {}
        missing = [key for key in ("phone", "order_no") if not slots.get(key)]
        if missing:
            state["missing"] = missing
            return state
        order = get_order(db, slots.get("order_no"), slots.get("phone"))
        if order is None:
            state["lookup_error"] = "not_found"
            return state
        state["order_id"] = order.id
        rule = get_refund_rule(db, order.product_id)
        if rule is None:
            state["lookup_error"] = "no_rule"
            return state
        quote = quote_refund(order, rule)
        state["rule_id"] = rule.id
        state["quote"] = asdict(quote)
        return state

    def verify_node(state: ChatState) -> ChatState:
        if state.get("blocked") or state.get("screening_stop") or not state.get("quote"):
            return state
        order = db.get(Order, state["order_id"])
        rule = db.get(RefundRule, state["rule_id"])
        quote = RefundQuote(**state["quote"])
        verification = verify_snapshot(
            order,
            rule,
            quote,
            order_id=state.get("order_id"),
            refundable_amount=quote.refundable_amount,
            rule_version=quote.rule_version,
        )
        state["verification"] = verification
        if not (
            verification["order_match"]
            and verification["amount_match"]
            and verification["policy_version_match"]
        ):
            state["blocked"] = True
            notes = "；".join(verification.get("notes") or [])
            state["handoff_reason"] = f"三项核验不一致（{notes}）" if notes else "三项核验不一致"
            state["reply"] = "这笔订单的核验信息对不上，我已经帮您转给领导人工确认，请稍等。"
            state["mode"] = "done"
        return state

    def resolve_node(state: ChatState) -> ChatState:
        session_state = dict(state.get("session_state") or {})
        slots = dict(session_state.get("slots") or {})

        def contact_prompt() -> str:
            missing = [key for key in ("phone", "order_no") if not slots.get(key)]
            if "phone" in missing and "order_no" in missing:
                return "麻烦您把手机号和订单号发我一下，我帮您核实订单。"
            if "phone" in missing:
                return "还需要手机号哦，麻烦把下单手机号发我一下。"
            if "order_no" in missing:
                return "还需要订单号哦，您可以在「我的订单」里找到它。"
            return "没查到这个手机号和订单号对应的订单，麻烦核对后再发我一次。"

        # ---- 筛查低置信二次命中：转人工（有单即建，无单先收集） ------------
        if state.get("screening_handoff"):
            message = state["message"]
            note = state.get("handoff_reason") or "疑似敏感内容"
            flag = state.get("screening_flag") or {}
            order = get_order(db, slots.get("order_no"), slots.get("phone"))
            if order:
                creation = _create_handoff_ticket(
                    db,
                    order,
                    message,
                    message[:200],
                    state.get("reason", "other"),
                    state["session_id"],
                    note,
                )
                ticket = creation.ticket
                if not creation.created:
                    return _finish_reused_ticket(state, ticket, slots, note)
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["handoff"] = True
                state["reply"] = "理解。我已经把您的情况记录下来交给领导，他们会尽快接手处理。"
                state["mode"] = "done"
                new_session = {"mode": "done", "slots": slots}
            else:
                state["reply"] = contact_prompt()
                state["mode"] = "collecting"
                new_session = {
                    "mode": "collecting",
                    "slots": slots,
                    "screening_clarify_asked": True,
                    "pending_screening_handoff": True,
                    "screening_flag": flag,
                    "handoff_reason": note,
                }
            state["route"] = "deterministic"
            state["session_state"] = new_session
            return state

        # ---- 上一轮低置信转人工等待联系方式：拿到即建单 --------------------
        if session_state.get("pending_screening_handoff"):
            order = get_order(db, slots.get("order_no"), slots.get("phone"))
            if order:
                flag = state.get("screening_flag") or session_state.get("screening_flag") or {}
                note = state.get("handoff_reason") or session_state.get("handoff_reason") or (
                    f"疑似敏感内容（{flag.get('category', '未知类别')}）"
                )
                creation = _create_handoff_ticket(
                    db,
                    order,
                    state["message"],
                    state["message"][:200],
                    state.get("reason", "other"),
                    state["session_id"],
                    note,
                )
                ticket = creation.ticket
                if not creation.created:
                    return _finish_reused_ticket(state, ticket, slots, note)
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["handoff"] = True
                state["handoff_reason"] = note
                state["reply"] = (
                    "好的，我帮您把情况转给领导处理，他们会尽快跟进。"
                )
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            state["reply"] = contact_prompt()
            state["mode"] = "collecting"
            state["route"] = "deterministic"
            session_state["mode"] = "collecting"
            session_state["slots"] = slots
            state["session_state"] = session_state
            return state

        if state.get("screening_stop") and not state.get("screening_handoff"):
            # 低置信澄清轮：reply 已在 rewrite 节点定好，直达 respond。
            return state

        if state.get("blocked") and state.get("reply"):
            # 核验不一致：不生成可批准工单，但必须转人工并附上差异（refund-intake 规格要求）。
            if state.get("handoff_reason") and state.get("order_id"):
                order = db.get(Order, state["order_id"])
                if order:
                    creation = _create_handoff_ticket(
                        db,
                        order,
                        state["message"],
                        state["message"][:200],
                        state.get("reason", "other"),
                        state["session_id"],
                        state["handoff_reason"],
                    )
                    ticket = creation.ticket
                    if not creation.created:
                        return _finish_reused_ticket(
                            state, ticket, slots, state["handoff_reason"]
                        )
                    state["ticket_id"] = ticket.id
                    state["ticket_status"] = ticket.status
                    state["handoff"] = True
            return state

        pending_human = session_state.get("pending_human_request")
        if isinstance(pending_human, dict):
            withdrawal = any(
                key in state["message"]
                for key in (
                    "不用人工",
                    "不要人工",
                    "不想人工",
                    "不想找人工",
                    "不需要人工",
                    "取消人工",
                    "撤回人工",
                    "不用了",
                    "算了",
                )
            )
            if withdrawal:
                session_state.pop("pending_human_request", None)
                state["pending_human_cleared"] = True
                state["reply"] = "好的，已撤回人工请求。还需要我帮您处理退款吗？"
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state

            extracted = extract_intent_slots(state["message"])
            if not extracted.get("phone") and not extracted.get("order_no"):
                session_state.pop("pending_human_request", None)
                state["pending_human_cleared"] = True
                state["session_state"] = session_state
                pending_human = None

        if isinstance(pending_human, dict):
            order = get_order(db, slots.get("order_no"), slots.get("phone"))
            if order:
                note = str(pending_human.get("note") or "顾客要求人工")
                creation = _create_handoff_ticket(
                    db,
                    order,
                    str(pending_human.get("request") or state["message"]),
                    str(pending_human.get("normalized") or state["message"][:200]),
                    str(pending_human.get("reason") or state.get("reason", "other")),
                    state["session_id"],
                    note,
                )
                ticket = creation.ticket
                if not creation.created:
                    return _finish_reused_ticket(state, ticket, slots, note)
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["handoff"] = True
                state["handoff_reason"] = note
                state["pending_human_resolved"] = True
                state["reply"] = "好的，我帮您把情况转给领导处理，他们会尽快跟进。"
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            state["reply"] = contact_prompt()
            state["mode"] = "collecting"
            state["route"] = "deterministic"
            session_state["mode"] = "collecting"
            session_state["slots"] = slots
            session_state["pending_human_request"] = pending_human
            state["session_state"] = session_state
            return state

        mode = state.get("mode") or session_state.get("mode", "collecting")
        message = state["message"]
        request = message

        if state.get("wants_human") or state.get("intent") == "complaint" or state.get("emotion") == "angry":
            order = get_order(db, slots.get("order_no"), slots.get("phone"))
            if order:
                creation = _create_handoff_ticket(
                    db,
                    order,
                    message,
                    message[:200],
                    state.get("reason", "other"),
                    state["session_id"],
                    "顾客明确要求人工或投诉",
                )
                ticket = creation.ticket
                if not creation.created:
                    return _finish_reused_ticket(
                        state, ticket, slots, "顾客明确要求人工或投诉"
                    )
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["handoff"] = True
                state["handoff_reason"] = "顾客明确要求人工或投诉"
            state["reply"] = (
                "理解您的心情。我已经把您的情况记录下来交给领导，他们会尽快接手处理。"
                if order
                else contact_prompt()
            )
            state["mode"] = "done" if order else "collecting"
            state["route"] = "deterministic"
            state["session_state"] = {"mode": state["mode"], "slots": slots}
            if not order:
                state["session_state"]["pending_human_request"] = {
                    "request": message,
                    "normalized": message[:200],
                    "reason": state.get("reason", "other"),
                    "note": "顾客明确要求人工或投诉",
                }
            return state

        # ---- 等待顾客确认退款 ---------------------------------------------
        if mode == "awaiting_confirmation":
            pending = session_state.get("pending") or {}
            changed = bool(pending) and (
                (state.get("order_no") and state["order_no"] != pending.get("order_no"))
                or (state.get("phone") and state["phone"] != pending.get("phone"))
            )
            if not changed:
                if any(k in message for k in ("不退", "取消", "算了", "先不")):
                    state["reply"] = "好的，这次先不申请退款。如果之后需要，随时告诉我。"
                    state["mode"] = "done"
                    state["route"] = "deterministic"
                    state["session_state"] = {"mode": "done", "slots": slots}
                    return state
                if "确认" in message and "不" not in message:
                    order = db.get(Order, state.get("order_id"))
                    rule = db.get(RefundRule, state.get("rule_id"))
                    current_quote = (
                        RefundQuote(**state["quote"]) if state.get("quote") else None
                    )
                    if not order or not rule or current_quote is None:
                        state["reply"] = "订单信息已失效，麻烦重新提供手机号和订单号，我再帮您查一次。"
                        state["mode"] = "collecting"
                        state["session_state"] = {"mode": "collecting", "slots": slots}
                        return state
                    reason = str(pending.get("reason") or state.get("reason", "other"))
                    request_message = str(pending.get("request") or request)
                    normalized = str(
                        pending.get("normalized")
                        or f"退款：订单 {order.order_no}，原因 {reason_label(reason)}"
                    )
                    fresh_pending = {
                        "order_id": order.id,
                        "order_no": order.order_no,
                        "phone": order.customer_phone,
                        "rule_id": rule.id,
                        "reason": reason,
                        "request": request_message,
                        "normalized": normalized,
                        "quote": asdict(current_quote),
                        "rule_snapshot": _rule_snapshot(rule),
                    }
                    decision_changed = (
                        not pending
                        or pending.get("order_id") != order.id
                        or pending.get("rule_id") != rule.id
                        or pending.get("quote") != fresh_pending["quote"]
                        or pending.get("rule_snapshot") != fresh_pending["rule_snapshot"]
                    )
                    if decision_changed:
                        state["reply"] = (
                            f"退款条件有变化：{current_quote.reason}。"
                            f"最新可退 ¥{current_quote.refundable_amount:.2f}，"
                            "请重新回复「确认退款」；如果先不退，回复「先不退」。"
                        )
                        state["mode"] = "awaiting_confirmation"
                        state["route"] = "deterministic"
                        state["session_state"] = {
                            "mode": "awaiting_confirmation",
                            "slots": slots,
                            "pending": fresh_pending,
                        }
                        return state
                    if reason in ("illness", "weather", "consumed") or rule.evidence_required:
                        ticket_status = "evidence_needed"
                        evidence_status = "requested"
                        note = "例外情形，需材料后转人工"
                    elif not current_quote.eligible:
                        ticket_status = "escalated"
                        evidence_status = "none"
                        note = "规则判定不可退或可退金额为 0，转人工"
                    else:
                        ticket_status = "new"
                        evidence_status = "none"
                        note = ""
                    creation = _create_refund_ticket(
                        db,
                        order,
                        rule,
                        current_quote,
                        request_message,
                        normalized,
                        reason,
                        state["session_id"],
                        ticket_status,
                        evidence_status,
                        note,
                    )
                    ticket = creation.ticket
                    if not creation.created:
                        return _finish_reused_ticket(
                            state, ticket, slots, "订单已有处理中的退款工单"
                        )
                    state["ticket_id"] = ticket.id
                    state["ticket_status"] = ticket.status
                    state["route"] = "deterministic"
                    if ticket_status == "evidence_needed":
                        evidence_types = "、".join(
                            rule.evidence_types or ["就诊记录", "就医付款凭证"]
                        )
                        state["reply"] = (
                            f"退款条件已重新确认。请提供证明材料，比如{evidence_types}，"
                            "我帮您一起交给领导。"
                        )
                        state["handoff"] = True
                        state["handoff_reason"] = note
                        state["mode"] = "awaiting_evidence"
                        state["session_state"] = {
                            "mode": "awaiting_evidence",
                            "slots": slots,
                            "ticket_id": ticket.id,
                        }
                    elif ticket_status == "escalated":
                        state["reply"] = (
                            f"最新结果：{current_quote.reason}。"
                            "我已把情况转给领导人工判断，请稍等。"
                        )
                        state["handoff"] = True
                        state["handoff_reason"] = note
                        state["mode"] = "done"
                        state["session_state"] = {"mode": "done", "slots": slots}
                    else:
                        state["reply"] = (
                            f"好的，已经帮您把退款申请整理好交给{HANDOFF_TARGET}了。"
                            f"工单号 {ticket.ticket_no}，稍后会有工作人员帮您处理。"
                        )
                        state["mode"] = "done"
                        state["session_state"] = {"mode": "done", "slots": slots}
                    return state
                state["reply"] = (
                    "您确认的话回复「确认退款」，我帮您生成退款申请；如果先不退，回复「先不退」。"
                )
                state["mode"] = "awaiting_confirmation"
                state["route"] = "deterministic"
                state["session_state"] = {
                    "mode": "awaiting_confirmation",
                    "slots": slots,
                    "pending": pending,
                }
                return state
            # 顾客中途改了手机号或订单号：丢掉旧报价，按新槽位重新查。
            session_state.pop("pending", None)
            session_state["mode"] = "collecting"
            mode = "collecting"

        # ---- 等待顾客补充材料 ---------------------------------------------
        if mode == "awaiting_evidence":
            ticket = db.get(Ticket, session_state.get("ticket_id"))
            if not ticket:
                state["reply"] = "工单信息已失效，麻烦重新提供手机号和订单号。"
                state["mode"] = "collecting"
                state["session_state"] = {"mode": "collecting", "slots": slots}
                return state
            fabrication = any(
                k in message for k in ("编", "假的", "骗", "不想找", "懒得", "不准备找", "没打算找")
            )
            refusal = any(
                k in message
                for k in (
                    "没有",
                    "提供不了",
                    "开不出",
                    "找不到",
                    "算了",
                    "不想找",
                    "懒得",
                    "不准备找",
                    "没打算找",
                )
            )
            evidence_signal = any(
                k in message
                for k in ("已发", "发了", "发过去", "发送了", "发送过", "上传了", "传了", "提交了")
            )
            if fabrication:
                ticket.evidence_status = "suspected_fabrication"
                transition_ticket(
                    db,
                    ticket,
                    "escalate",
                    None,
                    note="疑似编造材料，停止追问，转主管判断",
                )
                state["reply"] = (
                    "好的，我不再追问材料了。已经把您的情况写清楚交给领导，他们会根据实际情况处理。"
                )
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            if refusal:
                if not session_state.get("evidence_asked_once"):
                    state["reply"] = (
                        "理解。这边需要您再试着提供一下证明材料哦，比如就诊记录、就医付款凭证；"
                        "如果确实没有，也请告诉我，我帮您把情况写清楚交给领导判断。"
                    )
                    state["mode"] = "awaiting_evidence"
                    state["route"] = "deterministic"
                    state["session_state"] = {
                        "mode": "awaiting_evidence",
                        "slots": slots,
                        "ticket_id": ticket.id,
                        "evidence_asked_once": True,
                    }
                    return state
                ticket.evidence_status = "asked_once_not_provided"
                transition_ticket(
                    db,
                    ticket,
                    "escalate",
                    None,
                    note="追问一次仍未提供材料，停止追问，转主管判断",
                )
                state["reply"] = (
                    "好的，我不再追问材料了。已经把您的情况写清楚交给领导，他们会根据实际情况处理。"
                )
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            if evidence_signal:
                files = [
                    item for item in (ticket.evidence_items or []) if item.get("file_id")
                ]
                if not files:
                    # 顾客只在文字里说「发了」但没有真实文件：不伪造材料记录，继续请对方发图。
                    state["reply"] = (
                        "我这边还没有收到图片哦，麻烦点输入框旁边的「图片」把材料发给我；"
                        "如果实在不方便拍，也可以把情况用文字描述一下。"
                    )
                    state["mode"] = "awaiting_evidence"
                    state["route"] = "deterministic"
                    state["session_state"] = {
                        "mode": "awaiting_evidence",
                        "slots": slots,
                        "ticket_id": ticket.id,
                        "evidence_asked_once": session_state.get("evidence_asked_once", False),
                    }
                    return state
                ticket.evidence_status = "provided"
                if ticket.status == "evidence_needed":
                    # 状态机：evidence_needed → in_review（材料补齐），人工后续判断是否升级。
                    transition_ticket(db, ticket, "evidence_provided", None, note="顾客已上传证明材料")
                state["reply"] = (
                    "收到，材料我这边已经收到，会连同您的情况说明一起交给供应商/领导，"
                    "他们会尽快帮您处理。"
                )
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            state["reply"] = "您方便的话，把证明材料拍成图片发给我就好，比如就诊记录、就医付款凭证。"
            state["mode"] = "awaiting_evidence"
            state["route"] = "deterministic"
            state["session_state"] = {
                "mode": "awaiting_evidence",
                "slots": slots,
                "ticket_id": ticket.id,
                "evidence_asked_once": session_state.get("evidence_asked_once", False),
            }
            return state

        intent = state.get("intent", "other")

        # ---- 非退款意图：改期/查单走固定话术，开放表达交给模型，含糊先澄清 ----
        if intent != "refund":
            if intent in ("change", "query"):
                state["reply"] = (
                    "改期、查订单这类需求目前还需要人工帮您处理，您可以回复「人工」，我帮您转给领导。"
                )
                state["mode"] = "done"
                state["route"] = "deterministic"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            if _is_open_ended(message):
                # 混合路由：开放表达交给 LLM，reply 留空由 respond 节点生成。
                state["route"] = "llm"
                state["mode"] = "done"
                state["session_state"] = {"mode": "done", "slots": slots}
                return state
            clarify_count = int(session_state.get("clarify_count") or 0) + 1
            if clarify_count <= 2:
                state["reply"] = (
                    "我这边主要帮您处理退款相关的问题。您是想咨询退款，还是需要我帮您转给领导？"
                )
                state["mode"] = "collecting"
                state["route"] = "deterministic"
                state["session_state"] = {
                    "mode": "collecting",
                    "slots": slots,
                    "clarify_count": clarify_count,
                }
                return state
            order = get_order(db, slots.get("order_no"), slots.get("phone"))
            if order:
                creation = _create_handoff_ticket(
                    db,
                    order,
                    message,
                    message[:200],
                    state.get("reason", "other"),
                    state["session_id"],
                    "连续两轮无法澄清意图，转人工",
                )
                ticket = creation.ticket
                if not creation.created:
                    return _finish_reused_ticket(
                        state, ticket, slots, "连续两轮无法澄清意图"
                    )
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["handoff"] = True
                state["handoff_reason"] = "连续两轮无法澄清意图"
                state["reply"] = "好的，我帮您把情况转给领导处理，他们会尽快跟进。"
                state["mode"] = "done"
            else:
                state["reply"] = contact_prompt()
                state["mode"] = "collecting"
            state["route"] = "deterministic"
            state["session_state"] = {"mode": state["mode"], "slots": slots}
            if not order:
                state["session_state"]["pending_human_request"] = {
                    "request": message,
                    "normalized": message[:200],
                    "reason": state.get("reason", "other"),
                    "note": "连续两轮无法澄清意图，转人工",
                }
            return state

        # ---- 退款主流程 ----------------------------------------------------
        missing = state.get("missing") or []
        if missing:
            if "phone" in missing and "order_no" in missing:
                state["reply"] = "麻烦您把手机号和订单号发我一下，我帮您查查这笔订单～"
            elif "phone" in missing:
                state["reply"] = "还需要手机号哦，麻烦把下单手机号发我一下。"
            else:
                state["reply"] = "还需要订单号哦，您可以在「我的订单」里找到它。"
            state["mode"] = "collecting"
            state["route"] = "deterministic"
            state["session_state"] = {"mode": "collecting", "slots": slots}
            return state

        if state.get("lookup_error") == "not_found":
            state["reply"] = "没查到这个订单，麻烦核对一下手机号和订单号，或者告诉我订单号在哪看到的。"
            state["mode"] = "collecting"
            state["route"] = "deterministic"
            state["session_state"] = {"mode": "collecting", "slots": slots}
            return state

        if state.get("lookup_error") == "no_rule":
            order = db.get(Order, state.get("order_id"))
            if order:
                creation = _create_handoff_ticket(
                    db,
                    order,
                    message,
                    message[:200],
                    state.get("reason", "other"),
                    state["session_id"],
                    "该产品查不到退款规则，转人工",
                )
                ticket = creation.ticket
                if not creation.created:
                    return _finish_reused_ticket(
                        state, ticket, slots, "该产品查不到退款规则，转人工"
                    )
                state["ticket_id"] = ticket.id
                state["ticket_status"] = ticket.status
                state["handoff"] = True
                state["handoff_reason"] = "该产品查不到退款规则"
            state["reply"] = "这个产品暂时查不到退款规则，我已经帮您转给领导确认，请稍等。"
            state["mode"] = "done"
            state["route"] = "deterministic"
            state["session_state"] = {"mode": "done", "slots": slots}
            return state

        if not state.get("quote"):
            return state

        order = db.get(Order, state["order_id"])
        rule = db.get(RefundRule, state["rule_id"])
        quote = RefundQuote(**state["quote"])
        reason = state.get("reason", "other")
        normalized = f"退款：订单 {order.order_no}，原因 {reason_label(reason)}"

        if reason in ("illness", "weather", "consumed") or rule.evidence_required:
            creation = _create_refund_ticket(
                db,
                order,
                rule,
                quote,
                message,
                normalized,
                reason,
                state["session_id"],
                "evidence_needed",
                "requested",
                "例外情形，需材料后转人工",
            )
            ticket = creation.ticket
            if not creation.created:
                return _finish_reused_ticket(
                    state, ticket, slots, "例外情形，需材料后转人工"
                )
            evidence_types = "、".join(rule.evidence_types or ["就诊记录", "就医付款凭证"])
            state["reply"] = (
                f"先别着急。这个产品的退款需要提供证明材料，比如{evidence_types}。"
                "您方便发图片给我吗？我帮您一起交给领导。"
            )
            state["ticket_id"] = ticket.id
            state["ticket_status"] = ticket.status
            state["handoff"] = True
            state["handoff_reason"] = "例外情形，需材料后转人工"
            state["mode"] = "awaiting_evidence"
            state["route"] = "deterministic"
            state["session_state"] = {
                "mode": "awaiting_evidence",
                "slots": slots,
                "ticket_id": ticket.id,
            }
            return state

        if not quote.eligible:
            creation = _create_refund_ticket(
                db,
                order,
                rule,
                quote,
                message,
                normalized,
                reason,
                state["session_id"],
                "escalated",
                "none",
                "规则判定不可退或可退金额为 0，转人工",
            )
            ticket = creation.ticket
            if not creation.created:
                return _finish_reused_ticket(
                    state,
                    ticket,
                    slots,
                    "规则判定不可退或可退金额为 0，转人工",
                )
            state["reply"] = (
                f"查到了：{quote.reason}。这个金额我这边改不了，"
                "但我可以把您的情况和诉求整理给领导，让他们帮您看看。"
            )
            state["ticket_id"] = ticket.id
            state["ticket_status"] = ticket.status
            state["mode"] = "done"
            state["route"] = "deterministic"
            state["session_state"] = {"mode": "done", "slots": slots}
            return state

        pending = {
            "order_id": order.id,
            "order_no": order.order_no,
            "phone": order.customer_phone,
            "rule_id": rule.id,
            "reason": reason,
            "request": message,
            "normalized": normalized,
            "quote": asdict(quote),
            "rule_snapshot": _rule_snapshot(rule),
        }
        state["reply"] = (
            f"查到了：订单 {order.order_no}，{order.product.name}，实付 ¥{order.paid_amount:.2f}。"
            f"{quote.policy_text} 按规则可退 ¥{quote.refundable_amount:.2f}。"
            "您确认的话回复「确认退款」，我帮您生成退款申请；如果先不退，回复「先不退」。"
        )
        state["mode"] = "awaiting_confirmation"
        state["route"] = "deterministic"
        state["session_state"] = {
            "mode": "awaiting_confirmation",
            "slots": slots,
            "pending": pending,
        }
        return state

    def respond_node(state: ChatState) -> ChatState:
        if state.get("reply"):
            state["route"] = state.get("route") or "deterministic"
            return state
        # 混合路由的开放表达分支：LLM 措辞受事实白名单约束，失败回落模板。
        fact_lines = [
            "本店只处理退款相关咨询。",
            "退款能否办理、能退多少，必须先查后台订单与产品规则，不能提前承诺。",
            "顾客需要人工时，回复「人工」即可转给领导。",
        ]
        try:
            reply = chat_completion(
                db,
                [
                    {
                        "role": "system",
                        "content": (
                            "你是本地宝「天天周末」的客服助手，用简短口语回答。"
                            "只依据以下事实，不编造订单、金额或政策，不承诺退款：\n"
                            + "\n".join(f"- {line}" for line in fact_lines)
                        ),
                    },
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

    graph = StateGraph(ChatState)
    graph.add_node("screen", screen_node)
    graph.add_node("rewrite", rewrite_node)
    graph.add_node("understand", understand_node)
    graph.add_node("lookup", lookup_node)
    graph.add_node("verify", verify_node)
    graph.add_node("resolve", resolve_node)
    graph.add_node("respond", respond_node)
    graph.add_edge(START, "screen")
    graph.add_edge("screen", "rewrite")
    graph.add_edge("rewrite", "understand")
    graph.add_edge("understand", "lookup")
    graph.add_edge("lookup", "verify")
    graph.add_edge("verify", "resolve")
    graph.add_edge("resolve", "respond")
    graph.add_edge("respond", END)
    return graph.compile()


def run_chat(db: Session, session_id: str | None, message: str) -> dict:
    session_id = session_id or f"S-{uuid.uuid4().hex[:10]}"
    session = db.get(ChatSession, session_id)
    if session is None:
        session = conversation_service.create_session(db, session_id)
    elif session.handling_mode == "closed":
        conversation_service.reopen(db, session)

    history_rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.created_at.asc())
        .all()
    )
    history = [{"role": row.role, "content": row.content} for row in history_rows]

    user_message = ConversationMessage(session_id=session_id, role="user", content=message)
    db.add(user_message)
    db.flush()
    user_message_id = user_message.id
    session.last_message_at = datetime.utcnow()
    session.unread_for_agent = (session.unread_for_agent or 0) + 1
    conversation_service.refresh_session(db, session, message)

    if session.handling_mode in ("human", "waiting_human"):
        # 人工接管后 AI 停发；顾客消息只落库，由客服回复。
        db.commit()
        return {
            "session_id": session_id,
            "reply": "",
            "ticket_id": None,
            "ticket_status": None,
            "intent": session.intent,
            "mode": (session.state or {}).get("mode"),
            "blocked": False,
            "route": "human",
            "handoff": session.handling_mode == "waiting_human",
            "handling_mode": session.handling_mode,
            "message_id": user_message_id,
            "reply_message_id": None,
            "rewrite_level": LEVEL_SKIPPED,
            "rewrite_reason": "human_mode",
            "rewrite_text": message,
            "screening": {"action": "none"},
        }

    if (session.state or {}).get("escalated_handback"):
        reply = (
            "这笔申请已由主管人工跟进。我只能帮您解释当前状态，"
            "不能重复转交或承诺退款结果，请等待人工继续处理。"
        )
        bot_message = ConversationMessage(
            session_id=session_id,
            role="bot",
            content=reply,
        )
        db.add(bot_message)
        db.flush()
        conversation_service.refresh_session(db, session, message)
        db.commit()
        return {
            "session_id": session_id,
            "reply": reply,
            "ticket_id": None,
            "ticket_status": None,
            "intent": session.intent,
            "mode": (session.state or {}).get("mode"),
            "blocked": False,
            "route": "template",
            "handoff": False,
            "handling_mode": "ai",
            "message_id": user_message_id,
            "reply_message_id": bot_message.id,
            "rewrite_level": LEVEL_SKIPPED,
            "rewrite_reason": "escalated_handback",
            "rewrite_text": message,
            "screening": {"action": "none"},
        }

    # 先把顾客消息提交，模型生成期间客服可以接管；接管后本轮 bot 消息丢弃。
    db.commit()

    graph = build_graph(db)
    initial: ChatState = {
        "session_id": session_id,
        "message": message,
        "history": history,
        "session_state": session.state or {},
    }
    result = graph.invoke(initial)
    reply = result.get("reply") or "抱歉，我这边没有理解，麻烦再说一遍。"
    session = db.get(ChatSession, session_id)

    guard = (
        db.query(ChatSession)
        .filter(ChatSession.session_id == session_id, ChatSession.handling_mode == "ai")
        .update({ChatSession.last_message_at: datetime.utcnow()}, synchronize_session=False)
    )
    reply_message_id = None
    handling_mode = session.handling_mode
    if guard:
        previous_state = session.state or {}
        new_state = result.get("session_state") or {}
        if previous_state.get("flow") and not new_state.get("flow"):
            new_state["flow"] = previous_state["flow"]
        if (
            previous_state.get("pending_human_request")
            and not result.get("pending_human_resolved")
            and not result.get("pending_human_cleared")
            and not new_state.get("pending_human_request")
        ):
            new_state["pending_human_request"] = previous_state["pending_human_request"]
        if (
            result.get("intent") == "refund"
            and new_state.get("mode") in ("collecting", "awaiting_confirmation", "awaiting_evidence")
            and not new_state.get("flow")
        ):
            new_state["flow"] = "refund"
        session.state = new_state
        if result.get("handoff") or result.get("ticket_status") in {
            "escalated",
            "evidence_needed",
        }:
            session.handling_mode = "waiting_human"
            session.waiting_since = datetime.utcnow()
            conversation_service.add_event(
                db,
                session,
                None,
                "handoff",
                "ai",
                "waiting_human",
                result.get("handoff_reason") or "AI 转人工",
            )
        bot_message = ConversationMessage(session_id=session_id, role="bot", content=reply)
        db.add(bot_message)
        db.flush()
        reply_message_id = bot_message.id
        handling_mode = session.handling_mode
    else:
        db.refresh(session)
        handling_mode = session.handling_mode

    conversation_service.refresh_session(db, session, message)
    db.commit()
    return {
        "session_id": session_id,
        "reply": reply if reply_message_id else "",
        "ticket_id": result.get("ticket_id"),
        "ticket_status": result.get("ticket_status"),
        "intent": result.get("intent") or session.intent,
        "mode": result.get("mode"),
        "blocked": bool(result.get("blocked")),
        "route": result.get("route"),
        "handoff": handling_mode == "waiting_human",
        "handling_mode": handling_mode,
        "message_id": user_message_id,
        "reply_message_id": reply_message_id,
        "rewrite_level": result.get("rewrite_level"),
        "rewrite_reason": result.get("rewrite_reason"),
        "rewrite_text": result.get("rewrite_text"),
        "screening": result.get("screening") or {"action": "none"},
    }
