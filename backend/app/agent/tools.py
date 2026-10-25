from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Order, RefundRule, Ticket
from ..services.rules import RefundQuote
from ..services.tickets import create_ticket, transition_ticket, verify_snapshot  # noqa: F401  (工具层统一出口)

REASON_LABELS = {
    "change_of_plan": "临时去不了",
    "illness": "生病",
    "weather": "天气",
    "consumed": "已消费",
    "other": "其他原因",
}


def reason_label(reason: str) -> str:
    return REASON_LABELS.get(reason, "其他原因")


def find_order(db: Session, order_no: str | None, phone: str | None) -> Order | None:
    order_no = (order_no or "").strip()
    phone = (phone or "").strip()
    if not order_no or not phone:
        return None
    return (
        db.query(Order)
        .filter(Order.order_no == order_no, Order.customer_phone == phone)
        .first()
    )


def get_rule(db: Session, product_id: int) -> RefundRule | None:
    return (
        db.query(RefundRule)
        .filter(RefundRule.product_id == product_id, RefundRule.active.is_(True))
        .order_by(RefundRule.created_at.desc())
        .first()
    )


# ---- Agent 工具出口（任务 3.2）---------------------------------------------
# 这些函数是节点与测试共用的稳定接口；具体实现落在服务层。


def get_order(db: Session, order_no: str | None, phone: str | None) -> Order | None:
    return find_order(db, order_no, phone)


def get_refund_rule(db: Session, product_id: int) -> RefundRule | None:
    return get_rule(db, product_id)


def handoff(
    db: Session,
    order: Order,
    request: str,
    normalized: str,
    reason: str,
    session_id: str,
    note: str,
    *,
    intent: str = "complaint",
    evidence_status: str = "none",
    task_id: int | None = None,
) -> Ticket:
    """把情况整理成转人工工单，走状态机 bot_escalate（缺口 #9/#18）。"""
    summary, facts, handoff_summary = build_ticket_content(
        order, None, reason, request, normalized, evidence_status
    )
    ticket = create_ticket(
        db,
        order,
        None,
        None,
        request,
        normalized,
        reason,
        session_id=session_id,
        summary=summary,
        key_facts=facts,
        evidence_status=evidence_status,
        status="new",
        intent=intent,
        handoff_summary=f"{note}\n{handoff_summary}" if note else handoff_summary,
        task_id=task_id,
    )
    if not getattr(ticket, "_created_this_call", True):
        return ticket
    return transition_ticket(db, ticket, "bot_escalate", None)


def reused_ticket_reply(status: str) -> str:
    if status == "escalated":
        return "这个订单已有升级工单在人工处理，本次补充已记录在原工单。"
    if status == "evidence_needed":
        return "这个订单已有待补材料的工单，本次补充已记录在原工单。"
    if status == "refund_pending":
        return "这个订单已进入退款处理，本次补充已记录在原工单。"
    return "这个订单已有处理中的工单，本次补充已记录在原工单。"


def mark_reused_ticket(state: dict, ticket: Ticket) -> bool:
    """create_ticket 复用了未结工单时，标记补充说明并调整转人工状态。"""
    if getattr(ticket, "_created_this_call", True):
        return False
    state["ticket_reused"] = True
    state["pending_human_resolved"] = True
    explicit_human = bool(
        state.get("wants_human")
        or state.get("intent") == "complaint"
        or state.get("emotion") == "angry"
    )
    state["handoff"] = explicit_human or ticket.status in ("escalated", "evidence_needed")
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    return True


def judge_summary(db: Session, ticket: Ticket) -> str:
    """Jev 判断模型接口（默认关闭）；只复核摘要忠实度，不覆盖程序校验。"""
    from .judge import judge_summary as _judge_summary

    return _judge_summary(db, ticket)


def build_ticket_content(
    order: Order,
    quote: RefundQuote | None,
    reason: str,
    customer_request: str,
    normalized_request: str,
    evidence_status: str,
    evidence_note: str = "",
) -> tuple[str, list[dict], str]:
    reason_text = reason_label(reason)
    evidence_text = {
        "provided": "材料已提供",
        "requested": "材料待补充",
        "asked_once_not_provided": "追问一次仍未提供",
        "suspected_fabrication": "疑似编造，停止追问",
        "none": "无需材料",
    }.get(evidence_status, evidence_status)
    if quote is None:
        summary = (
            f"顾客因{reason_text}提出诉求；订单 {order.order_no}；{evidence_text}；需人工判断。"
        )
        facts = [
            {
                "text": f"顾客诉求：{normalized_request}",
                "source_type": "conversation",
                "source_ref": "customer_message",
                "quote": (customer_request or "")[:200],
            },
            {
                "text": f"订单 {order.order_no}，实付 ¥{order.paid_amount:.2f}",
                "source_type": "order",
                "source_ref": "order_no,paid_amount",
                "quote": str(order.order_no),
            },
        ]
    else:
        summary = (
            f"顾客因{reason_text}申请退款；订单 {order.order_no}；"
            f"规则可退 ¥{quote.refundable_amount:.2f}；{evidence_text}。"
        )
        facts = [
            {
                "text": f"顾客诉求：{normalized_request}",
                "source_type": "conversation",
                "source_ref": "customer_message",
                "quote": (customer_request or "")[:200],
            },
            {
                "text": f"订单 {order.order_no}，实付 ¥{order.paid_amount:.2f}",
                "source_type": "order",
                "source_ref": "order_no,paid_amount",
                "quote": str(order.order_no),
            },
            {
                "text": f"政策 {quote.rule_version}：{quote.policy_text}",
                "source_type": "rule",
                "source_ref": f"refund_rules:{quote.rule_id}",
                "quote": quote.policy_text,
            },
            {
                "text": f"规则引擎计算可退 ¥{quote.refundable_amount:.2f}",
                "source_type": "rules_engine",
                "source_ref": f"quote:{quote.rule_id}",
                "quote": f"{quote.refundable_amount:.2f}",
            },
        ]
    handoff = f"顾客原话：{customer_request}\n摘要：{summary}\n材料状态：{evidence_text}"
    if evidence_note:
        handoff += f"\n备注：{evidence_note}"
    return summary, facts, handoff
