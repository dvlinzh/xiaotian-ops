"""评测集 · 单条用例真实运行（v1）：Run = 用例 × 配置 × N 轮。

不是演示数据：每轮的回复、节点耗时、token、工具调用都来自本机后端真实执行；
判分由规则引擎与裁判模型按评估器逐条给出，轮内合成与多轮汇总都在
``app.eval_engine`` 里。测试层面不给单一整体判定（判定粒度是轮次）。

运行是异步的：``POST /api/eval/run-case`` 先建运行记录并返回 202，后台任务
自建数据库会话逐轮执行；前端轮询 ``GET /api/eval/runs/{id}`` 看进度。
评测会话以 ``EVAL-`` 前缀保留（不清理），供 trace 与重判读取；各业务列表
靠前缀过滤（见 services 层）。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func
from sqlalchemy.orm import Session, sessionmaker

from ..agent.core import llm_config
from ..agent.core import prompts as core_prompts
from ..agent.graph import run_chat
from ..agent.llm import ModelNotConfigured
from ..db import get_db
from ..eval_engine import aggregate, compose, judges, rules
from ..eval_engine.contracts import CRITERIA_VERSION, default_evaluators
from ..models import (
    ConversationMessage,
    EvalCaseRun,
    EvalDataset,
    EvalEvaluator,
    EvalEvaluatorBinding,
    EvalExample,
    EvalFeedback,
    EvalRunRepetition,
    User,
)
from ..security import require_roles
from ..services import conversations as conversation_service
from ..services.settings import get_model_config, set_model_override
from .chat import _debug_turns

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/eval", tags=["eval"])

# 一次只跑一条用例的轮次：SQLite 单写者，串行避免并发写锁与大模型调用互相拖垮。
_RUN_LOCK = threading.Lock()
MAX_REPETITIONS = 10


class EvalRunRequest(BaseModel):
    case_id: str = Field(min_length=1, max_length=64)
    evaluator_ids: list[str] = Field(default_factory=list)
    repetitions: int = Field(default=1, ge=1, le=MAX_REPETITIONS)
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    model: str = Field(default="", max_length=100)
    temperature: float | None = None
    baseline_run_id: int | None = None


class RescoreRequest(BaseModel):
    evaluator_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 评估器解析与快照
# ---------------------------------------------------------------------------


def _snapshot_from_model(row: EvalEvaluator) -> dict:
    """评估器完整快照：运行记录里存这一份，评估器后来改过也能复现当时判法。"""
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "type": row.type,
        "feedback_key": row.feedback_key,
        "dimension": row.dimension or "",
        "version": row.version or 1,
        "rubric": row.rubric or "",
        "criteria": list(row.criteria or []),
        "judge_model": row.judge_model or "",
        "judge_temperature": row.judge_temperature or 0.0,
        "judge_max_tokens": row.judge_max_tokens or 2500,
        "few_shot": list(row.few_shot or []),
        "code_key": row.code_key or "",
        "criteria_version": CRITERIA_VERSION,
    }


def _default_snapshots() -> list[dict]:
    return [
        {**item, "id": f"default:{item['key']}", "criteria_version": CRITERIA_VERSION}
        for item in default_evaluators()
    ]


def _resolve_evaluators(
    db: Session, example: EvalExample, requested_ids: list[str]
) -> tuple[list[dict], str]:
    """用例 → split_ids → 各 split 上挂载且启用的评估器并集；显式 id 优先。

    没有任何挂载时回退到内置默认评估器（11 条规则 + 6 个模型裁判），来源标 default。
    """
    if requested_ids:
        rows = (
            db.query(EvalEvaluator)
            .filter(EvalEvaluator.id.in_(requested_ids))
            .all()
        )
        if not rows:
            raise HTTPException(status_code=400, detail="指定的评估器都不存在")
        return [_snapshot_from_model(row) for row in rows], "explicit"

    split_ids = [str(item) for item in (example.split_ids or []) if str(item)]
    if split_ids:
        rows = (
            db.query(EvalEvaluator)
            .join(
                EvalEvaluatorBinding,
                EvalEvaluatorBinding.evaluator_id == EvalEvaluator.id,
            )
            .filter(
                EvalEvaluatorBinding.split_id.in_(split_ids),
                EvalEvaluatorBinding.enabled.is_(True),
                EvalEvaluator.enabled.is_(True),
            )
            .order_by(EvalEvaluator.created_at.asc(), EvalEvaluator.id.asc())
            .all()
        )
        seen: set[str] = set()
        snapshots: list[dict] = []
        for row in rows:
            if row.id in seen:
                continue
            seen.add(row.id)
            snapshots.append(_snapshot_from_model(row))
        if snapshots:
            return snapshots, "split"
    return _default_snapshots(), "default"


def _current_prompt_versions(db: Session, overrides: dict[str, str]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for node_id in llm_config.NODE_IDS:
        _body, version = core_prompts.get_system_prompt(db, node_id)
        versions[node_id] = str(overrides.get(node_id) or version or "")
    return versions


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------


def _feedback_out(row: EvalFeedback) -> dict:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "repetition_id": row.repetition_id,
        "evaluator_id": row.evaluator_id or "",
        "feedback_key": row.feedback_key,
        "dimension": row.dimension or "",
        "value": row.value,
        "comment": row.comment or "",
        "checks": list(row.checks or []),
        "critical_hit": bool(row.critical_hit),
        "source": row.source or "evaluator",
        "reviewer": row.reviewer or "",
        "criteria_version": row.criteria_version or "",
        "batch": row.batch or 1,
        "rescore_of": row.rescore_of,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _repetition_out(rep: EvalRunRepetition, feedbacks: list[EvalFeedback]) -> dict:
    return {
        "id": rep.id,
        "run_id": rep.run_id,
        "repetition": rep.repetition,
        "session_id": rep.session_id or "",
        "verdict": rep.verdict or "",
        "critical_hit": bool(rep.critical_hit),
        "reply": rep.reply or "",
        "route": rep.route,
        "mode": rep.mode,
        "nodes": list(rep.nodes or []),
        "tool_events": list(rep.tool_events or []),
        "model_calls": list(rep.model_calls or []),
        "prompt_tokens": rep.prompt_tokens or 0,
        "completion_tokens": rep.completion_tokens or 0,
        "agent_ms": rep.agent_ms or 0,
        "judge_ms": rep.judge_ms or 0,
        "rules_ms": rep.rules_ms or 0,
        "judges_ms": rep.judges_ms or 0,
        "error": rep.error or "",
        "latest_batch": rep.latest_feedback_batch or 1,
        "criteria_version": rep.criteria_version or "",
        "created_at": rep.created_at.isoformat() if rep.created_at else None,
        "feedbacks": [_feedback_out(fb) for fb in feedbacks],
    }


def _summarize(repetitions: list[EvalRunRepetition]) -> dict | None:
    if not repetitions:
        return None
    return aggregate.summarize(
        [
            {
                "verdict": rep.verdict or "",
                "critical_hit": bool(rep.critical_hit),
                "checks": list(rep.checks or []),
            }
            for rep in repetitions
        ]
    )


def _run_out(run: EvalCaseRun, repetitions: list[EvalRunRepetition]) -> dict:
    config = run.config_snapshot or {}
    latest_batch = max(
        [int(rep.latest_feedback_batch or 1) for rep in repetitions] or [1]
    )
    return {
        "id": run.id,
        "case_id": run.case_id,
        "case_name": run.case_name or "",
        "ran_at": run.ran_at.isoformat() if run.ran_at else None,
        "status": run.status or "done",
        "stage": run.stage or "done",
        "done_rounds": len(repetitions),
        "repetitions": run.repetitions or len(repetitions) or 1,
        "evaluators": list(run.evaluator_snapshots or []),
        "config_snapshot": {
            "prompt_versions": config.get("prompt_versions") or {},
            "model": config.get("model") or "",
            "temperature": config.get("temperature"),
            "repetitions": config.get("repetitions") or run.repetitions or 1,
            "evaluator_source": config.get("evaluator_source") or "default",
        },
        "criteria_version": run.criteria_version or "",
        "dataset_revision": run.dataset_revision or 0,
        "baseline_of": run.baseline_of,
        "compared_to_run_id": run.compared_to_run_id,
        "latest_batch": latest_batch,
        "progress": run.progress or {},
        "summary": _summarize(repetitions) if run.status == "done" else None,
        "error": (run.reason or "") if run.status == "failed" else None,
    }


def _repetitions_by_run(
    db: Session, run_ids: list[int]
) -> dict[int, list[EvalRunRepetition]]:
    if not run_ids:
        return {}
    rows = (
        db.query(EvalRunRepetition)
        .filter(EvalRunRepetition.run_id.in_(run_ids))
        .order_by(EvalRunRepetition.repetition.asc(), EvalRunRepetition.id.asc())
        .all()
    )
    grouped: dict[int, list[EvalRunRepetition]] = {}
    for row in rows:
        grouped.setdefault(row.run_id, []).append(row)
    return grouped


def _feedbacks_by_repetition(
    db: Session, repetition_ids: list[int]
) -> dict[int, list[EvalFeedback]]:
    if not repetition_ids:
        return {}
    rows = (
        db.query(EvalFeedback)
        .filter(EvalFeedback.repetition_id.in_(repetition_ids))
        .order_by(EvalFeedback.batch.asc(), EvalFeedback.id.asc())
        .all()
    )
    grouped: dict[int, list[EvalFeedback]] = {}
    for row in rows:
        grouped.setdefault(row.repetition_id, []).append(row)
    return grouped


# ---------------------------------------------------------------------------
# 单轮执行
# ---------------------------------------------------------------------------


def _bind_history(db: Session, session_id: str, history: list[dict]) -> None:
    for turn in history or []:
        if not isinstance(turn, dict):
            continue
        text = str(turn.get("text") or "").strip()
        if not text:
            continue
        role = "user" if str(turn.get("role")) == "customer" else "bot"
        db.add(ConversationMessage(session_id=session_id, role=role, content=text))


def _tool_events_from(events: list) -> list[dict]:
    tool_events: list[dict] = []
    for event in events or []:
        if not isinstance(event, dict) or event.get("type") != "tool_call":
            continue
        payload = event.get("payload") or {}
        tool = str(payload.get("tool") or "")
        if not tool:
            continue
        args = payload.get("args")
        tool_events.append(
            {
                "tool": tool,
                "args": args if isinstance(args, dict) else {},
                "act_count": payload.get("act_count"),
            }
        )
    return tool_events


def _evaluate(
    db: Session, snapshot: dict, ctx: dict
) -> tuple[dict, int, int]:
    """跑一个评估器；返回 (feedback, 规则耗时, 模型耗时)。"""
    started = time.perf_counter()
    if (snapshot.get("type") or "") == "code":
        feedback = rules.evaluate_rules(snapshot, ctx)
        elapsed = round((time.perf_counter() - started) * 1000)
        return feedback, elapsed, 0
    feedback = judges.evaluate_judge(db, snapshot, ctx)
    elapsed = round((time.perf_counter() - started) * 1000)
    return feedback, 0, elapsed


def _error_comment(feedbacks: list[dict]) -> str:
    for feedback in feedbacks:
        if feedback.get("value") == "错误":
            return str(feedback.get("comment") or "工程异常")
    return ""


def _execute_round(
    db: Session,
    run: EvalCaseRun,
    example: EvalExample,
    snapshots: list[dict],
    options: dict,
    repetition: int,
) -> None:
    """真实执行一轮：EVAL- 会话 → 规则/模型判定 → 轮内合成 → 落库。"""
    payload = example.input_payload or {}
    message = str(payload.get("message") or "").strip()
    history = payload.get("history") or []
    if not message:
        raise ValueError("用例缺少本轮输入（input.message 为空）")

    session_id = f"EVAL-{uuid.uuid4().hex[:10]}"
    conversation_service.create_session(db, session_id)
    _bind_history(db, session_id, history)
    run.progress = {
        "round": repetition,
        "evaluators_done": 0,
        "evaluators_total": len(snapshots),
        "phase": "agent",
    }
    db.commit()

    prompt_versions = options.get("prompt_versions") or {}
    try:
        if options.get("model"):
            set_model_override({"model": options["model"]})
        if options.get("temperature") is not None:
            llm_config.set_run_override({"temperature": options["temperature"]})
        if prompt_versions:
            core_prompts.set_prompt_overrides(prompt_versions)
        started = time.perf_counter()
        result = run_chat(db, session_id, message)
        agent_ms = round((time.perf_counter() - started) * 1000)
    finally:
        set_model_override(None)
        llm_config.clear_run_override()
        core_prompts.clear_prompt_overrides()

    # 节点/模型调用/用量/事件只在 agent_traces 的 debug 里，run_chat 返回值不含。
    turns = _debug_turns(db, session_id, 1)
    debug = turns[0] if turns else {}
    events = debug.get("events") or []
    usages = [item for item in (debug.get("usages") or []) if isinstance(item, dict)]
    prompt_tokens = sum(int(item.get("prompt_tokens") or 0) for item in usages)
    completion_tokens = sum(int(item.get("completion_tokens") or 0) for item in usages)
    nodes = [
        {"name": str(node.get("name")), "ms": node.get("ms")}
        for node in (debug.get("nodes") or [])
        if isinstance(node, dict)
    ]
    model_calls = [
        {
            "node_id": str(call.get("node_id")),
            "ms": call.get("ms"),
            "prompt_tokens": call.get("prompt_tokens"),
            "completion_tokens": call.get("completion_tokens"),
        }
        for call in (debug.get("model_calls") or [])
        if isinstance(call, dict)
    ]
    tool_events = _tool_events_from(events)
    reply = str(result.get("reply") or "")

    expected = example.expected_output or {}
    ctx = {
        "reply": reply,
        "message": message,
        "history": [
            {"role": str(turn.get("role") or ""), "text": str(turn.get("text") or "")}
            for turn in history
            if isinstance(turn, dict)
        ],
        "expected": expected,
        "tool_events": tool_events,
        "nodes": nodes,
        "model_calls": model_calls,
        "events": events,
    }

    feedbacks: list[dict] = []
    rules_ms = 0
    judges_ms = 0
    run.stage = "rules"
    run.progress = {
        "round": repetition,
        "evaluators_done": 0,
        "evaluators_total": len(snapshots),
        "phase": "rules",
    }
    db.commit()
    for snapshot in snapshots:
        feedback, rule_ms, judge_ms = _evaluate(db, snapshot, ctx)
        feedbacks.append(feedback)
        rules_ms += rule_ms
        judges_ms += judge_ms
        # 轮询能看到「模型判定（已判 m/n 个）」：判完一个就落一次进度。
        phase = "judges" if (snapshot.get("type") or "") != "code" else "rules"
        run.stage = phase
        run.progress = {
            "round": repetition,
            "evaluators_done": len(feedbacks),
            "evaluators_total": len(snapshots),
            "phase": phase,
        }
        db.commit()
    run.stage = "aggregate"
    run.progress = {
        "round": repetition,
        "evaluators_done": len(feedbacks),
        "evaluators_total": len(snapshots),
        "phase": "aggregate",
    }
    db.commit()
    composed = compose.compose_round(feedbacks)

    error = _error_comment(feedbacks) if composed["verdict"] == "错误" else ""
    rep = EvalRunRepetition(
        run_id=run.id,
        repetition=repetition,
        session_id=session_id,
        reply=reply,
        route=result.get("route"),
        mode=result.get("reply_mode"),
        nodes=nodes,
        tool_events=tool_events,
        model_calls=model_calls,
        judge_input={
            "case_id": example.id,
            "name": example.name,
            "goal": example.goal or "",
            "message": message,
            "history": ctx["history"],
            "expected": expected,
            "reply": reply,
            "tool_events": tool_events,
            "nodes": nodes,
            "model_calls": model_calls,
            "events": events,
        },
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        agent_ms=agent_ms,
        judge_ms=rules_ms + judges_ms,
        rules_ms=rules_ms,
        judges_ms=judges_ms,
        verdict=composed["verdict"],
        critical_hit=bool(composed["critical_hit"]),
        checks=composed["checks"],
        criteria_version=CRITERIA_VERSION,
        error=error,
        latest_feedback_batch=1,
    )
    db.add(rep)
    db.flush()
    for feedback in feedbacks:
        db.add(
            EvalFeedback(
                repetition_id=rep.id,
                run_id=run.id,
                feedback_key=str(feedback.get("feedback_key") or ""),
                evaluator_id=str(feedback.get("evaluator_id") or ""),
                dimension=str(feedback.get("dimension") or ""),
                value=str(feedback.get("value") or ""),
                comment=str(feedback.get("comment") or ""),
                checks=list(feedback.get("checks") or []),
                critical_hit=bool(feedback.get("critical_hit")),
                source="evaluator",
                criteria_version=CRITERIA_VERSION,
                batch=1,
            )
        )
    db.commit()


def _execute_run(run_id: int, options: dict, engine: Engine) -> None:
    """后台任务：自建数据库会话，逐轮串行执行，状态 running → done | failed。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with _RUN_LOCK:
        db = factory()
        try:
            run = db.get(EvalCaseRun, run_id)
            if run is None:
                return
            example = db.get(EvalExample, run.case_id)
            if example is None:
                run.status = "failed"
                run.stage = "done"
                run.reason = "用例不存在"
                db.commit()
                return
            snapshots = list(run.evaluator_snapshots or [])
            try:
                for index in range(1, (run.repetitions or 1) + 1):
                    run.stage = "agent"
                    db.commit()
                    try:
                        _execute_round(db, run, example, snapshots, options, index)
                    except ModelNotConfigured as exc:
                        db.rollback()
                        run = db.get(EvalCaseRun, run_id)
                        run.status = "failed"
                        run.stage = "done"
                        run.reason = f"模型未配置：{exc}"
                        db.commit()
                        return
                    except Exception as exc:  # noqa: BLE001 - 单轮失败标错误，继续下一轮
                        db.rollback()
                        logger.exception("eval run %s repetition %s failed", run_id, index)
                        db.add(
                            EvalRunRepetition(
                                run_id=run_id,
                                repetition=index,
                                verdict="错误",
                                error=f"{type(exc).__name__}: {exc}",
                                criteria_version=CRITERIA_VERSION,
                            )
                        )
                        db.commit()
                run = db.get(EvalCaseRun, run_id)
                repetitions = (
                    db.query(EvalRunRepetition)
                    .filter(EvalRunRepetition.run_id == run_id)
                    .order_by(EvalRunRepetition.repetition.asc())
                    .all()
                )
                failures = [rep for rep in repetitions if rep.verdict == "错误"]
                if repetitions and len(failures) == len(repetitions):
                    run.status = "failed"
                    run.reason = next(
                        (rep.error for rep in failures if rep.error), "全部轮次执行失败"
                    )
                else:
                    run.status = "done"
                run.stage = "done"
                run.progress = {
                    "round": run.repetitions or len(repetitions),
                    "evaluators_done": len(snapshots),
                    "evaluators_total": len(snapshots),
                    "phase": "done",
                }
                # 旧字段只作技术缓存，前端不读：最后一轮结论 + 合计耗时/token。
                last = repetitions[-1] if repetitions else None
                run.verdict = last.verdict if last else ""
                run.elapsed_ms = sum(rep.agent_ms + rep.judge_ms for rep in repetitions)
                run.prompt_tokens = sum(rep.prompt_tokens for rep in repetitions)
                run.completion_tokens = sum(rep.completion_tokens for rep in repetitions)
                run.tools_used = sorted(
                    {
                        str(event.get("tool"))
                        for rep in repetitions
                        for event in (rep.tool_events or [])
                        if isinstance(event, dict) and event.get("tool")
                    }
                )
                run.nodes = (last.nodes if last else []) or []
                run.reply = last.reply if last else ""
                run.score = None
                db.commit()
            except Exception as exc:  # noqa: BLE001 - 整体失败标 failed，前端显示原因
                logger.exception("eval run %s failed", run_id)
                db.rollback()
                run = db.get(EvalCaseRun, run_id)
                if run is not None:
                    run.status = "failed"
                    run.stage = "done"
                    run.reason = f"{type(exc).__name__}: {exc}"
                    db.commit()
        finally:
            db.close()


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------


@router.post("/run-case", status_code=202)
def run_case(
    payload: EvalRunRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """建一次运行并立即返回；后台逐轮真实执行 + 判分。"""
    example = db.get(EvalExample, payload.case_id)
    if example is None:
        raise HTTPException(status_code=404, detail=f"用例不存在：{payload.case_id}")
    dataset = db.get(EvalDataset, example.dataset_id)
    cfg = get_model_config(db)
    if not cfg.get("api_key"):
        raise HTTPException(
            status_code=503,
            detail="模型未配置：请先在「配置 · LLM」里填写 API Key",
        )
    if payload.baseline_run_id is not None:
        baseline = db.get(EvalCaseRun, payload.baseline_run_id)
        if baseline is None or baseline.case_id != payload.case_id:
            raise HTTPException(status_code=400, detail="基线运行不存在或不属于该用例")

    snapshots, source = _resolve_evaluators(db, example, payload.evaluator_ids)
    prompt_versions = _current_prompt_versions(db, payload.prompt_versions)
    model = (payload.model or "").strip() or cfg["model"]
    temperature = (
        payload.temperature if payload.temperature is not None else cfg["temperature"]
    )
    run = EvalCaseRun(
        case_id=example.id,
        case_name=example.name,
        status="running",
        stage="agent",
        repetitions=payload.repetitions,
        evaluator_snapshots=snapshots,
        config_snapshot={
            "prompt_versions": prompt_versions,
            "model": model,
            "temperature": temperature,
            "repetitions": payload.repetitions,
            "evaluator_source": source,
        },
        dataset_revision=(dataset.revision or 1) if dataset else 1,
        criteria_version=CRITERIA_VERSION,
        compared_to_run_id=payload.baseline_run_id,
        progress={
            "round": 0,
            "evaluators_done": 0,
            "evaluators_total": len(snapshots),
            "phase": "agent",
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    options = {
        "model": model,
        "temperature": temperature,
        "prompt_versions": {
            node_id: version
            for node_id, version in prompt_versions.items()
            if version and payload.prompt_versions.get(node_id)
        },
    }
    background.add_task(_execute_run, run.id, options, db.get_bind())
    return {"run_id": run.id, "status": "running"}


@router.get("/run-config")
def get_run_config(
    case_id: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """单次测试配置层的默认值：当前生效模型/温度/提示词版本 + 可选评估器。"""
    cfg = get_model_config(db)
    versions = _current_prompt_versions(db, {})
    evaluator_ids: list[str] = []
    options: list[dict] = []
    source = "default"
    example = db.get(EvalExample, case_id) if case_id else None
    if example is not None:
        snapshots, source = _resolve_evaluators(db, example, [])
        evaluator_ids = [str(item.get("id")) for item in snapshots]
        options = [
            {
                "id": str(item.get("id")),
                "name": str(item.get("name") or ""),
                "type": str(item.get("type") or ""),
                "feedback_key": str(item.get("feedback_key") or ""),
                "dimension": str(item.get("dimension") or ""),
            }
            for item in snapshots
        ]
    return {
        "model": cfg["model"],
        "temperature": cfg["temperature"],
        "prompt_versions": versions,
        "repetitions": 1,
        "evaluator_ids": evaluator_ids,
        "evaluator_options": options,
        "evaluator_source": source,
    }


@router.get("/runs/compare")
def compare_runs(
    base: int,
    target: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """两次运行的 diff：逐轮结论、逐条判据、回复文本、耗时 token。"""
    base_run = db.get(EvalCaseRun, base)
    target_run = db.get(EvalCaseRun, target)
    if base_run is None or target_run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    grouped = _repetitions_by_run(db, [base, target])
    base_reps = grouped.get(base, [])
    target_reps = grouped.get(target, [])
    base_map = {rep.repetition: rep for rep in base_reps}
    target_map = {rep.repetition: rep for rep in target_reps}
    rounds: list[dict] = []
    for index in sorted(set(base_map) | set(target_map)):
        base_rep = base_map.get(index)
        target_rep = target_map.get(index)
        base_checks = {
            (str(item.get("feedback_key") or ""), str(item.get("criterion") or "")): item.get("result")
            for item in ((base_rep.checks or []) if base_rep else [])
            if isinstance(item, dict)
        }
        target_checks = {
            (str(item.get("feedback_key") or ""), str(item.get("criterion") or "")): item.get("result")
            for item in ((target_rep.checks or []) if target_rep else [])
            if isinstance(item, dict)
        }
        check_rows = [
            {
                "feedback_key": key[0],
                "criterion": key[1],
                "base_result": base_checks.get(key),
                "target_result": target_checks.get(key),
            }
            for key in sorted(set(base_checks) | set(target_checks))
        ]
        rounds.append(
            {
                "repetition": index,
                "base_verdict": base_rep.verdict if base_rep else None,
                "target_verdict": target_rep.verdict if target_rep else None,
                "base_reply": base_rep.reply if base_rep else "",
                "target_reply": target_rep.reply if target_rep else "",
                "base_elapsed_ms": (base_rep.agent_ms if base_rep else 0),
                "target_elapsed_ms": (target_rep.agent_ms if target_rep else 0),
                "base_critical_hit": bool(base_rep.critical_hit) if base_rep else False,
                "target_critical_hit": bool(target_rep.critical_hit) if target_rep else False,
                "checks": check_rows,
            }
        )
    return {
        "base_run_id": base,
        "target_run_id": target,
        "rounds": rounds,
        "summary": {"base": _summarize(base_reps), "target": _summarize(target_reps)},
        "tokens": {
            "base": {
                "prompt": sum(rep.prompt_tokens for rep in base_reps),
                "completion": sum(rep.completion_tokens for rep in base_reps),
            },
            "target": {
                "prompt": sum(rep.prompt_tokens for rep in target_reps),
                "completion": sum(rep.completion_tokens for rep in target_reps),
            },
        },
    }


@router.get("/runs/{run_id}")
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """某次运行的当前状态、进度与多轮汇总（前端轮询用）。"""
    run = db.get(EvalCaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    repetitions = _repetitions_by_run(db, [run_id]).get(run_id, [])
    return {"run": _run_out(run, repetitions)}


@router.get("/runs/{run_id}/repetitions")
def list_run_repetitions(
    run_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """逐轮明细：执行结果 + 每轮各评估器反馈（含历史批次）。"""
    run = db.get(EvalCaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    repetitions = _repetitions_by_run(db, [run_id]).get(run_id, [])
    feedbacks = _feedbacks_by_repetition(db, [rep.id for rep in repetitions])
    return {
        "repetitions": [
            _repetition_out(rep, feedbacks.get(rep.id, [])) for rep in repetitions
        ]
    }


@router.get("/runs/{run_id}/trace/{repetition}")
def get_run_trace(
    run_id: int,
    repetition: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """某轮的完整 trace，数据来自该轮保留的 EVAL- 会话。"""
    rep = (
        db.query(EvalRunRepetition)
        .filter(
            EvalRunRepetition.run_id == run_id,
            EvalRunRepetition.repetition == repetition,
        )
        .order_by(EvalRunRepetition.id.desc())
        .first()
    )
    if rep is None:
        raise HTTPException(status_code=404, detail="该轮不存在")
    turns = _debug_turns(db, rep.session_id, 1) if rep.session_id else []
    turn = turns[0] if turns else {}
    return {
        "run_id": run_id,
        "repetition": rep.repetition,
        "session_id": rep.session_id or "",
        "nodes": turn.get("nodes") or rep.nodes or [],
        "model_calls": turn.get("model_calls") or rep.model_calls or [],
        "events": turn.get("events") or [],
        "usages": turn.get("usages") or [],
    }


@router.post("/runs/{run_id}/baseline")
def mark_baseline(
    run_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """把某次运行标为该用例的基线（同用例只留一个基线）。"""
    run = db.get(EvalCaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    db.query(EvalCaseRun).filter(
        EvalCaseRun.case_id == run.case_id,
        EvalCaseRun.id != run.id,
        EvalCaseRun.baseline_of.isnot(None),
    ).update({"baseline_of": None}, synchronize_session=False)
    run.baseline_of = run.id
    db.commit()
    repetitions = _repetitions_by_run(db, [run_id]).get(run_id, [])
    return {"run": _run_out(run, repetitions)}


@router.post("/repetitions/{repetition_id}/rescore")
def rescore_repetition(
    repetition_id: int,
    payload: RescoreRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """按轮重判：不重跑 agent，只重新判分；新增一批反馈，不覆盖历史。"""
    rep = db.get(EvalRunRepetition, repetition_id)
    if rep is None:
        raise HTTPException(status_code=404, detail="该轮不存在")
    run = db.get(EvalCaseRun, rep.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    all_snapshots = list(run.evaluator_snapshots or [])
    requested = [str(item) for item in payload.evaluator_ids if str(item)]
    if requested:
        by_id = {str(item.get("id")): item for item in all_snapshots}
        for evaluator_id in requested:
            if evaluator_id in by_id:
                continue
            row = db.get(EvalEvaluator, evaluator_id)
            if row is not None:
                by_id[evaluator_id] = _snapshot_from_model(row)
        snapshots = [by_id[item] for item in requested if item in by_id]
        if not snapshots:
            raise HTTPException(status_code=400, detail="指定的评估器都不存在")
    else:
        snapshots = all_snapshots

    judge_input = rep.judge_input or {}
    ctx = {
        "reply": str(judge_input.get("reply") or rep.reply or ""),
        "message": str(judge_input.get("message") or ""),
        "history": judge_input.get("history") or [],
        "expected": judge_input.get("expected") or {},
        "tool_events": judge_input.get("tool_events") or rep.tool_events or [],
        "nodes": judge_input.get("nodes") or rep.nodes or [],
        "model_calls": judge_input.get("model_calls") or rep.model_calls or [],
        "events": judge_input.get("events") or [],
    }
    previous = (
        db.query(EvalFeedback)
        .filter(EvalFeedback.repetition_id == rep.id)
        .order_by(EvalFeedback.id.asc())
        .all()
    )
    # 未重判的评估器沿用各自最新一批反馈，合成口径不变。
    latest_old: dict[str, EvalFeedback] = {}
    for row in previous:
        key = row.evaluator_id or row.feedback_key
        if key not in latest_old or (row.batch or 1) >= (latest_old[key].batch or 1):
            latest_old[key] = row
    rescored_keys = {str(item.get("id")) for item in snapshots}
    new_batch = max([int(row.latest_feedback_batch or 1) for row in [rep]] + [1]) + 1
    feedbacks: list[dict] = []
    for snapshot in snapshots:
        feedback, _rule_ms, _judge_ms = _evaluate(db, snapshot, ctx)
        feedbacks.append(feedback)
        original = latest_old.get(str(snapshot.get("id")))
        db.add(
            EvalFeedback(
                repetition_id=rep.id,
                run_id=run.id,
                feedback_key=str(feedback.get("feedback_key") or ""),
                evaluator_id=str(feedback.get("evaluator_id") or ""),
                dimension=str(feedback.get("dimension") or ""),
                value=str(feedback.get("value") or ""),
                comment=str(feedback.get("comment") or ""),
                checks=list(feedback.get("checks") or []),
                critical_hit=bool(feedback.get("critical_hit")),
                source="evaluator",
                criteria_version=CRITERIA_VERSION,
                batch=new_batch,
                rescore_of=original.id if original else None,
            )
        )
    kept = [
        {
            "feedback_key": row.feedback_key,
            "evaluator_id": row.evaluator_id,
            "dimension": row.dimension,
            "value": row.value,
            "comment": row.comment,
            "checks": row.checks or [],
            "critical_hit": bool(row.critical_hit),
        }
        for key, row in latest_old.items()
        if key not in rescored_keys
    ]
    composed = compose.compose_round([*feedbacks, *kept])
    rep.verdict = composed["verdict"]
    rep.critical_hit = bool(composed["critical_hit"])
    rep.checks = composed["checks"]
    rep.latest_feedback_batch = new_batch
    db.commit()
    db.refresh(rep)
    rows = (
        db.query(EvalFeedback)
        .filter(EvalFeedback.repetition_id == rep.id)
        .order_by(EvalFeedback.batch.asc(), EvalFeedback.id.asc())
        .all()
    )
    return {"repetition": _repetition_out(rep, rows)}


@router.get("/runs")
def list_recent_runs(
    limit: int = 50,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """最近的运行记录（跨用例），带各自的多轮汇总。"""
    safe_limit = max(1, min(int(limit or 50), 200))
    rows = (
        db.query(EvalCaseRun)
        .order_by(EvalCaseRun.ran_at.desc(), EvalCaseRun.id.desc())
        .limit(safe_limit)
        .all()
    )
    grouped = _repetitions_by_run(db, [row.id for row in rows])
    return {"runs": [_run_out(row, grouped.get(row.id, [])) for row in rows]}


@router.get("/cases/{case_id}/runs")
def list_case_runs(
    case_id: str,
    limit: int = 20,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """某道用例的运行历史（与 Dataset 页 Runs 页签同源）。"""
    safe_limit = max(1, min(int(limit or 20), 100))
    rows = (
        db.query(EvalCaseRun)
        .filter(EvalCaseRun.case_id == case_id)
        .order_by(EvalCaseRun.ran_at.desc(), EvalCaseRun.id.desc())
        .limit(safe_limit)
        .all()
    )
    grouped = _repetitions_by_run(db, [row.id for row in rows])
    return {
        "case_id": case_id,
        "runs": [_run_out(row, grouped.get(row.id, [])) for row in rows],
    }


@router.get("/cases/latest")
def latest_case_runs(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """每道用例最近一次运行（没跑过的不返回），用于评测集总览。"""
    latest_ids = db.query(func.max(EvalCaseRun.id)).group_by(EvalCaseRun.case_id)
    rows = db.query(EvalCaseRun).filter(EvalCaseRun.id.in_(latest_ids)).all()
    grouped = _repetitions_by_run(db, [row.id for row in rows])
    return {
        "cases": [
            {
                "case_id": row.case_id,
                "run_id": row.id,
                "ran_at": row.ran_at.isoformat() if row.ran_at else None,
                "status": row.status or "done",
                "summary": _summarize(grouped.get(row.id, []))
                if row.status == "done"
                else None,
            }
            for row in rows
        ]
    }
