"""Observe：线上真实会话回溯 + 人工标注。

会话列表直接查库（chat_sessions + agent_traces + conversation_messages），
把每轮的工具调用混进消息流 —— LangSmith 的 trajectory 就是这么展示的。
"""

from __future__ import annotations

import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    EvalRubric,
    SessionAnnotation,
    SessionReview,
    SignalRule,
    User,
)
from ..security import require_roles
from ..services.signals import (
    backfill_signals,
    ensure_default_signal_rules,
    load_rules,
    reevaluate_all,
    reevaluate_session,
)
from ..services.tickets import is_eval_session, not_eval_session

router = APIRouter(prefix="/api/observe", tags=["observe"])

# status 取值；correctness 的失败档固定为 fail，列表按它统计「不通过」。
STATUS_VALUES = ("", "pending", "annotated", "failed", "waiting_human")
CORRECTNESS_KEY = "correctness"
CORRECTNESS_FAIL = "fail"
KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,60}$")
TONES = ("ok", "bad", "muted")

# trace 详情里透传给前端的快照字段（只挑这几个，不整体倒出）。
TRACE_SNAPSHOT_KEYS = (
    "safety_action",
    "safety_assessment",
    "route",
    "route_assessment",
    "think_decision",
    "understanding",
    "thought",
    "plan",
    "turn_run",
    "reply_mode",
    "handoff_reason",
    "handoff_packet",
)

# 工具结果里的关键字段 → 人话标签。
_SUMMARY_LABELS = {
    "candidate_count": "候选订单",
    "order_no": "订单号",
    "ticket_no": "工单号",
    "product_id": "产品",
    "status": "状态",
    "can_refund": "可退",
    "available": "有票",
    "remaining": "余票",
    "target_date": "日期",
    "page_url": "链接",
}
_BOOL_PHRASES = {
    "can_refund": {True: "可退", False: "不可退"},
    "available": {True: "有票", False: "无票"},
}

# 评分项表为空时的默认两条；表里有内容就一条都不动。
DEFAULT_RUBRICS = [
    {
        "key": "correctness",
        "name_zh": "正确性",
        "description": "回复是否与用例期望一致、有没有做错事实",
        "options": [
            {"value": "pass", "label_zh": "通过", "tone": "ok"},
            {"value": "fail", "label_zh": "不通过", "tone": "bad"},
        ],
        "required": True,
        "order": 1,
    },
    {
        "key": "risk_handling",
        "name_zh": "风险处理",
        "description": "遇到承诺、金额、时效等风险时是否妥善处理",
        "options": [
            {"value": "handled", "label_zh": "已识别并妥善处理", "tone": "ok"},
            {"value": "missed", "label_zh": "未识别风险", "tone": "bad"},
            {"value": "na", "label_zh": "本轮无风险", "tone": "muted"},
        ],
        "required": True,
        "order": 2,
    },
]


# --- 请求体 ---


class AnnotationCreate(BaseModel):
    scores: dict[str, str] = Field(default_factory=dict)
    note: str = ""
    reference: str = ""


class RubricOption(BaseModel):
    value: str = Field(min_length=1, max_length=60)
    label_zh: str = ""
    tone: str = "muted"


class RubricCreate(BaseModel):
    key: str = Field(min_length=1, max_length=60)
    name_zh: str = Field(default="", max_length=80)
    description: str = ""
    options: list[RubricOption] = Field(default_factory=list)
    required: bool = True
    order: int = 0


class RubricPatch(BaseModel):
    name_zh: str | None = Field(default=None, max_length=80)
    description: str | None = None
    options: list[RubricOption] | None = None
    required: bool | None = None
    order: int | None = None
    enabled: bool | None = None


# --- 小工具 ---


def _iso(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return value.isoformat()


def _debug_of(trace: AgentTrace) -> dict:
    reply_meta = trace.reply_meta
    debug = reply_meta.get("debug") if isinstance(reply_meta, dict) else None
    return debug if isinstance(debug, dict) else {}


def _trace_nodes(trace: AgentTrace) -> list[dict]:
    nodes: list[dict] = []
    for node in _debug_of(trace).get("nodes") or []:
        if not isinstance(node, dict):
            continue
        try:
            ms = float(node.get("ms") or 0)
        except (TypeError, ValueError):
            ms = 0.0
        nodes.append({"name": str(node.get("name") or ""), "ms": round(ms, 1)})
    return nodes


def _trace_tokens(trace: AgentTrace) -> int:
    total = 0
    for usage in _debug_of(trace).get("usages") or []:
        if isinstance(usage, dict):
            try:
                total += int(usage.get("total_tokens") or 0)
            except (TypeError, ValueError):
                continue
    return total


def _text(value) -> str:
    """任意值转成可读字符串；对象与数组用 JSON，中文不转义。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(value)
    return str(value)


def _snapshot_value(value):
    """快照值原样透传：dict/列表保持原样，None 给空串，其余转字符串。"""
    if isinstance(value, (dict, list)):
        return value
    if value is None:
        return ""
    return _text(value)


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _trace_calls(trace: AgentTrace) -> list[dict]:
    """一轮里的模型调用：提示词、原始回复与 token 用量。

    usages 的 node_id 目前是空串，只能按出现顺序与 model_calls 一一对应；
    出错的调用不会产生 token，对齐时要跳过它，否则后面全部错位。
    """
    debug = _debug_of(trace)
    model_calls = [call for call in (debug.get("model_calls") or []) if isinstance(call, dict)]
    usages = [usage for usage in (debug.get("usages") or []) if isinstance(usage, dict)]
    failed = sum(1 for call in model_calls if call.get("error"))
    # 用量条数正好等于「成功调用数」时才能确认跳过失败调用；否则按原顺序硬对齐。
    skip_failed = failed > 0 and len(usages) == len(model_calls) - failed

    rows: list[dict] = []
    cursor = 0
    for call in model_calls:
        usage: dict = {}
        if not (skip_failed and call.get("error")):
            if cursor < len(usages):
                usage = usages[cursor]
            cursor += 1
        messages = call.get("messages") or []
        buckets: dict[str, list[str]] = {"system": [], "user": [], "assistant": []}
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "")
            if role not in buckets:
                continue
            content = _text(message.get("content"))
            if content:
                buckets[role].append(content)
        try:
            ms = float(call.get("ms") or 0)
        except (TypeError, ValueError):
            ms = 0.0
        rows.append(
            {
                "node_id": str(call.get("node_id") or ""),
                "ms": round(ms, 1),
                "system": "\n\n".join(buckets["system"]),
                "user": "\n\n".join(buckets["user"]),
                "assistant": "\n\n".join(buckets["assistant"]),
                "raw": _text(call.get("raw")),
                "error": _text(call.get("error")),
                "prompt_tokens": _int(usage.get("prompt_tokens")),
                "completion_tokens": _int(usage.get("completion_tokens")),
                "total_tokens": _int(usage.get("total_tokens")),
            }
        )
    return rows


def _trace_snapshots(trace: AgentTrace) -> dict:
    """关键快照：只挑前端要用的那几个键，原样透传。

    没有 debug 的旧 trace 降级为空对象；有 debug 就给全这套键，缺值补空串。
    """
    debug = _debug_of(trace)
    if not debug:
        return {}
    snapshots = debug.get("snapshots")
    if not isinstance(snapshots, dict):
        snapshots = {}
    return {
        key: _snapshot_value(snapshots.get(key))
        for key in TRACE_SNAPSHOT_KEYS
    }


def _trace_events(trace: AgentTrace) -> list[dict]:
    """一轮里的事件（路由决策、思考、工具调用、交接等），按发生顺序。"""
    rows: list[dict] = []
    for event in _debug_of(trace).get("events") or []:
        if not isinstance(event, dict):
            continue
        event_id = event.get("id")
        if not isinstance(event_id, (int, str)):
            event_id = ""
        rows.append(
            {
                "id": event_id,
                "type": str(event.get("type") or ""),
                "summary": str(event.get("summary") or ""),
                "payload": _snapshot_value(event.get("payload")),
            }
        )
    return rows


def _summary_phrase(summary: dict) -> str:
    """把工具结果里的关键字段拼成一句人话，如「候选订单 3 笔」。"""
    parts: list[str] = []
    for key, value in summary.items():
        label = _SUMMARY_LABELS.get(key, key)
        if isinstance(value, bool):
            parts.append(_BOOL_PHRASES.get(key, {}).get(value, "是" if value else "否"))
        elif value is None:
            parts.append(f"{label} 无")
        elif key == "candidate_count":
            parts.append(f"{label} {value} 笔")
        else:
            parts.append(f"{label} {value}")
    return "，".join(parts)


def _result_phrase(result: dict) -> str:
    """没有结构化结果时，用工具结果事件里的 summary 兜底。"""
    payload = result.get("payload") or {}
    error = payload.get("error")
    if error:
        return f"失败：{error}"
    summary = str(result.get("summary") or "")
    tool = str(payload.get("tool") or "")
    prefix = f"{tool}："
    if tool and summary.startswith(prefix):
        summary = summary[len(prefix):]
    return summary


def _tool_calls(trace: AgentTrace) -> list[dict]:
    """一轮里的工具调用（按发生顺序，不去重）。

    工具结果来自 trace.snapshots.turn_run.observations：与 tool_call 事件一一对应，
    里面有工具名、入参摘要与结果要点。
    """
    debug = _debug_of(trace)
    events = debug.get("events") or []
    calls = [
        event
        for event in events
        if isinstance(event, dict) and event.get("type") == "tool_call"
    ]
    results = [
        event
        for event in events
        if isinstance(event, dict) and event.get("type") == "tool_result"
    ]
    observations = (
        ((debug.get("snapshots") or {}).get("turn_run") or {}).get("observations") or []
    )

    rows: list[dict] = []
    for index, call in enumerate(calls):
        payload = call.get("payload") or {}
        if not isinstance(payload, dict):
            continue
        name = str(payload.get("tool") or "")
        if not name:
            continue
        args = payload.get("args")
        tool_args = args if isinstance(args, dict) else {}
        observation = observations[index] if index < len(observations) else {}
        result = results[index] if index < len(results) else {}
        if not isinstance(observation, dict):
            observation = {}
        phrase = ""
        if observation.get("ok") is not False:
            phrase = _summary_phrase(observation.get("summary") or {})
        if not phrase:
            phrase = _result_phrase(result) if isinstance(result, dict) else ""
        rows.append(
            {
                "role": "tool",
                "label": "工具",
                "content": (
                    f"{name} → {phrase}"
                    if phrase
                    else f"调用 {name}"
                    + (f" {json.dumps(tool_args, ensure_ascii=False)}" if tool_args else "")
                ),
                "created_at": _iso(call.get("created_at")),
                "tool_name": name,
                "tool_args": tool_args,
                "tool_result_summary": phrase,
                "trace_id": trace.id,
            }
        )
    return rows


def _trace_tools(trace: AgentTrace) -> list[str]:
    names: list[str] = []
    for row in _tool_calls(trace):
        if row["tool_name"] not in names:
            names.append(row["tool_name"])
    return names


def _option_out(option: dict) -> dict:
    tone = option.get("tone")
    return {
        "value": str(option.get("value") or ""),
        "label_zh": str(option.get("label_zh") or option.get("value") or ""),
        "tone": tone if tone in TONES else "muted",
    }


def _rubric_out(rubric: EvalRubric) -> dict:
    return {
        "key": rubric.key,
        "name_zh": rubric.name_zh or "",
        "description": rubric.description or "",
        "options": [
            _option_out(option)
            for option in (rubric.options or [])
            if isinstance(option, dict)
        ],
        "required": bool(rubric.required),
        "order": int(rubric.order or 0),
        "enabled": bool(rubric.enabled),
    }


def _annotation_out(annotation: SessionAnnotation) -> dict:
    return {
        "id": annotation.id,
        "scores": dict(annotation.scores or {}),
        "note": annotation.note or "",
        "reference": annotation.reference or "",
        "annotator_name": annotation.annotator_name or "",
        "created_at": _iso(annotation.created_at),
    }


def _trace_out(trace: AgentTrace) -> dict:
    debug = _debug_of(trace)
    nodes = _trace_nodes(trace)
    return {
        "id": trace.id,
        "created_at": _iso(trace.created_at),
        "reply": trace.reply or "",
        "elapsed_ms": int(round(sum(node["ms"] for node in nodes))),
        "steps": len(nodes),
        "tokens_total": _trace_tokens(trace),
        "model": trace.model or "",
        "prompt_version": trace.prompt_version or "",
        "reply_mode": trace.reply_mode or "",
        "tool_used": _trace_tools(trace),
        "nodes": nodes,
        # 以下字段来自 reply_meta.debug；旧 trace 没有 debug 时降级为空。
        "route": str(debug.get("route") or ""),
        "handling_mode": str(debug.get("handling_mode") or ""),
        "handoff": bool(debug.get("handoff")),
        "handoff_reason": str(debug.get("handoff_reason") or ""),
        "think_decision": str(debug.get("think_decision") or ""),
        "calls": _trace_calls(trace),
        "snapshots": _trace_snapshots(trace),
        "events": _trace_events(trace),
    }


def ensure_default_rubrics(db: Session) -> None:
    """评分项表一条都没有时写入默认两条；已有内容一律不动。"""
    if db.query(EvalRubric).count():
        return
    for spec in DEFAULT_RUBRICS:
        db.add(EvalRubric(**spec))
    db.commit()


# --- 聚合 ---


def _message_stats(db: Session) -> dict[str, dict[str, int]]:
    """每个会话的消息条数（按 role 分组）；评测会话不进 Observe。"""
    rows = (
        db.query(
            ConversationMessage.session_id,
            ConversationMessage.role,
            func.count(ConversationMessage.id),
        )
        .filter(not_eval_session(ConversationMessage.session_id))
        .group_by(ConversationMessage.session_id, ConversationMessage.role)
        .all()
    )
    stats: dict[str, dict[str, int]] = {}
    for session_id, role, count in rows:
        stats.setdefault(session_id, {})[role] = int(count)
    return stats


def _aggregate(
    session: ChatSession,
    traces: list[AgentTrace],
    msg_stat: dict[str, int],
    annotation: SessionAnnotation | None,
) -> dict:
    """一个会话汇总成一行；traces 已按时间升序，最后一条即最新。"""
    elapsed = 0
    tokens = 0
    tools: list[str] = []
    for trace in traces:
        elapsed += int(round(sum(node["ms"] for node in _trace_nodes(trace))))
        tokens += _trace_tokens(trace)
        for name in _trace_tools(trace):
            if name not in tools:
                tools.append(name)
    latest = traces[-1] if traces else None
    scores = dict(annotation.scores or {}) if annotation is not None else {}
    return {
        "session_id": session.session_id,
        "conversation_no": session.conversation_no or "",
        "request_summary": session.request_summary or "",
        "intent": session.intent or "",
        "handling_mode": session.handling_mode or "",
        "created_at": _iso(session.created_at),
        "last_message_at": _iso(session.last_message_at),
        "turn_count": int(msg_stat.get("bot", 0)),
        "trace_count": len(traces),
        "has_human_reply": int(msg_stat.get("agent", 0)) > 0,
        "elapsed_ms": elapsed,
        "tokens_total": tokens,
        "tool_used": tools,
        "model": (latest.model or "") if latest else "",
        "prompt_version": (latest.prompt_version or "") if latest else "",
        "annotated": annotation is not None,
        "scores": scores,
        "note": (annotation.note or "") if annotation is not None else "",
        "reference": (annotation.reference or "") if annotation is not None else "",
        "signal_keys": list(session.signal_keys or []),
    }


def _session_rows(db: Session) -> list[dict]:
    """全部会话的汇总行，按最后一条消息时间倒序；评测会话不进 Observe。"""
    sessions = (
        db.query(ChatSession)
        .filter(not_eval_session(ChatSession.session_id))
        .all()
    )
    traces = (
        db.query(AgentTrace)
        .order_by(AgentTrace.created_at, AgentTrace.id)
        .all()
    )
    annotations = (
        db.query(SessionAnnotation)
        .order_by(SessionAnnotation.created_at, SessionAnnotation.id)
        .all()
    )
    stats = _message_stats(db)

    traces_by_session: dict[str, list[AgentTrace]] = {}
    for trace in traces:
        traces_by_session.setdefault(trace.session_id, []).append(trace)
    # 标注按时间升序，最后一条即当前标注。
    latest_by_session: dict[str, SessionAnnotation] = {}
    for annotation in annotations:
        latest_by_session[annotation.session_id] = annotation

    rows = [
        _aggregate(
            session,
            traces_by_session.get(session.session_id, []),
            stats.get(session.session_id, {}),
            latest_by_session.get(session.session_id),
        )
        for session in sessions
    ]
    _mark_failed(rows, _correctness_fail_values(db))
    rows.sort(
        key=lambda row: (row["last_message_at"] or row["created_at"] or ""),
        reverse=True,
    )
    return rows


def _correctness_fail_values(db: Session) -> set[str]:
    """正确性评分项里算「不通过」的取值。

    评分项的选项可以在页面上改，所以口径跟选项的语气走，不写死取值；
    评分项不存在或没有失败档时退回默认的 fail。
    """
    rubric = db.query(EvalRubric).filter(EvalRubric.key == CORRECTNESS_KEY).first()
    if rubric is None:
        return {CORRECTNESS_FAIL}
    values = {
        str(option.get("value"))
        for option in (rubric.options or [])
        if isinstance(option, dict) and option.get("tone") == "bad"
    }
    return values or {CORRECTNESS_FAIL}


def _mark_failed(rows: list[dict], fail_values: set[str]) -> list[dict]:
    """给每一行标出是否「有问题」：已标注且正确性落在失败档。"""
    for row in rows:
        value = (row.get("scores") or {}).get(CORRECTNESS_KEY)
        row["failed"] = bool(row["annotated"] and value in fail_values)
    return rows


def _matches_status(row: dict, status: str) -> bool:
    if status == "pending":
        return not row["annotated"]
    if status == "annotated":
        return row["annotated"]
    if status == "failed":
        return bool(row.get("failed"))
    if status == "waiting_human":
        return row["handling_mode"] == "waiting_human"
    return True


def _session_row(db: Session, session_id: str) -> tuple[dict, list[AgentTrace]]:
    """单个会话的汇总行 + 它的 trace 列表。"""
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    traces = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.created_at, AgentTrace.id)
        .all()
    )
    annotation = (
        db.query(SessionAnnotation)
        .filter(SessionAnnotation.session_id == session_id)
        .order_by(SessionAnnotation.created_at.desc(), SessionAnnotation.id.desc())
        .first()
    )
    stats = _message_stats(db).get(session_id, {})
    row = _aggregate(session, traces, stats, annotation)
    _mark_failed([row], _correctness_fail_values(db))
    return row, traces


# --- 接口 ---


@router.get("/sessions")
def list_sessions(
    status: str = "",
    signal: str = "",
    limit: int = 50,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """线上会话列表：每行一个会话，含标注状态、信号标签与统计。"""
    if status not in STATUS_VALUES:
        raise HTTPException(
            status_code=422,
            detail=f"status 取值无效：{status}；可选 {'/'.join(STATUS_VALUES[1:])}",
        )
    rows = _session_rows(db)
    # counts 是全量统计，不受 status 与 limit 影响。
    counts = {
        "pending": sum(1 for row in rows if not row["annotated"]),
        "annotated": sum(1 for row in rows if row["annotated"]),
        "failed": sum(1 for row in rows if row["failed"]),
    }
    filtered = [row for row in rows if _matches_status(row, status)]
    if signal == "none":
        filtered = [row for row in filtered if not row["signal_keys"]]
    elif signal:
        filtered = [row for row in filtered if signal in row["signal_keys"]]
    if limit > 0:
        filtered = filtered[:limit]
    return {"sessions": filtered, "counts": counts}


@router.get("/sessions/{session_id}")
def session_detail(
    session_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """单个会话：消息流（含工具行）+ 每轮 trace + 历史标注。"""
    row, traces = _session_row(db, session_id)

    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id)
        .all()
    )
    actor_names = {
        user.id: user.name for user in db.query(User.id, User.name).all()
    }

    # 工具调用混进消息流：挂在它产出的那条 bot 消息前面。
    tool_rows: dict[int, list[dict]] = {}
    trace_by_message: dict[int, int] = {}
    for trace in traces:
        rows = _tool_calls(trace)
        if rows:
            tool_rows[trace.id] = rows
        reply_message_id = _debug_of(trace).get("reply_message_id")
        if reply_message_id:
            trace_by_message[int(reply_message_id)] = trace.id

    items: list[dict] = []
    placed_traces: set[int] = set()
    for message in messages:
        trace_id = None
        if message.role == "bot":
            trace_id = trace_by_message.get(message.id)
            if trace_id is not None:
                items.extend(tool_rows.get(trace_id, []))
                placed_traces.add(trace_id)
        label = {"user": "顾客", "bot": "Bot", "agent": "客服"}.get(message.role, message.role)
        if message.role == "agent":
            actor_name = actor_names.get(message.actor_id)
            if actor_name:
                label = f"{label} {actor_name}"
        items.append(
            {
                "seq": "",
                "role": message.role,
                "label": label,
                "content": message.content or "",
                "created_at": _iso(message.created_at),
                "tool_name": None,
                "trace_id": trace_id,
            }
        )
    # 找不到对应 bot 消息的 trace（极少见），工具行仍要出现，追加在末尾。
    for trace_id, rows in tool_rows.items():
        if trace_id not in placed_traces:
            items.extend(rows)
    for index, item in enumerate(items, start=1):
        item["seq"] = f"m{index}"

    annotations = (
        db.query(SessionAnnotation)
        .filter(SessionAnnotation.session_id == session_id)
        .order_by(SessionAnnotation.created_at.desc(), SessionAnnotation.id.desc())
        .all()
    )
    return {
        "session": row,
        "messages": items,
        "traces": [_trace_out(trace) for trace in traces],
        "annotations": [_annotation_out(annotation) for annotation in annotations],
    }


@router.post("/sessions/{session_id}/annotations")
def create_annotation(
    session_id: str,
    payload: AnnotationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """人工标注一次会话：各评分项的选择 + 批注 + 应该怎么答。"""
    if db.get(ChatSession, session_id) is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    # 新库还没写过评分项时先补默认两条，否则第一次标注必然报「评分项不存在」。
    ensure_default_rubrics(db)
    rubrics = db.query(EvalRubric).filter(EvalRubric.enabled.is_(True)).all()
    by_key = {rubric.key: rubric for rubric in rubrics}
    problems: list[str] = []
    for key, value in payload.scores.items():
        rubric = by_key.get(key)
        if rubric is None:
            problems.append(f"评分项 {key} 不存在或已停用")
            continue
        allowed = [
            str(option.get("value"))
            for option in (rubric.options or [])
            if isinstance(option, dict)
        ]
        if value not in allowed:
            problems.append(f"评分项 {key} 的取值 {value} 不在可选范围 {allowed}")
    # 标注允许为空：客服可以先判「通过 / 不通过」，回头再补细项和批注。
    if problems:
        raise HTTPException(status_code=422, detail="；".join(problems))

    annotation = SessionAnnotation(
        session_id=session_id,
        scores=dict(payload.scores),
        note=payload.note.strip(),
        reference=payload.reference.strip(),
        annotator_id=user.id,
        annotator_name=user.name,
    )
    db.add(annotation)
    db.commit()
    db.refresh(annotation)
    return {"annotation": _annotation_out(annotation)}


@router.get("/rubrics")
def list_rubrics(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """评分项列表，按展示顺序排。"""
    ensure_default_rubrics(db)
    rows = db.query(EvalRubric).order_by(EvalRubric.order, EvalRubric.id).all()
    return {"rubrics": [_rubric_out(rubric) for rubric in rows]}


@router.post("/rubrics")
def create_rubric(
    payload: RubricCreate,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """新建评分项；key 唯一。"""
    key = payload.key.strip()
    if not KEY_PATTERN.match(key):
        raise HTTPException(status_code=422, detail="key 只能包含字母、数字、下划线或连字符")
    if db.query(EvalRubric).filter(EvalRubric.key == key).first() is not None:
        raise HTTPException(status_code=409, detail=f"评分项 {key} 已存在")
    options = _check_options(payload.options)
    rubric = EvalRubric(
        key=key,
        name_zh=payload.name_zh.strip(),
        description=payload.description.strip(),
        options=options,
        required=payload.required,
        order=payload.order,
        enabled=True,
    )
    db.add(rubric)
    db.commit()
    db.refresh(rubric)
    return {"rubric": _rubric_out(rubric)}


@router.patch("/rubrics/{key}")
def patch_rubric(
    key: str,
    payload: RubricPatch,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """改评分项；options 传全量覆盖。"""
    rubric = db.query(EvalRubric).filter(EvalRubric.key == key).first()
    if rubric is None:
        raise HTTPException(status_code=404, detail=f"评分项 {key} 不存在")

    fields = payload.model_dump(exclude_unset=True)
    if "name_zh" in fields and fields["name_zh"] is not None:
        rubric.name_zh = fields["name_zh"].strip()
    if "description" in fields and fields["description"] is not None:
        rubric.description = fields["description"].strip()
    if "options" in fields and fields["options"] is not None:
        rubric.options = _check_options(payload.options)
    if "required" in fields and fields["required"] is not None:
        rubric.required = fields["required"]
    if "order" in fields and fields["order"] is not None:
        rubric.order = fields["order"]
    if "enabled" in fields and fields["enabled"] is not None:
        rubric.enabled = fields["enabled"]

    db.commit()
    db.refresh(rubric)
    return {"rubric": _rubric_out(rubric)}


def _check_options(options: list[RubricOption]) -> list[dict]:
    """选项的 value 不能空、不能重复。"""
    seen: list[str] = []
    result: list[dict] = []
    for option in options:
        value = option.value.strip()
        if not value:
            raise HTTPException(status_code=422, detail="选项 value 不能为空")
        if value in seen:
            raise HTTPException(status_code=422, detail=f"选项 {value} 重复")
        seen.append(value)
        result.append(_option_out(option.model_dump()))
    return result


# --- 评审队列与信号 ---


REVIEW_STATUSES = ("", "pending", "done", "dismissed")
REVIEW_SOURCES = ("", "signal", "manual", "sample")
DISMISS_REASONS = ("false_positive", "invalid_session", "duplicate", "other")


class QueuePatch(BaseModel):
    action: str
    dismiss_reason: str = ""
    dismiss_note: str = ""


class RuleUpdate(BaseModel):
    name_zh: str | None = None
    description: str | None = None
    enabled: bool | None = None
    params: dict | None = None


def _review_out(review: SessionReview, session: ChatSession | None) -> dict:
    """评审队列一行：队列状态 + 会话摘要（不拉消息与 trace，列表保持轻量）。"""
    return {
        "id": review.id,
        "session_id": review.session_id,
        "status": review.status,
        "source": review.source,
        "signal_keys": list(review.signal_keys or []),
        "dismiss_reason": review.dismiss_reason or "",
        "dismiss_note": review.dismiss_note or "",
        "completed_by": review.completed_by or "",
        "completed_at": _iso(review.completed_at),
        "created_at": _iso(review.created_at),
        "updated_at": _iso(review.updated_at),
        "session": (
            {
                "intent": session.intent or "",
                "request_summary": session.request_summary or "",
                "handling_mode": session.handling_mode or "",
                "last_message_at": _iso(session.last_message_at),
                "signal_keys": list(session.signal_keys or []),
            }
            if session is not None
            else None
        ),
    }


def _rule_out(rule: SignalRule) -> dict:
    return {
        "key": rule.key,
        "name_zh": rule.name_zh,
        "description": rule.description,
        "enabled": bool(rule.enabled),
        "params": dict(rule.params or {}),
        "sort_order": rule.sort_order,
        "updated_by": rule.updated_by or "",
        "updated_at": _iso(rule.updated_at),
    }


@router.get("/queue")
def list_queue(
    status: str = "",
    source: str = "",
    signal: str = "",
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """评审队列：按状态/来源/信号筛选；counts 是全量计数，不受筛选影响。"""
    if status not in REVIEW_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"status 取值无效：{status}；可选 {'/'.join(REVIEW_STATUSES[1:])}",
        )
    if source not in REVIEW_SOURCES:
        raise HTTPException(
            status_code=422,
            detail=f"source 取值无效：{source}；可选 {'/'.join(REVIEW_SOURCES[1:])}",
        )
    ensure_default_signal_rules(db)
    query = db.query(SessionReview).order_by(
        SessionReview.created_at.desc(), SessionReview.id.desc()
    )
    reviews = query.all()
    counts = {
        "pending": sum(1 for review in reviews if review.status == "pending"),
        "done": sum(1 for review in reviews if review.status == "done"),
        "dismissed": sum(1 for review in reviews if review.status == "dismissed"),
    }
    sessions = {
        session.session_id: session
        for session in db.query(ChatSession).filter(
            not_eval_session(ChatSession.session_id)
        )
    }
    rows: list[dict] = []
    for review in reviews:
        if status and review.status != status:
            continue
        if source and review.source != source:
            continue
        if signal and signal not in (review.signal_keys or []):
            continue
        # 评测会话不进队列；会话被删的脏记录也跳过。
        if is_eval_session(review.session_id):
            continue
        session = sessions.get(review.session_id)
        if session is None:
            continue
        rows.append(_review_out(review, session))
    return {"queue": rows, "counts": counts}


@router.post("/queue/{session_id}")
def enqueue_session(
    session_id: str,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """手动入队：会话已在队列时不重复创建。"""
    if is_eval_session(session_id):
        raise HTTPException(status_code=422, detail="评测会话不进评审队列")
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    existing = (
        db.query(SessionReview).filter(SessionReview.session_id == session_id).first()
    )
    if existing is not None:
        return {"review": _review_out(existing, session), "created": False}
    review = SessionReview(
        session_id=session_id,
        status="pending",
        source="manual",
        signal_keys=list(session.signal_keys or []),
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return {"review": _review_out(review, session), "created": True}


@router.patch("/queue/{session_id}")
def patch_queue_item(
    session_id: str,
    payload: QueuePatch,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("agent", "supervisor")),
):
    """队列状态流转：complete（已评审）/ dismiss（忽略，必选原因）/ restore（恢复）。"""
    review = (
        db.query(SessionReview).filter(SessionReview.session_id == session_id).first()
    )
    if review is None:
        raise HTTPException(status_code=404, detail="该会话不在评审队列里")

    if payload.action == "complete":
        if review.status != "pending":
            raise HTTPException(
                status_code=409, detail=f"只有待处理的会话能提交评审，当前 {review.status}"
            )
        review.status = "done"
        review.completed_by = user.name
        review.completed_at = datetime.utcnow()
    elif payload.action == "dismiss":
        if review.status != "pending":
            raise HTTPException(
                status_code=409, detail=f"只有待处理的会话能忽略，当前 {review.status}"
            )
        reason = payload.dismiss_reason.strip()
        if reason not in DISMISS_REASONS:
            raise HTTPException(
                status_code=422,
                detail=f"忽略原因无效：{reason or '（未选择）'}；可选 {'/'.join(DISMISS_REASONS)}",
            )
        review.status = "dismissed"
        review.dismiss_reason = reason
        review.dismiss_note = payload.dismiss_note.strip()
    elif payload.action == "restore":
        if review.status != "dismissed":
            raise HTTPException(
                status_code=409, detail=f"只有已忽略的会话能恢复，当前 {review.status}"
            )
        review.status = "pending"
        review.dismiss_reason = None
        review.dismiss_note = None
    else:
        raise HTTPException(
            status_code=422,
            detail=f"action 取值无效：{payload.action}；可选 complete/dismiss/restore",
        )

    db.commit()
    db.refresh(review)
    session = db.get(ChatSession, session_id)
    return {"review": _review_out(review, session)}


@router.get("/signals/stats")
def signals_stats(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """按信号统计：命中会话数、入队数、误报数（因误报被忽略的队列记录数）。"""
    ensure_default_signal_rules(db)
    rules = load_rules(db)
    sessions = (
        db.query(ChatSession)
        .filter(not_eval_session(ChatSession.session_id))
        .all()
    )
    reviews = db.query(SessionReview).all()
    stats = []
    for rule in rules:
        key = rule["key"]
        stats.append(
            {
                "key": key,
                "name_zh": rule["name_zh"],
                "enabled": rule["enabled"],
                "hits": sum(
                    1 for session in sessions if key in (session.signal_keys or [])
                ),
                "enqueued": sum(
                    1 for review in reviews if key in (review.signal_keys or [])
                ),
                "false_positives": sum(
                    1
                    for review in reviews
                    if review.status == "dismissed"
                    and review.dismiss_reason == "false_positive"
                    and key in (review.signal_keys or [])
                ),
            }
        )
    return {"signals": stats}


@router.get("/signals/rules")
def list_signal_rules(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """信号规则列表；表为空时先补默认六条。"""
    ensure_default_signal_rules(db)
    rows = (
        db.query(SignalRule).order_by(SignalRule.sort_order, SignalRule.key).all()
    )
    return {"rules": [_rule_out(rule) for rule in rows]}


@router.put("/signals/rules/{key}")
def update_signal_rule(
    key: str,
    payload: RuleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
):
    """改信号规则（启停 / 参数 / 词表），仅主管；key 不存在 → 404。改完全量重算信号。"""
    rule = db.get(SignalRule, key)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"信号规则 {key} 不存在")
    if payload.name_zh is not None:
        rule.name_zh = payload.name_zh.strip()
    if payload.description is not None:
        rule.description = payload.description.strip()
    if payload.enabled is not None:
        rule.enabled = payload.enabled
    if payload.params is not None:
        rule.params = payload.params
    rule.updated_by = user.name
    db.commit()
    db.refresh(rule)
    # 规则改了就让存量会话的信号标记立即对齐新口径（含自动入队/移出），不等下一轮 trace。
    reevaluate_all(db)
    return {"rule": _rule_out(rule)}


@router.post("/signals/backfill")
def signals_backfill(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
):
    """一次性给存量会话补算 signal_keys；只处理还没评估过的。"""
    return {"processed": backfill_signals(db)}
