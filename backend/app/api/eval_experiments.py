"""评测集 · Experiment 批跑（LangSmith experiment）：一份配置 × 一个数据集全量跑一遍。

批跑 = 选定配置（提示词版本 / 模型 / 温度）+ 选定评估器 + 一个数据集，全量跑一遍。
配置与评估器在发起时定下并快照进实验，运行期只认快照——之后改配置或改评估器，
历史批跑照旧可复现。批跑起名 = 版本名；成员运行 = eval_case_runs 挂 experiment_id，
执行复用单条运行内核（``eval_cases._execute_run``），失败一条不中断整批。

结果页按用例给出「用例 × 反馈键」的结论矩阵；对比按用例与反馈键对齐出
「变好 / 变差 / 没变 / 新增 / 缺失」，错误单列。
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..agent.core import llm_config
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
    EvalNodeVarsIn,
    _current_prompt_versions,
    _effective_node_configs,
    _execute_run,
    _feedbacks_by_repetition,
    _repetitions_by_run,
    _resolve_evaluators,
    _resolve_node_configs,
    _run_out,
    _summarize,
    eval_max_concurrency,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/eval", tags=["eval"])

# 四态序：错误不参与大小比较（单列），其余按 0/1/2 排。
_VERDICT_RANK = {"不通过": 0, "不确定": 1, "通过": 2}
_DELTAS = ("变好", "变差", "没变", "新增", "缺失", "错误")
# 多轮结论不一致时的显示值（不是第五种判定，是「这几次没对齐」）。
_UNSTABLE = "不稳定"


class ExperimentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    dataset_id: str = Field(min_length=1, max_length=64)
    repetitions: int | None = Field(default=None, ge=1, le=10)
    baseline_experiment_id: int | None = None
    # 本次用的评估器；空 = 数据集挂载的默认判定组。
    evaluator_ids: list[str] = Field(default_factory=list)
    # 本次用的配置：逐节点变量。snapshot_id 给底，这里的显式字段覆盖。
    node_configs: dict[str, EvalNodeVarsIn] = Field(default_factory=dict)
    snapshot_id: int | None = None
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    model: str = Field(default="", max_length=100)
    temperature: float | None = None


class ExperimentBaselineIn(BaseModel):
    baseline_experiment_id: int | None = None


class ExperimentRenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


# ---------------------------------------------------------------------------
# 结论矩阵：每条用例 × 每个反馈键
# ---------------------------------------------------------------------------


def _key_verdicts(
    db: Session, members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]]
) -> dict[int, dict[str, dict]]:
    """每个成员运行：每个反馈键在各轮的结论（全同给该结论，不一致给「不稳定」）。"""
    rep_ids = [rep.id for _run, reps in members for rep in reps]
    feedbacks = _feedbacks_by_repetition(db, rep_ids)
    out: dict[int, dict[str, dict]] = {}
    for run, reps in members:
        per_key: dict[str, list[str]] = {}
        for rep in reps:
            for fb in feedbacks.get(rep.id, []):
                if (fb.batch or 1) != (rep.latest_feedback_batch or 1):
                    continue  # 只看最新批次：重判后的旧批次不作数
                key = fb.feedback_key or ""
                if not key:
                    continue
                per_key.setdefault(key, []).append(fb.value or "")
        verdicts: dict[str, dict] = {}
        for key, values in per_key.items():
            same = len(set(values)) == 1
            verdicts[key] = {
                "value": values[0] if same else _UNSTABLE,
                "rounds": values,
            }
        out[run.id] = verdicts
    return out


def _key_stats(rows: list[dict]) -> dict[str, dict]:
    """按反馈键聚合：各状态的轮次数与通过率（只统计计分轮次）。"""
    counters: dict[str, dict[str, int]] = {}
    for row in rows:
        for key, item in (row.get("key_verdicts") or {}).items():
            bucket = counters.setdefault(
                key, {"通过": 0, "不通过": 0, "不确定": 0, "错误": 0}
            )
            for value in item.get("rounds") or []:
                if value in bucket:
                    bucket[value] += 1
    stats: dict[str, dict] = {}
    for key, bucket in counters.items():
        scored = bucket["通过"] + bucket["不通过"]
        stats[key] = {
            **bucket,
            "scored": scored,
            "pass_rate": (bucket["通过"] / scored) if scored else None,
        }
    return stats


def _aggregate_verdict(values: list[str]) -> str:
    """多轮合成一个显示结论：错 > 不通过 > 全通过 > 不确定（混着不确定按不确定算）。"""
    if not values:
        return ""
    if any(value == "错误" for value in values):
        return "错误"
    if all(value == "通过" for value in values):
        return "通过"
    if any(value == "不通过" for value in values):
        return "不通过"
    return "不确定"


def _delta_by_verdict(base_value: str, new_value: str) -> str:
    if base_value == "错误" or new_value == "错误":
        return "错误"
    if not base_value:
        return "新增"
    if not new_value:
        return "缺失"
    base_rank = _VERDICT_RANK.get(base_value)
    new_rank = _VERDICT_RANK.get(new_value)
    if base_rank is None or new_rank is None:
        return "没变"
    if new_rank > base_rank:
        return "变好"
    if new_rank < base_rank:
        return "变差"
    return "没变"


# ---------------------------------------------------------------------------
# 批跑执行
# ---------------------------------------------------------------------------


def _execute_experiment(experiment_id: int, engine: Engine) -> None:
    """后台任务：建好成员运行后按并发上限并行跑；失败一条继续。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    run_ids: list[int] = []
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
        config = experiment.config_snapshot or {}
        # 评估器快照优先用发起时定下的（历史批跑可复现）；老数据没有再回落默认组。
        snapshots = list(config.get("evaluator_snapshots") or [])
        source = config.get("evaluator_source") or "default"
        if not snapshots:
            snapshots, source = _resolve_evaluators(db, [], experiment.dataset_id)
        cfg = get_model_config(db)
        prompt_versions = config.get("prompt_versions") or _current_prompt_versions(db, {})
        model = (config.get("model") or "").strip() or cfg["model"]
        temperature = config.get("temperature")
        node_configs = config.get("node_configs") or {}
        node_overrides = {
            node_id: {
                field: values[field]
                for field in llm_config.NODE_OVERRIDE_FIELDS
                if values.get(field) is not None
            }
            for node_id, values in node_configs.items()
        }
        node_overrides = {
            node_id: values for node_id, values in node_overrides.items() if values
        }
        repetitions = experiment.repetitions or 1
        options = {
            "model": model,
            "temperature": temperature,
            "prompt_versions": prompt_versions,
            "node_overrides": node_overrides,
        }
        dataset = db.get(EvalDataset, experiment.dataset_id)
        # 先把每条用例的成员运行建出来，再交给线程池按并发上限并行跑
        for example in examples:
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
                    "node_configs": node_configs
                    or _effective_node_configs(db, {}, prompt_versions),
                    "snapshot_id": config.get("snapshot_id"),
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
            db.flush()
            run_ids.append(run.id)
        db.commit()
        workers = max(1, min(eval_max_concurrency(), len(run_ids)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_run_experiment_case, experiment_id, run_id, options, engine)
                for run_id in run_ids
            ]
            for future in as_completed(futures):
                future.result()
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
            experiment.progress = {
                **(experiment.progress or {}),
                "error": f"{type(exc).__name__}: {exc}",
            }
            db.commit()
    finally:
        db.close()


# 并行收尾时多条线程都会刷新同一条实验的进度：进程内加锁，按库里的实际完成数覆盖写。
_PROGRESS_LOCK = threading.Lock()


def _run_experiment_case(experiment_id: int, run_id: int, options: dict, engine: Engine) -> None:
    """线程池里跑一条成员运行；异常标 failed，不拖垮整批。"""
    try:
        _execute_run(run_id, options, engine)
    except Exception as exc:  # noqa: BLE001 - 单条失败标 failed，整批继续
        logger.exception("experiment %s case run %s failed", experiment_id, run_id)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        db = factory()
        try:
            failed = db.get(EvalCaseRun, run_id)
            if failed is not None and failed.status != "failed":
                failed.status = "failed"
                failed.stage = "done"
                failed.reason = f"{type(exc).__name__}: {exc}"
                db.commit()
        finally:
            db.close()
    _refresh_experiment_progress(experiment_id, engine)


def _refresh_experiment_progress(experiment_id: int, engine: Engine) -> None:
    """按成员运行的实际状态刷新实验进度；并行下谁跑完谁触发，避免互相覆盖。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with _PROGRESS_LOCK:
        db = factory()
        try:
            experiment = db.get(EvalExperiment, experiment_id)
            if experiment is None:
                return
            members = (
                db.query(EvalCaseRun)
                .filter(EvalCaseRun.experiment_id == experiment_id)
                .all()
            )
            done = sum(1 for item in members if item.status in ("done", "failed"))
            running = next((item for item in members if item.status == "running"), None)
            experiment.progress = {
                "done_cases": done,
                "total": len(members),
                "current_case": running.case_name if running else "",
            }
            db.commit()
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------


def _config_out(experiment: EvalExperiment) -> dict:
    """这次批跑用的配置：模型 / 提示词版本 / 评估器——列表页一眼看出跑的是哪一版。"""
    config = experiment.config_snapshot or {}
    snapshots = list(config.get("evaluator_snapshots") or [])
    return {
        "model": config.get("model") or "",
        "temperature": config.get("temperature"),
        "prompt_versions": config.get("prompt_versions") or {},
        "node_configs": config.get("node_configs") or {},
        "evaluator_ids": config.get("evaluator_ids")
        or [str(item.get("id")) for item in snapshots],
        "evaluator_names": [str(item.get("name") or "") for item in snapshots],
        "evaluator_keys": [str(item.get("feedback_key") or "") for item in snapshots],
        "evaluator_source": config.get("evaluator_source") or "default",
        "snapshot_id": config.get("snapshot_id"),
    }


def _experiment_out(
    experiment: EvalExperiment,
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]],
    rows: list[dict] | None = None,
) -> dict:
    progress = experiment.progress or {}
    pooled = [rep for _run, reps in members for rep in reps]
    out = {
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
        "config": _config_out(experiment),
    }
    if rows is not None:
        out["key_stats"] = _key_stats(rows)
    return out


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


def _rows_out(
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]],
    verdicts: dict[int, dict[str, dict]],
) -> list[dict]:
    """结果表的一行 = 一条用例：结论 + 每个反馈键的结论 + 这一轮的输入输出与运行数据。"""
    rows: list[dict] = []
    for run, reps in members:
        summary = _summarize(reps) if run.status == "done" else None
        # 输入输出与运行数据取最后一轮：多轮时看最后一次跑出来的样子。
        last = reps[-1] if reps else None
        judge_input = (last.judge_input if last else None) or {}
        nodes = list(last.nodes or []) if last else []
        tools = list(last.tool_events or []) if last else []
        rows.append(
            {
                "case_id": run.case_id,
                "case_name": run.case_name or "",
                "run_id": run.id,
                "status": run.status or "done",
                "rounds": len(reps),
                "repetitions": run.repetitions or len(reps) or 1,
                "verdict": (reps[0].verdict or "") if len(reps) == 1 else "",
                "pass_rate": summary.get("pass_rate") if summary else None,
                "summary": summary,
                "key_verdicts": verdicts.get(run.id, {}),
                "input": judge_input.get("message") or "",
                "reply": (last.reply or "") if last else "",
                "trace": [
                    {"name": node.get("name") or "", "ms": node.get("ms") or 0}
                    for node in nodes
                ],
                "tools": [item.get("tool") or "" for item in tools],
                "agent_ms": (last.agent_ms or 0) if last else 0,
                "judge_ms": (last.judge_ms or 0) if last else 0,
                "prompt_tokens": (last.prompt_tokens or 0) if last else 0,
                "completion_tokens": (last.completion_tokens or 0) if last else 0,
            }
        )
    return rows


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

    # 配置与评估器在发起时定下并快照：之后改配置或改评估器都不影响这次批跑。
    snapshots, source = _resolve_evaluators(
        db, payload.evaluator_ids, payload.dataset_id
    )
    node_configs, snapshot_id, repetitions = _resolve_node_configs(
        db, payload.node_configs, payload.snapshot_id, payload.repetitions, cfg["model"]
    )
    requested_prompt = {
        node_id: str(version)
        for node_id, version in payload.prompt_versions.items()
        if version
    }
    for node_id, values in node_configs.items():
        version = values.get("prompt_version")
        if version:
            requested_prompt[node_id] = str(version)
    prompt_versions = _current_prompt_versions(db, requested_prompt)
    model = (payload.model or "").strip() or cfg["model"]
    temperature = (
        payload.temperature if payload.temperature is not None else cfg["temperature"]
    )

    experiment = EvalExperiment(
        name=payload.name.strip(),
        dataset_id=payload.dataset_id,
        repetitions=repetitions,
        baseline_experiment_id=payload.baseline_experiment_id,
        config_snapshot={
            "model": model,
            "temperature": temperature,
            "prompt_versions": prompt_versions,
            "node_configs": _effective_node_configs(db, node_configs, prompt_versions),
            "evaluator_ids": [str(item.get("id")) for item in snapshots],
            "evaluator_source": source,
            "evaluator_snapshots": snapshots,
            "repetitions": repetitions,
            "snapshot_id": snapshot_id,
            "criteria_version": CRITERIA_VERSION,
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
    """批跑实验列表（新在前）；带成员数、池化多轮汇总与这次用的配置。"""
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
    """实验详情：状态、进度、汇总、成员单条运行与「用例 × 反馈键」结论矩阵。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    members = _load_members(db, experiment_id)
    rows = _rows_out(members, _key_verdicts(db, members))
    return {
        "experiment": _experiment_out(experiment, members, rows),
        "members": _members_out(members),
        "rows": rows,
    }


@router.post("/experiments/{experiment_id}/baseline")
def set_experiment_baseline(
    experiment_id: int,
    payload: ExperimentBaselineIn,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """记住这次批跑的对比对象（基线）；列表页据此显示与基线的差。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    if payload.baseline_experiment_id is None:
        experiment.baseline_experiment_id = None
    else:
        baseline = db.get(EvalExperiment, payload.baseline_experiment_id)
        if baseline is None:
            raise HTTPException(status_code=404, detail="基线实验不存在")
        if baseline.dataset_id != experiment.dataset_id:
            raise HTTPException(status_code=400, detail="只能对比同一数据集的实验")
        if baseline.id == experiment.id:
            raise HTTPException(status_code=400, detail="不能把自己设为基线")
        experiment.baseline_experiment_id = baseline.id
    db.commit()
    return {"experiment_id": experiment.id, "baseline_experiment_id": experiment.baseline_experiment_id}


@router.patch("/experiments/{experiment_id}")
def rename_experiment(
    experiment_id: int,
    payload: ExperimentRenameIn,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """改版本名。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    experiment.name = payload.name.strip()
    db.commit()
    return {"experiment_id": experiment.id, "name": experiment.name}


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

    def case_key_verdicts(experiment_id: int) -> dict[str, dict[str, dict]]:
        """{用例 id: {反馈键: {value, rounds}}}"""
        rows = (
            db.query(EvalCaseRun)
            .filter(EvalCaseRun.experiment_id == experiment_id)
            .order_by(EvalCaseRun.id.asc())
            .all()
        )
        grouped = _repetitions_by_run(db, [row.id for row in rows])
        members = [(row, grouped.get(row.id, [])) for row in rows]
        verdicts = _key_verdicts(db, members)
        return {
            row.case_id: verdicts.get(row.id, {}) for row, _reps in members
        }

    base_map = conclusions(baseline)
    target_map = conclusions(experiment_id)
    base_keys = case_key_verdicts(baseline)
    target_keys = case_key_verdicts(experiment_id)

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
    key_counts: dict[str, dict[str, int]] = {}
    for case_id in case_ids:
        base_item = base_map.get(case_id)
        new_item = target_map.get(case_id)
        delta = delta_of(base_item, new_item)
        counts[delta] += 1

        # 逐反馈键的 delta：每个键各比各的，一列变好一列变差互不抵消。
        base_verdicts = base_keys.get(case_id, {})
        new_verdicts = target_keys.get(case_id, {})
        key_deltas: dict[str, str] = {}
        for key in dict.fromkeys([*base_verdicts.keys(), *new_verdicts.keys()]):
            base_value = _aggregate_verdict(
                (base_verdicts.get(key) or {}).get("rounds") or []
            )
            new_value = _aggregate_verdict(
                (new_verdicts.get(key) or {}).get("rounds") or []
            )
            key_delta = _delta_by_verdict(base_value, new_value)
            key_deltas[key] = key_delta
            bucket = key_counts.setdefault(key, {name: 0 for name in _DELTAS})
            bucket[key_delta] += 1

        rows.append(
            {
                "case_id": case_id,
                "case_name": (new_item or base_item or {}).get("case_name", ""),
                "base_verdict": display(base_item),
                "new_verdict": display(new_item),
                "delta": delta,
                "base_run_id": base_item["run_id"] if base_item else None,
                "new_run_id": new_item["run_id"] if new_item else None,
                "key_deltas": key_deltas,
            }
        )

    def key_stats_of(experiment_id: int) -> dict[str, dict]:
        rows_of = (
            db.query(EvalCaseRun)
            .filter(EvalCaseRun.experiment_id == experiment_id)
            .order_by(EvalCaseRun.id.asc())
            .all()
        )
        grouped = _repetitions_by_run(db, [row.id for row in rows_of])
        members = [(row, grouped.get(row.id, [])) for row in rows_of]
        verdicts = _key_verdicts(db, members)
        return _key_stats(_rows_out(members, verdicts))

    return {
        "base": {"id": base.id, "name": base.name},
        "target": {"id": target.id, "name": target.name},
        "rows": rows,
        "summary": counts,
        "key_deltas": key_counts,
        "key_stats": {
            "base": key_stats_of(baseline),
            "target": key_stats_of(experiment_id),
        },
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
