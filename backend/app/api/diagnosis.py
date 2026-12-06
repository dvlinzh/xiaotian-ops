"""会话问题诊断工单：列表、详情、处理 / 无需处理 / 改派、标注、转评测集。

客服只看派给自己的工单；主管与开发者（运营）可以看全部并改派。
工单在列表时懒生成：每条命中问题标签的会话补一张，自动派给在线客服。

状态只有三种：pending 未处理 / done 已处理 / dismissed 无需处理。
「已加入评测集」不是状态，是横切标记 —— 一张已处理的工单照样可能有一张用例，
所以它单独存 eval_example_id，列表和统计都按标记算。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    AgentTrace,
    ChatSession,
    ConversationEvent,
    ConversationMessage,
    DiagnosisTicket,
    EvalDataset,
    SessionAnnotation,
    User,
)
from ..security import permissions_of, require_feature, require_roles
from ..services.diagnosis import agent_options, primary_kind, sync_tickets, ticket_no
from ..services.problem_tags import TAG_KEYS, evaluate_problem_tags, tag_catalog
from ..services.repliers import reply_summary
from .eval_datasets import EvalExampleCreate, create_example_row
from .observe import build_session_detail

router = APIRouter(prefix="/api/diagnosis", tags=["diagnosis"])

TICKET_STATUSES = ("pending", "done", "dismissed")
ASSIGNEE_ROLES = ("agent",)


class TicketPatch(BaseModel):
    action: Literal["complete", "dismiss", "reopen", "reassign", "return"]
    assignee_id: int | None = None
    # 处理时一起带上问题诊断，避免「界面写了但没保存」导致空结论。
    note: str = ""
    # 无需处理必须给理由；打回不需要理由，直接退回原派单人。
    reason: str = ""


class AnnotationIn(BaseModel):
    note: str = ""
    reference: str = ""


class TicketCreate(BaseModel):
    """从历史会话手动补一张工单：系统标签没扫到的漏网会话走这里。"""

    session_id: str = Field(min_length=1, max_length=100)


def _assignee_out(user: User | None) -> dict | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "name": user.name or user.email or "",
        "status": user.status or "offline",
    }


def _ticket_out(
    ticket: DiagnosisTicket,
    session: ChatSession | None,
    assignee: User | None,
    reply: dict | None = None,
    diagnosis: SessionAnnotation | None = None,
) -> dict:
    # 诊断结论：正常取最新标注；历史「无需处理」没有 annotation 时退回关闭原因。
    note = (diagnosis.note or "") if diagnosis is not None else ""
    if not note and ticket.status == "dismissed":
        note = ticket.dismiss_reason or ""
    return {
        "id": ticket.id,
        "ticket_no": ticket_no(ticket),
        "session_id": ticket.session_id,
        "status": ticket.status,
        "problem_tags": list(ticket.problem_tags or []),
        "diagnosis_note": note,
        "diagnosis_by": (diagnosis.annotator_name or "") if diagnosis is not None else "",
        "diagnosis_at": (
            diagnosis.created_at.isoformat() + "Z"
            if diagnosis is not None and diagnosis.created_at
            else None
        ),
        "has_diagnosis": bool(note.strip()),
        "assignee": _assignee_out(assignee),
        "conversation_no": (session.conversation_no or "") if session else "",
        "request_summary": (session.request_summary or "") if session else "",
        "intent": (session.intent or "") if session else "",
        # 谁在回复：ai / human / mixed / none，以及参与的人工客服与最后回复人。
        **(reply or {}),
        "last_message_at": session.last_message_at.isoformat() + "Z" if session and session.last_message_at else None,
        "created_at": ticket.created_at.isoformat() + "Z" if ticket.created_at else None,
        "completed_by": ticket.completed_by or "",
        "completed_at": ticket.completed_at.isoformat() + "Z" if ticket.completed_at else None,
        "dismiss_reason": ticket.dismiss_reason or "",
        # 已加入评测集：空串 = 没加过；名称是快照，跳转以 id 为准。
        "eval_example_id": ticket.eval_example_id or "",
        "eval_dataset_id": ticket.eval_dataset_id or "",
        "eval_dataset_name": ticket.eval_dataset_name or "",
        "promoted": bool(ticket.eval_example_id),
    }


def _annotation_out(annotation: SessionAnnotation) -> dict:
    return {
        "id": annotation.id,
        "note": annotation.note or "",
        "reference": annotation.reference or "",
        "annotator_name": annotation.annotator_name or "",
        "created_at": annotation.created_at.isoformat() + "Z" if annotation.created_at else None,
    }


def _visible_ticket(
    db: Session, ticket_id: int, user: User
) -> DiagnosisTicket:
    ticket = db.get(DiagnosisTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    if user.role == "agent" and ticket.assignee_id != user.id:
        raise HTTPException(status_code=403, detail="只能处理派给自己的工单")
    return ticket


def _latest_annotation(db: Session, session_id: str) -> SessionAnnotation | None:
    return (
        db.query(SessionAnnotation)
        .filter(SessionAnnotation.session_id == session_id)
        .order_by(SessionAnnotation.created_at.desc(), SessionAnnotation.id.desc())
        .first()
    )


def _save_diagnosis_note(
    db: Session, ticket: DiagnosisTicket, user: User, note: str
) -> SessionAnnotation | None:
    """把问题诊断写一条快照；内容与本人上一条完全一样就不重复写。"""
    note = (note or "").strip()
    if not note:
        return _latest_annotation(db, ticket.session_id)
    latest = _latest_annotation(db, ticket.session_id)
    if (
        latest is not None
        and latest.annotator_id == user.id
        and (latest.note or "") == note
    ):
        return latest
    annotation = SessionAnnotation(
        session_id=ticket.session_id,
        scores={},
        note=note,
        reference="",
        annotator_id=user.id,
        annotator_name=user.name or user.email or "",
    )
    db.add(annotation)
    db.flush()
    return annotation


@router.get("/tickets")
def list_tickets(
    scope: str = "all",
    status: str = "pending",
    tag: str = "",
    promoted: bool | None = None,
    ready: bool = False,
    q: str = "",
    limit: int = 200,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """诊断工单列表：客服强制只看自己的；主管 / 运营可看全部。

    status 传空串 = 全部状态；tag 传问题标签 key（细则项），空串 = 全部；
    promoted=true / false 只看已入集 / 未入集；ready=true 是主管复查队列：
    已处理、有诊断结论、还没转用例。统计在过滤前算，切 tab 时数字不跳。
    """
    if status not in ("", *TICKET_STATUSES):
        raise HTTPException(status_code=422, detail=f"status 取值无效：{status}")
    if tag and tag not in TAG_KEYS:
        raise HTTPException(status_code=422, detail=f"tag 取值无效：{tag}")

    sync_tickets(db)
    tickets = (
        db.query(DiagnosisTicket)
        .order_by(DiagnosisTicket.created_at.desc(), DiagnosisTicket.id.desc())
        .all()
    )
    sessions = {row.session_id: row for row in db.query(ChatSession).all()}
    users = {row.id: row for row in db.query(User).all()}

    if user.role == "agent" or scope == "mine":
        tickets = [ticket for ticket in tickets if ticket.assignee_id == user.id]

    annotations: dict[str, SessionAnnotation] = {}
    if tickets:
        annotation_rows = (
            db.query(SessionAnnotation)
            .filter(SessionAnnotation.session_id.in_([ticket.session_id for ticket in tickets]))
            .order_by(SessionAnnotation.created_at.desc(), SessionAnnotation.id.desc())
            .all()
        )
        for row in annotation_rows:
            annotations.setdefault(row.session_id, row)

    def diagnosis_of(ticket: DiagnosisTicket) -> str:
        row = annotations.get(ticket.session_id)
        note = (row.note or "") if row is not None else ""
        if not note and ticket.status == "dismissed":
            note = ticket.dismiss_reason or ""
        return note.strip()

    counts = {
        "all": len(tickets),
        "pending": sum(1 for ticket in tickets if ticket.status == "pending"),
        "done": sum(1 for ticket in tickets if ticket.status == "done"),
        "dismissed": sum(1 for ticket in tickets if ticket.status == "dismissed"),
        "promoted": sum(1 for ticket in tickets if ticket.eval_example_id),
        # 主管复查队列：已经处理、写了诊断、但还没转成用例。
        "to_promote": sum(
            1
            for ticket in tickets
            if ticket.status == "done"
            and not ticket.eval_example_id
            and diagnosis_of(ticket)
        ),
    }

    if status:
        tickets = [ticket for ticket in tickets if ticket.status == status]
    if tag:
        tickets = [ticket for ticket in tickets if tag in (ticket.problem_tags or [])]
    if promoted is not None:
        tickets = [
            ticket
            for ticket in tickets
            if bool(ticket.eval_example_id) == promoted
        ]
    if ready:
        tickets = [
            ticket
            for ticket in tickets
            if ticket.status == "done"
            and not ticket.eval_example_id
            and diagnosis_of(ticket)
        ]

    keyword = q.strip().lower()
    if keyword:
        number = keyword.removeprefix("pg-").removeprefix("pg").strip()
        numeric = int(number) if number.isdigit() else None
        matched: list[DiagnosisTicket] = []
        for ticket in tickets:
            session = sessions.get(ticket.session_id)
            haystack = " ".join(
                [
                    ticket_no(ticket).lower(),
                    (session.conversation_no or "").lower() if session else "",
                    (session.request_summary or "").lower() if session else "",
                    (session.intent or "").lower() if session else "",
                    diagnosis_of(ticket).lower(),
                ]
            )
            if (numeric is not None and ticket.id == numeric) or keyword in haystack:
                matched.append(ticket)
        tickets = matched

    if limit > 0:
        tickets = tickets[:limit]

    # 回复方：一次把最终这批工单的消息角色捞齐，避免每行一次查询。
    entries_by_session: dict[str, list[tuple[str, int | None]]] = {}
    session_ids = [ticket.session_id for ticket in tickets]
    if session_ids:
        message_rows = (
            db.query(
                ConversationMessage.session_id,
                ConversationMessage.role,
                ConversationMessage.actor_id,
            )
            .filter(ConversationMessage.session_id.in_(session_ids))
            .order_by(ConversationMessage.id)
            .all()
        )
        for session_id, role, actor_id in message_rows:
            entries_by_session.setdefault(session_id, []).append((role, actor_id))
    names = {user_id: user.name for user_id, user in users.items()}

    return {
        "tickets": [
            _ticket_out(
                ticket,
                sessions.get(ticket.session_id),
                users.get(ticket.assignee_id) if ticket.assignee_id else None,
                reply_summary(entries_by_session.get(ticket.session_id, []), names),
                annotations.get(ticket.session_id),
            )
            for ticket in tickets
        ],
        "counts": counts,
        "tags": tag_catalog(),
    }


@router.post("/tickets", status_code=201)
def create_ticket(
    payload: TicketCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("diagnosis")),
):
    """手动把一条历史会话补进问题诊断；已有工单就原样返回，不重复建。"""
    session = db.get(ChatSession, payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if user.role == "agent" and session.owner_id != user.id:
        raise HTTPException(status_code=403, detail="只能把自己名下的会话加入诊断")

    existing = (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.session_id == session.session_id)
        .first()
    )
    if existing is not None:
        assignee = db.get(User, existing.assignee_id) if existing.assignee_id else None
        return {"ticket": _ticket_out(existing, session, assignee), "created": False}

    traces = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session.session_id)
        .order_by(AgentTrace.created_at, AgentTrace.id)
        .all()
    )
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session.session_id)
        .order_by(ConversationMessage.id)
        .all()
    )
    tags = evaluate_problem_tags(session, traces, messages)

    # 有负责人就派给他；没有就留在未指派，由主管在诊断页改派。
    owner = db.get(User, session.owner_id) if session.owner_id else None
    assignee_id = owner.id if owner is not None and owner.role == "agent" else None
    ticket = DiagnosisTicket(
        session_id=session.session_id,
        status="pending",
        kind=primary_kind(tags) if tags else "quality",
        problem_tags=list(tags),
        assignee_id=assignee_id,
        original_assignee_id=assignee_id,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return {
        "ticket": _ticket_out(ticket, session, owner if assignee_id else None),
        "created": True,
    }


@router.get("/tickets/{ticket_id}")
def ticket_detail(
    ticket_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    ticket = _visible_ticket(db, ticket_id, user)
    assignee = db.get(User, ticket.assignee_id) if ticket.assignee_id else None
    session = db.get(ChatSession, ticket.session_id)
    permissions = permissions_of(user)
    message_rows = (
        db.query(ConversationMessage.role, ConversationMessage.actor_id)
        .filter(ConversationMessage.session_id == ticket.session_id)
        .order_by(ConversationMessage.id)
        .all()
    )
    names = {row.id: row.name for row in db.query(User.id, User.name).all()}
    return_events = (
        db.query(ConversationEvent)
        .filter(
            ConversationEvent.session_id == ticket.session_id,
            ConversationEvent.action == "diagnosis_return",
        )
        .order_by(ConversationEvent.created_at.desc(), ConversationEvent.id.desc())
        .all()
    )
    return {
        "ticket": _ticket_out(
            ticket,
            session,
            assignee,
            reply_summary(message_rows, names),
            _latest_annotation(db, ticket.session_id),
        ),
        "detail": build_session_detail(db, ticket.session_id),
        "return_info": (
            {
                "reason": return_events[0].note or "",
                "actor": names.get(return_events[0].actor_id, ""),
                "created_at": (
                    return_events[0].created_at.isoformat() + "Z"
                    if return_events[0].created_at
                    else None
                ),
            }
            if return_events
            else None
        ),
        "return_events": [
            {
                "id": event.id,
                "reason": event.note or "",
                "actor": names.get(event.actor_id, ""),
                "created_at": (
                    event.created_at.isoformat() + "Z" if event.created_at else None
                ),
            }
            for event in return_events
        ],
        # 客服能标注（写归因和参考答案），但「加入评测集」是单独一档权限。
        "can_annotate": user.role == "developer"
        or permissions.get("diagnosis") == "edit",
        "can_promote": user.role == "developer"
        or permissions.get("diagnosis_eval") == "edit",
    }


@router.patch("/tickets/{ticket_id}")
def patch_ticket(
    ticket_id: int,
    payload: TicketPatch,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    ticket = _visible_ticket(db, ticket_id, user)

    if payload.action == "complete":
        if ticket.status != "pending":
            raise HTTPException(status_code=409, detail="只有待处理工单能标记完成")
        _save_diagnosis_note(db, ticket, user, payload.note)
        latest = _latest_annotation(db, ticket.session_id)
        if latest is None or not (latest.note or "").strip():
            raise HTTPException(status_code=422, detail="完成处理前要写问题诊断")
        ticket.status = "done"
        ticket.completed_by = user.name or user.email or ""
        ticket.completed_at = datetime.utcnow()
    elif payload.action == "dismiss":
        if ticket.status == "dismissed":
            raise HTTPException(status_code=409, detail="这张工单已经是无需处理")
        reason = (payload.note.strip() or payload.reason.strip())
        if not reason:
            raise HTTPException(status_code=422, detail="无需处理也要写问题诊断")
        _save_diagnosis_note(db, ticket, user, reason)
        ticket.status = "dismissed"
        ticket.dismiss_reason = reason
        ticket.completed_by = user.name or user.email or ""
        ticket.completed_at = datetime.utcnow()
    elif payload.action == "return":
        if user.role == "agent":
            raise HTTPException(status_code=403, detail="只有主管能打回工单")
        if ticket.status not in ("done", "dismissed"):
            raise HTTPException(status_code=409, detail="只有已处理或无需处理的工单能打回")
        # 打回不写理由：直接退回系统最初派的人，改派过也回到原人。
        session = db.get(ChatSession, ticket.session_id)
        candidate_ids = [ticket.original_assignee_id]
        if session is not None:
            candidate_ids.append(session.owner_id)
        for candidate_id in candidate_ids:
            candidate = db.get(User, candidate_id) if candidate_id else None
            if candidate is not None and candidate.role in ASSIGNEE_ROLES:
                ticket.assignee_id = candidate.id
                break
        before = ticket.status
        ticket.status = "pending"
        ticket.completed_by = None
        ticket.completed_at = None
        db.add(
            ConversationEvent(
                session_id=ticket.session_id,
                actor_id=user.id,
                action="diagnosis_return",
                before=before,
                after="pending",
            )
        )
    elif payload.action == "reopen":
        if ticket.status == "pending":
            raise HTTPException(status_code=409, detail="只有已处理或无需处理的工单能重新打开")
        ticket.status = "pending"
        ticket.completed_by = None
        ticket.completed_at = None
    elif payload.action == "reassign":
        if ticket.status != "pending":
            raise HTTPException(status_code=409, detail="只有待处理工单能改派")
        if payload.assignee_id is None:
            raise HTTPException(status_code=422, detail="改派需要指定客服")
        target = db.get(User, payload.assignee_id)
        if target is None or target.role not in ASSIGNEE_ROLES:
            raise HTTPException(status_code=422, detail="只能改派给客服")
        if target.id == ticket.assignee_id:
            return {
                "ticket": _ticket_out(
                    ticket,
                    db.get(ChatSession, ticket.session_id),
                    target,
                    diagnosis=_latest_annotation(db, ticket.session_id),
                )
            }
        ticket.assignee_id = target.id

    db.commit()
    db.refresh(ticket)
    assignee = db.get(User, ticket.assignee_id) if ticket.assignee_id else None
    return {
        "ticket": _ticket_out(
            ticket,
            db.get(ChatSession, ticket.session_id),
            assignee,
            diagnosis=_latest_annotation(db, ticket.session_id),
        )
    }


@router.post("/tickets/{ticket_id}/annotation")
def save_annotation(
    ticket_id: int,
    payload: AnnotationIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """人工标注：每次写一条新快照，不改旧记录。

    快照带内容、时间、编辑人，谁在什么时候改了什么都能倒查。
    内容和上一条完全一样就不落库，避免连点保存把表写满。
    """
    ticket = _visible_ticket(db, ticket_id, user)
    note = payload.note.strip()
    reference = payload.reference.strip()
    if not note and not reference:
        raise HTTPException(status_code=422, detail="问题诊断不能为空")

    latest = (
        db.query(SessionAnnotation)
        .filter(SessionAnnotation.session_id == ticket.session_id)
        .order_by(SessionAnnotation.created_at.desc(), SessionAnnotation.id.desc())
        .first()
    )
    if (
        latest is not None
        and latest.annotator_id == user.id
        and (latest.note or "") == note
        and (latest.reference or "") == reference
    ):
        return {
            "annotation": _annotation_out(latest),
            "ticket": _ticket_out(
                ticket,
                db.get(ChatSession, ticket.session_id),
                db.get(User, ticket.assignee_id) if ticket.assignee_id else None,
                diagnosis=latest,
            ),
            "unchanged": True,
        }

    annotation = SessionAnnotation(
        session_id=ticket.session_id,
        scores={},
        note=note,
        reference=reference,
        annotator_id=user.id,
        annotator_name=user.name or user.email or "",
    )
    db.add(annotation)
    # 自动保存即视为处理完成：诊断窗口不再单设「保存 / 完成」两个重复动作。
    # 只有待处理工单会被自动置为已处理；已处理 / 无需处理的状态不被覆盖。
    if note and ticket.status == "pending":
        ticket.status = "done"
        ticket.completed_by = user.name or user.email or ""
        ticket.completed_at = datetime.utcnow()
    db.commit()
    db.refresh(annotation)
    db.refresh(ticket)
    return {
        "annotation": _annotation_out(annotation),
        "ticket": _ticket_out(
            ticket,
            db.get(ChatSession, ticket.session_id),
            db.get(User, ticket.assignee_id) if ticket.assignee_id else None,
            diagnosis=annotation,
        ),
        "unchanged": False,
    }


@router.post("/tickets/{ticket_id}/promote")
def promote_to_eval(
    ticket_id: int,
    payload: EvalExampleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("diagnosis_eval")),
):
    """把工单转成一条评测用例，并回写「已加入评测集」标记。

    权限单独一档：客服做归因和参考答案，能不能入集由主管 / 开发者决定。
    一张工单只转一次，转过的直接 409，避免同一问题在集里出现两道题。
    """
    ticket = db.get(DiagnosisTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    if ticket.eval_example_id:
        raise HTTPException(status_code=409, detail="这张工单已经加入过评测集")
    if ticket.status != "done":
        raise HTTPException(status_code=409, detail="先完成问题诊断并标记已处理，才能转评测集")
    latest = _latest_annotation(db, ticket.session_id)
    if latest is None or not (latest.note or "").strip():
        raise HTTPException(status_code=422, detail="先填写问题诊断，才能转评测集")

    data = EvalExampleCreate(
        dataset_id=payload.dataset_id,
        name=payload.name,
        goal=payload.goal,
        message=payload.message,
        history=payload.history,
        difficulty=payload.difficulty,
        risk=payload.risk,
        source="会话诊断",
        source_session_id=ticket.session_id,
        creator=payload.creator or user.name or "",
        expected_output=payload.expected_output,
        few_shot=payload.few_shot,
    )
    example = create_example_row(db, data, version_note="会话诊断转入")
    dataset = db.get(EvalDataset, example.dataset_id)
    ticket.eval_example_id = example.id
    ticket.eval_dataset_id = example.dataset_id
    ticket.eval_dataset_name = (dataset.name if dataset is not None else "") or ""
    db.commit()
    db.refresh(ticket)

    session = db.get(ChatSession, ticket.session_id)
    assignee = db.get(User, ticket.assignee_id) if ticket.assignee_id else None
    return {
        "ticket": _ticket_out(ticket, session, assignee),
        "example": {
            "id": example.id,
            "name": example.name,
            "dataset_id": example.dataset_id,
            "dataset_name": ticket.eval_dataset_name,
        },
    }


@router.get("/agents")
def list_agents(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    return {"agents": agent_options(db)}
