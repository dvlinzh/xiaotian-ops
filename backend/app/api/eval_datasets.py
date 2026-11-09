"""评测数据集与样例：LangSmith 式的 Dataset / Example 数据层。

数据集是样例的容器；样例带输入与期望，改一次记一版版本号。
"""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import EvalDataset, EvalExample, User
from ..security import require_roles

router = APIRouter(prefix="/api/eval", tags=["eval"])

_SCALAR_FIELDS = (
    "name",
    "goal",
    "category",
    "dimension",
    "difficulty",
    "risk",
    "source",
    "tags",
    "creator",
)


class EvalDatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    example_ids: list[str] = Field(default_factory=list)


class EvalExamplePatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    goal: str | None = None
    category: str | None = Field(default=None, max_length=60)
    dimension: str | None = Field(default=None, max_length=60)
    difficulty: str | None = Field(default=None, max_length=20)
    risk: str | None = Field(default=None, max_length=20)
    source: str | None = Field(default=None, max_length=40)
    tags: list[str] | None = None
    creator: str | None = Field(default=None, max_length=60)
    input: dict | None = None
    expected_output: dict | None = None


def _next_version(version: str) -> str:
    """版本号只递增小版本：v1.3 → v1.4。"""
    match = re.match(r"^v(\d+)\.(\d+)$", (version or "").strip())
    if not match:
        return "v1.1"
    return f"v{int(match.group(1))}.{int(match.group(2)) + 1}"


def _dataset_out(dataset: EvalDataset, example_count: int) -> dict:
    return {
        "id": dataset.id,
        "name": dataset.name,
        "description": dataset.description or "",
        "example_count": example_count,
        "created_at": dataset.created_at.isoformat() if dataset.created_at else None,
        "updated_at": dataset.updated_at.isoformat() if dataset.updated_at else None,
    }


def _example_out(example: EvalExample) -> dict:
    payload = example.input_payload or {}
    expected = example.expected_output or {}
    return {
        "id": example.id,
        "dataset_id": example.dataset_id,
        "name": example.name,
        "goal": example.goal or "",
        "category": example.category or "",
        "dimension": example.dimension or "",
        "difficulty": example.difficulty or "",
        "risk": example.risk or "",
        "source": example.source or "",
        "tags": list(example.tags or []),
        "creator": example.creator or "",
        "created_label": example.created_label or "",
        "version": example.version or "",
        "prev_version": example.prev_version or "",
        "input": {
            "history": [
                {"role": str(turn.get("role") or ""), "text": str(turn.get("text") or "")}
                for turn in (payload.get("history") or [])
                if isinstance(turn, dict)
            ],
            "message": str(payload.get("message") or ""),
        },
        "expected_output": {
            "should_do": list(expected.get("should_do") or []),
            "should_reply": str(expected.get("should_reply") or ""),
            "hard_boundaries": list(expected.get("hard_boundaries") or []),
            "risk_expect": str(expected.get("risk_expect") or ""),
            "must_use": list(expected.get("must_use") or []),
            "must_not_use": list(expected.get("must_not_use") or []),
            "reference": str(expected.get("reference") or ""),
        },
    }


def _copy_example(source: EvalExample, new_id: str, dataset_id: str) -> EvalExample:
    """复制一条样例到新数据集：内容一样，id 与归属换掉。"""
    return EvalExample(
        id=new_id,
        dataset_id=dataset_id,
        name=source.name,
        goal=source.goal,
        category=source.category,
        dimension=source.dimension,
        difficulty=source.difficulty,
        risk=source.risk,
        source=source.source,
        tags=list(source.tags or []),
        creator=source.creator,
        created_label=source.created_label,
        version=source.version,
        prev_version=source.prev_version,
        input_payload=dict(source.input_payload or {}),
        expected_output=dict(source.expected_output or {}),
    )


@router.get("/datasets")
def list_datasets(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """评测数据集列表，带每个集的样例数。"""
    rows = db.query(EvalDataset).order_by(EvalDataset.created_at, EvalDataset.id).all()
    counts = dict(
        db.query(EvalExample.dataset_id, func.count(EvalExample.id))
        .group_by(EvalExample.dataset_id)
        .all()
    )
    return {
        "datasets": [
            _dataset_out(row, int(counts.get(row.id, 0) or 0))
            for row in rows
        ]
    }


@router.get("/datasets/{dataset_id}/examples")
def list_dataset_examples(
    dataset_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """某个数据集下的样例。"""
    rows = (
        db.query(EvalExample)
        .filter(EvalExample.dataset_id == dataset_id)
        .order_by(EvalExample.id)
        .all()
    )
    return {"examples": [_example_out(row) for row in rows]}


@router.get("/examples/{example_id}")
def get_example(
    example_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """单条样例。"""
    row = db.get(EvalExample, example_id)
    if row is None:
        raise HTTPException(status_code=404, detail="样例不存在")
    return {"example": _example_out(row)}


@router.post("/datasets")
def create_dataset(
    payload: EvalDatasetCreate,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """新建数据集；给了 example_ids 就把这些样例复制一份挂到新集下。"""
    code = uuid.uuid4().hex[:8].upper()
    dataset = EvalDataset(
        id=f"G-{code}",
        name=payload.name.strip(),
        description=payload.description.strip(),
    )
    db.add(dataset)

    copied = 0
    for example_id in payload.example_ids:
        source = db.get(EvalExample, example_id.strip())
        if source is None:
            continue
        db.add(_copy_example(source, f"{source.id}-{code}", dataset.id))
        copied += 1

    db.commit()
    db.refresh(dataset)
    return {"dataset": _dataset_out(dataset, copied), "example_count": copied}


@router.patch("/examples/{example_id}")
def patch_example(
    example_id: str,
    payload: EvalExamplePatch,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """改样例：版本号递增，并记下上一版。"""
    row = db.get(EvalExample, example_id)
    if row is None:
        raise HTTPException(status_code=404, detail="样例不存在")

    fields = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if value is not None
    }
    for field in _SCALAR_FIELDS:
        if field in fields:
            setattr(row, field, fields[field])
    if "input" in fields:
        merged = dict(row.input_payload or {})
        merged.update(fields["input"])
        row.input_payload = merged
    if "expected_output" in fields:
        merged = dict(row.expected_output or {})
        merged.update(fields["expected_output"])
        row.expected_output = merged

    if fields:
        old_version = row.version or "v1.0"
        row.prev_version = f"上一版 {old_version}"
        row.version = _next_version(old_version)

    db.commit()
    db.refresh(row)
    return {"example": _example_out(row)}
