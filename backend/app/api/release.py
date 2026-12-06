"""发布管理接口：候选配置、A/B 回归、门禁、发布与紧急回滚。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ReleasePublication, ReleaseRun, ReleaseSnapshot, User
from ..security import get_current_user, require_feature
from ..services import release as release_service

router = APIRouter(prefix="/api/release", tags=["release"])


class ReleaseRunIn(BaseModel):
    # release：发布回归（固定三集 + 门禁）；normal：普通回归（选 1-4 个范围，可 A/B）。
    run_type: str = Field(default="release", max_length=20)
    # ab：线上 vs 候选；candidate：只跑候选。发布回归固定 ab。
    mode: str = Field(default="ab", max_length=20)
    # 四块配置；缺块沿用当前线上值。
    bundle: dict = Field(default_factory=dict)
    # 可选：显式指定 A 组基线；默认取当前线上。
    baseline: dict | None = None
    dataset_id: str | None = Field(default=None, max_length=64)
    dataset_ids: list[str] = Field(default_factory=list)
    # 普通回归可按标记集选范围：standard / regression / adversarial，跨评测集聚合。
    tag_keys: list[str] = Field(default_factory=list)
    case_ids: list[str] = Field(default_factory=list)
    evaluator_ids: list[str] = Field(default_factory=list)
    repetitions: int = Field(default=1, ge=1, le=10)


class GateIn(BaseModel):
    completion_rate: float | None = None
    max_errors: int | None = None
    max_red_lines: int | None = None
    overall_pass_rate: float | None = None
    standard_not_worse: bool | None = None
    regression_not_worse: bool | None = None
    adversarial_not_worse: bool | None = None
    max_key_regressions: int | None = None
    max_latency_ratio: float | None = None
    max_unsure_rate: float | None = None


class EmergencyRollbackIn(BaseModel):
    snapshot_id: int
    reason: str = Field(min_length=1, max_length=500)


@router.get("/overview")
def overview(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return release_service.overview(db, user)


@router.post("/validate")
def validate_bundle(
    payload: dict,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """预览候选包与变更差异；不落库、不跑回归。"""
    try:
        candidate = release_service.normalize_bundle(db, payload.get("bundle") or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    current = release_service.release_snapshots.current_content(db)
    return {
        "bundle": candidate,
        "diff": release_service.bundle_diff(current, candidate),
    }


@router.get("/gate")
def get_gate(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return release_service.get_gate(db)


@router.put("/gate")
def put_gate(
    payload: GateIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("release")),
):
    try:
        return release_service.save_gate(db, payload.model_dump(exclude_unset=True), user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/runs")
def list_runs(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return {
        "runs": [
            release_service._run_out(db, run, brief=True)
            for run in release_service._recent_runs(db, 20)
        ]
    }


@router.post("/runs", status_code=202)
def create_run(
    payload: ReleaseRunIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("release")),
):
    try:
        run = release_service.create_run(
            db, payload=payload.model_dump(), user=user
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return release_service.get_run(db, run.id)


@router.get("/runs/{run_id}")
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        return release_service.get_run(db, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/runs/{run_id}/cancel")
def cancel_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("release")),
):
    run = db.get(ReleaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="回归记录不存在")
    try:
        return release_service.cancel_run(db, run, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/runs/{run_id}/retry")
def retry_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("release")),
):
    run = db.get(ReleaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="回归记录不存在")
    try:
        return release_service.retry_run(db, run, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/runs/{run_id}/publish", status_code=202)
def publish_run(
    run_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("release")),
):
    run = db.get(ReleaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="回归记录不存在")
    try:
        publication = release_service.publish_run(db, run, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return release_service.publication_out(db, publication)


@router.get("/publications/{publication_id}")
def get_publication(
    publication_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = db.get(ReleasePublication, publication_id)
    if row is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    return release_service.publication_out(db, row)


@router.get("/snapshots")
def list_snapshots(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = (
        db.query(ReleaseSnapshot)
        .order_by(ReleaseSnapshot.created_at.desc(), ReleaseSnapshot.id.desc())
        .limit(30)
        .all()
    )
    return {
        "snapshots": [
            {
                "id": row.id,
                "version": row.version,
                "name": row.name,
                "status": row.status or "",
                "bundle_hash": row.bundle_hash or "",
                "gate_result": row.gate_result or {},
                "release_run_id": row.release_run_id,
                "created_by": row.created_by_name or "",
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(
    snapshot_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = db.get(ReleaseSnapshot, snapshot_id)
    if row is None:
        raise HTTPException(status_code=404, detail="版本不存在")
    return {
        "id": row.id,
        "version": row.version,
        "name": row.name,
        "status": row.status or "",
        "content": row.content or {},
        "gate_result": row.gate_result or {},
        "bundle_hash": row.bundle_hash or "",
        "created_by": row.created_by_name or "",
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/emergency-rollback", status_code=202)
def emergency_rollback(
    payload: EmergencyRollbackIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("release")),
):
    try:
        publication = release_service.emergency_rollback(
            db,
            snapshot_id=payload.snapshot_id,
            reason=payload.reason,
            user=user,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return release_service.publication_out(db, publication)
