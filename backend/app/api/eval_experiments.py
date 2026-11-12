"""评测集 · Experiment 批跑（LangSmith experiment）：一份配置 × 一个数据集全量跑一遍。

批跑起名 = 版本名；成员运行 = eval_case_runs 挂 experiment_id，执行复用单条运行
内核（``eval_cases._execute_run``），失败一条不中断整批。对比（compare）按用例
对齐出「变好 / 变差 / 没变 / 新增 / 缺失」，错误单列。
"""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..db import get_db
from ..eval_engine.contracts import CRITERIA_VERSION
from ..models import (
    EvalCaseRun,
    EvalDataset,
    EvalExample,
    EvalExperiment,
    EvalFeedback,
    EvalRunRepetition,
    User,
    utcnow,
)
from ..security import require_roles
from ..services.settings import get_model_config
from .eval_cases import (
    _current_prompt_versions,
    _effective_node_configs,
    _execute_run,
    _repetitions_by_run,
    _resolve_evaluators,
    _run_out,
    _summarize,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/eval", tags=["eval"])

# 四态序：错误不参与大小比较（单列），其余按 0/1/2 排。
_VERDICT_RANK = {"不通过": 0, "不确定": 1, "通过": 2}
_DELTAS = ("变好", "变差", "没变", "新增", "缺失", "错误")


class ExperimentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    dataset_id: str = Field(min_length=1, max_length=64)
    repetitions: int | None = Field(default=None, ge=1, le=10)
    baseline_experiment_id: int | None = None


def _experiment_out(
    experiment: EvalExperiment, members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]]
) -> dict:
    progress = experiment.progress or {}
    pooled = [rep for _run, reps in members for rep in reps]
    return {
        "id": experiment.id,
        "name": experiment.name,
        "dataset_id": experiment.dataset_id,
        "repetitions": experiment.repetitions or 1,
        "baseline_experiment_id": experiment.baseline_experiment_id,
        "status": experiment.status or "running",
        "progress": progress,
        "case_count": progress.get("total") or len(members),
        "done_cases": progress.get("done_cases") or 0,
        "created_at": experiment.created_at.isoformat() if experiment.created_at else None,
        "finished_at": experiment.finished_at.isoformat() if experiment.finished_at else None,
        "summary": _summarize(pooled),
    }


def _members_out(
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]]
) -> list[dict]:
    return [_run_out(run, reps) for run, reps in members]


def _load_members(db: Session, experiment_id: int) -> list[tuple[EvalCaseRun, list[EvalRunRepetition]]]:
    runs = (
        db.query(EvalCaseRun)
        .filter(EvalCaseRun.experiment_id == experiment_id)
        .order_by(EvalCaseRun.id.asc())
        .all()
    )
    grouped = _repetitions_by_run(db, [run.id for run in runs])
    return [(run, grouped.get(run.id, [])) for run in runs]


# ---------------------------------------------------------------------------
# 批跑执行
# ---------------------------------------------------------------------------


def _execute_experiment(experiment_id: int, engine: Engine) -> None:
    """后台任务：逐用例建成员运行并调用单条运行内核；失败一条继续。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        experiment = db.get(EvalExperiment, experiment_id)
        if experiment is None:
            return
        examples = (
            db.query(EvalExample)
            .filter(EvalExample.dataset_id == experiment.dataset_id)
            .order_by(EvalExample.id.asc())
            .all()
        )
        snapshots, source = _resolve_evaluators(db, [], experiment.dataset_id)
        cfg = get_model_config(db)
        config = experiment.config_snapshot or {}
        prompt_versions = config.get("prompt_versions") or _current_prompt_versions(db, {})
        model = (config.get("model") or "").strip() or cfg["model"]
        temperature = config.get("temperature")
        repetitions = experiment.repetitions or 1
        options = {
            "model": model,
            "temperature": temperature,
            "prompt_versions": prompt_versions,
            "node_overrides": {},
        }
        dataset = db.get(EvalDataset, experiment.dataset_id)
        total = len(examples)
        for index, example in enumerate(examples, 1):
            experiment = db.get(EvalExperiment, experiment_id)
            experiment.progress = {
                "done_cases": index - 1,
                "total": total,
                "current_case": example.name,
            }
            db.commit()
            run = EvalCaseRun(
                case_id=example.id,
                case_name=example.name,
                status="running",
                stage="agent",
                repetitions=repetitions,
                evaluator_snapshots=snapshots,
                config_snapshot={
                    "prompt_versions": prompt_versions,
                    "model": model,
                    "temperature": temperature,
                    "repetitions": repetitions,
                    "evaluator_source": source,
                    "node_configs": _effective_node_configs(db, {}, prompt_versions),
                    "snapshot_id": None,
                },
                dataset_revision=(dataset.revision or 1) if dataset else 1,
                criteria_version=CRITERIA_VERSION,
                experiment_id=experiment_id,
                progress={
                    "round": 0,
                    "evaluators_done": 0,
                    "evaluators_total": len(snapshots),
                    "phase": "agent",
                },
            )
            db.add(run)
            db.commit()
            run_id = run.id
            try:
                # 单条运行内核自建会话、自拿串行锁；这里只做批调度。
                _execute_run(run_id, options, engine)
            except Exception as exc:  # noqa: BLE001 - 单条失败标 failed，整批继续
                logger.exception("experiment %s case %s failed", experiment_id, example.id)
                failed = db.get(EvalCaseRun, run_id)
                if failed is not None and failed.status != "failed":
                    failed.status = "failed"
                    failed.stage = "done"
                    failed.reason = f"{type(exc).__name__}: {exc}"
                    db.commit()
            experiment = db.get(EvalExperiment, experiment_id)
            experiment.progress = {
                "done_cases": index,
                "total": total,
                "current_case": example.name,
            }
            db.commit()
        experiment = db.get(EvalExperiment, experiment_id)
        experiment.status = "done"
        experiment.finished_at = utcnow()
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 整批失败标 failed，前端显示原因
        logger.exception("experiment %s failed", experiment_id)
        db.rollback()
        experiment = db.get(EvalExperiment, experiment_id)
        if experiment is not None:
            experiment.status = "failed"
            experiment.finished_at = utcnow()
            experiment.progress = {**(experiment.progress or {}), "error": f"{type(exc).__name__}: {exc}"}
            db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------


@router.post("/experiments", status_code=202)
def create_experiment(
    payload: ExperimentCreate,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """建一次批跑并立即返回；后台逐用例执行。批跑起名 = 版本名。"""
    dataset = db.get(EvalDataset, payload.dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"数据集不存在：{payload.dataset_id}")
    case_count = (
        db.query(EvalExample).filter(EvalExample.dataset_id == payload.dataset_id).count()
    )
    if not case_count:
        raise HTTPException(status_code=400, detail="数据集里还没有用例")
    cfg = get_model_config(db)
    if not cfg.get("api_key"):
        raise HTTPException(
            status_code=503,
            detail="模型未配置：请先在「配置 · LLM」里填写 API Key",
        )
    if payload.baseline_experiment_id is not None:
        baseline = db.get(EvalExperiment, payload.baseline_experiment_id)
        if baseline is None or baseline.dataset_id != payload.dataset_id:
            raise HTTPException(status_code=400, detail="基线实验不存在或不属于该数据集")
    repetitions = payload.repetitions or 1
    experiment = EvalExperiment(
        name=payload.name.strip(),
        dataset_id=payload.dataset_id,
        repetitions=repetitions,
        baseline_experiment_id=payload.baseline_experiment_id,
        config_snapshot={
            "model": cfg["model"],
            "temperature": cfg["temperature"],
            "prompt_versions": _current_prompt_versions(db, {}),
            "repetitions": repetitions,
        },
        status="running",
        progress={"done_cases": 0, "total": case_count, "current_case": ""},
    )
    db.add(experiment)
    db.commit()
    db.refresh(experiment)
    background.add_task(_execute_experiment, experiment.id, db.get_bind())
    return {"experiment_id": experiment.id, "status": "running"}


@router.get("/experiments")
def list_experiments(
    dataset_id: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """批跑实验列表（新在前）；带成员数与池化多轮汇总。"""
    query = db.query(EvalExperiment)
    if dataset_id:
        query = query.filter(EvalExperiment.dataset_id == dataset_id)
    rows = query.order_by(EvalExperiment.created_at.desc(), EvalExperiment.id.desc()).all()
    return {
        "experiments": [
            _experiment_out(row, _load_members(db, row.id)) for row in rows
        ]
    }


@router.get("/experiments/{experiment_id}")
def get_experiment(
    experiment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """实验详情：状态、进度、汇总与成员单条运行（前端轮询用）。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    members = _load_members(db, experiment_id)
    return {
        "experiment": _experiment_out(experiment, members),
        "members": _members_out(members),
    }


@router.get("/experiments/{experiment_id}/compare")
def compare_experiments(
    experiment_id: int,
    baseline: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """基线对比：按用例对齐出逐条 diff（变好/变差/没变/新增/缺失，错误单列）+ 汇总计数。"""
    target = db.get(EvalExperiment, experiment_id)
    base = db.get(EvalExperiment, baseline)
    if target is None or base is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    if target.dataset_id != base.dataset_id:
        raise HTTPException(status_code=400, detail="只能对比同一数据集的实验")
    if target.id == base.id:
        raise HTTPException(status_code=400, detail="不能和自己对比")

    def conclusions(experiment_id: int) -> dict[str, dict]:
        rows = (
            db.query(EvalCaseRun)
            .filter(EvalCaseRun.experiment_id == experiment_id)
            .order_by(EvalCaseRun.id.asc())
            .all()
        )
        grouped = _repetitions_by_run(db, [row.id for row in rows])
        out: dict[str, dict] = {}
        for row in rows:
            reps = grouped.get(row.id, [])
            summary = _summarize(reps)
            pass_rate = summary.get("pass_rate") if summary else None
            out[row.case_id] = {
                "case_name": row.case_name or "",
                "run_id": row.id,
                "rounds": len(reps),
                "verdict": (reps[0].verdict or "") if len(reps) == 1 else "",
                "pass_rate": pass_rate,
            }
        return out

    base_map = conclusions(baseline)
    target_map = conclusions(experiment_id)

    def display(item: dict | None) -> str:
        if item is None:
            return "—"
        if item["rounds"] == 1:
            return item["verdict"] or "—"
        if item["pass_rate"] is None:
            return "—"
        return f"通过率 {round(item['pass_rate'] * 100)}%"

    def delta_of(base_item: dict | None, new_item: dict | None) -> str:
        if base_item is None:
            return "新增"
        if new_item is None:
            return "缺失"
        if base_item["rounds"] == 0 or new_item["rounds"] == 0:
            return "错误"
        if base_item["rounds"] == 1 and new_item["rounds"] == 1:
            base_verdict = base_item["verdict"]
            new_verdict = new_item["verdict"]
            if base_verdict not in _VERDICT_RANK or new_verdict not in _VERDICT_RANK:
                return "错误"
            if _VERDICT_RANK[new_verdict] > _VERDICT_RANK[base_verdict]:
                return "变好"
            if _VERDICT_RANK[new_verdict] < _VERDICT_RANK[base_verdict]:
                return "变差"
            return "没变"
        base_rate = base_item["pass_rate"]
        new_rate = new_item["pass_rate"]
        if base_rate is None or new_rate is None:
            return "错误"
        if new_rate > base_rate:
            return "变好"
        if new_rate < base_rate:
            return "变差"
        return "没变"

    case_ids = list(dict.fromkeys([*target_map.keys(), *base_map.keys()]))
    rows: list[dict] = []
    counts = {key: 0 for key in _DELTAS}
    for case_id in case_ids:
        base_item = base_map.get(case_id)
        new_item = target_map.get(case_id)
        delta = delta_of(base_item, new_item)
        counts[delta] += 1
        rows.append(
            {
                "case_id": case_id,
                "case_name": (new_item or base_item or {}).get("case_name", ""),
                "base_verdict": display(base_item),
                "new_verdict": display(new_item),
                "delta": delta,
                "base_run_id": base_item["run_id"] if base_item else None,
                "new_run_id": new_item["run_id"] if new_item else None,
            }
        )
    return {
        "base": {"id": base.id, "name": base.name},
        "target": {"id": target.id, "name": target.name},
        "rows": rows,
        "summary": counts,
    }


@router.delete("/experiments/{experiment_id}")
def delete_experiment(
    experiment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """删除一次批跑：连同全部成员运行、轮次与反馈一起删（同单条运行的删除语义）。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    run_ids = [
        row.id
        for row in db.query(EvalCaseRun)
        .filter(EvalCaseRun.experiment_id == experiment_id)
        .all()
    ]
    if run_ids:
        db.query(EvalFeedback).filter(EvalFeedback.run_id.in_(run_ids)).delete(
            synchronize_session=False
        )
        db.query(EvalRunRepetition).filter(EvalRunRepetition.run_id.in_(run_ids)).delete(
            synchronize_session=False
        )
        db.query(EvalCaseRun).filter(EvalCaseRun.id.in_(run_ids)).delete(
            synchronize_session=False
        )
    db.delete(experiment)
    db.commit()
    return {"deleted": experiment_id}
