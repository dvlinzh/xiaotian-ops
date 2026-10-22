from __future__ import annotations

import json
import re
import uuid

import yaml
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ConversationMessage, EvalCase, EvalResult, EvalRun, Ticket, User
from ..schemas import (
    EvalCaseIn,
    EvalCaseOut,
    EvalImportRequest,
    EvalRunOut,
    EvalRunRequest,
)
from ..security import require_roles
from ..services.eval_engine import execute_run
from ..services.settings import get_model_config

router = APIRouter(prefix="/api/eval", tags=["eval"])

PHONE_MASK_RE = re.compile(r"(1[3-9]\d)\d{4}(\d{4})")
ORDER_MASK_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")


def mask_text(text: str, name: str = "") -> str:
    """导入 badcase 前脱敏：订单号只留首尾，手机号保留头三位与末四位，姓名替换为「顾客」。"""
    text = text or ""
    if name:
        text = text.replace(name, "顾客")
    text = ORDER_MASK_RE.sub(lambda m: f"{m.group(1)[0]}***{m.group(1)[-1]}", text)
    text = PHONE_MASK_RE.sub(r"\1****\2", text)
    return text


def case_out(case: EvalCase, db: Session) -> EvalCaseOut:
    latest = (
        db.query(EvalResult)
        .filter(EvalResult.case_pk == case.id)
        .order_by(EvalResult.id.desc())
        .first()
    )
    return EvalCaseOut(
        id=case.id,
        case_id=case.case_id,
        scenario=case.scenario,
        case_set=case.case_set,
        input_turns=case.input_turns or [],
        expected_intent=case.expected_intent,
        expected_slots=case.expected_slots or {},
        expected_rule=case.expected_rule or {},
        expected_ticket=case.expected_ticket or {},
        expected_handoff=case.expected_handoff,
        expected_handoff_reason=case.expected_handoff_reason,
        pass_criteria=case.pass_criteria or [],
        severity=case.severity,
        source=case.source,
        enabled=case.enabled,
        created_at=case.created_at,
        updated_at=case.updated_at,
        latest_result=(
            {
                "run_id": latest.run_id,
                "passed": latest.passed,
                "failures": latest.failures,
                "judge_score": latest.judge_score,
                "created_at": latest.created_at.isoformat(),
            }
            if latest
            else None
        ),
    )


def _apply(case: EvalCase, payload: EvalCaseIn) -> EvalCase:
    case.case_id = payload.case_id or case.case_id
    case.scenario = payload.scenario
    case.case_set = payload.case_set
    case.input_turns = payload.input_turns
    case.expected_intent = payload.expected_intent
    case.expected_slots = payload.expected_slots
    case.expected_rule = payload.expected_rule
    case.expected_ticket = payload.expected_ticket
    case.expected_handoff = payload.expected_handoff
    case.expected_handoff_reason = payload.expected_handoff_reason
    case.pass_criteria = payload.pass_criteria
    case.severity = payload.severity
    case.source = payload.source
    case.enabled = payload.enabled
    return case


@router.get("/cases", response_model=list[EvalCaseOut])
def list_cases(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    cases = db.query(EvalCase).order_by(EvalCase.case_id.asc()).all()
    return [case_out(case, db) for case in cases]


@router.post("/cases", response_model=EvalCaseOut)
def create_case(
    payload: EvalCaseIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    case_id = payload.case_id or f"R-{uuid.uuid4().hex[:6].upper()}"
    if db.query(EvalCase).filter(EvalCase.case_id == case_id).first():
        raise HTTPException(status_code=409, detail=f"用例编号已存在：{case_id}")
    case = _apply(
        EvalCase(case_id=case_id), payload.model_copy(update={"case_id": case_id})
    )
    db.add(case)
    db.commit()
    db.refresh(case)
    return case_out(case, db)


@router.put("/cases/{case_pk}", response_model=EvalCaseOut)
def update_case(
    case_pk: int,
    payload: EvalCaseIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    case = db.get(EvalCase, case_pk)
    if case is None:
        raise HTTPException(status_code=404, detail="用例不存在")
    if payload.case_id and payload.case_id != case.case_id:
        if db.query(EvalCase).filter(EvalCase.case_id == payload.case_id).first():
            raise HTTPException(status_code=409, detail=f"用例编号已存在：{payload.case_id}")
    _apply(case, payload)
    db.commit()
    db.refresh(case)
    return case_out(case, db)


@router.post("/cases/import/{ticket_id}", response_model=EvalCaseOut)
def import_from_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == ticket.session_id)
        .order_by(ConversationMessage.created_at.asc(), ConversationMessage.id.asc())
        .all()
        if ticket.session_id
        else []
    )
    customer_name = ticket.order.customer_name if ticket.order else ""
    turns = [mask_text(row.content, customer_name) for row in rows if row.role == "user"]
    if not turns:
        turns = [mask_text(ticket.customer_request or "顾客要求退款", customer_name)]
    case = EvalCase(
        case_id=f"B-{ticket.ticket_no}",
        scenario=f"从工单 {ticket.ticket_no} 导入的 badcase（已脱敏）",
        case_set="boundary",
        input_turns=turns,
        expected_intent="refund",
        expected_slots={},
        expected_rule={},
        expected_ticket={},
        expected_handoff=ticket.status == "escalated",
        expected_handoff_reason="",
        pass_criteria=[],
        severity="high",
        source="ticket",
        enabled=True,
    )
    if db.query(EvalCase).filter(EvalCase.case_id == case.case_id).first():
        raise HTTPException(status_code=409, detail="该工单已导入过用例")
    db.add(case)
    db.commit()
    db.refresh(case)
    return case_out(case, db)


def _export_payload(cases: list[EvalCase]) -> dict:
    return {
        "version": "v1",
        "cases": [
            {
                "case_id": case.case_id,
                "scenario": case.scenario,
                "case_set": case.case_set,
                "input_turns": case.input_turns,
                "expected_intent": case.expected_intent,
                "expected_slots": case.expected_slots,
                "expected_rule": case.expected_rule,
                "expected_ticket": case.expected_ticket,
                "expected_handoff": case.expected_handoff,
                "expected_handoff_reason": case.expected_handoff_reason,
                "pass_criteria": case.pass_criteria,
                "severity": case.severity,
                "source": case.source,
                "enabled": case.enabled,
            }
            for case in cases
        ],
    }


@router.get("/cases/export")
def export_cases(
    format: str = "json",
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    payload = _export_payload(db.query(EvalCase).order_by(EvalCase.case_id.asc()).all())
    if format == "yaml":
        content = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
        filename, media_type = "eval-cases.yaml", "application/x-yaml"
    else:
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        filename, media_type = "eval-cases.json", "application/json"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/cases/import")
def import_cases(
    payload: EvalImportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    try:
        if payload.format == "yaml":
            data = yaml.safe_load(payload.content) or {}
        else:
            data = json.loads(payload.content)
    except Exception as exc:  # noqa: BLE001 - 返回可读错误
        raise HTTPException(status_code=400, detail=f"文件解析失败：{exc}") from exc
    items = data.get("cases") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="文件需要包含 cases 数组")
    imported: list[str] = []
    conflicts: list[str] = []
    for item in items:
        try:
            case_payload = EvalCaseIn(**item)
        except Exception as exc:  # noqa: BLE001
            conflicts.append(f"格式错误：{exc}")
            continue
        case_id = case_payload.case_id or f"R-{uuid.uuid4().hex[:6].upper()}"
        if db.query(EvalCase).filter(EvalCase.case_id == case_id).first():
            conflicts.append(case_id)
            continue
        case_payload = case_payload.model_copy(update={"case_id": case_id, "source": "import"})
        db.add(_apply(EvalCase(case_id=case_id), case_payload))
        imported.append(case_id)
    db.commit()
    return {"imported": imported, "conflicts": conflicts}


@router.post("/runs", response_model=EvalRunOut)
def start_run(
    payload: EvalRunRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    cfg = get_model_config(db)
    overrides = {
        key: value
        for key, value in (
            ("provider", payload.provider),
            ("base_url", payload.base_url),
            ("model", payload.model),
        )
        if value
    }
    run = EvalRun(
        status="pending",
        model_provider=overrides.get("provider", cfg["provider"]),
        model_base_url=overrides.get("base_url", cfg["base_url"]),
        model_name=overrides.get("model", cfg["model"]),
        judge_enabled=payload.judge,
        created_by_id=user.id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    background_tasks.add_task(execute_run, run.id, db.get_bind(), overrides)
    return EvalRunOut.model_validate(run)


@router.get("/runs", response_model=list[EvalRunOut])
def list_runs(
    db: Session = Depends(get_db), user: User = Depends(require_roles("supervisor"))
):
    runs = db.query(EvalRun).order_by(EvalRun.id.desc()).limit(20).all()
    return [
        EvalRunOut.model_validate(run).model_copy(update={"results": []}) for run in runs
    ]


@router.get("/runs/{run_id}", response_model=EvalRunOut)
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    run = db.get(EvalRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="评测运行不存在")
    return EvalRunOut.model_validate(run)
