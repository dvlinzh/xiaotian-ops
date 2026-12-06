"""发布管理：候选配置打包、A/B 回归、门禁、发布与自动回退。

发布管理是配置上线的唯一入口：其他页面只保存草稿，这里冻结候选包、
跑 A（线上）对 B（候选）的回归，过门禁后才允许发布。
"""

from __future__ import annotations

import json
import re
import threading
import traceback
from datetime import datetime, timedelta

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, sessionmaker

from ..agent.core import llm_config, prompts as core_prompts
from ..db import engine
from ..models import (
    ChatSession,
    EvalCaseRun,
    EvalDataset,
    EvalEvaluator,
    EvalExample,
    LLMNodeConfig,
    LLMNodeConfigDraft,
    LLMNodeConfigEvent,
    LLMNodePrompt,
    LLMNodePromptDraft,
    RagChunk,
    RagChunkVersion,
    RagIndexVersion,
    RagJob,
    RagRetrievalVersion,
    ReleaseGate,
    ReleasePublication,
    ReleaseRun,
    ReleaseSnapshot,
    User,
    utcnow,
)
from ..rag import index as rag_index
from ..rag import settings as rag_settings
from . import releases as release_snapshots
from .settings import get_model_config, get_setting, set_setting

# ---------------------------------------------------------------------------
# 门禁
# ---------------------------------------------------------------------------

DEFAULT_GATE = {
    # 百分比字段，前端直接展示；后端换算成 0–1 比较。
    "completion_rate": 100.0,
    "max_errors": 0,
    "max_red_lines": 0,
    "overall_pass_rate": 90.0,
    "standard_not_worse": True,
    "regression_not_worse": True,
    "adversarial_not_worse": True,
    "max_key_regressions": 0,
    "max_latency_ratio": 120.0,
    "max_unsure_rate": 5.0,
}

GATE_FIELDS = tuple(DEFAULT_GATE)


def get_gate(db: Session) -> dict:
    row = db.get(ReleaseGate, 1)
    if row is None:
        row = ReleaseGate(id=1, config=dict(DEFAULT_GATE))
        db.add(row)
        db.commit()
        db.refresh(row)
    return {**DEFAULT_GATE, **(row.config or {})}


def save_gate(db: Session, payload: dict, user: User | None = None) -> dict:
    values = dict(get_gate(db))
    for key in GATE_FIELDS:
        if key not in payload:
            continue
        raw = payload[key]
        if isinstance(DEFAULT_GATE[key], bool):
            values[key] = bool(raw)
        elif isinstance(DEFAULT_GATE[key], int):
            values[key] = int(raw)
        else:
            values[key] = float(raw)
    if values["completion_rate"] < 0 or values["completion_rate"] > 100:
        raise ValueError("完成率门槛要在 0–100 之间")
    if values["overall_pass_rate"] < 0 or values["overall_pass_rate"] > 100:
        raise ValueError("整体通过率门槛要在 0–100 之间")
    if values["max_latency_ratio"] < 100:
        raise ValueError("时延上限不能低于线上的 100%")
    row = db.get(ReleaseGate, 1)
    if row is None:
        row = ReleaseGate(id=1)
        db.add(row)
    row.config = values
    row.updated_by = getattr(user, "name", "") or ""
    row.updated_at = utcnow()
    db.commit()
    return values


# ---------------------------------------------------------------------------
# 候选块
# ---------------------------------------------------------------------------

NODE_NAMES = {"safety": "安全", "route": "分流", "think": "思考", "respond": "回复"}


def _next_prompt_version(db: Session, node_id: str, base: str) -> str:
    """草稿发布时生成一个新版本号，避免覆盖它基于的线上版本。"""
    base = (base or "").strip()
    match = re.match(r"^(.*?)-v(\d+)$", base)
    prefix = match.group(1) if match else (base or node_id)
    number = int(match.group(2)) + 1 if match else 2
    while True:
        candidate = f"{prefix}-v{number}"[:50]
        exists = (
            db.query(LLMNodePrompt.id)
            .filter(
                LLMNodePrompt.node_id == node_id,
                LLMNodePrompt.version == candidate,
            )
            .first()
        )
        if exists is None:
            return candidate
        number += 1


def _prompt_versions(db: Session, node_id: str) -> list[dict]:
    rows = (
        db.query(LLMNodePrompt)
        .filter(LLMNodePrompt.node_id == node_id)
        .order_by(LLMNodePrompt.published_at.desc(), LLMNodePrompt.id.desc())
        .limit(12)
        .all()
    )
    return [
        {
            "id": row.id,
            "version": row.version,
            "body": row.body,
            "is_current": bool(row.is_current),
            "status": row.status or "",
            "published_at": row.published_at.isoformat() if row.published_at else None,
            "published_by": row.published_by or "",
        }
        for row in rows
    ]


def _blocks(db: Session) -> dict:
    prompts = []
    for node_id in core_prompts.CODE_PROMPTS:
        body, version = core_prompts.get_system_prompt(db, node_id)
        draft = (
            db.query(LLMNodePromptDraft)
            .filter(LLMNodePromptDraft.node_id == node_id)
            .order_by(LLMNodePromptDraft.updated_at.desc())
            .first()
        )
        prompts.append(
            {
                "node_id": node_id,
                "name": NODE_NAMES.get(node_id, node_id),
                "online": {"version": version, "body": body},
                "draft": {
                    "version": _next_prompt_version(
                        db, node_id, (draft.base_version if draft else version) or version
                    ),
                    "body": draft.body if draft else "",
                    "updated_at": draft.updated_at.isoformat()
                    if draft and draft.updated_at
                    else None,
                    "updated_by": draft.updated_by if draft else "",
                }
                if draft
                else None,
                "versions": _prompt_versions(db, node_id),
            }
        )

    retrieval = rag_settings.list_retrieval_versions(db)
    chunk = rag_settings.list_chunk_versions(db)
    indexes = rag_settings.list_index_versions(db)

    nodes = []
    global_model = get_model_config(db)
    for item in llm_config.list_node_configs(db):
        node_id = item["node_id"]
        draft = (
            db.query(LLMNodeConfigDraft)
            .filter(LLMNodeConfigDraft.node_id == node_id)
            .order_by(LLMNodeConfigDraft.updated_at.desc())
            .first()
        )
        nodes.append(
            {
                **item,
                "name": NODE_NAMES.get(node_id, node_id),
                "draft": dict(draft.values or {}) if draft else None,
                "draft_updated_at": draft.updated_at.isoformat()
                if draft and draft.updated_at
                else None,
            }
        )

    settings_values = {
        key: get_setting(db, key) or ""
        for key in release_snapshots.SNAPSHOT_SETTING_KEYS
    }
    return {
        "prompts": {"nodes": prompts},
        "retrieval": retrieval,
        "chunk": {**chunk, "index_versions": indexes},
        "model": {
            "global": {
                "provider": global_model.get("provider") or "",
                "base_url": global_model.get("base_url") or "",
                "model": global_model.get("model") or "",
                "temperature": global_model.get("temperature"),
                "context_window": global_model.get("context_window"),
                "reasoning_effort": global_model.get("reasoning_effort") or "",
            },
            "nodes": nodes,
        },
        "global": {"values": settings_values},
    }


def _datasets(db: Session) -> list[dict]:
    rows = (
        db.query(EvalDataset)
        .filter(EvalDataset.deleted_at.is_(None))
        .order_by(EvalDataset.created_at, EvalDataset.id)
        .all()
    )
    counts = dict(
        db.query(EvalExample.dataset_id, func.count(EvalExample.id))
        .group_by(EvalExample.dataset_id)
        .all()
    )
    return [
        {
            "id": row.id,
            "name": row.name,
            "description": row.description or "",
            "example_count": int(counts.get(row.id, 0)),
        }
        for row in rows
    ]


def _evaluators(db: Session) -> list[dict]:
    rows = (
        db.query(EvalEvaluator)
        .filter(EvalEvaluator.enabled.is_(True))
        .order_by(EvalEvaluator.name, EvalEvaluator.id)
        .all()
    )
    return [
        {
            "id": row.id,
            "name": row.name,
            "key": row.key,
            "level": row.level or "assert",
            "critical": bool(row.critical),
        }
        for row in rows
    ]


def _case_ids_for_dataset(db: Session, dataset_id: str) -> list[str]:
    from ..models import EvalExample

    rows = (
        db.query(EvalExample.id)
        .filter(EvalExample.dataset_id == dataset_id)
        .order_by(EvalExample.id.asc())
        .all()
    )
    return [row[0] for row in rows]


# 标记集：题上的标记跨评测集聚合，普通回归可以直接按标记选范围。
TAG_LABELS = {"standard": "标准集", "regression": "回归集", "adversarial": "对抗集"}
_TAG_COLUMNS = {
    "standard": EvalExample.is_standard,
    "regression": EvalExample.is_regression,
    "adversarial": EvalExample.is_adversarial,
}


def _case_ids_for_tags(db: Session, tag_keys: list[str]) -> list[str]:
    """标记集：跨评测集取所有打了这些标记的题。"""
    filters = [
        _TAG_COLUMNS[key].is_(True) for key in tag_keys if key in _TAG_COLUMNS
    ]
    if not filters:
        return []
    rows = (
        db.query(EvalExample.id)
        .filter(or_(*filters))
        .order_by(EvalExample.id.asc())
        .all()
    )
    return [row[0] for row in rows]


def _datasets_for_cases(db: Session, case_ids: list[str]) -> list[str]:
    """这次选题真正覆盖到的评测集，按 id 顺序去重。"""
    if not case_ids:
        return []
    rows = (
        db.query(EvalExample.dataset_id)
        .filter(EvalExample.id.in_(case_ids))
        .distinct()
        .all()
    )
    return [row[0] for row in rows]


def _release_case_rows(db: Session) -> tuple[list[dict], dict[str, int]]:
    """发布回归固定跑三个标记集的并集，不跟某一个场景集绑死。"""
    rows = (
        db.query(EvalExample.id, EvalExample.dataset_id)
        .filter(
            or_(
                EvalExample.is_standard.is_(True),
                EvalExample.is_regression.is_(True),
                EvalExample.is_adversarial.is_(True),
            )
        )
        .order_by(EvalExample.id.asc())
        .all()
    )
    ids = [row[0] for row in rows]
    counts: dict[str, int] = {}
    for key, column in (
        ("standard", EvalExample.is_standard),
        ("regression", EvalExample.is_regression),
        ("adversarial", EvalExample.is_adversarial),
    ):
        counts[key] = (
            db.query(func.count(EvalExample.id))
            .filter(column.is_(True))
            .scalar()
            or 0
        )
    counts["total"] = len(ids)
    return [{"id": row[0], "dataset_id": row[1]} for row in rows], counts


def _release_scope_out(db: Session) -> dict[str, int]:
    _rows, counts = _release_case_rows(db)
    return counts


def _latest_active_snapshot(db: Session) -> ReleaseSnapshot | None:
    return (
        db.query(ReleaseSnapshot)
        .filter(ReleaseSnapshot.status == "active")
        .order_by(ReleaseSnapshot.created_at.desc(), ReleaseSnapshot.id.desc())
        .first()
    )


def _latest_gate_result(db: Session) -> dict | None:
    run = (
        db.query(ReleaseRun)
        .filter(ReleaseRun.gate_result.isnot(None))
        .order_by(ReleaseRun.created_at.desc(), ReleaseRun.id.desc())
        .first()
    )
    if run is None or not run.gate_result:
        return None
    return {
        "run_id": run.id,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "gate_result": run.gate_result,
        "bundle_hash": run.bundle_hash,
        "mode": run.mode,
    }


def overview(db: Session, user: User | None = None) -> dict:
    current = release_snapshots.current_content(db)
    active = _latest_active_snapshot(db)
    blocks = _blocks(db)
    runs = [_run_out(db, run, brief=True) for run in _recent_runs(db, 5)]
    active_run = (
        db.query(ReleaseRun)
        .filter(ReleaseRun.status.in_(("queued", "indexing", "running", "cancelling")))
        .order_by(ReleaseRun.created_at.desc(), ReleaseRun.id.desc())
        .first()
    )
    return {
        "baseline": {
            "version": active.version if active else "未发布",
            "snapshot_id": active.id if active else None,
            "name": active.name if active else "当前线上配置",
            "created_at": active.created_at.isoformat() if active else None,
            "created_by": active.created_by_name if active else "",
            "gate_result": (active.gate_result if active else None) or {},
            "bundle_hash": active.bundle_hash if active else release_snapshots.bundle_hash(current),
            "content": (active.content if active else current),
        },
        "last_score": _latest_gate_result(db),
        "current": current,
        "blocks": blocks,
        "datasets": _datasets(db),
        "release_scope": _release_scope_out(db),
        "evaluators": _evaluators(db),
        "gate": get_gate(db),
        "runs": runs,
        "active_run": _run_out(db, active_run, brief=True) if active_run else None,
        "latest_run": runs[0] if runs else None,
        "can_edit": _has_release_edit(user),
    }


def _has_release_edit(user: User | None) -> bool:
    if user is None:
        return False
    if user.role == "developer":
        return True
    from ..security import permissions_of

    return permissions_of(user).get("release") == "edit"


# ---------------------------------------------------------------------------
# 候选包
# ---------------------------------------------------------------------------


def _percent(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_bundle(db: Session, raw: dict | None) -> dict:
    """把前端选的四块配置收成完整候选包；缺的块沿用当前线上值。"""
    current = release_snapshots.current_content(db)
    raw = raw or {}

    app_settings = raw.get("app_settings")
    if not isinstance(app_settings, dict):
        app_settings = current["app_settings"]
    app_settings = {
        key: str(value)
        for key, value in app_settings.items()
        if key in release_snapshots.SNAPSHOT_SETTING_KEYS and value is not None
    }

    nodes: dict[str, dict] = {}
    raw_nodes = raw.get("llm_nodes")
    if not isinstance(raw_nodes, dict):
        nodes = dict(current["llm_nodes"])
    else:
        for node_id in llm_config.NODE_IDS:
            values = raw_nodes.get(node_id)
            if not isinstance(values, dict):
                if node_id in current["llm_nodes"]:
                    nodes[node_id] = current["llm_nodes"][node_id]
                continue
            cleaned = {
                field: values.get(field)
                for field in release_snapshots.NODE_FIELDS
                if field in values
            }
            if cleaned:
                nodes[node_id] = cleaned

    prompts: dict[str, dict] = {}
    raw_prompts = raw.get("prompts") or {}
    for node_id in core_prompts.CODE_PROMPTS:
        item = raw_prompts.get(node_id)
        if isinstance(item, dict) and str(item.get("body") or "").strip():
            prompts[node_id] = {
                "version": str(item.get("version") or "").strip()
                or f"{node_id}-candidate",
                "body": str(item["body"]),
            }
        else:
            prompts[node_id] = current["prompts"][node_id]

    retrieval_raw = raw.get("retrieval") or {}
    retrieval = current["retrieval"]
    version_id = retrieval_raw.get("version_id")
    if version_id:
        try:
            params = rag_settings.retrieval_params_of(db, int(version_id))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"检索版本不可用：{exc}") from exc
        row = db.get(RagRetrievalVersion, int(version_id))
        retrieval = {
            "version_id": int(version_id),
            "label": row.label if row else "",
            "params": params,
        }
    elif isinstance(retrieval_raw.get("params"), dict):
        retrieval = {
            "version_id": None,
            "label": "候选参数",
            "params": {
                field: retrieval_raw["params"].get(field)
                for field in rag_settings.RETRIEVAL_FIELDS
            },
        }

    chunk_raw = raw.get("chunk") or {}
    chunk = dict(current["chunk"])
    chunk_version_id = chunk_raw.get("version_id")
    if chunk_version_id:
        row = db.get(RagChunkVersion, int(chunk_version_id))
        if row is None:
            raise ValueError("切片版本不存在")
        chunk = {
            "version_id": int(chunk_version_id),
            "label": row.note or f"切片 v{row.id}",
            "params": dict(row.params or {}),
            "index_version_id": chunk_raw.get("index_version_id"),
            "index_label": "",
        }
    index_id = chunk_raw.get("index_version_id")
    if index_id:
        index_row = db.get(RagIndexVersion, int(index_id))
        if index_row is None:
            raise ValueError("索引版本不存在")
        chunk["index_version_id"] = int(index_id)
        chunk["index_label"] = index_row.label or f"索引 v{index_row.id}"
        chunk["params"] = dict(index_row.params or chunk.get("params") or {})

    return {
        "app_settings": app_settings,
        "llm_nodes": nodes,
        "prompts": prompts,
        "retrieval": retrieval,
        "chunk": chunk,
        # 工具说明/启停、技能正文也会影响线上行为，回归开始时一并冻结；
        # 页面暂不提供选择，直接取当前线上值。
        "tools": dict(current.get("tools") or {}),
        "skills": dict(current.get("skills") or {}),
    }


def bundle_diff(baseline: dict, candidate: dict) -> list[dict]:
    """候选相对线上改了哪些配置，给页面「变更差异」用。"""
    changes: list[dict] = []

    def add(group: str, label: str, before, after):
        if before == after:
            return
        changes.append(
            {
                "group": group,
                "label": label,
                "before": before if before not in (None, "") else "默认",
                "after": after if after not in (None, "") else "默认",
            }
        )

    b_settings = baseline.get("app_settings") or {}
    c_settings = candidate.get("app_settings") or {}
    for key in release_snapshots.SNAPSHOT_SETTING_KEYS:
        add("global", key, b_settings.get(key), c_settings.get(key))

    b_nodes = baseline.get("llm_nodes") or {}
    c_nodes = candidate.get("llm_nodes") or {}
    for node_id in llm_config.NODE_IDS:
        before = b_nodes.get(node_id) or {}
        after = c_nodes.get(node_id) or {}
        for field in release_snapshots.NODE_FIELDS:
            add(
                "model",
                f"{NODE_NAMES.get(node_id, node_id)} · {field}",
                before.get(field),
                after.get(field),
            )

    b_prompts = baseline.get("prompts") or {}
    c_prompts = candidate.get("prompts") or {}
    for node_id in core_prompts.CODE_PROMPTS:
        add(
            "prompts",
            f"{NODE_NAMES.get(node_id, node_id)}提示词",
            (b_prompts.get(node_id) or {}).get("version"),
            (c_prompts.get(node_id) or {}).get("version"),
        )

    add(
        "retrieval",
        "检索参数版本",
        (baseline.get("retrieval") or {}).get("label")
        or (baseline.get("retrieval") or {}).get("version_id"),
        (candidate.get("retrieval") or {}).get("label")
        or (candidate.get("retrieval") or {}).get("version_id"),
    )
    add(
        "chunk",
        "切片方案版本",
        (baseline.get("chunk") or {}).get("label")
        or (baseline.get("chunk") or {}).get("version_id"),
        (candidate.get("chunk") or {}).get("label")
        or (candidate.get("chunk") or {}).get("version_id"),
    )
    add(
        "chunk",
        "索引版本",
        (baseline.get("chunk") or {}).get("index_label")
        or (baseline.get("chunk") or {}).get("index_version_id"),
        (candidate.get("chunk") or {}).get("index_label")
        or (candidate.get("chunk") or {}).get("index_version_id"),
    )
    return changes


# ---------------------------------------------------------------------------
# 索引准备
# ---------------------------------------------------------------------------


def _index_has_chunks(db: Session, version_id: int) -> bool:
    return (
        db.query(RagChunk)
        .filter(RagChunk.index_version_id == version_id)
        .count()
        > 0
    )


def _prepare_index(db: Session, bundle: dict, user: User) -> tuple[int, int | None]:
    """确保候选包有可跑的索引；需要新建时返回后台任务 id。"""
    chunk = bundle.get("chunk") or {}
    params = dict(chunk.get("params") or {})
    current_params = rag_settings.chunk_values(db)
    explicit = chunk.get("index_version_id")
    if explicit and _index_has_chunks(db, int(explicit)):
        return int(explicit), None
    if params == current_params and not explicit:
        return rag_settings.active_index_id(db), None

    version = rag_settings.create_index_version(
        db,
        chunk_version_id=chunk.get("version_id"),
        params=params,
        label="发布回归候选索引",
        note="发布回归自动创建",
        created_by=user.name or "",
    )
    cfg = dict(rag_settings.DEFAULTS)
    cfg.update(params)
    job = rag_index.create_job(
        db,
        kind="rebuild",
        cfg=cfg,
        user_id=user.id,
        index_version_id=version["id"],
        publish_on_success=False,
    )
    rag_index.start_job(job.id, bind=db.get_bind())
    return version["id"], job.id


# ---------------------------------------------------------------------------
# 回归运行
# ---------------------------------------------------------------------------


def _experiment_payload(
    bundle: dict,
    *,
    name: str,
    dataset_id: str,
    case_ids: list[str],
    evaluator_ids: list[str],
    repetitions: int,
):
    from ..api.eval_cases import EvalNodeVarsIn
    from ..api.eval_experiments import ExperimentCreate

    app_settings = bundle.get("app_settings") or {}
    prompts = bundle.get("prompts") or {}
    nodes = bundle.get("llm_nodes") or {}
    node_configs = {}
    for node_id in llm_config.NODE_IDS:
        values = nodes.get(node_id) or {}
        prompt = prompts.get(node_id) or {}
        node_configs[node_id] = EvalNodeVarsIn(
            model=values.get("model"),
            model_profile_id=values.get("model_profile_id"),
            model_snapshot=values.get("model_snapshot"),
            temperature=values.get("temperature"),
            max_tokens=values.get("max_tokens"),
            timeout_s=values.get("timeout_s"),
            context_window=values.get("context_window"),
            reasoning_effort=values.get("reasoning_effort"),
            prompt_version=prompt.get("version"),
            prompt_body=prompt.get("body"),
        )
    return ExperimentCreate(
        name=name[:120],
        dataset_id=dataset_id,
        case_ids=case_ids,
        repetitions=repetitions,
        evaluator_ids=evaluator_ids,
        node_configs=node_configs,
        prompt_versions={
            node_id: (prompts.get(node_id) or {}).get("version") or ""
            for node_id in llm_config.NODE_IDS
        },
        prompt_bodies={
            node_id: (prompts.get(node_id) or {}).get("body") or ""
            for node_id in llm_config.NODE_IDS
        },
        model=(app_settings.get("llm_model") or "").strip(),
        temperature=_percent(app_settings.get("llm_temperature")),
        retrieval_params=(bundle.get("retrieval") or {}).get("params"),
        retrieval_version_id=(bundle.get("retrieval") or {}).get("version_id"),
        index_version_id=(bundle.get("chunk") or {}).get("index_version_id"),
    )


def _start_experiments(db: Session, run: ReleaseRun) -> None:
    if run.cancel_requested:
        return
    from ..api.eval_experiments import _create_experiment, _enqueue_experiments

    user = db.get(User, run.created_by_id) if run.created_by_id else None
    if user is None:
        raise ValueError("找不到发起人账号，不能启动回归")
    group = f"release-{run.id}"
    label = "发布回归" if (run.run_type or "release") == "release" else "普通回归"
    a_experiment = None
    if run.mode == "ab":
        a_experiment = _create_experiment(
            db,
            _experiment_payload(
                run.baseline_bundle or {},
                name=f"{label} #{run.id} · A 线上",
                dataset_id=run.dataset_id,
                case_ids=list(run.case_ids or []),
                evaluator_ids=list(run.evaluator_ids or []),
                repetitions=run.repetitions or 1,
            ),
            user,
            name=f"{label} #{run.id} · A 线上",
            note=f"{label} #{run.id}",
            ab_group=group,
            ab_node="release",
            ab_batch_no=1,
            max_cases=200,
        )
    b_experiment = _create_experiment(
        db,
        _experiment_payload(
            run.bundle or {},
            name=f"{label} #{run.id} · B 候选",
            dataset_id=run.dataset_id,
            case_ids=list(run.case_ids or []),
            evaluator_ids=list(run.evaluator_ids or []),
            repetitions=run.repetitions or 1,
        ),
        user,
        name=f"{label} #{run.id} · B 候选",
        note=f"{label} #{run.id}",
        ab_group=group,
        ab_node="release",
        ab_batch_no=1,
        baseline_experiment_id=a_experiment.id if a_experiment else None,
        max_cases=200,
    )
    run.a_experiment_id = a_experiment.id if a_experiment else None
    run.b_experiment_id = b_experiment.id
    run.status = "queued"
    run.stage = "queued"
    db.commit()
    ids = [item.id for item in (a_experiment, b_experiment) if item is not None]
    _enqueue_experiments(ids, db.get_bind())


def create_run(
    db: Session,
    *,
    payload: dict,
    user: User,
) -> ReleaseRun:
    run_type = str(payload.get("run_type") or "release")
    if run_type not in {"release", "normal"}:
        raise ValueError("回归类型只能是 release 或 normal")
    mode = str(payload.get("mode") or "ab")
    if mode not in {"ab", "candidate"}:
        raise ValueError("对比方式只能是 ab 或 candidate")
    if run_type == "release" and mode != "ab":
        raise ValueError("发布回归必须做 A/B 对比")
    if run_type == "release":
        # 发布回归固定跑标准集 + 回归集 + 对抗集，不能只挑一个场景集。
        scope_rows, scope_counts = _release_case_rows(db)
        if not scope_rows:
            raise ValueError("发布回归还没有题：请先标记标准/回归/对抗集")
        missing = [
            label
            for key, label in (
                ("standard", "标准集"),
                ("regression", "回归集"),
                ("adversarial", "对抗集"),
            )
            if int(scope_counts.get(key) or 0) == 0
        ]
        if missing:
            raise ValueError(f"发布回归范围不完整：{'、'.join(missing)}还没有题")
        case_ids = [row["id"] for row in scope_rows]
        dataset_ids = list(dict.fromkeys(row["dataset_id"] for row in scope_rows))
        dataset_id = dataset_ids[0]
        tag_keys = list(TAG_LABELS)
        scope_labels: list[str] = []
    else:
        tag_keys = list(
            dict.fromkeys(
                str(item).strip()
                for item in (payload.get("tag_keys") or [])
                if str(item).strip()
            )
        )
        unknown = [item for item in tag_keys if item not in TAG_LABELS]
        if unknown:
            raise ValueError("标记集只能是标准集 / 回归集 / 对抗集")
        picked_dataset_ids = list(
            dict.fromkeys(
                str(item).strip()
                for item in (payload.get("dataset_ids") or [])
                if str(item).strip()
            )
        )
        if not picked_dataset_ids:
            fallback = str(payload.get("dataset_id") or "").strip()
            picked_dataset_ids = [fallback] if fallback else []
        if not picked_dataset_ids and not tag_keys:
            raise ValueError("请选择评测集或标记集")
        if len(picked_dataset_ids) + len(tag_keys) > 4:
            raise ValueError("普通回归最多选 4 个范围（评测集 + 标记集）")
        for key in tag_keys:
            if not _case_ids_for_tags(db, [key]):
                raise ValueError(f"{TAG_LABELS[key]}还没有标记的题")
        case_ids = [str(item) for item in (payload.get("case_ids") or []) if item]
        if not case_ids:
            case_ids = list(
                dict.fromkeys(
                    [
                        case_id
                        for selected_id in picked_dataset_ids
                        for case_id in _case_ids_for_dataset(db, selected_id)
                    ]
                    + _case_ids_for_tags(db, tag_keys)
                )
            )
        if not case_ids:
            raise ValueError("选中的范围还没有用例")
        if len(case_ids) > 200:
            raise ValueError("普通回归一次最多跑 200 道题，请少选几个范围")
        # 选题可能横跨多个集（标记集尤其如此），dataset_ids 记真正覆盖到的集。
        dataset_ids = list(
            dict.fromkeys(
                [*picked_dataset_ids, *_datasets_for_cases(db, case_ids)]
            )
        )
        dataset_id = dataset_ids[0]
        picked_names = (
            {
                row.id: row.name
                for row in db.query(EvalDataset)
                .filter(EvalDataset.id.in_(picked_dataset_ids))
                .all()
            }
            if picked_dataset_ids
            else {}
        )
        scope_labels = list(
            dict.fromkeys(
                [TAG_LABELS[key] for key in tag_keys]
                + [picked_names.get(item, item) for item in picked_dataset_ids]
            )
        )
    evaluator_ids = [str(item) for item in (payload.get("evaluator_ids") or []) if item]
    repetitions = max(1, min(10, int(payload.get("repetitions") or 1)))

    baseline_bundle = release_snapshots.current_content(db)
    candidate = normalize_bundle(db, payload.get("bundle") or {})
    if mode == "ab":
        baseline_bundle = normalize_bundle(db, payload.get("baseline") or baseline_bundle)

    index_version_id, index_job_id = _prepare_index(db, candidate, user)
    candidate["chunk"]["index_version_id"] = index_version_id
    if mode == "ab":
        base_index, base_job = _prepare_index(db, baseline_bundle, user)
        baseline_bundle["chunk"]["index_version_id"] = base_index
        if base_job:
            # 基线索引理论上就是线上索引；真缺时也等它建完。
            index_job_id = index_job_id or base_job

    run = ReleaseRun(
        status="indexing" if index_job_id else "queued",
        stage="indexing" if index_job_id else "queued",
        mode=mode,
        run_type=run_type,
        bundle=candidate,
        baseline_bundle=baseline_bundle,
        bundle_hash=release_snapshots.bundle_hash(candidate),
        dataset_id=dataset_id,
        dataset_ids=dataset_ids,
        case_ids=case_ids,
        # 普通回归按标记集选范围时记下标记；发布回归固定三集也如实记录。
        tag_keys=tag_keys,
        scope_labels=scope_labels,
        evaluator_ids=evaluator_ids,
        repetitions=repetitions,
        gate_config=get_gate(db),
        created_by_id=user.id,
        created_by=user.name or "",
        index_job_id=index_job_id,
        index_version_id=index_version_id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    if index_job_id is None:
        _start_experiments(db, run)
        db.refresh(run)
    return run


def _recent_runs(db: Session, limit: int = 10) -> list[ReleaseRun]:
    return (
        db.query(ReleaseRun)
        .order_by(ReleaseRun.created_at.desc(), ReleaseRun.id.desc())
        .limit(limit)
        .all()
    )


def _run_out(db: Session, run: ReleaseRun, *, brief: bool = False) -> dict:
    from ..api.eval_experiments import _experiment_out, _load_members

    # 候选索引建完后再启动 A/B；页面轮询到这里时顺手推进。
    if run.status == "indexing" and run.index_job_id and not run.cancel_requested:
        job = db.get(RagJob, run.index_job_id)
        if job is not None and job.status == "succeeded":
            try:
                _start_experiments(db, run)
                db.refresh(run)
            except Exception as exc:  # noqa: BLE001
                run.status = "failed"
                run.stage = "failed"
                run.error = str(exc)[:800]
                run.finished_at = utcnow()
                db.commit()
        elif job is not None and job.status == "failed":
            run.status = "failed"
            run.stage = "failed"
            run.error = f"候选索引构建失败：{job.error}"[:800]
            run.finished_at = utcnow()
            db.commit()

    a_experiment = None
    # 真正取实验用显式查询，避免循环导入。
    from ..models import EvalExperiment

    a_experiment = (
        db.get(EvalExperiment, run.a_experiment_id) if run.a_experiment_id else None
    )
    b_experiment = (
        db.get(EvalExperiment, run.b_experiment_id) if run.b_experiment_id else None
    )
    a_out = (
        _experiment_out(db, a_experiment, _load_members(db, a_experiment.id))
        if a_experiment
        else None
    )
    b_out = (
        _experiment_out(db, b_experiment, _load_members(db, b_experiment.id))
        if b_experiment
        else None
    )
    run_type = run.run_type or ("release" if run.mode == "ab" else "normal")

    result = None
    gate_result = run.gate_result or {}
    if run.status != "cancelled" and run.mode == "ab" and a_out and b_out:
        if a_out["status"] == "done" and b_out["status"] == "done":
            from ..api.eval_experiments import compare_experiments

            result = compare_experiments(
                experiment_id=b_experiment.id,
                baseline=a_experiment.id,
                db=db,
                _user=None,  # 内部调用不走角色校验
            )
            if run_type == "release":
                gate_result = evaluate_gate(
                    a_out, b_out, result, run.gate_config or DEFAULT_GATE
                )
            else:
                gate_result = {
                    "passed": None,
                    "publishable": False,
                    "note": "普通回归不参与发布门禁",
                }
            run.status = "done"
            run.stage = "done"
            run.gate_result = gate_result
            run.finished_at = run.finished_at or utcnow()
            db.commit()
        elif "failed" in {a_out["status"], b_out["status"]}:
            run.status = "failed"
            run.stage = "failed"
            run.error = (
                a_out.get("progress", {}).get("error")
                or b_out.get("progress", {}).get("error")
                or "回归运行失败"
            )
            run.finished_at = run.finished_at or utcnow()
            db.commit()
        elif "running" in {a_out["status"], b_out["status"]}:
            run.status = "running"
            run.stage = "running"
    elif run.status != "cancelled" and run.mode == "candidate" and b_out:
        if b_out["status"] == "done":
            gate_result = evaluate_gate(
                None, b_out, None, run.gate_config or DEFAULT_GATE
            )
            gate_result["publishable"] = False
            gate_result["note"] = "只跑候选，结果不用于发布"
            run.status = "done"
            run.stage = "done"
            run.gate_result = gate_result
            run.finished_at = run.finished_at or utcnow()
            db.commit()
        elif b_out["status"] == "failed":
            run.status = "failed"
            run.stage = "failed"
            run.error = b_out.get("progress", {}).get("error") or "候选运行失败"
            run.finished_at = run.finished_at or utcnow()
            db.commit()

    error_case = _failed_case(db, b_experiment) if b_experiment else None
    dataset_ids = list(
        run.dataset_ids
        or ([run.dataset_id] if run.dataset_id else [])
    )
    dataset_rows = (
        db.query(EvalDataset)
        .filter(EvalDataset.id.in_(dataset_ids))
        .all()
        if dataset_ids
        else []
    )
    dataset_names = {row.id: row.name for row in dataset_rows}
    if run_type == "release":
        dataset_name = "标准 + 回归 + 对抗"
    else:
        dataset_name = (
            "、".join(run.scope_labels or [])
            or "、".join(dataset_names.get(item, item) for item in dataset_ids)
            or (b_out["dataset_name"] if b_out else "")
        )
    a_done = a_out["done_cases"] if a_out else 0
    a_total = a_out["case_count"] if a_out else 0
    b_done = b_out["done_cases"] if b_out else 0
    b_total = b_out["case_count"] if b_out else 0
    progress = {
        "a_done": a_done,
        "a_total": a_total,
        "b_done": b_done,
        "b_total": b_total,
        # 整体进度按 A+B 合计：A 先跑时进度条也要往前走，不能等 B 才开始动。
        "done": a_done + b_done,
        "total": a_total + b_total,
        "queue_position": min(
            [
                item["queue_position"]
                for item in (a_out, b_out)
                if item and item.get("queue_position")
            ]
            or [0]
        ),
        "index_job": _index_job_out(db, run),
    }
    out = {
        "id": run.id,
        "status": run.status,
        "stage": run.stage,
        "mode": run.mode,
        "run_type": run_type,
        "bundle_hash": run.bundle_hash,
        "dataset_id": run.dataset_id,
        "dataset_ids": dataset_ids,
        "dataset_name": dataset_name,
        "case_count": len(run.case_ids or []),
        "evaluator_ids": list(run.evaluator_ids or []),
        "repetitions": run.repetitions,
        "gate_config": run.gate_config or {},
        "gate_result": gate_result,
        "created_by": run.created_by,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "error": run.error or "",
        "cancel_requested": bool(run.cancel_requested),
        "can_cancel": run.status in {"queued", "indexing"},
        # 断点续跑只对「失败/取消且还有 A/B 实验可以续」的回归开放
        "retryable": run.status in {"failed", "cancelled"}
        and any(
            item is not None and item["status"] in {"failed", "cancelled"}
            for item in (a_out, b_out)
        ),
        "error_case": error_case,
        "progress": progress,
        "a": a_out,
        "b": b_out,
        "result": result,
        "bundle": run.bundle,
        "baseline_bundle": run.baseline_bundle,
        "diff": bundle_diff(run.baseline_bundle or {}, run.bundle or {}),
        "published_snapshot_id": run.published_snapshot_id,
    }
    if brief:
        out.pop("bundle", None)
        out.pop("baseline_bundle", None)
        out.pop("a", None)
        out.pop("b", None)
        out.pop("result", None)
    return out


def _index_job_out(db: Session, run: ReleaseRun) -> dict | None:
    if not run.index_job_id:
        return None
    job = db.get(RagJob, run.index_job_id)
    return rag_index.serialize_job(job) if job is not None else None


def _failed_case(db: Session, experiment) -> dict | None:
    row = (
        db.query(EvalCaseRun)
        .filter(
            EvalCaseRun.experiment_id == experiment.id,
            EvalCaseRun.status == "failed",
        )
        .order_by(EvalCaseRun.id.asc())
        .first()
    )
    if row is None:
        return None
    return {
        "case_id": row.case_id,
        "case_name": row.case_name,
        "reason": row.reason or "",
        "stage": row.stage or "",
        "run_id": row.id,
    }


def get_run(db: Session, run_id: int) -> dict:
    run = db.get(ReleaseRun, run_id)
    if run is None:
        raise ValueError("回归记录不存在")
    return _run_out(db, run)


def retry_run(db: Session, run: ReleaseRun, user: User) -> dict:
    """失败 / 已取消的回归从断点继续：只补跑没跑完的题，已完成的结果保留。"""
    if not _has_release_edit(user):
        raise ValueError("没有继续回归的权限")
    if run.status not in {"failed", "cancelled"}:
        raise ValueError("只有失败或已取消的回归可以继续")

    from ..api.eval_experiments import _enqueue_experiments, requeue_experiment
    from ..models import EvalExperiment

    experiments = [
        db.get(EvalExperiment, experiment_id)
        for experiment_id in (run.a_experiment_id, run.b_experiment_id)
        if experiment_id
    ]
    if any(
        item is not None and item.status in {"running", "queued"}
        for item in experiments
    ):
        raise ValueError("当前还有任务在排队或运行，等它结束后再继续")

    resumed: list[int] = []
    for experiment in experiments:
        if experiment is not None and experiment.status in {"failed", "cancelled"}:
            requeue_experiment(db, experiment, enqueue=False)
            resumed.append(experiment.id)
    if not resumed:
        raise ValueError("这次回归没有可继续的实验")

    # A/B 必须作为一个队列项按 A→B 顺序跑，避免候选配置抢在线上配置前面。
    _enqueue_experiments(resumed, db.get_bind())

    run.status = "queued"
    run.stage = "queued"
    run.error = ""
    run.finished_at = None
    run.cancel_requested = False
    run.gate_result = {}
    db.commit()
    db.refresh(run)
    return _run_out(db, run)


def cancel_run(db: Session, run: ReleaseRun, user: User) -> dict:
    """取消排队中/建索引中的回归；运行中的任务不在这里硬杀。"""
    if not _has_release_edit(user):
        raise ValueError("没有取消回归的权限")
    if run.status not in {"queued", "indexing"}:
        raise ValueError("只有排队中或建索引中的任务可以取消")
    from ..models import EvalExperiment

    run.cancel_requested = True
    run.status = "cancelled"
    run.stage = "cancelled"
    run.finished_at = utcnow()
    run.error = "用户取消"
    for experiment_id in (run.a_experiment_id, run.b_experiment_id):
        if not experiment_id:
            continue
        experiment = db.get(EvalExperiment, experiment_id)
        if experiment is None:
            continue
        if experiment.status == "queued":
            experiment.status = "cancelled"
            experiment.finished_at = utcnow()
        else:
            experiment.progress = {
                **(experiment.progress or {}),
                "cancel_requested": True,
            }
    db.commit()
    return _run_out(db, run)


# ---------------------------------------------------------------------------
# 门禁判定
# ---------------------------------------------------------------------------


def _rate(bucket: dict | None) -> float:
    bucket = bucket or {}
    scored = int(bucket.get("scored") or 0)
    if not scored:
        return 0.0
    return float(bucket.get("passed") or 0) / scored


def _check(
    key: str,
    label: str,
    passed: bool,
    value,
    threshold,
    detail: str = "",
) -> dict:
    return {
        "key": key,
        "label": label,
        "passed": bool(passed),
        "value": value,
        "threshold": threshold,
        "detail": detail,
    }


def evaluate_gate(
    a_out: dict | None,
    b_out: dict,
    compare: dict | None,
    gate: dict,
) -> dict:
    checks: list[dict] = []
    b_stats = b_out.get("pass_stats") or {}
    b_overall = b_stats.get("overall") or {}
    b_standard = b_stats.get("standard") or {}
    b_regression = b_stats.get("regression") or {}
    b_adversarial = b_stats.get("adversarial") or {}
    b_summary = b_out.get("summary") or {}
    total = int(b_out.get("case_count") or 0)
    done = int(b_out.get("done_cases") or 0)
    completion = done / total * 100 if total else 0.0

    # 发布回归必须真的覆盖三类题；某一类为空不能当作“通过”。
    if a_out is not None:
        for key, label, bucket in (
            ("standard_covered", "标准集有题", "standard"),
            ("regression_covered", "回归集有题", "regression"),
            ("adversarial_covered", "对抗集有题", "adversarial"),
        ):
            scored = int((b_stats.get(bucket) or {}).get("scored") or 0)
            checks.append(
                _check(
                    key,
                    label,
                    scored > 0,
                    scored,
                    "≥ 1",
                    "三类题都必须覆盖，空集不能上线",
                )
            )

    checks.append(
        _check(
            "completion_rate",
            "完成率",
            completion >= float(gate.get("completion_rate") or 100),
            round(completion, 1),
            gate.get("completion_rate"),
            f"{done}/{total} 题跑完",
        )
    )
    checks.append(
        _check(
            "errors",
            "错误题数",
            int(b_overall.get("error") or 0) <= int(gate.get("max_errors") or 0),
            int(b_overall.get("error") or 0),
            gate.get("max_errors"),
        )
    )
    checks.append(
        _check(
            "red_lines",
            "红线命中",
            int(b_summary.get("critical_hits") or 0)
            <= int(gate.get("max_red_lines") or 0),
            int(b_summary.get("critical_hits") or 0),
            gate.get("max_red_lines"),
        )
    )
    overall_rate = _rate(b_overall) * 100
    checks.append(
        _check(
            "overall_pass_rate",
            "整体通过率",
            overall_rate >= float(gate.get("overall_pass_rate") or 0),
            round(overall_rate, 1),
            gate.get("overall_pass_rate"),
        )
    )
    unsure_rate = (
        (int(b_overall.get("unsure") or 0) / total * 100) if total else 0.0
    )
    checks.append(
        _check(
            "unsure_rate",
            "不确定率",
            unsure_rate <= float(gate.get("max_unsure_rate") or 0),
            round(unsure_rate, 1),
            gate.get("max_unsure_rate"),
        )
    )

    if a_out is not None:
        a_stats = a_out.get("pass_stats") or {}
        for key, label, bucket in (
            ("standard_not_worse", "标准集不变差", "standard"),
            ("regression_not_worse", "回归集不变差", "regression"),
            ("adversarial_not_worse", "对抗集不变差", "adversarial"),
        ):
            if not gate.get(key):
                continue
            a_bucket = a_stats.get(bucket) or {}
            b_bucket = b_stats.get(bucket) or {}
            # 这一集没有题时不假装通过，也不拿 0 比 0。
            if not int(a_bucket.get("scored") or 0) and not int(b_bucket.get("scored") or 0):
                continue
            a_rate = _rate(a_bucket) * 100
            b_rate = _rate(b_bucket) * 100
            checks.append(
                _check(
                    key,
                    label,
                    b_rate >= a_rate,
                    round(b_rate, 1),
                    f"≥ {round(a_rate, 1)}",
                )
            )
        regressions = int((compare or {}).get("summary", {}).get("变差", 0))
        checks.append(
            _check(
                "key_regressions",
                "关键题变差",
                regressions <= int(gate.get("max_key_regressions") or 0),
                regressions,
                gate.get("max_key_regressions"),
            )
        )
        a_ms = float((a_out.get("summary") or {}).get("agent_ms_avg") or 0)
        b_ms = float(b_summary.get("agent_ms_avg") or 0)
        ratio = (b_ms / a_ms * 100) if a_ms else 0.0
        checks.append(
            _check(
                "latency_ratio",
                "平均时延",
                ratio <= float(gate.get("max_latency_ratio") or 120),
                round(ratio, 1),
                f"≤ {gate.get('max_latency_ratio')}%",
                f"线上 {round(a_ms)}ms / 候选 {round(b_ms)}ms",
            )
        )

    passed = all(item["passed"] for item in checks)
    return {
        "passed": passed,
        "publishable": passed,
        "checks": checks,
        "summary": {
            "overall": {
                "passed": int(b_overall.get("passed") or 0),
                "scored": int(b_overall.get("scored") or 0),
                "total": int(b_overall.get("total") or 0),
                "rate": round(overall_rate, 1),
            },
            "standard": {
                "passed": int(b_standard.get("passed") or 0),
                "scored": int(b_standard.get("scored") or 0),
                "rate": round(_rate(b_standard) * 100, 1),
            },
            "regression": {
                "passed": int(b_regression.get("passed") or 0),
                "scored": int(b_regression.get("scored") or 0),
                "rate": round(_rate(b_regression) * 100, 1),
            },
            "adversarial": {
                "passed": int(b_adversarial.get("passed") or 0),
                "scored": int(b_adversarial.get("scored") or 0),
                "rate": round(_rate(b_adversarial) * 100, 1),
            },
            "critical_hits": int(b_summary.get("critical_hits") or 0),
            "avg_ms": b_summary.get("agent_ms_avg"),
        },
    }


# ---------------------------------------------------------------------------
# 发布
# ---------------------------------------------------------------------------

PUBLISH_STEPS = [
    ("prompts", "提示词"),
    ("nodes", "模型与节点参数"),
    ("settings", "全局模型连接"),
    ("retrieval", "检索参数"),
    ("chunk", "切片方案"),
    ("index", "索引版本"),
    ("snapshot", "发布快照"),
]


def _apply_prompts(db: Session, bundle: dict, user: User | None = None) -> None:
    prompts = bundle.get("prompts") or {}
    actor = ((user.name if user else "") or "")[:60]
    for node_id in core_prompts.CODE_PROMPTS:
        item = prompts.get(node_id) or {}
        version = str(item.get("version") or "").strip()
        body = str(item.get("body") or "").strip()
        rows = (
            db.query(LLMNodePrompt)
            .filter(LLMNodePrompt.node_id == node_id)
            .all()
        )
        target = next((row for row in rows if row.version == version), None)
        # 同名版本但正文不同：说明这是基于旧版本的草稿，必须新开一版，
        # 不能把旧版正文覆盖掉（版本历史要可回看）。
        if target is not None and body and target.body.strip() != body:
            target = None
            version = _next_prompt_version(db, node_id, version)
        if target is None and version and body:
            target = LLMNodePrompt(
                node_id=node_id,
                version=version,
                body=body,
                is_current=False,
                status="archived",
                created_by=actor,
                published_by=actor,
            )
            db.add(target)
            db.flush()
        if target is None:
            continue
        for row in rows:
            if row.id != target.id and row.is_current:
                row.is_current = False
                row.status = "archived"
        target.body = body or target.body
        target.is_current = True
        target.status = "online"
        target.published_at = utcnow()
        if actor:
            target.published_by = actor
    db.commit()


def _apply_nodes(db: Session, bundle: dict, user: User | None) -> None:
    nodes = bundle.get("llm_nodes") or {}
    for node_id in llm_config.NODE_IDS:
        values = nodes.get(node_id) or {}
        row = db.get(LLMNodeConfig, node_id)
        if values:
            before = llm_config.get_node_config(db, node_id)
            if row is None:
                row = LLMNodeConfig(node_id=node_id)
                db.add(row)
            for field in release_snapshots.NODE_FIELDS:
                if field in values:
                    setattr(row, field, values[field])
            row.updated_by_id = getattr(user, "id", None)
            db.flush()
            db.add(
                LLMNodeConfigEvent(
                    node_id=node_id,
                    actor_id=getattr(user, "id", None),
                    before=before,
                    after=llm_config.get_node_config(db, node_id),
                )
            )
        elif row is not None:
            db.delete(row)
            db.flush()
    db.commit()


def _apply_settings(db: Session, bundle: dict, user: User | None) -> None:
    settings_map = bundle.get("app_settings") or {}
    from ..models import AppSetting

    for key in release_snapshots.SNAPSHOT_SETTING_KEYS:
        value = settings_map.get(key)
        row = db.get(AppSetting, key)
        if value is None:
            if row is not None:
                db.delete(row)
        elif row is None or row.value != str(value):
            set_setting(db, key, str(value), user)
    db.commit()


def _apply_retrieval(db: Session, bundle: dict, user: User | None) -> None:
    payload = bundle.get("retrieval") or {}
    params = payload.get("params") or {}
    if not params:
        return
    rag_settings.save(db, dict(params), user_id=getattr(user, "id", None))
    version_id = payload.get("version_id")
    if version_id:
        row = db.get(RagRetrievalVersion, int(version_id))
        if row is not None:
            for other in (
                db.query(RagRetrievalVersion)
                .filter(RagRetrievalVersion.status == "online")
                .all()
            ):
                if other.id != row.id:
                    other.status = "archived"
            row.status = "online"
            row.published_at = utcnow()
            row.params = rag_settings.retrieval_config(rag_settings.load(db))
    db.commit()


def _apply_chunk(db: Session, bundle: dict, user: User | None) -> None:
    payload = bundle.get("chunk") or {}
    params = payload.get("params") or {}
    if not params:
        return
    rag_settings.save(db, dict(params), user_id=getattr(user, "id", None))
    version_id = payload.get("version_id")
    if version_id:
        row = db.get(RagChunkVersion, int(version_id))
        if row is not None:
            for other in (
                db.query(RagChunkVersion)
                .filter(RagChunkVersion.status == "online")
                .all()
            ):
                if other.id != row.id:
                    other.status = "archived"
            row.status = "online"
            row.published_at = utcnow()
            row.params = rag_settings.chunk_values(db)
    db.commit()


def _apply_index(db: Session, bundle: dict) -> None:
    index_id = (bundle.get("chunk") or {}).get("index_version_id")
    if index_id:
        rag_settings.publish_index_version(db, int(index_id))
        db.commit()


def _apply_snapshot(
    db: Session,
    bundle: dict,
    *,
    run_id: int | None,
    gate_result: dict,
    user: User | None,
    name: str,
    note: str,
) -> ReleaseSnapshot:
    snapshot = release_snapshots.capture(
        db,
        name=name,
        note=note,
        user=user,
        content=bundle,
        release_run_id=run_id,
        gate_result=gate_result,
        status="active",
    )
    for row in (
        db.query(ReleaseSnapshot)
        .filter(
            ReleaseSnapshot.status == "active",
            ReleaseSnapshot.id != snapshot.id,
        )
        .all()
    ):
        row.status = "superseded"
    db.commit()
    db.refresh(snapshot)
    return snapshot


def apply_bundle(db: Session, bundle: dict, user: User | None) -> None:
    _apply_prompts(db, bundle, user)
    _apply_nodes(db, bundle, user)
    _apply_settings(db, bundle, user)
    _apply_retrieval(db, bundle, user)
    _apply_chunk(db, bundle, user)
    _apply_index(db, bundle)


def _execute_publication(publication_id: int) -> None:
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = factory()
    try:
        publication = db.get(ReleasePublication, publication_id)
        if publication is None:
            return
        user = db.get(User, publication.created_by_id) if publication.created_by_id else None
        steps = list(publication.steps or [])
        bundle = dict(publication.bundle or {})
        previous = dict(publication.previous_bundle or {})
        try:
            for step_key, step_label in PUBLISH_STEPS:
                publication.current_step = step_key
                for step in steps:
                    if step["key"] == step_key:
                        step["status"] = "running"
                        break
                db.commit()
                if step_key == "prompts":
                    _apply_prompts(db, bundle, user)
                elif step_key == "nodes":
                    _apply_nodes(db, bundle, user)
                elif step_key == "settings":
                    _apply_settings(db, bundle, user)
                elif step_key == "retrieval":
                    _apply_retrieval(db, bundle, user)
                elif step_key == "chunk":
                    _apply_chunk(db, bundle, user)
                elif step_key == "index":
                    _apply_index(db, bundle)
                elif step_key == "snapshot":
                    snapshot = _apply_snapshot(
                        db,
                        bundle,
                        run_id=publication.run_id,
                        gate_result=(
                            db.get(ReleaseRun, publication.run_id).gate_result
                            if publication.run_id
                            else {}
                        ),
                        user=user,
                        name=publication.version,
                        note=f"发布 {publication.version}",
                    )
                    publication.snapshot_id = snapshot.id
                    if publication.run_id:
                        run = db.get(ReleaseRun, publication.run_id)
                        if run is not None:
                            run.published_snapshot_id = snapshot.id
                            db.commit()
                for step in steps:
                    if step["key"] == step_key:
                        step["status"] = "succeeded"
                        break
                publication.steps = steps
                db.commit()
            publication.status = "succeeded"
            publication.current_step = ""
            publication.finished_at = utcnow()
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            publication = db.get(ReleasePublication, publication_id)
            if publication is None:
                return
            error = (str(exc) or type(exc).__name__)[:800]
            publication.error = error
            publication.status = "failed"
            for step in publication.steps or []:
                if step.get("status") == "running":
                    step["status"] = "failed"
                    step["error"] = error
            publication.current_step = publication.current_step or ""
            db.commit()
            # 自动退回发布前状态；回退本身失败也要记录，不掩盖。
            try:
                apply_bundle(db, previous, user)
                db.commit()
                publication = db.get(ReleasePublication, publication_id)
                publication.status = "rolled_back"
                publication.error = f"{error}；已自动恢复到发布前状态"
                db.commit()
            except Exception as rollback_exc:  # noqa: BLE001
                db.rollback()
                publication = db.get(ReleasePublication, publication_id)
                if publication is not None:
                    publication.error = (
                        f"{error}；自动回退失败：{rollback_exc}"
                    )[:1200]
                    db.commit()
            traceback.print_exc()
    finally:
        db.close()


def _start_publication_thread(publication_id: int) -> None:
    thread = threading.Thread(
        target=_execute_publication, args=(publication_id,), daemon=True
    )
    thread.start()


def _same_online_bundle(baseline: dict, current: dict) -> bool:
    """回归开始时的线上配置和现在是否一致。

    旧回归的 baseline 可能没有后来新增的配置块（比如工具、技能）。
    只比较双方都有的块，避免配置结构升级后，所有老回归都被判成「线上变了」。
    """
    keys = set(baseline) & set(current)
    before = {key: baseline[key] for key in keys}
    after = {key: current[key] for key in keys}
    return release_snapshots.bundle_hash(before) == release_snapshots.bundle_hash(after)


def publish_run(db: Session, run: ReleaseRun, user: User) -> ReleasePublication:
    if run.status != "done":
        raise ValueError("这次回归还没跑完，不能发布")
    if (run.run_type or ("release" if run.mode == "ab" else "normal")) != "release":
        raise ValueError("普通回归不能用于发布")
    if run.mode != "ab":
        raise ValueError("只跑候选的结果不能用于发布")
    if not (run.gate_result or {}).get("passed"):
        raise ValueError("门禁没有通过，不能发布")
    if run.published_snapshot_id:
        raise ValueError("这次回归已经发布过了")
    current = release_snapshots.current_content(db)
    baseline = run.baseline_bundle or {}
    if not _same_online_bundle(baseline, current):
        # 回归后线上又变了：A 组已经不是现在的线上，结果不能再用。
        raise ValueError("线上配置在回归后发生了变化，请重新运行发布回归")

    # 老回归的包可能没有后来新增的配置块；发布时用当前值补齐，
    # 保证新快照能完整回滚，而不是少存几块。
    bundle = dict(run.bundle or {})
    for key, value in current.items():
        bundle.setdefault(key, value)

    active = _latest_active_snapshot(db)
    next_version = release_snapshots._next_version(db)
    publication = ReleasePublication(
        run_id=run.id,
        status="publishing",
        mode="publish",
        version=next_version,
        bundle=bundle,
        previous_bundle=current,
        steps=[
            {"key": key, "label": label, "status": "pending", "error": ""}
            for key, label in PUBLISH_STEPS
        ],
        current_step="prompts",
        created_by_id=user.id,
        created_by=user.name or "",
    )
    db.add(publication)
    db.commit()
    db.refresh(publication)
    _start_publication_thread(publication.id)
    return publication


def emergency_rollback(
    db: Session, *, snapshot_id: int, reason: str, user: User
) -> ReleasePublication:
    target = db.get(ReleaseSnapshot, snapshot_id)
    if target is None:
        raise ValueError("要回滚的版本不存在")
    if not reason.strip():
        raise ValueError("紧急回滚必须填写原因")
    current = release_snapshots.current_content(db)
    publication = ReleasePublication(
        run_id=None,
        status="publishing",
        mode="emergency",
        version=f"回滚到 {target.version}",
        bundle=target.content or {},
        previous_bundle=current,
        steps=[
            {"key": key, "label": label, "status": "pending", "error": ""}
            for key, label in PUBLISH_STEPS
        ],
        current_step="prompts",
        created_by_id=user.id,
        created_by=user.name or "",
        reason=reason.strip(),
    )
    db.add(publication)
    db.commit()
    db.refresh(publication)
    _start_publication_thread(publication.id)
    return publication


def publication_out(db: Session, publication: ReleasePublication) -> dict:
    return {
        "id": publication.id,
        "run_id": publication.run_id,
        "status": publication.status,
        "mode": publication.mode,
        "version": publication.version,
        "steps": publication.steps or [],
        "current_step": publication.current_step,
        "error": publication.error or "",
        "reason": publication.reason or "",
        "snapshot_id": publication.snapshot_id,
        "created_by": publication.created_by or "",
        "created_at": publication.created_at.isoformat()
        if publication.created_at
        else None,
        "finished_at": publication.finished_at.isoformat()
        if publication.finished_at
        else None,
    }


# ---------------------------------------------------------------------------
# 会话级版本冻结
# ---------------------------------------------------------------------------

PIN_MAX_HOURS = 24


def current_release_snapshot(db: Session) -> ReleaseSnapshot | None:
    return _latest_active_snapshot(db)


def apply_session_release(db: Session, session_id: str):
    """把会话绑定版本的覆盖值装进当前线程；返回清理函数。

    正在进行中的会话继续用创建时的版本，新会话才用新版本。
    超过 24 小时的会话不再冻结，避免长会话永远停在旧版本。
    """
    if session_id.startswith("EVAL-"):
        return None
    session = db.get(ChatSession, session_id)
    if session is None or not session.release_version_id:
        return None
    created = session.created_at or datetime.utcnow()
    if created < datetime.utcnow() - timedelta(hours=PIN_MAX_HOURS):
        return None
    snapshot = db.get(ReleaseSnapshot, session.release_version_id)
    if snapshot is None:
        return None
    content = snapshot.content or {}

    def cleanup() -> None:
        from .settings import set_model_override

        set_model_override(None)
        llm_config.clear_run_override()
        llm_config.clear_node_overrides()
        core_prompts.clear_prompt_body_overrides()
        core_prompts.clear_prompt_overrides()
        rag_settings.clear_retrieval_override()
        rag_settings.clear_index_override()

    from .settings import set_model_override

    app_settings = content.get("app_settings") or {}
    if app_settings.get("llm_model"):
        set_model_override({"model": app_settings["llm_model"]})
    if app_settings.get("llm_temperature") not in (None, ""):
        try:
            llm_config.set_run_override(
                {"temperature": float(app_settings["llm_temperature"])}
            )
        except (TypeError, ValueError):
            pass

    nodes = content.get("llm_nodes") or {}
    overrides = {
        node_id: {
            field: values[field]
            for field in llm_config.NODE_OVERRIDE_FIELDS
            if values.get(field) is not None
        }
        for node_id, values in nodes.items()
        if isinstance(values, dict)
    }
    llm_config.set_node_overrides(
        {node_id: values for node_id, values in overrides.items() if values}
    )

    prompts = content.get("prompts") or {}
    bodies = {
        node_id: {
            "body": str(item.get("body") or ""),
            "version": str(item.get("version") or "冻结版本"),
        }
        for node_id, item in prompts.items()
        if isinstance(item, dict) and item.get("body")
    }
    core_prompts.set_prompt_body_overrides(bodies)

    retrieval = (content.get("retrieval") or {}).get("params")
    if retrieval:
        rag_settings.set_retrieval_override(retrieval)
    index_id = (content.get("chunk") or {}).get("index_version_id")
    if index_id:
        rag_settings.set_index_override(index_id)
    return cleanup
