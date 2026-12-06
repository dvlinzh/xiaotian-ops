"""评测体系 v1 · 评估器管理（交接 §六 / §八 / §九）。

一个评估器 = 一组判据 + 一个裁判（模型裁判或内置规则），落库可复用，聚合轴是
``feedback_key``；评估器在单次测试向导的评估器页被勾选，另可挂载到数据集（默认判定组）。
当前内置基线：3 条规则 + 7 个模型裁判；规则池与裁判基线只在
``eval_engine.contracts`` 里定义一份，这里只落库与校验。

接口（前端 api.ts / types.ts 已按此写死）::

    GET    /api/eval/evaluators                 列表 + 规则键/维度/级别清单
    GET    /api/eval/evaluators/{id}
    POST   /api/eval/evaluators                 新建
    PATCH  /api/eval/evaluators/{id}            局部更新，version +1
    DELETE /api/eval/evaluators/{id}            直接删除（历史反馈按 feedback_key 留档）
    POST   /api/eval/evaluators/{id}/preview    示例试跑，不落库
    GET    /api/eval/evaluators/{id}/feedbacks  最近判定

权限：写操作（新建/编辑/删除）限 supervisor；列表、详情、预览与最近反馈是读操作，
跑测试的 agent 也需要，因此放开到 agent + supervisor。
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..eval_engine import judges, rules
from ..eval_engine.contracts import (
    HUMAN_FEEDBACK_PREFIX,
    LEVELS,
    RULE_NAMES,
    RULE_SPECS,
    LEVEL_ASSERT,
    VISIBLE_RULE_KEYS,
)
from ..models import (
    EvalEvaluator,
    EvalExample,
    EvalFeedback,
    User,
)
from ..security import require_roles

router = APIRouter(prefix="/api/eval", tags=["eval"])

EVALUATOR_TYPES: tuple[str, ...] = ("llm_judge", "code")

# 固定 8 个维度（标准 §三）；维度不支持后台自定义，避免统计轴碎片化。
DIMENSIONS: tuple[str, ...] = (
    "task_completion",
    "reply_content",
    "factual",
    "tool_discipline",
    "risk_handling",
    "handoff_clarify",
    "boundary",
    "tone",
)

MAX_CRITERION_CHARS = 400


class EvalEvaluatorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    type: str = Field(min_length=1, max_length=20)
    feedback_key: str = Field(min_length=1, max_length=80)
    dimension: str = ""
    level: str = LEVEL_ASSERT
    critical: bool = False
    rubric: str = ""
    criteria: list[dict] = Field(default_factory=list)
    judge_model: str = ""
    judge_model_profile_id: int | None = None
    judge_temperature: float = 0.0
    judge_max_tokens: int = 2500
    judge_context_window: int | None = None
    judge_top_k: int | None = None
    judge_reasoning_effort: str | None = None
    few_shot: list[dict] = Field(default_factory=list)
    code_key: str = ""
    dataset_ids: list[str] = Field(default_factory=list)
    enabled: bool = True
    creator: str = ""


class EvalEvaluatorPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    type: str | None = None
    feedback_key: str | None = None
    dimension: str | None = None
    level: str | None = None
    critical: bool | None = None
    rubric: str | None = None
    criteria: list[dict] | None = None
    judge_model: str | None = None
    judge_model_profile_id: int | None = None
    judge_temperature: float | None = None
    judge_max_tokens: int | None = None
    judge_context_window: int | None = None
    judge_top_k: int | None = None
    judge_reasoning_effort: str | None = None
    few_shot: list[dict] | None = None
    code_key: str | None = None
    dataset_ids: list[str] | None = None
    enabled: bool | None = None
    creator: str | None = None


class EvalPreviewIn(BaseModel):
    case_id: str | None = None
    reply: str | None = None
    tool_events: list[dict] = Field(default_factory=list)
    history: list[dict] = Field(default_factory=list)


# --- 输出 ---


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _criteria_out(value: object) -> list[dict]:
    items: list[dict] = []
    for item in value or []:
        if not isinstance(item, dict):
            continue
        items.append(
            {
                "text": str(item.get("text") or ""),
                "level": str(item.get("level") or LEVEL_ASSERT),
                "critical": bool(item.get("critical")),
                "class": str(item.get("class") or ""),
                "note": str(item.get("note") or ""),
            }
        )
    return items


def _rule_keys() -> list[dict]:
    return [
        {
            "key": key,
            "name": RULE_NAMES[key],
            "dimension": spec["dimension"],
            "level": spec["level"],
            "critical": bool(spec["critical"]),
        }
        for key in VISIBLE_RULE_KEYS
        for spec in (RULE_SPECS[key],)
    ]


def _evaluator_out(row: EvalEvaluator) -> dict:
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "description": row.description or "",
        "type": row.type,
        "feedback_key": row.feedback_key,
        "dimension": row.dimension or "",
        "level": row.level or LEVEL_ASSERT,
        "critical": bool(row.critical),
        "rubric": row.rubric or "",
        "criteria": _criteria_out(row.criteria),
        "judge_model": row.judge_model or "",
        "judge_model_profile_id": row.judge_model_profile_id,
        "judge_temperature": float(row.judge_temperature or 0.0),
        "judge_max_tokens": int(row.judge_max_tokens or 0),
        "judge_context_window": row.judge_context_window,
        "judge_top_k": row.judge_top_k,
        "judge_reasoning_effort": row.judge_reasoning_effort,
        "few_shot": list(row.few_shot or []),
        "code_key": row.code_key or "",
        "dataset_ids": list(row.dataset_ids or []),
        "version": int(row.version or 1),
        "enabled": bool(row.enabled),
        "creator": row.creator or "",
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def _get_evaluator(db: Session, evaluator_id: str) -> EvalEvaluator:
    row = db.get(EvalEvaluator, evaluator_id)
    if row is None:
        raise HTTPException(status_code=404, detail="评估器不存在")
    return row


def _evaluator_payload(row: EvalEvaluator) -> dict:
    """给 rules/judges 的评估器快照：只带判定需要的字段。"""
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "type": row.type,
        "feedback_key": row.feedback_key,
        "dimension": row.dimension or "",
        "level": row.level or LEVEL_ASSERT,
        "critical": bool(row.critical),
        "rubric": row.rubric or "",
        "criteria": _criteria_out(row.criteria),
        "judge_model": row.judge_model or "",
        "judge_model_profile_id": row.judge_model_profile_id,
        "judge_temperature": float(row.judge_temperature or 0.0),
        "judge_max_tokens": int(row.judge_max_tokens or 0),
        "judge_context_window": row.judge_context_window,
        "judge_top_k": row.judge_top_k,
        "judge_reasoning_effort": row.judge_reasoning_effort,
        "few_shot": list(row.few_shot or []),
        "code_key": row.code_key or "",
    }


# --- 入参校验 ---


def _validate_type(raw: str) -> str:
    value = str(raw or "").strip()
    if value not in EVALUATOR_TYPES:
        raise HTTPException(
            status_code=400, detail="评估器类型只能是 llm_judge 或 code"
        )
    return value


def _validate_name(raw: str) -> str:
    value = str(raw or "").strip()
    if not value:
        raise HTTPException(status_code=400, detail="评估器名称不能为空")
    return value


def _validate_level(raw: str) -> str:
    value = str(raw or "").strip() or LEVEL_ASSERT
    if value not in LEVELS:
        raise HTTPException(status_code=400, detail="判定档位只能是 assert 或 metric")
    return value


def _validate_feedback_key(
    db: Session, raw: str, *, exclude_id: str | None = None
) -> str:
    """指标 = 记账科目：允许中文、全局唯一、禁 human_ 前缀（一个评估器一个指标）。"""
    key = str(raw or "").strip()
    if not key:
        raise HTTPException(status_code=400, detail="指标不能为空")
    if len(key) > 80:
        raise HTTPException(status_code=400, detail="指标不能超过 80 字")
    if key.startswith(HUMAN_FEEDBACK_PREFIX):
        raise HTTPException(
            status_code=400, detail="指标不能使用 human_ 前缀（那是人工评分项）"
        )
    query = db.query(EvalEvaluator).filter(EvalEvaluator.feedback_key == key)
    if exclude_id:
        query = query.filter(EvalEvaluator.id != exclude_id)
    conflict = query.first()
    if conflict is not None:
        raise HTTPException(
            status_code=409, detail=f"指标已被评估器「{conflict.name}」使用"
        )
    return key


def _validate_dataset_ids(raw: object) -> list[str]:
    """挂载数据集：数据集清单是稳定种子，不做存在性校验；只防形状错误。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise HTTPException(status_code=400, detail="挂载评测集必须是列表")
    result: list[str] = []
    for item in raw:
        dataset_id = str(item or "").strip()
        if not dataset_id:
            raise HTTPException(status_code=400, detail="挂载评测集 id 不能为空")
        if dataset_id not in result:
            result.append(dataset_id)
    return result


def _validate_criteria(items: object) -> list[dict]:
    if not isinstance(items, list):
        raise HTTPException(status_code=400, detail="判据必须是列表")
    result: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            raise HTTPException(status_code=400, detail="判据格式不正确")
        text = str(item.get("text") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="判据文本不能为空")
        if len(text) > MAX_CRITERION_CHARS:
            raise HTTPException(
                status_code=400, detail=f"判据文本不能超过 {MAX_CRITERION_CHARS} 字"
            )
        level = str(item.get("level") or LEVEL_ASSERT).strip()
        if level not in LEVELS:
            raise HTTPException(
                status_code=400, detail=f"判据级别只能是 assert 或 metric：{level}"
            )
        result.append(
            {
                "text": text,
                "level": level,
                "critical": bool(item.get("critical")),
                "class": str(item.get("class") or "").strip(),
                "note": str(item.get("note") or "").strip(),
            }
        )
    return result


def _validate_code_key(raw: str) -> str:
    key = str(raw or "").strip()
    if key not in RULE_SPECS:
        raise HTTPException(
            status_code=400, detail=f"内置规则不存在：{key or '（空）'}"
        )
    return key


# --- 接口 ---


@router.get("/evaluators")
def list_evaluators(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """全部评估器（含停用的），附带规则键、维度、级别清单供编辑页下拉。"""
    rows = (
        db.query(EvalEvaluator)
        .order_by(EvalEvaluator.created_at, EvalEvaluator.id)
        .all()
    )
    return {
        "evaluators": [_evaluator_out(row) for row in rows],
        "rule_keys": _rule_keys(),
        "dimensions": list(DIMENSIONS),
        "levels": list(LEVELS),
    }


@router.get("/evaluators/{evaluator_id}")
def get_evaluator(
    evaluator_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    row = _get_evaluator(db, evaluator_id)
    return {"evaluator": _evaluator_out(row)}


@router.post("/evaluators")
def create_evaluator(
    payload: EvalEvaluatorIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """新建评估器；code 类型直接绑定一条内置规则，不落自定义判据。"""
    evaluator_type = _validate_type(payload.type)
    name = _validate_name(payload.name)
    feedback_key = _validate_feedback_key(db, payload.feedback_key)
    dataset_ids = _validate_dataset_ids(payload.dataset_ids)
    criteria = _validate_criteria(payload.criteria)
    dimension = payload.dimension.strip()
    code_key = ""
    if evaluator_type == "code":
        code_key = _validate_code_key(payload.code_key)
        criteria = []
        if not dimension:
            dimension = RULE_SPECS[code_key]["dimension"]
    # code 评估器没显式传档位时跟随规则默认档；模型裁判默认门禁。
    if "level" in payload.model_fields_set:
        level = _validate_level(payload.level)
    else:
        level = RULE_SPECS[code_key]["level"] if code_key else LEVEL_ASSERT
    if "critical" in payload.model_fields_set:
        critical = bool(payload.critical)
    else:
        critical = bool(RULE_SPECS[code_key]["critical"]) if code_key else False
    critical = critical and level == LEVEL_ASSERT
    evaluator = EvalEvaluator(
        id=f"ev-{uuid.uuid4().hex[:10]}",
        key=f"custom_{uuid.uuid4().hex[:8]}",
        name=name,
        description=payload.description.strip(),
        type=evaluator_type,
        feedback_key=feedback_key,
        dimension=dimension,
        level=level,
        critical=critical,
        rubric=payload.rubric.strip(),
        criteria=criteria,
        judge_model=payload.judge_model.strip(),
        judge_model_profile_id=payload.judge_model_profile_id or None,
        judge_temperature=float(payload.judge_temperature),
        judge_max_tokens=int(payload.judge_max_tokens or 2500),
        judge_context_window=payload.judge_context_window,
        judge_top_k=payload.judge_top_k,
        judge_reasoning_effort=(payload.judge_reasoning_effort or "").strip() or None,
        few_shot=list(payload.few_shot or []),
        code_key=code_key,
        dataset_ids=dataset_ids,
        version=1,
        enabled=bool(payload.enabled),
        creator=payload.creator.strip() or (user.name or user.email),
    )
    db.add(evaluator)
    db.flush()
    db.commit()
    db.refresh(evaluator)
    return {"evaluator": _evaluator_out(evaluator)}


@router.patch("/evaluators/{evaluator_id}")
def update_evaluator(
    evaluator_id: str,
    payload: EvalEvaluatorPatch,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """局部更新；任一字段改动都升 version，历史语义由 version 字段留档。"""
    row = _get_evaluator(db, evaluator_id)
    if payload.name is not None:
        row.name = _validate_name(payload.name)
    if payload.description is not None:
        row.description = payload.description.strip()
    if payload.feedback_key is not None:
        row.feedback_key = _validate_feedback_key(
            db, payload.feedback_key, exclude_id=row.id
        )
    if payload.dataset_ids is not None:
        row.dataset_ids = _validate_dataset_ids(payload.dataset_ids)
    if payload.level is not None:
        row.level = _validate_level(payload.level)
    if payload.critical is not None:
        row.critical = bool(payload.critical)

    evaluator_type = (
        _validate_type(payload.type) if payload.type is not None else row.type
    )
    criteria = (
        _validate_criteria(payload.criteria)
        if payload.criteria is not None
        else _criteria_out(row.criteria)
    )
    code_key = (
        str(payload.code_key or "").strip()
        if payload.code_key is not None
        else str(row.code_key or "")
    )
    dimension = (
        payload.dimension.strip()
        if payload.dimension is not None
        else str(row.dimension or "")
    )
    if evaluator_type == "code":
        code_key = _validate_code_key(code_key)
        criteria = []
        if not dimension:
            dimension = RULE_SPECS[code_key]["dimension"]
    else:
        code_key = ""
    row.type = evaluator_type
    row.code_key = code_key
    row.criteria = criteria
    row.dimension = dimension
    if evaluator_type == "code" and payload.code_key is not None:
        if payload.level is None:
            row.level = RULE_SPECS[code_key]["level"]
        if payload.critical is None:
            row.critical = bool(RULE_SPECS[code_key]["critical"])

    if payload.rubric is not None:
        row.rubric = payload.rubric.strip()
    if payload.judge_model is not None:
        row.judge_model = payload.judge_model.strip()
    if payload.judge_model_profile_id is not None:
        row.judge_model_profile_id = payload.judge_model_profile_id or None
    if payload.judge_temperature is not None:
        row.judge_temperature = float(payload.judge_temperature)
    if payload.judge_max_tokens is not None:
        row.judge_max_tokens = int(payload.judge_max_tokens or 2500)
    if payload.judge_context_window is not None:
        row.judge_context_window = int(payload.judge_context_window) or None
    if payload.judge_top_k is not None:
        row.judge_top_k = int(payload.judge_top_k) or None
    if payload.judge_reasoning_effort is not None:
        row.judge_reasoning_effort = (payload.judge_reasoning_effort or "").strip() or None
    if payload.few_shot is not None:
        row.few_shot = list(payload.few_shot)
    if payload.enabled is not None:
        row.enabled = bool(payload.enabled)
    if payload.creator is not None:
        row.creator = payload.creator.strip()
    if row.level != LEVEL_ASSERT:
        row.critical = False

    row.version = int(row.version or 1) + 1
    db.commit()
    db.refresh(row)
    return {"evaluator": _evaluator_out(row)}


@router.delete("/evaluators/{evaluator_id}")
def delete_evaluator(
    evaluator_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """删除评估器；历史反馈按 feedback_key 留档，不跟着删。"""
    row = _get_evaluator(db, evaluator_id)
    db.delete(row)
    db.commit()
    return {"deleted": evaluator_id}


def _preview_context(db: Session, payload: EvalPreviewIn) -> dict:
    expected: dict = {}
    history = list(payload.history or [])
    few_shot: list = []
    message = ""
    goal = ""
    if payload.case_id:
        example = db.get(EvalExample, payload.case_id)
        if example is None:
            raise HTTPException(status_code=404, detail="用例不存在")
        expected = dict(example.expected_output or {})
        input_payload = example.input_payload or {}
        if not history:
            history = list(input_payload.get("history") or [])
        message = str(input_payload.get("message") or "")
        few_shot = list(example.few_shot or [])
        goal = str(example.goal or "")
    return {
        "reply": payload.reply or "",
        "history": history,
        "expected": expected,
        "goal": goal,
        "intent_info": {},
        "tool_events": list(payload.tool_events or []),
        "nodes": [],
        "model_calls": [],
        "events": [],
        "message": message,
        "few_shot": few_shot,
    }


@router.post("/evaluators/{evaluator_id}/preview")
def preview_evaluator(
    evaluator_id: str,
    payload: EvalPreviewIn,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """用一条示例试跑该评估器，返回逐条结论，不落库。"""
    if not payload.case_id and payload.reply is None:
        raise HTTPException(
            status_code=400, detail="预览需要提供 case_id 或回复文本"
        )
    row = _get_evaluator(db, evaluator_id)
    ctx = _preview_context(db, payload)
    evaluator = _evaluator_payload(row)
    try:
        if row.type == "code":
            feedback = rules.evaluate_rules(evaluator, ctx)
        else:
            feedback = judges.evaluate_judge(db, evaluator, ctx)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"评估器配置无效：{exc}") from exc
    return {
        "evaluator_id": row.id,
        "value": feedback["value"],
        "comment": feedback["comment"],
        "checks": feedback["checks"],
        "critical_hit": feedback["critical_hit"],
    }


@router.get("/evaluators/{evaluator_id}/feedbacks")
def list_evaluator_feedbacks(
    evaluator_id: str,
    limit: int = 20,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """该评估器最近判过的轮次与结论（最新在前）。"""
    _get_evaluator(db, evaluator_id)
    safe_limit = max(1, min(int(limit or 20), 100))
    rows = (
        db.query(EvalFeedback)
        .filter(EvalFeedback.evaluator_id == evaluator_id)
        .order_by(EvalFeedback.created_at.desc(), EvalFeedback.id.desc())
        .limit(safe_limit)
        .all()
    )
    return {
        "feedbacks": [
            {
                "id": row.id,
                "run_id": row.run_id,
                "repetition_id": row.repetition_id,
                "evaluator_id": row.evaluator_id,
                "feedback_key": row.feedback_key,
                "dimension": row.dimension or "",
                "value": row.value,
                "comment": row.comment or "",
                "checks": list(row.checks or []),
                "critical_hit": bool(row.critical_hit),
                "source": row.source,
                "reviewer": row.reviewer or "",
                "criteria_version": row.criteria_version or "",
                "batch": int(row.batch or 1),
                "rescore_of": row.rescore_of,
                "created_at": _iso(row.created_at),
            }
            for row in rows
        ]
    }
