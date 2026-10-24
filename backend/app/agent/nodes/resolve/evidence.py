from __future__ import annotations

from ....models import Ticket
from ....services.tickets import transition_ticket
from ...text import mentions_fabrication
from .context import ResolveContext


def handle_evidence(ctx: ResolveContext):
    state = ctx.state
    ticket = ctx.db.get(Ticket, ctx.session_state.get("ticket_id"))
    if not ticket:
        return _missing_ticket(ctx)
    if ticket.evidence_status != "provided" and mentions_fabrication(ctx.message):
        return _escalate_fabrication(ctx, ticket)
    if _has_evidence_signal(ctx.message):
        return _handle_evidence_signal(ctx, ticket)
    if _has_refusal(ctx.message):
        return _handle_refusal(ctx, ticket)
    return _ask_for_evidence(ctx, ticket)


def _has_evidence_signal(message: str) -> bool:
    return any(k in message for k in ("图", "已发", "上传", "就诊", "病历", "凭证", "照片"))


def _has_refusal(message: str) -> bool:
    return any(k in message for k in ("没有", "提供不了", "开不出", "找不到", "算了"))


def _missing_ticket(ctx: ResolveContext):
    state = ctx.state
    state["reply"] = "工单信息已失效，麻烦重新提供手机号和订单号。"
    state["mode"] = "collecting"
    ctx.set_session("collecting")
    return state


def _handle_evidence_signal(ctx: ResolveContext, ticket: Ticket):
    state = ctx.state
    files = [item for item in (ticket.evidence_items or []) if item.get("file_id")]
    if not files:
        # 顾客只在文字里说「发了」但没有真实文件：不伪造材料记录，继续请对方发图。
        state["reply"] = (
            "我这边还没有收到图片哦，麻烦点输入框旁边的「图片」把材料发给我；"
            "如果实在不方便拍，也可以把情况用文字描述一下。"
        )
        state["mode"] = "awaiting_evidence"
        state["route"] = "deterministic"
        ctx.set_session(
            "awaiting_evidence",
            ticket_id=ticket.id,
            evidence_asked_once=ctx.session_state.get("evidence_asked_once", False),
        )
        return state
    ticket.evidence_status = "provided"
    if ticket.status == "evidence_needed":
        # 状态机：evidence_needed → in_review（材料补齐），人工后续判断是否升级。
        transition_ticket(ctx.db, ticket, "evidence_provided", None, note="顾客已上传证明材料")
    state["reply"] = (
        "收到，材料我这边已经收到，会连同您的情况说明一起交给供应商/领导，"
        "他们会尽快帮您处理。"
    )
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state


def _handle_refusal(ctx: ResolveContext, ticket: Ticket):
    state = ctx.state
    if not ctx.session_state.get("evidence_asked_once"):
        state["reply"] = (
            "理解。这边需要您再试着提供一下证明材料哦，比如就诊记录、就医付款凭证；"
            "如果确实没有，也请告诉我，我帮您把情况写清楚交给领导判断。"
        )
        state["mode"] = "awaiting_evidence"
        state["route"] = "deterministic"
        ctx.set_session("awaiting_evidence", ticket_id=ticket.id, evidence_asked_once=True)
        return state
    fabrication = mentions_fabrication(ctx.message)
    return _escalate_after_refusal(ctx, ticket, fabrication)


def _escalate_fabrication(ctx: ResolveContext, ticket: Ticket):
    return _escalate_after_refusal(ctx, ticket, True)


def _escalate_after_refusal(ctx: ResolveContext, ticket: Ticket, fabrication: bool):
    state = ctx.state
    ticket.evidence_status = (
        "suspected_fabrication" if fabrication else "asked_once_not_provided"
    )
    transition_ticket(
        ctx.db,
        ticket,
        "escalate",
        None,
        note="疑似编造材料，停止追问，转主管判断"
        if fabrication
        else "追问一次仍未提供材料，停止追问，转主管判断",
    )
    state["reply"] = (
        "好的，我不再追问材料了。已经把您的情况写清楚交给领导，他们会根据实际情况处理。"
    )
    state["ticket_id"] = ticket.id
    state["ticket_status"] = ticket.status
    state["mode"] = "done"
    state["route"] = "deterministic"
    ctx.set_session("done")
    return state


def _ask_for_evidence(ctx: ResolveContext, ticket: Ticket):
    state = ctx.state
    state["reply"] = "您方便的话，把证明材料拍成图片发给我就好，比如就诊记录、就医付款凭证。"
    state["mode"] = "awaiting_evidence"
    state["route"] = "deterministic"
    ctx.set_session(
        "awaiting_evidence",
        ticket_id=ticket.id,
        evidence_asked_once=ctx.session_state.get("evidence_asked_once", False),
    )
    return state
