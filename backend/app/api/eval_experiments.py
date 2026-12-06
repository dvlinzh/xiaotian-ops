"""评测集 · Experiment 批跑（LangSmith experiment）：一份配置 × 一个数据集全量跑一遍。

批跑 = 选定配置（提示词版本 / 模型 / 温度）+ 选定评估器 + 一个数据集，全量跑一遍。
配置与评估器在发起时定下并快照进实验，运行期只认快照——之后改配置或改评估器，
历史批跑照旧可复现。批跑起名 = 版本名；成员运行 = eval_case_runs 挂 experiment_id，
执行复用单条运行内核（``eval_cases._execute_run``），失败一条不中断整批。

结果页按用例给出「用例 × 指标」的结论矩阵；对比按用例与指标对齐出
「变好 / 变差 / 没变 / 新增 / 缺失」，错误单列；另给两边的事实点级准确率。
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func
from sqlalchemy.orm import Session, sessionmaker

from ..agent.core import llm_config
from ..agent.core import prompts as core_prompts
from ..db import get_db
from ..eval_engine.contracts import CHECK_FAIL, CHECK_PASS, CHECK_UNSURE, CRITERIA_VERSION
from ..models import (
    EvalCaseRun,
    EvalDataset,
    EvalExample,
    EvalExperiment,
    EvalFeedback,
    EvalRunRepetition,
    LLMNodePromptDraft,
    RagRetrievalVersion,
    User,
    utcnow,
)
from ..rag import settings as rag_settings
from ..security import require_roles
from ..services import showcase_data
from ..services.settings import get_model_config
from .eval_cases import (
    EvalNodeVarsIn,
    _current_prompt_versions,
    _effective_node_configs,
    _execute_run,
    _feedback_skipped,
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
    # 单集（旧入口）或多集（运行评测工作台）；case_ids 优先。
    dataset_id: str = Field(default="", max_length=64)
    dataset_ids: list[str] = Field(default_factory=list)
    case_ids: list[str] = Field(default_factory=list)
    repetitions: int | None = Field(default=None, ge=1, le=10)
    baseline_experiment_id: int | None = None
    # 本次用的评估器；空 = 数据集挂载的默认判定组。
    evaluator_ids: list[str] = Field(default_factory=list)
    # 本次用的配置：逐节点变量。snapshot_id 给底，这里的显式字段覆盖。
    node_configs: dict[str, EvalNodeVarsIn] = Field(default_factory=dict)
    snapshot_id: int | None = None
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    # A/B 测试用：直接把草稿正文注入本次运行，不落版本表（只有本次实验可见）。
    prompt_bodies: dict[str, str] = Field(default_factory=dict)
    model: str = Field(default="", max_length=100)
    temperature: float | None = None
    # 检索参数版本（草稿或历史）；空 = 用当前在线参数。
    retrieval_version_id: int | None = None
    # 发布回归用：直接冻结参数，不依赖版本表后续变化。
    retrieval_params: dict | None = None
    # 发布回归用：跑哪一版切片索引；空 = 当前在线索引。
    index_version_id: int | None = None


class ExperimentBaselineIn(BaseModel):
    baseline_experiment_id: int | None = None


class ExperimentRenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RunReviewIn(BaseModel):
    """逐题人工复核：通过 / 不通过 / 撤销（空串）；不通过必须写原因。"""

    status: str = Field(default="", max_length=10)
    note: str = Field(default="", max_length=2000)


# ---------------------------------------------------------------------------
# 结论矩阵：每条用例 × 每个指标
# ---------------------------------------------------------------------------


def _key_verdicts(
    db: Session,
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]],
    feedbacks: dict[int, list[EvalFeedback]] | None = None,
) -> dict[int, dict[str, dict]]:
    """每个成员运行：每个指标在各轮的结论（全同给该结论，不一致给「不稳定」）。"""
    if feedbacks is None:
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
                per_key.setdefault(key, []).append(
                    "跳过" if _feedback_skipped(fb.checks) else (fb.value or "")
                )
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
    """按指标聚合：各状态的轮次数与通过率（只统计计分轮次）。"""
    counters: dict[str, dict[str, int]] = {}
    for row in rows:
        for key, item in (row.get("key_verdicts") or {}).items():
            bucket = counters.setdefault(
                key, {"通过": 0, "不通过": 0, "不确定": 0, "错误": 0, "跳过": 0}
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


def _fact_stats(
    db: Session,
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]],
    feedbacks: dict[int, list[EvalFeedback]] | None = None,
) -> dict:
    """事实点级准确率：只统计事实裁判最新批次里的 FACTUAL check。

    口径：对 ÷（对 + 错）；不确定不进分母，总数单列。
    """
    if feedbacks is None:
        rep_ids = [rep.id for _run, reps in members for rep in reps]
        feedbacks = _feedbacks_by_repetition(db, rep_ids)
    counts = {"total": 0, "correct": 0, "wrong": 0, "unsure": 0, "scored": 0}
    for _run, reps in members:
        for rep in reps:
            for fb in feedbacks.get(rep.id, []):
                if (fb.feedback_key or "") != "eval_fact":
                    continue
                if (fb.batch or 1) != (rep.latest_feedback_batch or 1):
                    continue
                for check in fb.checks or []:
                    if str(check.get("class") or "").upper() != "FACTUAL":
                        continue
                    result = str(check.get("result") or "")
                    counts["total"] += 1
                    if result == CHECK_PASS:
                        counts["correct"] += 1
                        counts["scored"] += 1
                    elif result == CHECK_FAIL:
                        counts["wrong"] += 1
                        counts["scored"] += 1
                    elif result == CHECK_UNSURE:
                        counts["unsure"] += 1
    counts["rate"] = (
        counts["correct"] / counts["scored"] if counts["scored"] else None
    )
    return counts


def _aggregate_verdict(values: list[str]) -> str:
    """多轮合成一个显示结论：错 > 不通过 > 全通过 > 不确定（混着不确定按不确定算）。

    「跳过」表示该轮没配这项、不参与判定，先剔除；全跳过时显示跳过。
    """
    if not values:
        return ""
    scored = [value for value in values if value != "跳过"]
    if not scored:
        return "跳过"
    values = scored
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
    if base_value == "跳过":
        base_value = ""
    if new_value == "跳过":
        new_value = ""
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
        if experiment.status == "cancelled" or (experiment.progress or {}).get(
            "cancel_requested"
        ):
            return
        config = experiment.config_snapshot or {}
        # 工作台选题按 case_ids（可跨集）；老记录没有 case_ids 就按 dataset 全量。
        case_ids = [str(item) for item in (config.get("case_ids") or [])]
        if case_ids:
            found = {
                row.id: row
                for row in db.query(EvalExample).filter(EvalExample.id.in_(case_ids)).all()
            }
            examples = [found[item] for item in case_ids if item in found]
        else:
            examples = (
                db.query(EvalExample)
                .filter(EvalExample.dataset_id == experiment.dataset_id)
                .order_by(EvalExample.id.asc())
                .all()
            )
        # 评估器快照优先用发起时定下的（历史批跑可复现）；老数据没有再回落默认组。
        snapshots = list(config.get("evaluator_snapshots") or [])
        source = config.get("evaluator_source") or "default"
        if not snapshots:
            snapshots, source = _resolve_evaluators(db, [], experiment.dataset_id)
        cfg = get_model_config(db)
        prompt_versions = config.get("prompt_versions") or _current_prompt_versions(db, {})
        prompt_bodies = config.get("prompt_bodies") or {}
        model = (config.get("model") or "").strip() or cfg["model"]
        temperature = config.get("temperature")
        retrieval = config.get("retrieval") or {}
        retrieval_params = retrieval.get("params") or None
        index_version_id = config.get("index_version_id") or retrieval.get(
            "index_version_id"
        )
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
            "prompt_bodies": prompt_bodies,
            "node_overrides": node_overrides,
            "retrieval_params": retrieval_params,
            "index_version_id": index_version_id,
        }
        dataset = db.get(EvalDataset, experiment.dataset_id)
        # 跑批前把演示订单的出行时间对齐到当前：种子时间是生成那一刻固定的，
        # 隔天再跑会整体变成「已过出行」，可退金额等场景全失真。刷新失败不阻断跑批。
        try:
            refreshed = showcase_data.refresh_showcase_order_times(db)
            if refreshed:
                logger.info("experiment %s refreshed %s showcase orders", experiment_id, refreshed)
        except Exception:  # noqa: BLE001 - 演示数据刷新失败不阻断评测
            db.rollback()
            logger.warning("refresh showcase order times failed", exc_info=True)
        # 先把每条用例的成员运行建出来，再交给线程池按并发上限并行跑
        # 重试时已有成员运行的用例不再重复建，只补跑缺的那些。
        existing_case_ids = {
            row[0]
            for row in db.query(EvalCaseRun.case_id)
            .filter(EvalCaseRun.experiment_id == experiment_id)
            .all()
        }
        if existing_case_ids:
            examples = [item for item in examples if item.id not in existing_case_ids]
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
                    "prompt_bodies": prompt_bodies,
                    "model": model,
                    "temperature": temperature,
                    "repetitions": repetitions,
                    "evaluator_source": source,
                    "node_configs": node_configs
                    or _effective_node_configs(db, {}, prompt_versions),
                    "retrieval": retrieval,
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
                # 子任务自己已经写过失败原因；这里再兜一层，避免一条意外异常把整批判成失败。
                try:
                    future.result()
                except Exception:  # noqa: BLE001
                    logger.warning(
                        "experiment %s case thread crashed", experiment_id, exc_info=True
                    )
        experiment = db.get(EvalExperiment, experiment_id)
        cancelled = (
            experiment is not None
            and (
                experiment.status == "cancelled"
                or (experiment.progress or {}).get("cancel_requested")
            )
        )
        experiment.status = "cancelled" if cancelled else "done"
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
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    check = factory()
    try:
        experiment = check.get(EvalExperiment, experiment_id)
        if experiment is not None and (
            experiment.status == "cancelled"
            or (experiment.progress or {}).get("cancel_requested")
        ):
            member = check.get(EvalCaseRun, run_id)
            if member is not None and member.status in ("queued", "running"):
                member.status = "cancelled"
                member.stage = "done"
                member.reason = "任务已取消"
                check.commit()
            return
    finally:
        check.close()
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
    """按成员运行的实际状态刷新实验进度；并行下谁跑完谁触发，避免互相覆盖。

    进度是展示信息：数据库忙时只记日志，不让一行 progress 把整批实验判成失败。
    """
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
            # 总数按这次实验要跑的题集算，不能按「已建出来的成员数」算：
            # 中途重启时成员只建了一部分，若按 len(members) 会把 28 题缩成 16 题。
            total = max(
                len(experiment.case_ids or []),
                (experiment.progress or {}).get("total") or 0,
                len(members),
            )
            experiment.progress = {
                "done_cases": done,
                "total": total,
                "current_case": running.case_name if running else "",
            }
            db.commit()
        except Exception:  # noqa: BLE001 - 进度刷新失败不影响判定
            db.rollback()
            logger.warning("refresh experiment %s progress failed", experiment_id, exc_info=True)
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 单机评测队列：同一时间只跑一个任务；后来的排队，前端能看到前面还有几个。
# ---------------------------------------------------------------------------

_EXPERIMENT_QUEUE: "queue.Queue[tuple[list[int], Engine]]" = queue.Queue()
_QUEUE_WORKER: threading.Thread | None = None
_QUEUE_GUARD = threading.Lock()


def _ensure_experiment_worker() -> None:
    global _QUEUE_WORKER
    with _QUEUE_GUARD:
        if _QUEUE_WORKER is not None and _QUEUE_WORKER.is_alive():
            return
        _QUEUE_WORKER = threading.Thread(
            target=_experiment_queue_worker,
            name="eval-experiment-queue",
            daemon=True,
        )
        _QUEUE_WORKER.start()


def _enqueue_experiments(experiment_ids: list[int], engine: Engine) -> None:
    """把一次任务（单实验或 A/B 一对）放进同一个队列，按提交顺序串行跑。"""
    _ensure_experiment_worker()
    _EXPERIMENT_QUEUE.put((list(experiment_ids), engine))


def _experiment_queue_skip(experiment_id: int, engine: Engine) -> bool:
    """排队任务被取消后不再启动；运行中的任务由各自用例检查取消标记。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        experiment = db.get(EvalExperiment, experiment_id)
        if experiment is None:
            return True
        if experiment.status == "cancelled":
            return True
        return bool((experiment.progress or {}).get("cancel_requested"))
    finally:
        db.close()


def _experiment_queue_worker() -> None:
    while True:
        experiment_ids, engine = _EXPERIMENT_QUEUE.get()
        try:
            for experiment_id in experiment_ids:
                try:
                    if _experiment_queue_skip(experiment_id, engine):
                        continue
                    _mark_experiment_running(experiment_id, engine)
                    _execute_experiment(experiment_id, engine)
                except Exception:  # noqa: BLE001 - 单条挂掉不能拖垮整条队列
                    logger.exception("eval experiment %s crashed in queue", experiment_id)
                    _mark_experiment_crashed(experiment_id, engine)
        finally:
            _EXPERIMENT_QUEUE.task_done()


def _mark_experiment_crashed(experiment_id: int, engine: Engine) -> None:
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        experiment = db.get(EvalExperiment, experiment_id)
        if experiment is None:
            return
        experiment.status = "failed"
        experiment.finished_at = utcnow()
        progress = dict(experiment.progress or {})
        progress["error"] = "运行异常，请查看日志后重试"
        experiment.progress = progress
        db.commit()
    finally:
        db.close()


def _mark_experiment_running(experiment_id: int, engine: Engine) -> None:
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        experiment = db.get(EvalExperiment, experiment_id)
        if experiment is None:
            return
        # 排队期间被取消：状态已经是 cancelled，不能再翻回 running。
        if experiment.status == "cancelled" or (experiment.progress or {}).get(
            "cancel_requested"
        ):
            return
        # 重试时保留已跑完的进度，别把列表里的 5/10 打回 0/10。
        done_cases = (
            db.query(EvalCaseRun)
            .filter(
                EvalCaseRun.experiment_id == experiment_id,
                EvalCaseRun.status == "done",
            )
            .count()
        )
        experiment.status = "running"
        experiment.progress = {
            "done_cases": done_cases,
            "total": max(
                done_cases,
                (experiment.progress or {}).get("total") or 0,
            ),
            "current_case": "",
        }
        db.commit()
    finally:
        db.close()


def _experiment_queue_position(db: Session, experiment: EvalExperiment) -> int:
    """排队位置：1 = 下一个就跑；已在跑/已结束返回 0。"""
    if (experiment.status or "") != "queued":
        return 0
    ahead = (
        db.query(EvalExperiment)
        .filter(
            EvalExperiment.status.in_(("queued", "running")),
            EvalExperiment.id < experiment.id,
        )
        .count()
    )
    return ahead + 1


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
        "prompt_batch": config.get("prompt_batch") or {},
        "node_configs": config.get("node_configs") or {},
        "evaluator_ids": config.get("evaluator_ids")
        or [str(item.get("id")) for item in snapshots],
        "evaluator_names": [str(item.get("name") or "") for item in snapshots],
        "evaluator_keys": [str(item.get("feedback_key") or "") for item in snapshots],
        "evaluator_source": config.get("evaluator_source") or "default",
        "snapshot_id": config.get("snapshot_id"),
        "retrieval": config.get("retrieval") or {},
    }


def _case_run_config_out(run: EvalCaseRun) -> dict:
    """单次运行的配置快照，字段与批跑一致，运行报告可以直接复用。"""
    config = run.config_snapshot or {}
    snapshots = list(run.evaluator_snapshots or [])
    return {
        "model": config.get("model") or "",
        "temperature": config.get("temperature"),
        "prompt_versions": config.get("prompt_versions") or {},
        "prompt_batch": config.get("prompt_batch") or {},
        "node_configs": config.get("node_configs") or {},
        "evaluator_ids": [str(item.get("id")) for item in snapshots],
        "evaluator_names": [str(item.get("name") or "") for item in snapshots],
        "evaluator_keys": [str(item.get("feedback_key") or "") for item in snapshots],
        "evaluator_source": config.get("evaluator_source") or "default",
        "snapshot_id": config.get("snapshot_id"),
        "retrieval": config.get("retrieval") or {},
    }


def _pass_stats(
    db: Session, members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]]
) -> tuple[dict, dict]:
    """标准集 / 回归集 / 整体通过率，以及人工复核进度。

    计分口径：分母只含「通过 + 不通过」；不确定、错误单列，不进分母。
    只算跑完（status=done）且有判定的题，还在跑/排队的不算。
    标准集、回归集、对抗集是子集，可重叠，各自独立统计。
    """
    case_ids = [run.case_id for run, _reps in members]
    examples = {
        row.id: row
        for row in db.query(EvalExample).filter(EvalExample.id.in_(case_ids)).all()
    } if case_ids else {}
    buckets: dict[str, dict] = {
        "standard": {
            "passed": 0,
            "total": 0,
            "failed": 0,
            "unsure": 0,
            "error": 0,
            "skipped": 0,
            "scored": 0,
        },
        "regression": {
            "passed": 0,
            "total": 0,
            "failed": 0,
            "unsure": 0,
            "error": 0,
            "skipped": 0,
            "scored": 0,
        },
        "adversarial": {
            "passed": 0,
            "total": 0,
            "failed": 0,
            "unsure": 0,
            "error": 0,
            "skipped": 0,
            "scored": 0,
        },
        "overall": {
            "passed": 0,
            "total": 0,
            "failed": 0,
            "unsure": 0,
            "error": 0,
            "skipped": 0,
            "scored": 0,
        },
    }
    reviewed = 0
    for run, reps in members:
        if run.review_status in ("pass", "fail"):
            reviewed += 1
        verdict = (reps[-1].verdict if reps else run.verdict) or ""
        # 「错误」即使整题失败也要单列出来，不能因为没跑完就从统计里消失；
        # 通过/不通过仍只认跑完的题。
        if run.status != "done" and verdict != "错误":
            continue
        if not verdict:
            continue
        example = examples.get(run.case_id)
        keys = ["overall"]
        if example is not None and example.is_standard:
            keys.append("standard")
        if example is not None and example.is_regression:
            keys.append("regression")
        if example is not None and example.is_adversarial:
            keys.append("adversarial")
        for key in keys:
            buckets[key]["total"] += 1
            if verdict == "通过":
                buckets[key]["passed"] += 1
                buckets[key]["scored"] += 1
            elif verdict == "不通过":
                buckets[key]["failed"] += 1
                buckets[key]["scored"] += 1
            elif verdict == "不确定":
                buckets[key]["unsure"] += 1
            elif verdict == "错误":
                buckets[key]["error"] += 1
            elif verdict == "跳过":
                buckets[key]["skipped"] += 1
    for bucket in buckets.values():
        bucket["rate"] = (
            bucket["passed"] / bucket["scored"] if bucket["scored"] else None
        )
    return buckets, {"done": reviewed, "total": len(members)}


def _experiment_out(
    db: Session,
    experiment: EvalExperiment,
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]],
    rows: list[dict] | None = None,
) -> dict:
    progress = experiment.progress or {}
    # 总数以题集为准：中断重试时 progress.total 可能被旧逻辑写成「已建成员数」，展示时纠正。
    progress = {
        **progress,
        "total": max(
            len(experiment.case_ids or []),
            progress.get("total") or 0,
            len(members),
        ),
    }
    pooled = [rep for _run, reps in members for rep in reps]
    pass_stats, review_progress = _pass_stats(db, members)
    dataset = db.get(EvalDataset, experiment.dataset_id)
    dataset_names = [
        str(item) for item in ((experiment.config_snapshot or {}).get("dataset_names") or [])
    ]
    out = {
        "id": experiment.id,
        "name": experiment.name,
        "dataset_id": experiment.dataset_id,
        "dataset_name": "、".join(dataset_names)
        if dataset_names
        else (dataset.name if dataset else experiment.dataset_id),
        "operator": experiment.operator or "",
        "note": experiment.note or "",
        "ab_group": experiment.ab_group or "",
        "ab_node": experiment.ab_node or "",
        "ab_batch_no": experiment.ab_batch_no or 0,
        "queue_position": _experiment_queue_position(db, experiment),
        "repetitions": experiment.repetitions or 1,
        "baseline_experiment_id": experiment.baseline_experiment_id,
        "status": experiment.status or "running",
        "progress": progress,
        "case_count": progress.get("total") or len(members),
        "done_cases": progress.get("done_cases") or 0,
        "created_at": experiment.created_at.isoformat() if experiment.created_at else None,
        "finished_at": experiment.finished_at.isoformat() if experiment.finished_at else None,
        "summary": _summarize(pooled),
        "pass_stats": pass_stats,
        "review_progress": review_progress,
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


def _latest_key_details(
    feedbacks: list[EvalFeedback], latest_batch: int
) -> dict[str, dict]:
    """每个指标最新一批的判决细节：裁判原因（comment）+ 判据（criterion / 结果 / 说明）。

    同一指标可能挂多个评估器（共用聚合轴），按 key 合并；重判前的旧批次不作数。
    """
    out: dict[str, dict] = {}
    for fb in feedbacks:
        if (fb.batch or 1) != latest_batch:
            continue
        key = fb.feedback_key or ""
        if not key:
            continue
        item = out.setdefault(key, {"comment": "", "skipped": False, "checks": []})
        comment = (fb.comment or "").strip()
        if comment and comment not in item["comment"]:
            item["comment"] = (
                f"{item['comment']}\n{comment}" if item["comment"] else comment
            )
        checks = [check for check in (fb.checks or []) if isinstance(check, dict)]
        if _feedback_skipped(checks):
            item["skipped"] = True
        for check in checks:
            item["checks"].append(
                {
                    "criterion": str(check.get("criterion") or ""),
                    "result": str(check.get("result") or ""),
                    "level": str(check.get("level") or ""),
                    "critical": bool(check.get("critical")),
                    "class": str(check.get("class") or ""),
                    "note": str(check.get("note") or ""),
                }
            )
    return out


def _rows_out(
    db: Session,
    members: list[tuple[EvalCaseRun, list[EvalRunRepetition]]],
    verdicts: dict[int, dict[str, dict]],
) -> list[dict]:
    """结果表的一行 = 一条用例：结论 + 每个指标的结论 + 这一轮的输入输出与运行数据。"""
    case_ids = [run.case_id for run, _reps in members]
    examples = {
        row.id: row
        for row in db.query(EvalExample).filter(EvalExample.id.in_(case_ids)).all()
    } if case_ids else {}

    def hit(text: str, needle: str) -> bool:
        want = re.sub(r"\s+", "", needle or "").lower()
        return bool(want) and want in re.sub(r"\s+", "", text or "").lower()

    rows: list[dict] = []
    # 逐题卡片要展示「最新一批」的评分原因与判据：只取最后一轮、最新批次的反馈。
    last_feedbacks = _feedbacks_by_repetition(
        db, [reps[-1].id for _run, reps in members if reps]
    )
    for run, reps in members:
        summary = _summarize(reps) if run.status == "done" else None
        # 输入输出与运行数据取最后一轮：多轮时看最后一次跑出来的样子。
        last = reps[-1] if reps else None
        judge_input = (last.judge_input if last else None) or {}
        nodes = list(last.nodes or []) if last else []
        tools = list(last.tool_events or []) if last else []
        reply = (last.reply or "") if last else ""
        example = examples.get(run.case_id)
        keywords = [str(item) for item in ((example.keywords if example else []) or [])]
        policies = [str(item) for item in ((example.cited_policies if example else []) or [])]
        verdict = (reps[-1].verdict or "") if reps else (run.verdict or "")
        rows.append(
            {
                "case_id": run.case_id,
                "case_name": run.case_name or "",
                "run_id": run.id,
                "status": run.status or "done",
                "rounds": len(reps),
                "repetitions": run.repetitions or len(reps) or 1,
                "verdict": verdict,
                "is_standard": bool(example.is_standard) if example else False,
                "is_regression": bool(example.is_regression) if example else False,
                "is_adversarial": bool(example.is_adversarial) if example else False,
                "expected_keywords": keywords,
                "keyword_hits": [{"text": item, "hit": hit(reply, item)} for item in keywords],
                "cited_policies": policies,
                "policy_hits": [{"text": item, "hit": hit(reply, item)} for item in policies],
                # 行为是否符合期望：四态里只有「通过」算符合；错误/不通过都不算。
                "behavior_ok": verdict == "通过",
                "review": {
                    "status": run.review_status or "",
                    "note": run.review_note or "",
                    "reviewer": run.reviewer or "",
                    "reviewed_at": run.reviewed_at.isoformat() if run.reviewed_at else None,
                },
                "pass_rate": summary.get("pass_rate") if summary else None,
                "summary": summary,
                "key_verdicts": verdicts.get(run.id, {}),
                "key_details": _latest_key_details(
                    last_feedbacks.get(last.id, []) if last else [],
                    (last.latest_feedback_batch or 1) if last else 1,
                ),
                "input": judge_input.get("message") or "",
                "history": [
                    {
                        "role": str(turn.get("role") or ""),
                        "text": str(turn.get("text") or ""),
                    }
                    for turn in (judge_input.get("history") or [])
                    if isinstance(turn, dict)
                ],
                "reply": reply,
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


def _create_experiment(
    db: Session,
    payload: ExperimentCreate,
    user: User,
    *,
    name: str | None = None,
    note: str = "",
    ab_group: str = "",
    ab_node: str = "",
    ab_batch_no: int = 0,
    baseline_experiment_id: int | None = None,
    prompt_bodies: dict[str, str] | None = None,
    prompt_batch: dict | None = None,
    max_cases: int = 60,
) -> EvalExperiment:
    """校验选题与配置并落一条实验（不启动）；批跑接口和 A/B 测试共用。"""
    # 选题：case_ids 优先（可跨集）；否则按 dataset_id / dataset_ids 全量。
    if payload.case_ids:
        wanted = list(dict.fromkeys(item for item in payload.case_ids if item))
        examples = (
            db.query(EvalExample).filter(EvalExample.id.in_(wanted)).all()
            if wanted
            else []
        )
        if len(examples) != len(wanted):
            raise HTTPException(status_code=400, detail="有用例不存在，请重新选择")
        dataset_ids = list(dict.fromkeys(example.dataset_id for example in examples))
    else:
        target_ids = list(
            dict.fromkeys(
                payload.dataset_ids or ([payload.dataset_id] if payload.dataset_id else [])
            )
        )
        if not target_ids:
            raise HTTPException(status_code=400, detail="请先选择评测集或用例")
        for dataset_id in target_ids:
            if db.get(EvalDataset, dataset_id) is None:
                raise HTTPException(status_code=404, detail=f"评测集不存在：{dataset_id}")
        examples = (
            db.query(EvalExample)
            .filter(EvalExample.dataset_id.in_(target_ids))
            .order_by(EvalExample.id.asc())
            .all()
        )
        dataset_ids = target_ids
    if not examples:
        raise HTTPException(status_code=400, detail="评测集里还没有用例")
    # 按数据集选才限 3 个；直接点题（标准集 / 回归集跨集）不设这个上限。
    if not payload.case_ids and len(dataset_ids) > 3:
        raise HTTPException(status_code=400, detail="一次最多选 3 个评测集")
    if len(examples) > max_cases:
        raise HTTPException(status_code=400, detail=f"一次最多跑 {max_cases} 道题")
    case_count = len(examples)
    primary_dataset = db.get(EvalDataset, dataset_ids[0])
    if primary_dataset is None:
        raise HTTPException(status_code=400, detail="评测集不存在")
    dataset_names = [
        (db.get(EvalDataset, item).name if db.get(EvalDataset, item) else item)
        for item in dataset_ids
    ]
    cfg = get_model_config(db)
    if not cfg.get("api_key"):
        raise HTTPException(
            status_code=503,
            detail="模型未配置：请先在「配置 · LLM」里填写 API Key",
        )
    baseline_id = (
        baseline_experiment_id
        if baseline_experiment_id is not None
        else payload.baseline_experiment_id
    )
    if baseline_id is not None:
        baseline = db.get(EvalExperiment, baseline_id)
        if baseline is None:
            raise HTTPException(status_code=400, detail="基线实验不存在")

    # 配置与评估器在发起时定下并快照：之后改配置或改评估器都不影响这次批跑。
    snapshots, source = _resolve_evaluators(
        db, payload.evaluator_ids, primary_dataset.id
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
    bodies: dict[str, dict[str, str]] = {}
    for node_id, body in {
        **(payload.prompt_bodies or {}),
        **(prompt_bodies or {}),
    }.items():
        if body:
            bodies[node_id] = {
                "body": str(body),
                "version": str(requested_prompt.get(node_id) or "草稿"),
            }
    model = (payload.model or "").strip() or cfg["model"]
    temperature = (
        payload.temperature if payload.temperature is not None else cfg["temperature"]
    )
    # 检索参数：选了版本就把参数快照进这次运行；发布包可直接传冻结参数。
    retrieval: dict = {}
    if payload.retrieval_params:
        retrieval = {
            "version_id": payload.retrieval_version_id,
            "label": "发布包冻结参数",
            "status": "frozen",
            "params": {
                field: payload.retrieval_params.get(field)
                for field in rag_settings.RETRIEVAL_FIELDS
            },
        }
    elif payload.retrieval_version_id:
        try:
            params = rag_settings.retrieval_params_of(db, payload.retrieval_version_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        version = db.get(RagRetrievalVersion, payload.retrieval_version_id)
        retrieval = {
            "version_id": payload.retrieval_version_id,
            "label": version.label if version else "",
            "status": version.status if version else "",
            "params": params,
        }
    if payload.index_version_id:
        rag_settings.index_params_of(db, payload.index_version_id)
        retrieval["index_version_id"] = payload.index_version_id

    experiment = EvalExperiment(
        name=(name or payload.name).strip(),
        dataset_id=primary_dataset.id,
        case_ids=[example.id for example in examples],
        operator=user.name or "",
        note=(note or "")[:120],
        ab_group=ab_group[:64],
        ab_node=ab_node[:40],
        ab_batch_no=ab_batch_no,
        repetitions=repetitions,
        baseline_experiment_id=baseline_id,
        config_snapshot={
            "model": model,
            "temperature": temperature,
            "prompt_versions": prompt_versions,
            "prompt_bodies": bodies,
            "prompt_batch": prompt_batch or {},
            "node_configs": _effective_node_configs(db, node_configs, prompt_versions),
            "evaluator_ids": [str(item.get("id")) for item in snapshots],
            "evaluator_source": source,
            "evaluator_snapshots": snapshots,
            "repetitions": repetitions,
            "snapshot_id": snapshot_id,
            "criteria_version": CRITERIA_VERSION,
            "retrieval": retrieval,
            "index_version_id": payload.index_version_id,
            "case_ids": [example.id for example in examples],
            "dataset_names": dataset_names,
        },
        status="queued",
        progress={"done_cases": 0, "total": case_count, "current_case": ""},
    )
    db.add(experiment)
    db.commit()
    db.refresh(experiment)
    return experiment


@router.post("/experiments", status_code=202)
def create_experiment(
    payload: ExperimentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """建一次批跑并进入评测队列；同一时间只跑一个任务，后来的排队。"""
    experiment = _create_experiment(db, payload, user)
    _enqueue_experiments([experiment.id], db.get_bind())
    return {"experiment_id": experiment.id, "status": "queued"}


# ---------------------------------------------------------------------------
# 提示词 A/B：A = 线上版本，B = 唯一草稿；除了提示词，其余配置同一份快照。
# ---------------------------------------------------------------------------

_NODE_LABELS = {
    "safety": "安全筛查",
    "route": "分流",
    "think": "思考",
    "respond": "回复生成",
}
PROMPT_AB_NOTE = "Prompt A/B 测试"
PROMPT_BATCH_SIZE = len(llm_config.NODE_IDS)


def _prompt_version_label(raw: str) -> str:
    """展示用版本号：safety-v2 → V2，think-v6·草稿 → V6·草稿。"""
    text = (raw or "").strip()
    draft = text.endswith("·草稿")
    base = text[:-3] if draft else text
    match = re.search(r"(?:^|[\s_-])[vV](\d+)$", base)
    label = f"V{match.group(1)}" if match else base
    return f"{label}·草稿" if draft else label


def _batch_nodes_from_versions(
    base_versions: dict, target_versions: dict
) -> list[dict]:
    nodes: list[dict] = []
    for node_id in llm_config.NODE_IDS:
        base = str(base_versions.get(node_id) or "")
        target = str(target_versions.get(node_id) or base)
        nodes.append(
            {
                "node_id": node_id,
                "name": _NODE_LABELS.get(node_id, node_id),
                "base_version": base,
                "target_version": target,
                "base_label": _prompt_version_label(base),
                "target_label": _prompt_version_label(target),
                "changed": target != base,
            }
        )
    return nodes


def _batch_nodes(a: EvalExperiment, b: EvalExperiment | None) -> list[dict]:
    """一次 A/B 批次的 4 个节点版本快照：A 线上 → B 草稿。"""
    a_versions = (a.config_snapshot or {}).get("prompt_versions") or {}
    b_versions = ((b.config_snapshot or {}) if b is not None else {}).get(
        "prompt_versions"
    ) or {}
    return _batch_nodes_from_versions(a_versions, b_versions)


def _batch_snapshot(batch_no: int, nodes: list[dict]) -> dict:
    return {
        "batch_no": batch_no,
        "node_count": len(nodes),
        "nodes": nodes,
    }


class PromptABCreate(BaseModel):
    dataset_id: str = Field(default="", max_length=64)
    case_ids: list[str] = Field(default_factory=list)
    evaluator_ids: list[str] = Field(default_factory=list)
    repetitions: int = Field(default=1, ge=1, le=10)


def _ensure_prompt_node(node_id: str) -> None:
    if node_id not in llm_config.NODE_IDS:
        raise HTTPException(status_code=404, detail=f"未知节点：{node_id}")


@router.post("/prompt-ab", status_code=202)
def create_prompt_ab(
    payload: PromptABCreate,
    node_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """发起一次 Prompt A/B：把 4 个节点的版本打包成批次，A 线上 / B 草稿。"""
    # 老前端还会带 node_id；这里只做兼容校验，不再按单节点发测。
    if node_id:
        _ensure_prompt_node(node_id)

    base_versions: dict[str, str] = {}
    target_versions: dict[str, str] = {}
    bodies: dict[str, str] = {}
    changed_nodes: list[str] = []
    for key in llm_config.NODE_IDS:
        online_body, online_version = core_prompts.get_system_prompt(db, key)
        base_versions[key] = online_version
        target_versions[key] = online_version
        draft = db.get(LLMNodePromptDraft, key)
        if (
            draft is not None
            and (draft.body or "").strip()
            and (draft.body or "").strip() != (online_body or "").strip()
        ):
            target_versions[key] = f"{online_version}·草稿"
            bodies[key] = draft.body
            changed_nodes.append(key)
    if not changed_nodes:
        raise HTTPException(
            status_code=400,
            detail="4 个节点的草稿都和线上批次完全一致，改一个节点再测",
        )

    batch_no = int(
        db.query(func.max(EvalExperiment.ab_batch_no)).scalar() or 0
    ) + 1
    batch_nodes = _batch_nodes_from_versions(base_versions, target_versions)
    prompt_batch = _batch_snapshot(batch_no, batch_nodes)
    group = uuid.uuid4().hex
    base_name = "提示词批次 A/B"
    # 检索参数锁成同一份在线快照，避免 A/B 跑批期间有人改检索导致两边不一致。
    retrieval_overview = rag_settings.list_retrieval_versions(db)
    base = ExperimentCreate(
        name=base_name,
        dataset_id=payload.dataset_id,
        case_ids=list(payload.case_ids),
        evaluator_ids=list(payload.evaluator_ids),
        repetitions=payload.repetitions,
        prompt_versions=base_versions,
        retrieval_version_id=retrieval_overview.get("online_id"),
    )

    a = _create_experiment(
        db,
        base,
        user,
        name=f"{base_name} · 批次 {batch_no} · A 线上",
        note=PROMPT_AB_NOTE,
        ab_group=group,
        ab_node="batch",
        ab_batch_no=batch_no,
        prompt_batch=prompt_batch,
    )

    b_payload = base.model_copy(deep=True)
    b_payload.case_ids = list(a.case_ids or [])
    b_payload.evaluator_ids = [
        str(item.get("id"))
        for item in (a.config_snapshot or {}).get("evaluator_snapshots", [])
        if item.get("id")
    ]
    b_payload.prompt_versions = target_versions
    b_payload.prompt_bodies = bodies
    b = _create_experiment(
        db,
        b_payload,
        user,
        name=f"{base_name} · 批次 {batch_no} · B 草稿",
        note=PROMPT_AB_NOTE,
        ab_group=group,
        ab_node="batch",
        ab_batch_no=batch_no,
        baseline_experiment_id=a.id,
        prompt_bodies=bodies,
        prompt_batch=prompt_batch,
    )
    _enqueue_experiments([a.id, b.id], db.get_bind())
    return {
        "group": group,
        "batch_no": batch_no,
        "node_count": PROMPT_BATCH_SIZE,
        "changed_nodes": changed_nodes,
        "prompt_batch": prompt_batch,
        "a_experiment_id": a.id,
        "b_experiment_id": b.id,
        "status": "queued",
    }


def _ab_status(a: EvalExperiment, b: EvalExperiment) -> str:
    statuses = {a.status or "", b.status or ""}
    if statuses <= {"done", "failed", "cancelled"}:
        if "failed" in statuses:
            return "failed"
        if "cancelled" in statuses:
            return "cancelled"
        return "done"
    # 一边在跑优先算运行中；只剩排队就是排队中（重试时常见 A 排队 / B 已完成）。
    if "running" in statuses:
        return "running"
    if "queued" in statuses:
        return "queued"
    return "running"


@router.get("/prompt-ab/latest")
def latest_prompt_ab(
    node_id: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """最近一次提示词批次 A/B：排队位置、进度、两边通过率、逐指标对比。"""
    # node_id 只为兼容老前端保留；结果按批次返回，不再按节点过滤。
    if node_id:
        _ensure_prompt_node(node_id)
    latest = (
        db.query(EvalExperiment)
        .filter(EvalExperiment.ab_group != "")
        .order_by(EvalExperiment.id.desc())
        .first()
    )
    if latest is None:
        return {
            "node_id": "",
            "status": "idle",
            "group": "",
            "batch_no": 0,
            "batch_nodes": [],
            "prompt_batch": {"batch_no": 0, "node_count": 0, "nodes": []},
        }

    rows = (
        db.query(EvalExperiment)
        .filter(EvalExperiment.ab_group == latest.ab_group)
        .order_by(EvalExperiment.id.asc())
        .all()
    )
    a = next((row for row in rows if (row.name or "").endswith("A 线上")), rows[0])
    b = next((row for row in rows if row.id != a.id), None)
    batch_no = a.ab_batch_no or 0
    batch_nodes = _batch_nodes(a, b)
    prompt_batch = _batch_snapshot(batch_no, batch_nodes)
    a_out = _experiment_out(db, a, _load_members(db, a.id))
    b_out = (
        _experiment_out(db, b, _load_members(db, b.id)) if b is not None else None
    )
    status = _ab_status(a, b) if b is not None else (a.status or "failed")
    progress = {
        "done": (a_out.get("done_cases") or 0)
        + ((b_out or {}).get("done_cases") or 0),
        "total": (a_out.get("case_count") or 0)
        + ((b_out or {}).get("case_count") or 0),
        "current_case": (b_out or {}).get("progress", {}).get("current_case")
        or a_out.get("progress", {}).get("current_case")
        or "",
    }
    compare = None
    if status == "done" and b is not None:
        compare = compare_experiments(
            experiment_id=b.id,
            baseline=a.id,
            db=db,
            _user=user,
        )
    dataset = db.get(EvalDataset, a.dataset_id)
    finished = [row.finished_at for row in rows if row.finished_at is not None]
    return {
        "node_id": "",
        "group": a.ab_group,
        "batch_no": batch_no,
        "batch_nodes": batch_nodes,
        "prompt_batch": prompt_batch,
        "status": status,
        "queue_position": _experiment_queue_position(db, a),
        "progress": progress,
        "a": a_out,
        "b": b_out,
        "compare": compare,
        "dataset_id": a.dataset_id,
        "dataset_name": dataset.name if dataset else a.dataset_id,
        "case_ids": [str(item) for item in (a.case_ids or [])],
        "evaluator_names": (a_out.get("config") or {}).get("evaluator_names") or [],
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "finished_at": max(finished).isoformat() if finished else None,
        "note": a.note or "",
    }


@router.get("/experiments")
def list_experiments(
    dataset_id: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """批跑实验列表（新在前）；带成员数、池化多轮汇总与这次用的配置。"""
    query = db.query(EvalExperiment)
    if dataset_id:
        query = query.filter(EvalExperiment.dataset_id == dataset_id)
    rows = query.order_by(EvalExperiment.created_at.desc(), EvalExperiment.id.desc()).all()
    return {
        "experiments": [
            _experiment_out(db, row, _load_members(db, row.id)) for row in rows
        ]
    }


@router.get("/experiments/{experiment_id}")
def get_experiment(
    experiment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """实验详情：状态、进度、汇总、成员单条运行与「用例 × 指标」结论矩阵。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    members = _load_members(db, experiment_id)
    rows = _rows_out(db, members, _key_verdicts(db, members))
    return {
        "experiment": _experiment_out(db, experiment, members, rows),
        "members": _members_out(members),
        "rows": rows,
    }


@router.get("/case-runs/{run_id}/report")
def get_case_run_report(
    run_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """单次运行也按「实验详情」的形状返回，运行记录统一用一套报告模板渲染。"""
    run = db.get(EvalCaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    reps = _repetitions_by_run(db, [run.id]).get(run.id, [])
    members = [(run, reps)]
    rows = _rows_out(db, members, _key_verdicts(db, members))
    pass_stats, review_progress = _pass_stats(db, members)
    example = db.get(EvalExample, run.case_id)
    dataset = db.get(EvalDataset, example.dataset_id) if example else None
    # 只借实验的外壳：字段口径与批跑一致，前端就不用再分两套报告。
    experiment = {
        "id": run.id,
        "name": run.case_name or run.case_id,
        "dataset_id": example.dataset_id if example else "",
        "dataset_name": dataset.name if dataset else "",
        "operator": "",
        "note": "单次运行",
        "ab_group": "",
        "ab_node": "",
        "ab_batch_no": 0,
        "queue_position": 0,
        "repetitions": run.repetitions or len(reps) or 1,
        "baseline_experiment_id": None,
        "status": run.status or "done",
        "progress": run.progress or {},
        "case_count": 1,
        "done_cases": 1 if run.status in ("done", "failed") else 0,
        "created_at": run.ran_at.isoformat() if run.ran_at else None,
        "finished_at": run.ran_at.isoformat()
        if run.status in ("done", "failed") and run.ran_at
        else None,
        "summary": _summarize(reps) if run.status == "done" else None,
        "pass_stats": pass_stats,
        "review_progress": review_progress,
        "config": _case_run_config_out(run),
        "key_stats": _key_stats(rows),
    }
    return {
        "experiment": experiment,
        "members": _members_out(members),
        "rows": rows,
    }


@router.patch("/case-runs/{run_id}/review")
def review_case_run(
    run_id: int,
    payload: RunReviewIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """逐题人工复核：标通过/不通过并写原因；传空 status 撤销复核。"""
    run = db.get(EvalCaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    status = (payload.status or "").strip().lower()
    if status not in ("", "pass", "fail"):
        raise HTTPException(status_code=400, detail="复核结论只能是 pass / fail / 空")
    note = (payload.note or "").strip()
    if status == "fail" and not note:
        raise HTTPException(status_code=400, detail="判不通过要写原因")
    run.review_status = status
    run.review_note = note
    if status:
        run.reviewer = user.name or ""
        run.reviewed_at = utcnow()
    else:
        run.reviewer = ""
        run.reviewed_at = None
    db.commit()
    return {
        "run_id": run.id,
        "review": {
            "status": run.review_status or "",
            "note": run.review_note or "",
            "reviewer": run.reviewer or "",
            "reviewed_at": run.reviewed_at.isoformat() if run.reviewed_at else None,
        },
    }


@router.post("/experiments/{experiment_id}/baseline")
def set_experiment_baseline(
    experiment_id: int,
    payload: ExperimentBaselineIn,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
            raise HTTPException(status_code=400, detail="只能对比同一评测集的实验")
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
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
):
    """基线对比：按用例对齐出逐条 diff（变好/变差/没变/新增/缺失，错误单列）+ 汇总计数。"""
    target = db.get(EvalExperiment, experiment_id)
    base = db.get(EvalExperiment, baseline)
    if target is None or base is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    if target.dataset_id != base.dataset_id:
        raise HTTPException(status_code=400, detail="只能对比同一评测集的实验")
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
        """{用例 id: {指标: {value, rounds}}}"""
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
            if base_verdict == "跳过" or new_verdict == "跳过":
                if base_verdict == new_verdict:
                    return "没变"
                return "新增" if base_verdict == "跳过" else "缺失"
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

        # 逐指标的 delta：每个指标各比各的，一列变好一列变差互不抵消。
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

    def stats_of(experiment_id: int) -> tuple[dict[str, dict], dict]:
        rows_of = (
            db.query(EvalCaseRun)
            .filter(EvalCaseRun.experiment_id == experiment_id)
            .order_by(EvalCaseRun.id.asc())
            .all()
        )
        grouped = _repetitions_by_run(db, [row.id for row in rows_of])
        members = [(row, grouped.get(row.id, [])) for row in rows_of]
        rep_ids = [rep.id for _run, reps in members for rep in reps]
        feedbacks = _feedbacks_by_repetition(db, rep_ids)
        verdicts = _key_verdicts(db, members, feedbacks)
        return (
            _key_stats(_rows_out(db, members, verdicts)),
            _fact_stats(db, members, feedbacks),
        )

    base_key_stats, base_fact_stats = stats_of(baseline)
    target_key_stats, target_fact_stats = stats_of(experiment_id)

    return {
        "base": {"id": base.id, "name": base.name},
        "target": {"id": target.id, "name": target.name},
        "rows": rows,
        "summary": counts,
        "key_deltas": key_counts,
        "key_stats": {
            "base": base_key_stats,
            "target": target_key_stats,
        },
        "fact_stats": {
            "base": base_fact_stats,
            "target": target_fact_stats,
        },
    }


@router.post("/experiments/{experiment_id}/cancel")
def cancel_experiment(
    experiment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """取消排队中 / 运行中的批跑。

    排队中的直接作废，队列轮到它时跳过；运行中的打取消标记，未跑完的逐题运行收成
    cancelled，已跑完的保留结果。已结束的任务不允许再取消。
    """
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    if experiment.status not in ("queued", "running"):
        raise HTTPException(status_code=400, detail="只有排队中或运行中的任务可以取消")
    experiment.status = "cancelled"
    experiment.finished_at = utcnow()
    experiment.progress = {
        **(experiment.progress or {}),
        "cancel_requested": True,
    }
    members = (
        db.query(EvalCaseRun)
        .filter(EvalCaseRun.experiment_id == experiment_id)
        .all()
    )
    cancelled_cases = 0
    for member in members:
        if member.status in ("queued", "running"):
            member.status = "cancelled"
            member.stage = "done"
            member.reason = "任务已取消"
            cancelled_cases += 1
    db.commit()
    return {
        "experiment_id": experiment_id,
        "status": "cancelled",
        "cancelled_cases": cancelled_cases,
    }


@router.post("/experiments/{experiment_id}/retry")
def retry_experiment(
    experiment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """失败 / 已取消的批跑原地重试：保留已跑完的题，只补跑剩下的。"""
    experiment = db.get(EvalExperiment, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=404, detail="实验不存在")
    try:
        return requeue_experiment(db, experiment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def requeue_experiment(
    db: Session, experiment: EvalExperiment, *, enqueue: bool = True
) -> dict:
    """失败 / 已取消的批跑原地重排：跑完的题保留，未跑完的成员连轮次、判定一起清掉重建。

    发布回归的断点续跑也走这里，所以不绑路由权限；A/B 成对续跑时传 enqueue=False，
    由调用方把 A、B 作为一个队列项按顺序一起入队。
    """
    if experiment.status not in ("failed", "cancelled"):
        raise ValueError("只有失败或已取消的任务可以重试")

    members = (
        db.query(EvalCaseRun)
        .filter(EvalCaseRun.experiment_id == experiment.id)
        .order_by(EvalCaseRun.id.asc())
        .all()
    )
    done_cases = sum(1 for item in members if item.status == "done")
    retry_ids = [item.id for item in members if item.status != "done"]
    if retry_ids:
        db.query(EvalFeedback).filter(EvalFeedback.run_id.in_(retry_ids)).delete(
            synchronize_session=False
        )
        db.query(EvalRunRepetition).filter(
            EvalRunRepetition.run_id.in_(retry_ids)
        ).delete(synchronize_session=False)
        db.query(EvalCaseRun).filter(EvalCaseRun.id.in_(retry_ids)).delete(
            synchronize_session=False
        )

    # 总数以题集为准：中途重启时成员可能只建了一部分，不能拿 len(members) 当总数。
    total = max(
        len(experiment.case_ids or []),
        (experiment.progress or {}).get("total") or 0,
        len(members),
    )
    experiment.status = "queued"
    experiment.finished_at = None
    experiment.progress = {
        "done_cases": done_cases,
        "total": total,
        "current_case": "",
    }
    db.commit()
    if enqueue:
        _enqueue_experiments([experiment.id], db.get_bind())
    return {
        "experiment_id": experiment.id,
        "status": "queued",
        "kept_cases": done_cases,
        "retry_cases": max(total - done_cases, 0),
    }


@router.delete("/experiments/{experiment_id}")
def delete_experiment(
    experiment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
