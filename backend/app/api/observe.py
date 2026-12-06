"""Observe：线上真实会话回溯 + 人工标注。

会话列表直接查库（chat_sessions + agent_traces + conversation_messages），
把每轮的工具调用混进消息流 —— LangSmith 的 trajectory 就是这么展示的。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    AgentTrace,
    ChatSession,
    ConversationEvent,
    ConversationMessage,
    DiagnosisTicket,
    EvalDataset,
    EvalExample,
    EvalRubric,
    SessionAnnotation,
    SessionReview,
    SignalRule,
    User,
)
from ..security import get_current_user, require_feature, require_roles
from ..services.diagnosis import ticket_no
from ..services.problem_tags import evaluate_problem_tags, tag_catalog
from ..services.repliers import reply_summary
from ..services.signal_catalog import GROUP_LABELS, signal_by_key
from ..services.signals import (
    backfill_signals,
    ensure_default_signal_rules,
    load_rules,
    reevaluate_all,
    reevaluate_session,
)
from ..services.tickets import is_eval_session, not_eval_session
from .eval_datasets import EvalExampleCreate, create_example_row

router = APIRouter(prefix="/api/observe", tags=["observe"])

# status 取值；correctness 的失败档固定为 fail，列表按它统计「不通过」。
STATUS_VALUES = ("", "pending", "annotated", "failed", "waiting_human")
REPLY_MODE_VALUES = ("", "ai", "human", "mixed", "none")
DATE_FIELDS = ("last", "created")
# 库里的时间统一按 UTC 存，列表的日期筛选按北京时间切天。
CST = timezone(timedelta(hours=8))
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
    """库里的时间统一是 UTC（naive），输出时补 Z，前端按本地时区换算。"""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    text = value.isoformat()
    if value.tzinfo is None:
        text += "Z"
    return text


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
    messages: list[ConversationMessage] | None = None,
    names: dict[int, str] | None = None,
) -> dict:
    """一个会话汇总成一行；traces 已按时间升序，最后一条即最新。"""
    elapsed = 0
    tokens = 0
    tools: list[str] = []
    knowledge_miss = False
    for trace in traces:
        elapsed += int(round(sum(node["ms"] for node in _trace_nodes(trace))))
        tokens += _trace_tokens(trace)
        for name in _trace_tools(trace):
            if name not in tools:
                tools.append(name)
        if not knowledge_miss:
            # 检索工具调了但没带回任何结果要点，按「未检索到知识」算。
            knowledge_miss = any(
                row["tool_name"] == "search_knowledge"
                and not row["tool_result_summary"]
                for row in _tool_calls(trace)
            )
    latest = traces[-1] if traces else None
    scores = dict(annotation.scores or {}) if annotation is not None else {}
    reply = reply_summary(
        ((message.role, message.actor_id) for message in (messages or [])),
        names or {},
    )
    return {
        "session_id": session.session_id,
        "owner_id": session.owner_id,
        "conversation_no": session.conversation_no or "",
        # 会话从哪个入口进来：web / wecom / feishu / miniapp。
        "channel": session.channel or "web",
        "request_summary": session.request_summary or "",
        "intent": session.intent or "",
        "handling_mode": session.handling_mode or "",
        "created_at": _iso(session.created_at),
        "last_message_at": _iso(session.last_message_at),
        "turn_count": int(msg_stat.get("bot", 0)),
        "trace_count": len(traces),
        "has_human_reply": reply["human_reply_count"] > 0,
        # 谁在回复：ai / human / mixed / none，以及参与的人工客服与最后回复人。
        **reply,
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
        "problem_tags": evaluate_problem_tags(
            session, traces, messages or [], knowledge_miss=knowledge_miss
        ),
    }


def _session_messages(db: Session) -> dict[str, list[ConversationMessage]]:
    """每个会话的消息（按时间升序），用来算问题标签。"""
    rows = (
        db.query(ConversationMessage)
        .filter(not_eval_session(ConversationMessage.session_id))
        .order_by(ConversationMessage.id)
        .all()
    )
    grouped: dict[str, list[ConversationMessage]] = {}
    for message in rows:
        grouped.setdefault(message.session_id, []).append(message)
    return grouped


def _session_rows(db: Session, owner_id: int | None = None) -> list[dict]:
    """会话汇总行，按最后一条消息时间倒序；评测会话不进 Observe。

    owner_id 不为空时只算这个人名下的会话（客服看自己的历史用）。
    """
    query = db.query(ChatSession).filter(not_eval_session(ChatSession.session_id))
    if owner_id is not None:
        # 我名下 + 我经手过的（改派走之后仍留在自己的历史里）。
        handled = select(ConversationEvent.session_id).where(
            ConversationEvent.actor_id == owner_id
        )
        query = query.filter(
            or_(ChatSession.owner_id == owner_id, ChatSession.session_id.in_(handled))
        )
    sessions = query.all()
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
    messages = _session_messages(db)
    names = {user.id: user.name for user in db.query(User.id, User.name).all()}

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
            messages.get(session.session_id, []),
            names,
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


def _local_day(value: str | None) -> str:
    """库里是 UTC ISO；按北京时间切天，跟界面显示的日期一致。"""
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value[:10]
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(CST).date().isoformat()


def _snippet(text: str, needle: str, before: int = 8, after: int = 30) -> str:
    """截命中词前后一小段：前面少留、后面多留，列表里第一眼能看到关键词。"""
    index = text.lower().find(needle)
    if index < 0:
        return text[: before + after]
    start = max(0, index - before)
    end = min(len(text), index + len(needle) + after)
    head = "…" if start > 0 else ""
    tail = "…" if end < len(text) else ""
    return f"{head}{text[start:end]}{tail}"


def _match_session(
    row: dict,
    messages: list[ConversationMessage],
    actors: dict[int, User],
    keyword: str,
) -> dict | None:
    """一次检索覆盖四类目标，按「越具体越优先」返回第一个命中点。

    会话号 > 客服姓名/工号 > 顾客原话 > 我方回复 > 摘要/意图。
    命中消息带 message_id，前端打开抽屉后直接定位到那句。
    """
    if not keyword:
        return None

    conversation_no = row.get("conversation_no") or ""
    if conversation_no and keyword in conversation_no.lower():
        return {"kind": "conversation_no", "text": conversation_no, "message_id": None}

    # 负责人即使没发言也算「服务客服」，先查他，再查真正回过话的人。
    def actor_hit(actor: User | None) -> dict | None:
        if actor is None:
            return None
        name = (actor.name or "").lower()
        employee_no = (actor.employee_no or "").lower()
        if (name and keyword in name) or (employee_no and keyword in employee_no):
            text = actor.name or ""
            if actor.employee_no:
                text = f"{text} · 工号 {actor.employee_no}"
            return {"kind": "agent", "text": text, "message_id": None}
        return None

    owner_hit = actor_hit(actors.get(row.get("owner_id")))
    if owner_hit is not None:
        return owner_hit

    for message in messages:
        if message.role != "agent":
            continue
        hit = actor_hit(actors.get(message.actor_id))
        if hit is not None:
            return hit

    for message in messages:
        if message.role == "user" and keyword in (message.content or "").lower():
            return {
                "kind": "customer",
                "text": _snippet(message.content or "", keyword),
                "message_id": message.id,
            }

    for message in messages:
        if message.role in ("bot", "agent") and keyword in (message.content or "").lower():
            return {
                "kind": "reply",
                "text": _snippet(message.content or "", keyword),
                "message_id": message.id,
            }

    summary = row.get("request_summary") or ""
    if keyword in summary.lower():
        return {"kind": "summary", "text": _snippet(summary, keyword), "message_id": None}

    intent = row.get("intent") or ""
    if keyword in intent.lower():
        return {"kind": "intent", "text": intent, "message_id": None}
    return None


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
    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id)
        .all()
    )
    names = {user.id: user.name for user in db.query(User.id, User.name).all()}
    row = _aggregate(session, traces, stats, annotation, messages, names)
    _mark_failed([row], _correctness_fail_values(db))
    return row, traces


# --- 接口 ---


@router.get("/sessions")
def list_sessions(
    q: str = "",
    status: str = "",
    signal: str = "",
    reply_mode: str = "",
    agent_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    date_field: str = "last",
    limit: int = 50,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor", "agent")),
):
    """线上会话列表：关键词检索 + 多条件筛选，每行一个会话。

    q 一次覆盖会话号、顾客/客服原话、客服姓名与工号；
    过滤放在服务端做，因为消息正文在库里，前端拿不全。
    """
    if status not in STATUS_VALUES:
        raise HTTPException(
            status_code=422,
            detail=f"status 取值无效：{status}；可选 {'/'.join(STATUS_VALUES[1:])}",
        )
    if reply_mode not in REPLY_MODE_VALUES:
        raise HTTPException(
            status_code=422,
            detail=f"reply_mode 取值无效：{reply_mode}；可选 {'/'.join(REPLY_MODE_VALUES[1:])}",
        )
    if date_field not in DATE_FIELDS:
        date_field = "last"

    rows = _session_rows(db, user.id if user.role == "agent" else None)
    # counts 是全量统计，不受任何筛选与 limit 影响。
    counts = {
        "pending": sum(1 for row in rows if not row["annotated"]),
        "annotated": sum(1 for row in rows if row["annotated"]),
        "failed": sum(1 for row in rows if row["failed"]),
    }

    # 正文检索与客服筛选要读消息；一次查完再按会话分组，避免逐条会话查库。
    message_rows = (
        db.query(
            ConversationMessage.session_id,
            ConversationMessage.id,
            ConversationMessage.role,
            ConversationMessage.content,
            ConversationMessage.actor_id,
        )
        .order_by(ConversationMessage.id)
        .all()
    )
    messages_by_session: dict[str, list] = {}
    for message in message_rows:
        messages_by_session.setdefault(message.session_id, []).append(message)

    actors = {actor.id: actor for actor in db.query(User).all()}
    # 行上带负责人姓名：没发言也算这次会话的服务客服。
    for row in rows:
        owner = actors.get(row.get("owner_id"))
        row["owner_name"] = (owner.name or "") if owner is not None else ""
        row["owner_employee_no"] = (owner.employee_no or "") if owner is not None else ""

    # 客服下拉：负责过这些会话的人（没发言也算）+ 真正回过话的人，附带回复条数。
    visible_ids = {row["session_id"] for row in rows}
    agent_counter: dict[int, int] = {}
    for row in rows:
        owner_id = row.get("owner_id")
        if owner_id in actors:
            agent_counter.setdefault(owner_id, 0)
    for session_id, session_messages in messages_by_session.items():
        if session_id not in visible_ids:
            continue
        for message in session_messages:
            if message.role == "agent" and message.actor_id in actors:
                agent_counter[message.actor_id] = agent_counter.get(message.actor_id, 0) + 1
    agents = [
        {
            "id": actor.id,
            "name": actor.name or "",
            "employee_no": actor.employee_no or "",
            "reply_count": agent_counter[actor.id],
        }
        for actor in actors.values()
        if actor.id in agent_counter
    ]
    agents.sort(key=lambda item: (item["name"], item["employee_no"]))

    keyword = q.strip().lower()
    filtered: list[dict] = []
    for row in rows:
        if not _matches_status(row, status):
            continue
        if signal == "none":
            if row["signal_keys"]:
                continue
        elif signal and signal not in row["signal_keys"]:
            continue
        if reply_mode and row["reply_mode"] != reply_mode:
            continue

        session_messages = messages_by_session.get(row["session_id"], [])
        if agent_id is not None:
            served = row.get("owner_id") == agent_id or any(
                message.role == "agent" and message.actor_id == agent_id
                for message in session_messages
            )
            if not served:
                continue

        day = _local_day(row["last_message_at"] if date_field == "last" else row["created_at"])
        if date_from and (not day or day < date_from):
            continue
        if date_to and (not day or day > date_to):
            continue

        match = _match_session(row, session_messages, actors, keyword)
        if keyword and match is None:
            continue
        row["match"] = match
        filtered.append(row)

    if limit > 0:
        filtered = filtered[:limit]
    return {
        "sessions": filtered,
        "counts": counts,
        "tag_catalog": tag_catalog(),
        "agents": agents,
    }


def build_session_detail(db: Session, session_id: str) -> dict:
    """单个会话的完整回放：消息流（含工具行）+ 每轮 trace + 历史标注。"""
    row, traces = _session_row(db, session_id)

    messages = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id)
        .all()
    )
    actor_rows = db.query(User.id, User.name, User.employee_no).all()
    actors = {row.id: row for row in actor_rows}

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
        actor = actors.get(message.actor_id) if message.role == "agent" else None
        if actor is not None and actor.name:
            label = f"客服 {actor.name}"
        items.append(
            {
                "seq": "",
                "id": message.id,
                "role": message.role,
                "label": label,
                # 每句话的发言人：人工客服带姓名与工号，AI 由前端按 role 标注。
                "actor": (
                    {
                        "id": actor.id,
                        "name": actor.name or "",
                        "employee_no": actor.employee_no or "",
                    }
                    if actor is not None
                    else None
                ),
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

    # 参与客服名单：谁回过、回了多少条、首末时间；负责人没发言也登记。
    participants: dict[int | None, dict] = {}
    for message in messages:
        if message.role != "agent":
            continue
        actor = actors.get(message.actor_id)
        key = actor.id if actor is not None else None
        entry = participants.get(key)
        if entry is None:
            entry = {
                "id": key,
                "name": (actor.name if actor is not None else "") or "未登记客服",
                "employee_no": (actor.employee_no if actor is not None else "") or "",
                "reply_count": 0,
                "first_at": _iso(message.created_at),
                "last_at": _iso(message.created_at),
                "owner": False,
            }
            participants[key] = entry
        entry["reply_count"] += 1
        entry["last_at"] = _iso(message.created_at)

    session_row = db.get(ChatSession, session_id)
    owner = (
        actors.get(session_row.owner_id)
        if session_row is not None and session_row.owner_id
        else None
    )
    if owner is not None:
        if owner.id not in {entry["id"] for entry in participants.values()}:
            participants[owner.id] = {
                "id": owner.id,
                "name": owner.name or "",
                "employee_no": owner.employee_no or "",
                "reply_count": 0,
                "first_at": None,
                "last_at": None,
                "owner": True,
            }
        for entry in participants.values():
            if entry["id"] == owner.id:
                entry["owner"] = True

    participant_list = sorted(
        participants.values(),
        key=lambda entry: (not entry["owner"], entry["first_at"] or ""),
    )

    # 这条会话在诊断里的状态 + 已经转过的评测用例，抽屉上直接给结果。
    ticket_row = (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.session_id == session_id)
        .first()
    )
    ticket = None
    if ticket_row is not None:
        ticket_assignee = (
            db.get(User, ticket_row.assignee_id) if ticket_row.assignee_id else None
        )
        ticket = {
            "id": ticket_row.id,
            "ticket_no": ticket_no(ticket_row),
            "status": ticket_row.status,
            "assignee_name": (ticket_assignee.name if ticket_assignee is not None else "") or "",
        }

    example_rows = (
        db.query(EvalExample)
        .filter(EvalExample.source_session_id == session_id)
        .order_by(EvalExample.created_label.desc(), EvalExample.id.desc())
        .all()
    )
    dataset_ids = {example.dataset_id for example in example_rows}
    dataset_names = {
        dataset.id: dataset.name
        for dataset in db.query(EvalDataset).filter(EvalDataset.id.in_(dataset_ids)).all()
    } if dataset_ids else {}
    eval_examples = [
        {
            "id": example.id,
            "name": example.name,
            "dataset_id": example.dataset_id,
            "dataset_name": dataset_names.get(example.dataset_id, "") or example.dataset_id,
            "created_at": example.created_label or None,
        }
        for example in example_rows
    ]

    return {
        "session": row,
        "messages": items,
        "participants": participant_list,
        "ticket": ticket,
        "eval_examples": eval_examples,
        "traces": [_trace_out(trace) for trace in traces],
        "annotations": [_annotation_out(annotation) for annotation in annotations],
    }


@router.get("/sessions/{session_id}")
def session_detail(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor", "agent")),
):
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    # 客服只能翻自己名下或经手过的会话，别人的会话不给看。
    if user.role == "agent" and session.owner_id != user.id:
        handled = (
            db.query(ConversationEvent.id)
            .filter(
                ConversationEvent.session_id == session_id,
                ConversationEvent.actor_id == user.id,
            )
            .first()
        )
        if handled is None:
            raise HTTPException(status_code=403, detail="没有权限查看该会话")
    return build_session_detail(db, session_id)


@router.post("/sessions/{session_id}/eval-example", status_code=201)
def create_session_example(
    session_id: str,
    payload: EvalExampleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_feature("diagnosis_eval")),
):
    """把一条历史会话直接转成评测用例；同一会话在同一评测集只能转一次。"""
    session = db.get(ChatSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if user.role == "agent" and session.owner_id != user.id:
        raise HTTPException(status_code=403, detail="只能把自己名下的会话转成用例")

    duplicate = (
        db.query(EvalExample)
        .filter(
            EvalExample.source_session_id == session_id,
            EvalExample.dataset_id == payload.dataset_id,
        )
        .first()
    )
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="这条会话已经加入过这个评测集")

    data = payload.model_copy(
        update={
            "source": "历史会话",
            "source_session_id": session_id,
            "creator": payload.creator.strip() or user.name or "",
        }
    )
    example = create_example_row(db, data, version_note="历史会话转入")
    db.commit()
    db.refresh(example)
    dataset = db.get(EvalDataset, example.dataset_id)
    return {
        "example": {
            "id": example.id,
            "name": example.name,
            "dataset_id": example.dataset_id,
            "dataset_name": (dataset.name if dataset is not None else "") or example.dataset_id,
        }
    }


@router.post("/sessions/{session_id}/annotations")
def create_annotation(
    session_id: str,
    payload: AnnotationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
):
    """评分项列表，按展示顺序排。"""
    ensure_default_rubrics(db)
    rows = db.query(EvalRubric).order_by(EvalRubric.order, EvalRubric.id).all()
    return {"rubrics": [_rubric_out(rubric) for rubric in rows]}


@router.post("/rubrics")
def create_rubric(
    payload: RubricCreate,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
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


def _clean_signal_params(key: str, params: dict) -> dict:
    """按信号目录里的 params_schema 校验，避免把会算坏信号的脏值落库。"""
    spec = signal_by_key(key)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"信号规则 {key} 不存在")
    schema = spec.get("params_schema") or []
    if not schema:
        return {}
    allowed = {field["name"] for field in schema}
    extra = set(params or {}) - allowed
    if extra:
        raise HTTPException(status_code=422, detail=f"不认识的参数：{', '.join(sorted(extra))}")

    cleaned: dict = {}
    for field in schema:
        name = field["name"]
        label = field.get("label") or name
        kind = field.get("kind")
        value = (params or {}).get(name, field.get("default"))
        if kind == "int":
            if isinstance(value, bool):
                raise HTTPException(status_code=422, detail=f"{label}要是整数")
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail=f"{label}要是整数")
            if field.get("min") is not None and number < field["min"]:
                raise HTTPException(status_code=422, detail=f"{label}不能小于 {field['min']}")
            if field.get("max") is not None and number > field["max"]:
                raise HTTPException(status_code=422, detail=f"{label}不能大于 {field['max']}")
            cleaned[name] = number
        elif kind == "float":
            if isinstance(value, bool):
                raise HTTPException(status_code=422, detail=f"{label}要是数字")
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail=f"{label}要是数字")
            if field.get("min") is not None and number < field["min"]:
                raise HTTPException(status_code=422, detail=f"{label}不能小于 {field['min']}")
            if field.get("max") is not None and number > field["max"]:
                raise HTTPException(status_code=422, detail=f"{label}不能大于 {field['max']}")
            cleaned[name] = round(number, 4)
        elif kind == "keywords":
            if not isinstance(value, list):
                raise HTTPException(status_code=422, detail=f"{label}要是字符串数组")
            words: list[str] = []
            for item in value:
                if not isinstance(item, str):
                    raise HTTPException(status_code=422, detail=f"{label}里只能放字符串")
                word = item.strip()
                if word and word not in words:
                    words.append(word)
            if not words:
                raise HTTPException(status_code=422, detail=f"{label}至少保留一个词")
            if len(words) > 200:
                raise HTTPException(status_code=422, detail=f"{label}最多 200 个词")
            cleaned[name] = words
        elif kind == "bool":
            if not isinstance(value, bool):
                raise HTTPException(status_code=422, detail=f"{label}要是开关值")
            cleaned[name] = value
        else:
            raise HTTPException(status_code=422, detail=f"{label}的参数类型不支持")
    return cleaned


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


def _rule_out(rule: dict) -> dict:
    """页面用的规则行：目录字段 + 库里的启停/参数/更新人。"""
    return {
        "key": rule["key"],
        "name_zh": rule["name_zh"],
        "description": rule["description"],
        "enabled": bool(rule["enabled"]),
        "params": dict(rule.get("params") or {}),
        "sort_order": rule.get("sort_order", 0),
        "group": rule.get("group", ""),
        "group_label": GROUP_LABELS.get(rule.get("group", ""), ""),
        "diagnosis_tag": rule.get("diagnosis_tag", ""),
        "diagnosis_label": rule.get("diagnosis_label", ""),
        "params_schema": list(rule.get("params_schema") or []),
        "updated_by": rule.get("updated_by", ""),
        "updated_at": (
            _iso(rule.get("updated_at"))
            if isinstance(rule.get("updated_at"), datetime)
            else (rule.get("updated_at") or "")
        ),
    }


@router.get("/queue")
def list_queue(
    status: str = "",
    source: str = "",
    signal: str = "",
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(require_roles("supervisor")),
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
    user: User = Depends(require_roles("supervisor")),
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
    _user: User = Depends(get_current_user),
):
    """按信号统计：当前命中会话数、已进诊断工单数、诊断里被忽略数。"""
    ensure_default_signal_rules(db)
    rules = load_rules(db)
    sessions = (
        db.query(ChatSession)
        .filter(not_eval_session(ChatSession.session_id))
        .all()
    )
    tickets = (
        db.query(DiagnosisTicket)
        .filter(not_eval_session(DiagnosisTicket.session_id))
        .all()
    )
    stats = []
    for rule in rules:
        key = rule["key"]
        tag = rule.get("diagnosis_tag") or key
        diagnosed = sum(
            1 for ticket in tickets if tag in (ticket.problem_tags or [])
        )
        dismissed = sum(
            1
            for ticket in tickets
            if ticket.status == "dismissed"
            and tag in (ticket.problem_tags or [])
        )
        stats.append(
            {
                "key": key,
                "name_zh": rule["name_zh"],
                "enabled": rule["enabled"],
                "hits": sum(
                    1 for session in sessions if key in (session.signal_keys or [])
                ),
                "diagnosed": diagnosed,
                "dismissed": dismissed,
                # 兼容旧前端字段：入队=已进诊断，误报=诊断里已忽略。
                "enqueued": diagnosed,
                "false_positives": dismissed,
            }
        )
    return {"signals": stats}


@router.get("/signals/rules")
def list_signal_rules(
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """信号规则列表：目录 + 库里的启停/参数，表里缺的规则自动补齐。"""
    ensure_default_signal_rules(db)
    rules = load_rules(db)
    return {"rules": [_rule_out(rule) for rule in rules]}


@router.put("/signals/rules/{key}")
def update_signal_rule(
    key: str,
    payload: RuleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """改信号规则（启停 / 参数 / 词表），按「信号管理」权限判；key 不存在 → 404。改完全量重算信号。"""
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
        rule.params = _clean_signal_params(key, payload.params)
    rule.updated_by = user.name
    db.commit()
    # 规则改了就让存量会话的信号标记和诊断工单立即对齐新口径，不等下一轮 trace。
    reevaluate_all(db)
    current = next(item for item in load_rules(db) if item["key"] == key)
    return {"rule": _rule_out(current)}


@router.post("/signals/backfill")
def signals_backfill(
    force: bool = True,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """补算存量会话：默认全量重算，新增信号后也能把老会话对齐。"""
    return {"processed": backfill_signals(db, force=force)}
