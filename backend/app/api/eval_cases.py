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
import os
import threading
import time
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Engine, func
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from ..agent.core import llm_config
from ..agent.core import prompts as core_prompts
from ..agent.graph import run_chat
from ..agent.llm import ModelNotConfigured
from ..db import get_db
from ..eval_engine import aggregate, compose, judges, rules
from ..eval_engine.contracts import CRITERIA_VERSION, JUDGE_CONTEXT_FIELDS, default_evaluators
from ..rag import settings as rag_settings
from ..models import (
    ConversationMessage,
    EvalCaseRun,
    EvalDataset,
    EvalEvaluator,
    EvalExample,
    EvalFeedback,
    EvalRunRepetition,
    LLMNodePrompt,
    LLMRunConfigSnapshot,
    ScreeningEvent,
    User,
)
from ..security import require_roles
from ..services import conversations as conversation_service
from ..services.settings import get_judge_model, get_model_config, set_model_override
from .chat import _debug_turns

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/eval", tags=["eval"])

# 跑批并行度：全局同时最多多少条用例在跑（批跑线程池与单条测试共用这道闸门）。
# 默认 1：单机 SQLite 一写多读，并行跑批时 agent 侧整段事务会长时间占写锁，
# 出现过 `database is locked` 把用例打成「错误」。串行最稳，只是慢一些；
# 换到独立库或 Postgres 后可以用环境变量 EVAL_MAX_CONCURRENCY 放开（1–8）。
def eval_max_concurrency() -> int:
    raw = os.getenv("EVAL_MAX_CONCURRENCY", "1")
    try:
        value = int(raw)
    except ValueError:
        return 1
    return max(1, min(8, value))


_RUN_GATE = threading.BoundedSemaphore(eval_max_concurrency())
MAX_REPETITIONS = 10


class EvalNodeVarsIn(BaseModel):
    """一个节点的运行变量；prompt_body 只随配置快照留档，运行期只认版本。"""

    model: str | None = None
    model_profile_id: int | None = None
    model_snapshot: dict | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout_s: int | None = None
    context_window: int | None = None
    top_k: int | None = None
    reasoning_effort: str | None = None
    prompt_version: str | None = None
    prompt_body: str | None = None


class EvalRunRequest(BaseModel):
    case_id: str = Field(min_length=1, max_length=64)
    evaluator_ids: list[str] = Field(default_factory=list)
    # 不传（None）时按快照带的轮次，再退默认 1：显式传了才覆盖。
    repetitions: int | None = Field(default=None, ge=1, le=MAX_REPETITIONS)
    prompt_versions: dict[str, str] = Field(default_factory=dict)
    model: str = Field(default="", max_length=100)
    temperature: float | None = None
    # 逐节点运行变量；给了 snapshot_id 时请求里显式给的字段优先于快照。
    node_configs: dict[str, EvalNodeVarsIn] = Field(default_factory=dict)
    snapshot_id: int | None = None


class RunConfigSnapshotIn(BaseModel):
    name: str = ""
    nodes: dict[str, EvalNodeVarsIn] = Field(default_factory=dict)
    repetitions: int | None = Field(default=None, ge=1, le=MAX_REPETITIONS)


class RescoreRequest(BaseModel):
    evaluator_ids: list[str] = Field(default_factory=list)


class CorrectRequest(BaseModel):
    value: str = Field(min_length=1, max_length=20)
    explanation: str = Field(min_length=1, max_length=2000)


# 纠错结论 → 裁判输出契约的 verdict 词表。
CORRECT_VERDICTS = {"通过": "pass", "不通过": "fail", "不确定": "unsure"}


# ---------------------------------------------------------------------------
# 评估器解析与快照
# ---------------------------------------------------------------------------


def _snapshot_from_model(row: EvalEvaluator, db: Session) -> dict:
    """评估器完整快照：运行记录里存这一份，评估器后来改过也能复现当时判法。"""
    judge_cfg = get_judge_model(db)
    is_llm = row.type == "llm_judge"
    resolved_model = ""
    context_fields: list[str] = []
    if is_llm:
        resolved_model = str(row.judge_model or "").strip() or str(
            judge_cfg.get("effective_model") or ""
        )
        context_fields = list(JUDGE_CONTEXT_FIELDS.get(str(row.dimension or ""), ()))
    return {
        "id": row.id,
        "key": row.key,
        "name": row.name,
        "type": row.type,
        "feedback_key": row.feedback_key,
        "dimension": row.dimension or "",
        "level": row.level or "assert",
        "critical": bool(row.critical),
        "version": row.version or 1,
        "rubric": row.rubric or "",
        "criteria": list(row.criteria or []),
        "judge_model": row.judge_model or "",
        "judge_model_profile_id": row.judge_model_profile_id,
        "resolved_judge_model": resolved_model,
        "judge_temperature": row.judge_temperature or 0.0,
        "judge_max_tokens": row.judge_max_tokens or 2500,
        "judge_context_window": row.judge_context_window,
        "judge_top_k": row.judge_top_k,
        "judge_reasoning_effort": row.judge_reasoning_effort,
        "few_shot": list(row.few_shot or []),
        "code_key": row.code_key or "",
        "context_fields": context_fields,
        "criteria_version": CRITERIA_VERSION,
    }


def _default_snapshots(db: Session) -> list[dict]:
    judge_cfg = get_judge_model(db)
    items: list[dict] = []
    for item in default_evaluators():
        snapshot = {
            **item,
            "id": f"default:{item['key']}",
            "criteria_version": CRITERIA_VERSION,
        }
        if str(item.get("type") or "") == "llm_judge":
            snapshot["resolved_judge_model"] = (
                str(item.get("judge_model") or "").strip()
                or str(judge_cfg.get("effective_model") or "")
            )
            snapshot.setdefault("context_fields", [])
        items.append(snapshot)
    return items


def _library_evaluator_rows(db: Session) -> list[EvalEvaluator]:
    return (
        db.query(EvalEvaluator)
        .order_by(EvalEvaluator.created_at.asc(), EvalEvaluator.id.asc())
        .all()
    )


def _default_evaluator_rows(db: Session, dataset_id: str | None) -> list[EvalEvaluator]:
    """默认判定组：所有启用的评估器。判分是全量口径，不按评测集裁剪。

    场景差异由评估器自己用「不适用 → skip」处理；dataset_id 仅保留参数兼容。
    """
    return [row for row in _library_evaluator_rows(db) if row.enabled]


def _resolve_evaluators(
    db: Session, requested_ids: list[str], dataset_id: str | None = None
) -> tuple[list[dict], str]:
    """选评估器：显式 id 优先；否则全部启用的评估器；库空才用内置默认。

    显式 id 支持库里真实 id（ev-xxx）与内置默认伪 id（default:<key>），可混传。
    没传时库里一个评估器都没有（新库/未 seed 的测试库）才回退内置默认评估器；
    source 取 "explicit"（显式）或 "default"（全量启用 / 库里默认勾选 / 内置默认）。
    """
    if requested_ids:
        rows = (
            db.query(EvalEvaluator)
            .filter(EvalEvaluator.id.in_(requested_ids))
            .all()
        )
        by_id = {row.id: row for row in rows}
        # 内置默认评估器没有库行，用 default:<key> 指名；两类的混合请求也支持。
        judge_cfg = get_judge_model(db)
        defaults = {
            f"default:{item['key']}": item
            for item in default_evaluators()
        }
        snapshots: list[dict] = []
        missing: list[str] = []
        for evaluator_id in requested_ids:
            row = by_id.get(evaluator_id)
            if row is not None:
                snapshots.append(_snapshot_from_model(row, db))
                continue
            default_item = defaults.get(evaluator_id)
            if default_item is not None:
                snapshots.append(
                    {
                        **default_item,
                        "id": evaluator_id,
                        "resolved_judge_model": (
                            str(default_item.get("judge_model") or "").strip()
                            or str(judge_cfg.get("effective_model") or "")
                        )
                        if default_item.get("type") == "llm_judge"
                        else "",
                        "criteria_version": CRITERIA_VERSION,
                    }
                )
                continue
            missing.append(evaluator_id)
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"指定的评估器都不存在：{'、'.join(missing)}",
            )
        if not snapshots:
            raise HTTPException(status_code=400, detail="指定的评估器都不存在")
        return snapshots, "explicit"

    rows = _library_evaluator_rows(db)
    if rows:
        return [
            _snapshot_from_model(row, db) for row in _default_evaluator_rows(db, dataset_id)
        ], "default"
    return _default_snapshots(db), "default"


def _current_prompt_versions(db: Session, overrides: dict[str, str]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for node_id in llm_config.NODE_IDS:
        _body, version = core_prompts.get_system_prompt(db, node_id)
        versions[node_id] = str(overrides.get(node_id) or version or "")
    return versions


# ---------------------------------------------------------------------------
# 运行配置：逐节点变量 + 配置快照
# ---------------------------------------------------------------------------

NODE_NAMES = {"safety": "安全", "route": "分流", "think": "思考", "respond": "回复"}
NODE_VAR_FIELDS = (
    "model",
    "temperature",
    "max_tokens",
    "timeout_s",
    "context_window",
    "top_k",
    "reasoning_effort",
    "model_profile_id",
    "model_snapshot",
    "prompt_version",
)


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _node_current_vars(db: Session, node_id: str, global_model: str) -> dict:
    """节点当前生效的完整变量（模型空时回落到全局模型）。"""
    cfg = llm_config.get_node_config(db, node_id)
    _body, version = core_prompts.get_system_prompt(db, node_id)
    return {
        "model": cfg.get("model") or global_model or "",
        "temperature": cfg["temperature"],
        "max_tokens": cfg["max_tokens"],
        "timeout_s": cfg["timeout_s"],
        "context_window": cfg.get("context_window"),
        "top_k": cfg.get("top_k"),
        "reasoning_effort": cfg.get("reasoning_effort"),
        "model_profile_id": cfg.get("model_profile_id"),
        "model_snapshot": cfg.get("model_snapshot"),
        "prompt_version": version,
    }


def _node_prompts(db: Session, node_id: str) -> tuple[list[dict], str]:
    """该节点全部提示词版本（含正文）；DB 没有生效版本时补一条代码基线。"""
    rows = (
        db.query(LLMNodePrompt)
        .filter(LLMNodePrompt.node_id == node_id)
        .order_by(LLMNodePrompt.id.desc())
        .all()
    )
    prompts = [
        {
            "version": row.version,
            "body": row.body or "",
            "is_current": bool(row.is_current),
            "source": "库里版本",
            "created_by": row.created_by or "",
            "created_at": _iso(row.created_at),
        }
        for row in rows
    ]
    current = next((row.version for row in rows if row.is_current), "")
    if not current:
        body, version = core_prompts.CODE_PROMPTS[node_id]
        prompts.append(
            {
                "version": version,
                "body": body,
                "is_current": True,
                "source": "代码基线",
                "created_by": "",
                "created_at": None,
            }
        )
        current = version
    return prompts, current


def _snapshot_nodes(
    db: Session, payload: dict | None, global_model: str
) -> dict[str, dict]:
    """快照 payload 归一成 4 个节点的完整变量；老快照缺的节点/字段用当前生效值补齐。"""
    payload = payload or {}
    nodes: dict[str, dict] = {}
    for node_id in llm_config.NODE_IDS:
        item = _node_current_vars(db, node_id, global_model)
        raw = payload.get(node_id)
        if isinstance(raw, dict):
            for field in NODE_VAR_FIELDS:
                if raw.get(field) is not None:
                    item[field] = raw[field]
            if isinstance(raw.get("prompt_body"), str) and raw["prompt_body"].strip():
                item["prompt_body"] = raw["prompt_body"]
        nodes[node_id] = item
    return nodes


def _snapshot_repetitions(payload: dict | None) -> int:
    try:
        value = int((payload or {}).get("repetitions") or 1)
    except (TypeError, ValueError):
        value = 1
    return max(1, min(MAX_REPETITIONS, value))


def _snapshot_out(
    db: Session, row: LLMRunConfigSnapshot, global_model: str
) -> dict:
    return {
        "id": row.id,
        "name": row.name or "",
        "nodes": _snapshot_nodes(db, row.payload, global_model),
        "repetitions": _snapshot_repetitions(row.payload),
        "created_by": row.created_by or "",
        "created_at": _iso(row.created_at),
    }


def _model_options(
    db: Session, node_id: str, global_cfg: dict, snapshots: list[dict]
) -> list[dict]:
    """可选模型配置：全局 / 节点当前 / 已有快照；按变量组合去重，不允许自由填。"""
    options: list[dict] = []
    seen: set[tuple] = set()

    def add(
        value: str,
        label: str,
        source: str,
        model: str,
        temperature: float,
        max_tokens: int,
        timeout_s: int,
        context_window: int | None = None,
        top_k: int | None = None,
        reasoning_effort: str | None = None,
        model_profile_id: int | None = None,
        model_snapshot: dict | None = None,
    ) -> None:
        key = (
            str(model),
            int(model_profile_id or 0),
            round(float(temperature), 4),
            int(max_tokens),
            int(timeout_s),
            int(context_window or 0),
            int(top_k or 0),
            str(reasoning_effort or ""),
        )
        if key in seen:
            return
        seen.add(key)
        options.append(
            {
                "value": value,
                "label": label,
                "source": source,
                "model": str(model),
                "temperature": float(temperature),
                "max_tokens": int(max_tokens),
                "timeout_s": int(timeout_s),
                "context_window": int(context_window) if context_window else None,
                "top_k": int(top_k) if top_k else None,
                "reasoning_effort": str(reasoning_effort or "") or None,
                "model_profile_id": model_profile_id,
                "model_snapshot": model_snapshot,
            }
        )

    node_cfg = llm_config.get_node_config(db, node_id)
    global_model = global_cfg["model"]
    # 全局配置只有模型与温度，max_tokens/timeout_s 沿用节点当前值。
    add(
        "global",
        f"全局 · {global_model}",
        "全局配置",
        global_model,
        global_cfg["temperature"],
        node_cfg["max_tokens"],
        node_cfg["timeout_s"],
        global_cfg.get("context_window"),
        global_cfg.get("top_k"),
        global_cfg.get("reasoning_effort"),
    )
    add(
        "node",
        "节点当前",
        "节点配置",
        node_cfg.get("model") or global_model,
        node_cfg["temperature"],
        node_cfg["max_tokens"],
        node_cfg["timeout_s"],
        node_cfg.get("context_window"),
        node_cfg.get("top_k"),
        node_cfg.get("reasoning_effort"),
        node_cfg.get("model_profile_id"),
        node_cfg.get("model_snapshot"),
    )
    from ..models import ModelProfile, ModelProvider
    from ..services.model_profiles import snapshot_of

    rows = (
        db.query(ModelProfile)
        .join(ModelProvider, ModelProvider.id == ModelProfile.provider_id)
        .filter(ModelProfile.enabled.is_(True), ModelProvider.enabled.is_(True))
        .order_by(ModelProvider.sort_order, ModelProfile.sort_order, ModelProfile.id)
        .all()
    )
    for profile in rows:
        provider = db.get(ModelProvider, profile.provider_id)
        if provider is None:
            continue
        add(
            f"profile:{profile.id}",
            f"模型库 · {profile.name or profile.model}",
            "模型配置",
            profile.model,
            node_cfg["temperature"],
            node_cfg["max_tokens"],
            node_cfg["timeout_s"],
            llm_config.parse_context_window(profile.context_window),
            profile.top_k,
            profile.reasoning_effort,
            profile.id,
            snapshot_of(profile, provider),
        )
    for snapshot in snapshots:
        values = snapshot["nodes"][node_id]
        add(
            f"snapshot:{snapshot['id']}",
            f"快照 · {snapshot['name']}",
            "配置快照",
            values["model"],
            values["temperature"],
            values["max_tokens"],
            values["timeout_s"],
            values.get("context_window"),
            values.get("top_k"),
            values.get("reasoning_effort"),
            values.get("model_profile_id"),
            values.get("model_snapshot"),
        )
    return options


def _validate_snapshot_nodes(nodes: dict[str, EvalNodeVarsIn]) -> dict[str, dict]:
    """校验快照里的节点变量；非法值抛 400。prompt_body 可选，原样留档。"""
    if not nodes:
        raise HTTPException(status_code=400, detail="至少需要一个节点的配置")
    cleaned: dict[str, dict] = {}
    for node_id, item in nodes.items():
        if node_id not in llm_config.NODE_IDS:
            raise HTTPException(status_code=400, detail=f"未知节点：{node_id}")
        model = (item.model or "").strip()
        if len(model) > 100:
            raise HTTPException(status_code=400, detail=f"{node_id}.model 不能超过 100 个字符")
        if item.temperature is None or not 0 <= float(item.temperature) <= 2:
            raise HTTPException(
                status_code=400, detail=f"{node_id}.temperature 必须在 0 到 2 之间"
            )
        if item.max_tokens is None or not 64 <= int(item.max_tokens) <= 8192:
            raise HTTPException(
                status_code=400, detail=f"{node_id}.max_tokens 必须在 64 到 8192 之间"
            )
        if item.timeout_s is None or not 5 <= int(item.timeout_s) <= 300:
            raise HTTPException(
                status_code=400, detail=f"{node_id}.timeout_s 必须在 5 到 300 之间"
            )
        context_window = item.context_window
        if context_window is not None and not 0 <= int(context_window) <= 10_000_000:
            raise HTTPException(
                status_code=400,
                detail=f"{node_id}.context_window 必须在 0 到 10000000 之间",
            )
        top_k = item.top_k
        if top_k is not None and not 0 <= int(top_k) <= 1000:
            raise HTTPException(
                status_code=400, detail=f"{node_id}.top_k 必须在 0 到 1000 之间"
            )
        reasoning_effort = (item.reasoning_effort or "").strip()
        if reasoning_effort and reasoning_effort not in llm_config.REASONING_EFFORTS:
            raise HTTPException(
                status_code=400,
                detail=f"{node_id}.reasoning_effort 必须是 off / low / medium / high",
            )
        if item.prompt_version is None:
            raise HTTPException(
                status_code=400, detail=f"{node_id}.prompt_version 必填"
            )
        values = {
            "model": model,
            "temperature": float(item.temperature),
            "max_tokens": int(item.max_tokens),
            "timeout_s": int(item.timeout_s),
            "context_window": int(context_window) if context_window else None,
            "top_k": int(top_k) if top_k else None,
            "reasoning_effort": reasoning_effort or None,
            "prompt_version": item.prompt_version,
        }
        if isinstance(item.prompt_body, str) and item.prompt_body.strip():
            values["prompt_body"] = item.prompt_body
        cleaned[node_id] = values
    return cleaned


def _resolve_node_configs(
    db: Session,
    node_configs: dict[str, EvalNodeVarsIn],
    snapshot_id: int | None,
    repetitions: int | None,
    global_model: str,
) -> tuple[dict[str, dict], int | None, int]:
    """合并「快照 + 显式 node_configs」；返回 (节点变量, 快照 id, 轮次)。

    快照给底、显式字段覆盖；没有快照时只带显式给出的节点，其余沿用当前值。
    单条测试与批跑共用这条口径。
    """
    explicit: dict[str, dict] = {}
    for node_id, item in node_configs.items():
        if node_id not in llm_config.NODE_IDS:
            raise HTTPException(status_code=400, detail=f"未知节点：{node_id}")
        values = item.model_dump(exclude_none=True)
        values.pop("prompt_body", None)  # 正文只随快照留档，运行期只认版本
        if values:
            explicit[node_id] = values

    snapshot_row: LLMRunConfigSnapshot | None = None
    if snapshot_id is not None:
        snapshot_row = db.get(LLMRunConfigSnapshot, snapshot_id)
        if snapshot_row is None:
            raise HTTPException(status_code=404, detail="配置快照不存在")

    if snapshot_row is not None:
        snapshot_nodes = _snapshot_nodes(db, snapshot_row.payload, global_model)
        merged = {
            node_id: {**snapshot_nodes[node_id], **explicit.get(node_id, {})}
            for node_id in llm_config.NODE_IDS
        }
        snapshot_repetitions = _snapshot_repetitions(snapshot_row.payload)
    else:
        merged = dict(explicit)
        snapshot_repetitions = 1
    return merged, snapshot_id, repetitions or snapshot_repetitions


def _resolve_run_node_configs(
    db: Session, payload: EvalRunRequest, global_model: str
) -> tuple[dict[str, dict], int | None, int]:
    """单条测试用：请求体 → (节点变量, 快照 id, 轮次)。"""
    return _resolve_node_configs(
        db,
        payload.node_configs,
        payload.snapshot_id,
        payload.repetitions,
        global_model,
    )


def _effective_node_configs(
    db: Session, node_configs: dict[str, dict], prompt_versions: dict[str, str]
) -> dict[str, dict]:
    """这次运行最终生效的 4 个节点变量，写进运行记录便于复盘。"""
    cfg = get_model_config(db)
    effective: dict[str, dict] = {}
    for node_id in llm_config.NODE_IDS:
        base = _node_current_vars(db, node_id, cfg["model"])
        override = node_configs.get(node_id) or {}
        effective[node_id] = {
            "model": override.get("model") or base["model"],
            "temperature": (
                override["temperature"]
                if override.get("temperature") is not None
                else base["temperature"]
            ),
            "max_tokens": (
                override["max_tokens"]
                if override.get("max_tokens") is not None
                else base["max_tokens"]
            ),
            "timeout_s": (
                override["timeout_s"]
                if override.get("timeout_s") is not None
                else base["timeout_s"]
            ),
            "context_window": (
                override["context_window"]
                if override.get("context_window") is not None
                else base.get("context_window")
            ),
            "top_k": (
                override["top_k"]
                if override.get("top_k") is not None
                else base.get("top_k")
            ),
            "reasoning_effort": (
                override["reasoning_effort"]
                if override.get("reasoning_effort") is not None
                else base.get("reasoning_effort")
            ),
            "model_profile_id": (
                override["model_profile_id"]
                if override.get("model_profile_id") is not None
                else base.get("model_profile_id")
            ),
            "model_snapshot": (
                override["model_snapshot"]
                if override.get("model_snapshot") is not None
                else base.get("model_snapshot")
            ),
            "prompt_version": prompt_versions.get(node_id) or base["prompt_version"],
        }
    return effective


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------


def _feedback_skipped(checks: object) -> bool:
    for check in checks or []:
        if not isinstance(check, dict):
            continue
        evidence = check.get("evidence")
        if isinstance(evidence, dict) and evidence.get("skipped"):
            return True
    return False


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
        "skipped": _feedback_skipped(row.checks),
        "critical_hit": bool(row.critical_hit),
        "source": row.source or "evaluator",
        "reviewer": row.reviewer or "",
        "criteria_version": row.criteria_version or "",
        "batch": row.batch or 1,
        "rescore_of": row.rescore_of,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _repetition_out(rep: EvalRunRepetition, feedbacks: list[EvalFeedback]) -> dict:
    judge_input = rep.judge_input or {}
    return {
        "id": rep.id,
        "run_id": rep.run_id,
        "repetition": rep.repetition,
        "session_id": rep.session_id or "",
        "verdict": rep.verdict or "",
        "critical_hit": bool(rep.critical_hit),
        "reply": rep.reply or "",
        # 运行时输入快照（judge_input），页面按对话渲染上下文 + 本轮输入
        "input": {
            "message": judge_input.get("message") or "",
            "history": judge_input.get("history") or [],
        },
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
                "agent_ms": rep.agent_ms or 0,
                "judge_ms": rep.judge_ms or 0,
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
            "judge_model": config.get("judge_model") or "",
            "judge_model_inherited": bool(config.get("judge_model_inherited")),
            "node_configs": config.get("node_configs") or {},
            "snapshot_id": config.get("snapshot_id"),
        },
        "criteria_version": run.criteria_version or "",
        "dataset_revision": run.dataset_revision or 0,
        "latest_batch": latest_batch,
        # 空 = 单次运行；有值 = 属于某次批量运行，列表里并进那一行
        "experiment_id": run.experiment_id,
        "progress": run.progress or {},
        "summary": _summarize(repetitions) if run.status == "done" else None,
        "error": (run.reason or "") if run.status == "failed" else None,
        "review": {
            "status": run.review_status or "",
            "note": run.review_note or "",
            "reviewer": run.reviewer or "",
            "reviewed_at": run.reviewed_at.isoformat() if run.reviewed_at else None,
        },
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
    """把轨迹里的 tool_call / tool_result 合成裁判可读的调用记录。

    结果按 step 挂回对应的调用：裁判要按工具返回核对回复里的订单号、金额、
    排队信息；只给参数等于让它凭空判断「有没有依据」。
    结果事件一定排在调用事件后面，所以先整体收一遍结果，再按顺序拼调用。
    """
    rows = [event for event in events or [] if isinstance(event, dict)]
    result_by_step: dict[int, dict] = {}
    for event in rows:
        if event.get("type") != "tool_result":
            continue
        payload = event.get("payload") or {}
        step = payload.get("step")
        if isinstance(step, int):
            result_by_step[step] = {
                "ok": payload.get("ok"),
                "error": payload.get("error"),
                "anomaly": payload.get("anomaly"),
                "data": payload.get("data"),
                "facts": payload.get("fact_details") or [],
                "citations": payload.get("citations"),
            }
    tool_events: list[dict] = []
    for event in rows:
        if event.get("type") != "tool_call":
            continue
        payload = event.get("payload") or {}
        tool = str(payload.get("tool") or "")
        if not tool:
            continue
        args = payload.get("args")
        act_count = payload.get("act_count")
        result = result_by_step.get(act_count) if isinstance(act_count, int) else None
        tool_events.append(
            {
                "tool": tool,
                "args": args if isinstance(args, dict) else {},
                "act_count": act_count,
                "citations": (result or {}).get("citations") or [],
                "result": result or {},
            }
        )
    return tool_events


def _intent_info_from_events(events: list) -> dict:
    """从运行轨迹的 think_decision 事件里取意图理解；没有就返回空。"""
    for event in reversed(events or []):
        if not isinstance(event, dict) or event.get("type") != "think_decision":
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict):
            payload = event
        intent = str(payload.get("intent") or "").strip()
        understanding = payload.get("understanding")
        if not intent and not isinstance(understanding, dict):
            continue
        capabilities = payload.get("capabilities_needed")
        if capabilities is None and isinstance(understanding, dict):
            capabilities = understanding.get("capabilities_needed")
        return {
            "intent": intent or str((understanding or {}).get("intent") or "").strip(),
            "capabilities_needed": capabilities or [],
            "understanding": understanding if isinstance(understanding, dict) else {},
        }
    return {}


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


def _safe_commit(db: Session) -> bool:
    """进度类提交：数据库忙时只丢掉这次进度，不把整条用例判成「错误」。

    判定结论本身在内存里，进度只是轮询展示；为了写一行 progress 把用例打挂，
    会把「数据库锁」混进通过率里，污染评测结论。
    """
    try:
        db.commit()
        return True
    except OperationalError:
        db.rollback()
        logger.warning("eval progress commit skipped: database busy", exc_info=True)
        return False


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
    prompt_bodies = options.get("prompt_bodies") or {}
    node_overrides = options.get("node_overrides") or {}
    retrieval_params = options.get("retrieval_params") or None
    index_version_id = options.get("index_version_id") or None
    try:
        if options.get("model"):
            set_model_override({"model": options["model"]})
        if options.get("temperature") is not None:
            llm_config.set_run_override({"temperature": options["temperature"]})
        if node_overrides:
            llm_config.set_node_overrides(node_overrides)
        if prompt_bodies:
            core_prompts.set_prompt_body_overrides(prompt_bodies)
        if prompt_versions:
            core_prompts.set_prompt_overrides(prompt_versions)
        if retrieval_params:
            rag_settings.set_retrieval_override(retrieval_params)
        if index_version_id:
            rag_settings.set_index_override(index_version_id)
        started = time.perf_counter()
        result = run_chat(db, session_id, message)
        agent_ms = round((time.perf_counter() - started) * 1000)
    finally:
        set_model_override(None)
        llm_config.clear_run_override()
        llm_config.clear_node_overrides()
        core_prompts.clear_prompt_body_overrides()
        core_prompts.clear_prompt_overrides()
        rag_settings.clear_retrieval_override()
        rag_settings.clear_index_override()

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
    intent_info = _intent_info_from_events(events)
    reply = str(result.get("reply") or "")
    blocked = bool(
        result.get("blocked")
        or (result.get("screening") or {}).get("action") == "block"
    )
    # 系统繁忙 / 安全节点模型调用失败属于基础设施失败，不能拿固定兜底话术去判「不通过」；
    # 直接记为「错误」，不计入通过率，重试时会重新跑这一题。
    safety_action = str(
        result.get("safety_action")
        or (result.get("safety") or {}).get("action")
        or (result.get("screening") or {}).get("action")
        or ""
    )
    if not blocked and (
        reply == core_prompts.SAFETY_ERROR_REPLY
        or safety_action == "error"
        or str(result.get("handoff_reason") or "")
        == core_prompts.REASON_SEMANTIC_UNAVAILABLE
    ):
        reason = "系统繁忙：模型调用失败，未正常进入业务节点"
        run.stage = "done"
        run.reply = reply
        run.progress = {
            "round": repetition,
            "evaluators_done": 0,
            "evaluators_total": len(snapshots),
            "phase": "done",
        }
        db.add(
            EvalRunRepetition(
                run_id=run.id,
                repetition=repetition,
                verdict="错误",
                error=reason,
                agent_ms=agent_ms,
                criteria_version=CRITERIA_VERSION,
            )
        )
        db.commit()
        return

    expected = dict(example.expected_output or {})
    # 用例级可选校验项：关键词 / 引用制度，交给规则裁判逐条判。
    expected["keywords"] = [str(item) for item in (example.keywords or [])]
    expected["cited_policies"] = [str(item) for item in (example.cited_policies or [])]
    few_shot = list(example.few_shot or [])
    ctx = {
        "reply": reply,
        "message": message,
        "history": [
            {"role": str(turn.get("role") or ""), "text": str(turn.get("text") or "")}
            for turn in history
            if isinstance(turn, dict)
        ],
        "expected": expected,
        "goal": str(example.goal or ""),
        "intent_info": intent_info,
        "few_shot": few_shot,
        "tool_events": tool_events,
        "nodes": nodes,
        "model_calls": model_calls,
        "events": events,
        "blocked": blocked,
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
    _safe_commit(db)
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
        _safe_commit(db)
    run.stage = "aggregate"
    run.progress = {
        "round": repetition,
        "evaluators_done": len(feedbacks),
        "evaluators_total": len(snapshots),
        "phase": "aggregate",
    }
    _safe_commit(db)
    composed = compose.compose_round(feedbacks)

    error = _error_comment(feedbacks) if composed["verdict"] == "错误" else ""
    if composed["verdict"] == "错误" and not error:
        # 合成阶段的错误来自配置本身（没有可判定项），把原因写清楚，别让页面显示空错误。
        assert_checks = [
            check
            for feedback in feedbacks
            for check in (feedback.get("checks") or [])
            if check.get("level") == "assert"
        ]
        if not assert_checks:
            error = "所选评估器没有 level=assert 的判据，无法合成结论"
        else:
            error = "本轮判定为错误"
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
            "few_shot": few_shot,
            "reply": reply,
            "tool_events": tool_events,
            "nodes": nodes,
            "model_calls": model_calls,
            "events": events,
            "intent_info": intent_info,
            "blocked": blocked,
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
    """后台任务：自建数据库会话，轮内串行；全局受并发闸门限制，状态 running → done | failed。"""
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with _RUN_GATE:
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
                    _safe_commit(db)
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
    _user: User = Depends(require_roles("supervisor")),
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

    snapshots, source = _resolve_evaluators(
        db, payload.evaluator_ids, str(example.dataset_id or "") if example is not None else None
    )
    node_configs, snapshot_id, repetitions = _resolve_run_node_configs(
        db, payload, cfg["model"]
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
    judge_cfg = get_judge_model(db)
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
            "judge_model": judge_cfg.get("effective_model") or "",
            "judge_model_inherited": bool(judge_cfg.get("inherited")),
            # 这次跑的是哪份配置：逐节点最终生效值 + 用了哪份快照。
            "node_configs": _effective_node_configs(db, node_configs, prompt_versions),
            "snapshot_id": snapshot_id,
        },
        dataset_revision=(dataset.revision or 1) if dataset else 1,
        criteria_version=CRITERIA_VERSION,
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
        "prompt_versions": requested_prompt,
        "node_overrides": node_overrides,
    }
    background.add_task(_execute_run, run.id, options, db.get_bind())
    return {"run_id": run.id, "status": "running"}


@router.get("/run-config")
def get_run_config(
    case_id: str | None = None,
    dataset_id: str | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """单次测试配置层的默认值：当前生效模型/温度/提示词版本 + 可选评估器 + 逐节点配置。

    传 case_id 或 dataset_id 都行：评估器默认勾选按它挂载的判定组走。
    """
    cfg = get_model_config(db)
    versions = _current_prompt_versions(db, {})
    # 默认勾选与 run-case 同口径：用例（或数据集）挂载的启用评估器并集；库空时用内置默认。
    example = db.get(EvalExample, case_id) if case_id else None
    case_dataset_id = (
        str(example.dataset_id or "") if example is not None else (dataset_id or None)
    )
    evaluator_ids: list[str] = []
    options: list[dict] = []
    rows = _library_evaluator_rows(db)
    if rows:
        evaluator_ids = [row.id for row in _default_evaluator_rows(db, case_dataset_id)]
        options = [
            {
                "id": row.id,
                "name": row.name or "",
                "type": row.type or "",
                "feedback_key": row.feedback_key or "",
                "dimension": row.dimension or "",
            }
            for row in rows
        ]
    else:
        defaults = _default_snapshots(db)
        evaluator_ids = [str(item.get("id")) for item in defaults]
        options = [
            {
                "id": str(item.get("id")),
                "name": str(item.get("name") or ""),
                "type": str(item.get("type") or ""),
                "feedback_key": str(item.get("feedback_key") or ""),
                "dimension": str(item.get("dimension") or ""),
            }
            for item in defaults
        ]
    source = "default"
    snapshot_items = [
        _snapshot_out(db, row, cfg["model"])
        for row in (
            db.query(LLMRunConfigSnapshot)
            .order_by(LLMRunConfigSnapshot.id.desc())
            .all()
        )
    ]
    nodes: list[dict] = []
    for node_id in llm_config.NODE_IDS:
        node_cfg = llm_config.get_node_config(db, node_id)
        prompts, current_prompt_version = _node_prompts(db, node_id)
        nodes.append(
            {
                "node_id": node_id,
                "name": NODE_NAMES[node_id],
                "model_options": _model_options(db, node_id, cfg, snapshot_items),
                "current": {
                    "model": node_cfg.get("model") or cfg["model"],
                    "temperature": node_cfg["temperature"],
                    "max_tokens": node_cfg["max_tokens"],
                    "timeout_s": node_cfg["timeout_s"],
                    "enabled": bool(node_cfg.get("enabled", True)),
                },
                "prompts": prompts,
                "current_prompt_version": current_prompt_version,
            }
        )
    return {
        "model": cfg["model"],
        "temperature": cfg["temperature"],
        "prompt_versions": versions,
        "repetitions": 1,
        "evaluator_ids": evaluator_ids,
        "evaluator_options": options,
        "evaluator_source": source,
        "nodes": nodes,
        "snapshots": snapshot_items,
    }


@router.get("/run-config/snapshots")
def list_run_config_snapshots(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """已有的运行配置快照，新的在前。"""
    cfg = get_model_config(db)
    rows = (
        db.query(LLMRunConfigSnapshot)
        .order_by(LLMRunConfigSnapshot.id.desc())
        .all()
    )
    return {"snapshots": [_snapshot_out(db, row, cfg["model"]) for row in rows]}


@router.post("/run-config/snapshots")
def create_run_config_snapshot(
    payload: RunConfigSnapshotIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """把 4 个节点的全部变量存成一份快照；快照只作评测预设，不改全局配置。"""
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="快照名称不能为空")
    if len(name) > 80:
        raise HTTPException(status_code=400, detail="快照名称不能超过 80 个字符")
    nodes = _validate_snapshot_nodes(payload.nodes)
    repetitions = payload.repetitions or 1
    row = LLMRunConfigSnapshot(
        name=name,
        # 表里没有 repetitions 列，和节点变量一起放 payload；读取时只取 NODE_IDS 键。
        payload={**nodes, "repetitions": repetitions},
        created_by=user.name or user.email or "",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    cfg = get_model_config(db)
    return {"snapshot": _snapshot_out(db, row, cfg["model"])}


@router.delete("/run-config/snapshots/{snapshot_id}")
def delete_run_config_snapshot(
    snapshot_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    row = db.get(LLMRunConfigSnapshot, snapshot_id)
    if row is None:
        raise HTTPException(status_code=404, detail="配置快照不存在")
    db.delete(row)
    db.commit()
    return {"deleted": 1}


@router.get("/runs/{run_id}")
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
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


@router.delete("/runs/{run_id}")
def delete_run(
    run_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """删除一次运行：连同它的全部轮次与反馈（含重判历史批次）一起删。"""
    run = db.get(EvalCaseRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    db.query(EvalFeedback).filter(
        EvalFeedback.run_id == run_id
    ).delete(synchronize_session=False)
    db.query(EvalRunRepetition).filter(
        EvalRunRepetition.run_id == run_id
    ).delete(synchronize_session=False)
    db.delete(run)
    db.commit()
    return {"deleted": run_id}


@router.post("/repetitions/{repetition_id}/rescore")
def rescore_repetition(
    repetition_id: int,
    payload: RescoreRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
                by_id[evaluator_id] = _snapshot_from_model(row, db)
        snapshots = [by_id[item] for item in requested if item in by_id]
        if not snapshots:
            raise HTTPException(status_code=400, detail="指定的评估器都不存在")
    else:
        snapshots = all_snapshots

    judge_input = rep.judge_input or {}
    # few-shot / goal / expected 用当前用例的：改完用例再重判，应该按新口径判，
    # 否则重判仍拿旧快照，怎么改都过不了。老运行没有用例时回落 judge_input。
    rescore_example = db.get(EvalExample, run.case_id) if run.case_id else None
    few_shot = list(rescore_example.few_shot or []) if rescore_example is not None else []
    if not few_shot:
        few_shot = list(judge_input.get("few_shot") or [])
    current_expected = dict(rescore_example.expected_output or {}) if rescore_example is not None else {}
    if current_expected:
        current_expected["keywords"] = [str(item) for item in (rescore_example.keywords or [])]
        current_expected["cited_policies"] = [str(item) for item in (rescore_example.cited_policies or [])]
    blocked = judge_input.get("blocked")
    if blocked is None:
        # 老运行的重判输入没有 blocked，回到筛查审计里确认这一轮是不是被词表拦下。
        blocked = (
            db.query(ScreeningEvent)
            .filter(
                ScreeningEvent.session_id == rep.session_id,
                ScreeningEvent.action == "blocked",
            )
            .first()
            is not None
        )
    ctx = {
        "reply": str(judge_input.get("reply") or rep.reply or ""),
        "message": str(judge_input.get("message") or ""),
        "history": judge_input.get("history") or [],
        "goal": str((rescore_example.goal if rescore_example is not None else judge_input.get("goal")) or ""),
        "expected": current_expected or (judge_input.get("expected") or {}),
        "few_shot": few_shot,
        "tool_events": judge_input.get("tool_events") or rep.tool_events or [],
        "nodes": judge_input.get("nodes") or rep.nodes or [],
        "model_calls": judge_input.get("model_calls") or rep.model_calls or [],
        "events": judge_input.get("events") or [],
        "intent_info": judge_input.get("intent_info") or {},
        "blocked": bool(blocked),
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


@router.post("/feedbacks/{feedback_id}/correct")
def correct_feedback(
    feedback_id: int,
    payload: CorrectRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """人工纠错：新增一条 human 反馈（新批次），并把这条判例攒进所属用例的参考示例。"""
    original = db.get(EvalFeedback, feedback_id)
    if original is None:
        raise HTTPException(status_code=404, detail="反馈不存在")
    value = payload.value.strip()
    if value not in CORRECT_VERDICTS:
        raise HTTPException(status_code=400, detail="纠正结论只能是 通过 / 不通过 / 不确定")
    explanation = payload.explanation.strip()
    if not explanation:
        raise HTTPException(status_code=400, detail="请写一句纠正理由")

    rep = db.get(EvalRunRepetition, original.repetition_id)
    run = db.get(EvalCaseRun, original.run_id)
    example = db.get(EvalExample, run.case_id) if run is not None else None

    # ① 纠正结论落一条 human 反馈：新批次、指回原条，历史不覆盖。
    new_batch = int(original.batch or 1) + 1
    row = EvalFeedback(
        repetition_id=original.repetition_id,
        run_id=original.run_id,
        feedback_key=original.feedback_key,
        evaluator_id=original.evaluator_id,
        dimension=original.dimension,
        value=value,
        comment=explanation,
        checks=[],
        critical_hit=False,
        source="human",
        reviewer=(user.name or user.email or ""),
        criteria_version=original.criteria_version,
        batch=new_batch,
        rescore_of=original.id,
    )
    db.add(row)

    # ② 自动攒进所属用例的参考示例，后续判分会照它校准。
    judge_input = (rep.judge_input or {}) if rep is not None else {}
    input_text = str(judge_input.get("message") or "").strip()
    if not input_text and example is not None:
        input_text = str((example.input_payload or {}).get("message") or "").strip()
    output_text = str(judge_input.get("reply") or "").strip()
    if not output_text and rep is not None:
        output_text = str(rep.reply or "").strip()
    if example is not None:
        example.few_shot = list(example.few_shot or []) + [
            {
                "input": input_text,
                "output": output_text,
                "verdict": CORRECT_VERDICTS[value],
                "reason": explanation,
            }
        ]
    # 顺手推进轮次的批次游标，避免下次重判复用同一批次号。
    if rep is not None:
        rep.latest_feedback_batch = max(int(rep.latest_feedback_batch or 1), new_batch)

    db.commit()
    db.refresh(row)
    return {
        "feedback": _feedback_out(row),
        "few_shot_count": len(example.few_shot or []) if example is not None else 0,
    }


@router.get("/runs")
def list_recent_runs(
    limit: int = 50,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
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
