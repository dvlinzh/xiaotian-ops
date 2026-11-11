"""评测体系 v1 · 评估器管理（交接 §六 / §八 / §九）。

一个评估器 = 一组判据 + 一个裁判（模型裁判或内置规则），落库可复用，
挂载到 Split（场景族），聚合轴是 ``feedback_key``。11 条内置规则与 6 个默认
模型裁判的基线只在 ``eval_engine.contracts`` 里定义一份，这里只落库与校验。

接口（前端 api.ts / types.ts 已按此写死）::

    GET    /api/eval/evaluators                 列表 + 规则键/维度/级别清单
    GET    /api/eval/evaluators/{id}
    POST   /api/eval/evaluators                 新建（可带 split_ids 一并挂载）
    PATCH  /api/eval/evaluators/{id}            局部更新，version +1
    DELETE /api/eval/evaluators/{id}            有挂载 → 409
    POST   /api/eval/evaluators/{id}/attach     split_ids 全量同步挂载
    DELETE /api/eval/evaluators/{id}/attach/{split_id}
    POST   /api/eval/evaluators/{id}/preview    示例试跑，不落库
    GET    /api/eval/evaluators/{id}/feedbacks  最近判定

权限：写操作（新建/编辑/删除/挂载）限 supervisor；列表、详情、预览与
最近反馈是读操作，跑测试的 agent 也需要，因此放开到 agent + supervisor。
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..eval_engine import judges, rules
from ..eval_engine.contracts import (
    EVALUATOR_FEEDBACK_PREFIX,
    HUMAN_FEEDBACK_PREFIX,
    LEVELS,
    RULE_NAMES,
    RULE_SPECS,
    LEVEL_ASSERT,
)
from ..models import (
    EvalDatasetSplit,
    EvalEvaluator,
    EvalEvaluatorBinding,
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
    rubric: str = ""
    criteria: list[dict] = Field(default_factory=list)
    judge_model: str = ""
    judge_temperature: float = 0.0
    judge_max_tokens: int = 2500
    few_shot: list[dict] = Field(default_factory=list)
    code_key: str = ""
    enabled: bool = True
    creator: str = ""
    split_ids: list[str] = Field(default_factory=list)


class EvalEvaluatorPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    type: str | None = None
    feedback_key: str | None = None
    dimension: str | None = None
    rubric: str | None = None
    criteria: list[dict] | None = None
    judge_model: str | None = None
    judge_temperature: float | None = None
    judge_max_tokens: int | None = None
    few_shot: list[dict] | None = None
    code_key: str | None = None
    enabled: bool | None = None
    creator: str | None = None
    split_ids: list[str] | None = None


class EvalAttachIn(BaseModel):
    split_ids: list[str] = Field(default_factory=list)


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
        for key, spec in RULE_SPECS.items()
    ]


def _evaluator_out(
    row: EvalEvaluator,
    bindings: list[EvalEvaluatorBinding],
    split_names: dict[str, str],
) -> dict:
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "description": row.description or "",
        "type": row.type,
        "feedback_key": row.feedback_key,
        "dimension": row.dimension or "",
        "rubric": row.rubric or "",
        "criteria": _criteria_out(row.criteria),
        "judge_model": row.judge_model or "",
        "judge_temperature": float(row.judge_temperature or 0.0),
        "judge_max_tokens": int(row.judge_max_tokens or 0),
        "few_shot": list(row.few_shot or []),
        "code_key": row.code_key or "",
        "version": int(row.version or 1),
        "enabled": bool(row.enabled),
        "creator": row.creator or "",
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
        "bindings": [
            {
                "split_id": binding.split_id,
                "split_name": split_names.get(binding.split_id, ""),
                "enabled": bool(binding.enabled),
            }
            for binding in sorted(bindings, key=lambda item: item.split_id)
        ],
    }


def _evaluators_out(db: Session, rows: list[EvalEvaluator]) -> list[dict]:
    ids = [row.id for row in rows]
    split_names = {split.id: split.name for split in db.query(EvalDatasetSplit).all()}
    bindings: dict[str, list[EvalEvaluatorBinding]] = {}
    if ids:
        for binding in (
            db.query(EvalEvaluatorBinding)
            .filter(EvalEvaluatorBinding.evaluator_id.in_(ids))
            .all()
        ):
            bindings.setdefault(binding.evaluator_id, []).append(binding)
    return [
        _evaluator_out(row, bindings.get(row.id, []), split_names) for row in rows
    ]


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
        "rubric": row.rubric or "",
        "criteria": _criteria_out(row.criteria),
        "judge_model": row.judge_model or "",
        "judge_temperature": float(row.judge_temperature or 0.0),
        "judge_max_tokens": int(row.judge_max_tokens or 0),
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


def _validate_feedback_key(
    db: Session, raw: str, *, exclude_id: str | None = None
) -> str:
    key = str(raw or "").strip()
    if key.startswith(HUMAN_FEEDBACK_PREFIX):
        raise HTTPException(
            status_code=400, detail="反馈键不能使用 human_ 前缀（那是人工评分项）"
        )
    if not key.startswith(EVALUATOR_FEEDBACK_PREFIX):
        raise HTTPException(
            status_code=400, detail="反馈键必须以 eval_ 开头"
        )
    query = db.query(EvalEvaluator).filter(EvalEvaluator.feedback_key == key)
    if exclude_id:
        query = query.filter(EvalEvaluator.id != exclude_id)
    conflict = query.first()
    if conflict is not None:
        raise HTTPException(
            status_code=409, detail=f"反馈键 {key} 已被评估器「{conflict.name}」使用"
        )
    return key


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


def _validate_llm_assert(criteria: list[dict]) -> None:
    """模型裁判至少要一条 assert 判据，否则轮内合成没有判定依据。"""
    if not any(item["level"] == LEVEL_ASSERT for item in criteria):
        raise HTTPException(
            status_code=400,
            detail="模型裁判至少需要一条 level=assert 的判据，否则没有判定依据",
        )


def _validate_code_key(raw: str) -> str:
    key = str(raw or "").strip()
    if key not in RULE_SPECS:
        raise HTTPException(
            status_code=400, detail=f"内置规则不存在：{key or '（空）'}"
        )
    return key


def _validate_split_ids(db: Session, raw: list[str] | None) -> list[str]:
    ids: list[str] = []
    for item in raw or []:
        split_id = str(item or "").strip()
        if split_id and split_id not in ids:
            ids.append(split_id)
    if not ids:
        return ids
    found = {
        row.id
        for row in db.query(EvalDatasetSplit)
        .filter(EvalDatasetSplit.id.in_(ids))
        .all()
    }
    missing = [split_id for split_id in ids if split_id not in found]
    if missing:
        raise HTTPException(status_code=400, detail=f"分组不存在：{'、'.join(missing)}")
    return ids


def _sync_bindings(db: Session, evaluator_id: str, split_ids: list[str]) -> None:
    """全量同步挂载：缺的建、多的删、已有的恢复启用。"""
    existing = {
        binding.split_id: binding
        for binding in db.query(EvalEvaluatorBinding)
        .filter(EvalEvaluatorBinding.evaluator_id == evaluator_id)
        .all()
    }
    for split_id, binding in existing.items():
        if split_id not in split_ids:
            db.delete(binding)
        elif not binding.enabled:
            binding.enabled = True
    for split_id in split_ids:
        if split_id not in existing:
            db.add(
                EvalEvaluatorBinding(
                    evaluator_id=evaluator_id, split_id=split_id, enabled=True
                )
            )


# --- 接口 ---


@router.get("/evaluators")
def list_evaluators(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """全部评估器（含停用的），附带规则键、维度、级别清单供编辑页下拉。"""
    rows = (
        db.query(EvalEvaluator)
        .order_by(EvalEvaluator.created_at, EvalEvaluator.id)
        .all()
    )
    return {
        "evaluators": _evaluators_out(db, rows),
        "rule_keys": _rule_keys(),
        "dimensions": list(DIMENSIONS),
        "levels": list(LEVELS),
    }


@router.get("/evaluators/{evaluator_id}")
def get_evaluator(
    evaluator_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    row = _get_evaluator(db, evaluator_id)
    return {"evaluator": _evaluators_out(db, [row])[0]}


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
    criteria = _validate_criteria(payload.criteria)
    dimension = payload.dimension.strip()
    code_key = ""
    if evaluator_type == "code":
        code_key = _validate_code_key(payload.code_key)
        criteria = []
        if not dimension:
            dimension = RULE_SPECS[code_key]["dimension"]
    else:
        _validate_llm_assert(criteria)
    split_ids = _validate_split_ids(db, payload.split_ids)
    evaluator = EvalEvaluator(
        id=f"ev-{uuid.uuid4().hex[:10]}",
        key=f"custom_{uuid.uuid4().hex[:8]}",
        name=name,
        description=payload.description.strip(),
        type=evaluator_type,
        feedback_key=feedback_key,
        dimension=dimension,
        rubric=payload.rubric.strip(),
        criteria=criteria,
        judge_model=payload.judge_model.strip(),
        judge_temperature=float(payload.judge_temperature),
        judge_max_tokens=int(payload.judge_max_tokens or 2500),
        few_shot=list(payload.few_shot or []),
        code_key=code_key,
        version=1,
        enabled=bool(payload.enabled),
        creator=payload.creator.strip() or (user.name or user.email),
    )
    db.add(evaluator)
    db.flush()
    if split_ids:
        _sync_bindings(db, evaluator.id, split_ids)
    db.commit()
    db.refresh(evaluator)
    return {"evaluator": _evaluators_out(db, [evaluator])[0]}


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
        _validate_llm_assert(criteria)
    row.type = evaluator_type
    row.code_key = code_key
    row.criteria = criteria
    row.dimension = dimension

    if payload.rubric is not None:
        row.rubric = payload.rubric.strip()
    if payload.judge_model is not None:
        row.judge_model = payload.judge_model.strip()
    if payload.judge_temperature is not None:
        row.judge_temperature = float(payload.judge_temperature)
    if payload.judge_max_tokens is not None:
        row.judge_max_tokens = int(payload.judge_max_tokens or 2500)
    if payload.few_shot is not None:
        row.few_shot = list(payload.few_shot)
    if payload.enabled is not None:
        row.enabled = bool(payload.enabled)
    if payload.creator is not None:
        row.creator = payload.creator.strip()
    if payload.split_ids is not None:
        _sync_bindings(db, row.id, _validate_split_ids(db, payload.split_ids))

    row.version = int(row.version or 1) + 1
    db.commit()
    db.refresh(row)
    return {"evaluator": _evaluators_out(db, [row])[0]}


@router.delete("/evaluators/{evaluator_id}")
def delete_evaluator(
    evaluator_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """删除评估器；历史反馈按 feedback_key 留档，不跟着删。"""
    row = _get_evaluator(db, evaluator_id)
    mounted = (
        db.query(EvalEvaluatorBinding)
        .filter(EvalEvaluatorBinding.evaluator_id == evaluator_id)
        .count()
    )
    if mounted:
        raise HTTPException(
            status_code=409,
            detail=f"评估器还挂在 {mounted} 个分组上，请先摘除挂载再删除",
        )
    db.delete(row)
    db.commit()
    return {"deleted": evaluator_id}


@router.post("/evaluators/{evaluator_id}/attach")
def attach_evaluator(
    evaluator_id: str,
    payload: EvalAttachIn,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """按 split_ids 全量同步挂载：缺的建、多的删、已有的恢复启用。"""
    row = _get_evaluator(db, evaluator_id)
    _sync_bindings(db, row.id, _validate_split_ids(db, payload.split_ids))
    db.commit()
    db.refresh(row)
    return {"evaluator": _evaluators_out(db, [row])[0]}


@router.delete("/evaluators/{evaluator_id}/attach/{split_id}")
def detach_evaluator(
    evaluator_id: str,
    split_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """摘掉一个分组的挂载；没挂也返回当前评估器（重复点不报错）。"""
    row = _get_evaluator(db, evaluator_id)
    binding = (
        db.query(EvalEvaluatorBinding)
        .filter(
            EvalEvaluatorBinding.evaluator_id == evaluator_id,
            EvalEvaluatorBinding.split_id == split_id,
        )
        .first()
    )
    if binding is not None:
        db.delete(binding)
        db.commit()
        db.refresh(row)
    return {"evaluator": _evaluators_out(db, [row])[0]}


def _preview_context(db: Session, payload: EvalPreviewIn) -> dict:
    expected: dict = {}
    history = list(payload.history or [])
    message = ""
    if payload.case_id:
        example = db.get(EvalExample, payload.case_id)
        if example is None:
            raise HTTPException(status_code=404, detail="用例不存在")
        expected = dict(example.expected_output or {})
        input_payload = example.input_payload or {}
        if not history:
            history = list(input_payload.get("history") or [])
        message = str(input_payload.get("message") or "")
    return {
        "reply": payload.reply or "",
        "history": history,
        "expected": expected,
        "tool_events": list(payload.tool_events or []),
        "nodes": [],
        "model_calls": [],
        "events": [],
        "message": message,
    }


@router.post("/evaluators/{evaluator_id}/preview")
def preview_evaluator(
    evaluator_id: str,
    payload: EvalPreviewIn,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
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
    _user: User = Depends(require_roles("agent", "supervisor")),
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
