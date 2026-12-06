"""观察信号：按可配置规则给会话打信号标记，并自动送入会话问题诊断。

和旧版的区别：
- 信号目录统一在 `signal_catalog.py`，不再把阈值、词表写死在判定函数里；
- 命中后直接创建 / 更新 `diagnosis_tickets`，不再产生没人消费的 `session_reviews`；
- 参数从 `signal_rules.params` 读，页面按 schema 渲染，改完立即重算存量会话。
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from ..models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    SignalRule,
    Ticket,
)
from .problem_tags import knowledge_miss_from_traces
from .signal_catalog import (
    DEFAULT_NEGATIVE_KEYWORDS,
    SIGNALS,
    default_params,
    default_rules,
    diagnosis_tag_for,
)

# 评测会话前缀：与 services.tickets 同一口径；这里不 import tickets，避免循环依赖。
EVAL_SESSION_PREFIX = "EVAL-"

# 顾客消息归一化：去标点空白、转小写，用于「重复追问」的确定性粗判。
_NORMALIZE_RE = re.compile(r"[\s，。？！、,.?!;；:：\"'“”‘’()（）\[\]【】]+")
_PHONE_RE = re.compile(r"1[3-9]\d{9}")

DEFAULT_SIGNAL_RULES = default_rules()


def ensure_default_signal_rules(db: Session) -> None:
    """把目录里新增的信号补进库；已有规则一律不动，避免覆盖用户改过的参数。"""
    existing = {row.key: row for row in db.query(SignalRule).all()}
    changed = False
    for spec in SIGNALS:
        row = existing.get(spec["key"])
        if row is None:
            db.add(
                SignalRule(
                    key=spec["key"],
                    name_zh=spec["name_zh"],
                    description=spec["description"],
                    enabled=True,
                    params=default_params(spec["key"]),
                    sort_order=spec["sort_order"],
                )
            )
            changed = True
            continue
        # 老数据补空字段，不覆盖人工改过的文案。
        if not row.name_zh:
            row.name_zh = spec["name_zh"]
            changed = True
        if not row.description:
            row.description = spec["description"]
            changed = True
    if changed:
        db.flush()


def load_rules(db: Session) -> list[dict]:
    """合并目录默认值与库内规则；库里有哪条就覆盖哪条，参数缺字段补默认。"""
    ensure_default_signal_rules(db)
    rows = {row.key: row for row in db.query(SignalRule).all()}
    merged: list[dict] = []
    for spec in SIGNALS:
        row = rows.get(spec["key"])
        params = default_params(spec["key"])
        if row is not None:
            params.update(dict(row.params or {}))
        merged.append(
            {
                "key": spec["key"],
                "name_zh": spec["name_zh"],
                "description": spec["description"],
                "enabled": bool(row.enabled) if row is not None else True,
                "params": params,
                "sort_order": row.sort_order if row is not None else spec["sort_order"],
                "group": spec["group"],
                "diagnosis_tag": spec["diagnosis_tag"],
                "diagnosis_label": spec["diagnosis_label"],
                "params_schema": spec["params_schema"],
                "updated_by": (row.updated_by or "") if row is not None else "",
                "updated_at": row.updated_at if row is not None else None,
            }
        )
    return merged


def _stable_bucket(session_id: str) -> int:
    """会话 → 0..99 的稳定桶；用 md5 而不是内置 hash（PYTHONHASHSEED 会让重跑结果漂移）。"""
    digest = hashlib.md5(session_id.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def _messages(db: Session, session_id: str) -> list[ConversationMessage]:
    return (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )


def _texts(messages: list[ConversationMessage], role: str) -> list[str]:
    return [
        (message.content or "").strip()
        for message in messages
        if message.role == role and (message.content or "").strip()
    ]


def _times(messages: list[ConversationMessage], role: str) -> list[datetime]:
    return [
        message.created_at
        for message in messages
        if message.role == role and isinstance(message.created_at, datetime)
    ]


def _has_any(texts: list[str], keywords: list[str]) -> bool:
    return any(keyword and keyword in text for text in texts for keyword in keywords)


def _check_handoff(session: ChatSession) -> bool:
    return (session.handling_mode or "") in ("waiting_human", "human")


def _check_tool_error(traces: list[AgentTrace]) -> bool:
    for trace in traces:
        debug = (trace.reply_meta or {}).get("debug") or {}
        for event in debug.get("events") or []:
            if not isinstance(event, dict) or event.get("type") != "tool_result":
                continue
            payload = event.get("payload")
            if isinstance(payload, dict) and (payload.get("error") or payload.get("ok") is False):
                return True
        observations = (
            ((debug.get("snapshots") or {}).get("turn_run") or {}).get("observations") or []
        )
        for observation in observations:
            if isinstance(observation, dict) and observation.get("ok") is False:
                return True
    return False


def _check_repeat_question(
    messages: list[ConversationMessage], threshold: int
) -> bool:
    counts = Counter(
        text
        for text in (
            _NORMALIZE_RE.sub("", content).lower()
            for content in _texts(messages, "user")
        )
        if text
    )
    return any(count >= threshold for count in counts.values())


def _check_ticket_rejected(db: Session, session_id: str) -> bool:
    return (
        db.query(Ticket.id)
        .filter(Ticket.session_id == session_id, Ticket.status == "rejected")
        .first()
        is not None
    )


def _check_negative_feedback(
    messages: list[ConversationMessage], keywords: list[str]
) -> bool:
    return _has_any(_texts(messages, "user"), keywords)


def _check_low_confidence(traces: list[AgentTrace], threshold: float) -> bool:
    return any(
        isinstance(trace.confidence, (int, float))
        and trace.confidence < threshold
        for trace in traces
    )


def _check_fact_error(traces: list[AgentTrace]) -> bool:
    for trace in traces:
        verify = trace.verify_result
        if isinstance(verify, dict) and verify.get("passed") is False:
            return True
    return False


def _check_no_knowledge(traces: list[AgentTrace]) -> bool:
    return knowledge_miss_from_traces(traces)


def _similar(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _check_ai_repeat(
    traces: list[AgentTrace], ratio: float, min_chars: int
) -> bool:
    replies = [(trace.reply or "").strip() for trace in traces]
    for previous, current in zip(replies, replies[1:]):
        if len(current) < min_chars:
            continue
        if _similar(previous, current) >= ratio:
            return True
    return False


def _check_escalation(
    messages: list[ConversationMessage], keywords: list[str], min_customer_turns: int
) -> bool:
    customer_texts = _texts(messages, "user")
    if len(customer_texts) < min_customer_turns:
        return False
    return _has_any(customer_texts[min_customer_turns - 1 :], keywords)


def _check_unhelpful(messages: list[ConversationMessage], keywords: list[str]) -> bool:
    return _has_any(_texts(messages, "user"), keywords)


def _check_over_turns(messages: list[ConversationMessage], max_bot_turns: int) -> bool:
    return len(_texts(messages, "bot")) > max_bot_turns


def _check_slow_first_reply(
    messages: list[ConversationMessage], timeout_sec: int
) -> bool:
    customer_times = _times(messages, "user")
    bot_times = _times(messages, "bot")
    if not customer_times or not bot_times:
        return False
    gap = (bot_times[0] - customer_times[0]).total_seconds()
    return gap >= timeout_sec


def _check_safety_block(traces: list[AgentTrace]) -> bool:
    for trace in traces:
        reply_meta = trace.reply_meta or {}
        if isinstance(reply_meta, dict) and reply_meta.get("safety_action") in ("block", "error"):
            return True
    return False


def _check_customer_handoff_request(
    messages: list[ConversationMessage], keywords: list[str], skip_first: bool
) -> bool:
    customer_texts = _texts(messages, "user")
    if skip_first:
        customer_texts = customer_texts[1:]
    return _has_any(customer_texts, keywords)


def _check_ask_real_person(
    messages: list[ConversationMessage], keywords: list[str]
) -> bool:
    return _has_any(_texts(messages, "user"), keywords)


def _customer_key(session: ChatSession, messages: list[ConversationMessage]) -> str:
    """尽量找一个顾客标识：优先 state，退而求其次从消息里抽手机号。"""
    state = session.state or {}
    if isinstance(state, dict):
        for key in (
            "customer_id",
            "customer_key",
            "user_id",
            "open_id",
            "member_id",
            "phone",
            "mobile",
            "customer_phone",
        ):
            value = state.get(key)
            if value:
                return f"{key}:{value}"
    for content in reversed(_texts(messages, "user")):
        match = _PHONE_RE.search(content)
        if match:
            return f"phone:{match.group(0)}"
    return ""


def _check_repeat_contact(
    db: Session,
    session: ChatSession,
    messages: list[ConversationMessage],
    window_hours: int,
    min_sessions: int,
) -> bool:
    key = _customer_key(session, messages)
    if not key:
        return False
    since = datetime.utcnow() - timedelta(hours=window_hours)
    sessions = (
        db.query(ChatSession)
        .filter(
            ChatSession.created_at >= since,
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .all()
    )
    if len(sessions) < min_sessions:
        return False
    session_ids = [row.session_id for row in sessions]
    rows = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id.in_(session_ids),
            ConversationMessage.role == "user",
        )
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    by_session: dict[str, list[ConversationMessage]] = {}
    for message in rows:
        by_session.setdefault(message.session_id, []).append(message)
    matched = 0
    for row in sessions:
        if _customer_key(row, by_session.get(row.session_id, [])) == key:
            matched += 1
    return matched >= min_sessions


def evaluate_signals(db: Session, session: ChatSession) -> list[str]:
    """算一个会话命中的信号集合；顺序跟目录一致，结果幂等。"""
    rules = load_rules(db)
    messages = _messages(db, session.session_id)
    traces = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session.session_id)
        .order_by(AgentTrace.created_at.asc(), AgentTrace.id.asc())
        .all()
    )
    hits: list[str] = []
    sample_hit = False

    for rule in rules:
        if not rule["enabled"]:
            continue
        params = rule["params"] or {}
        key = rule["key"]
        if key == "sample":
            ratio = int(params.get("ratio", 5) or 0)
            sample_hit = 0 < ratio <= 100 and _stable_bucket(session.session_id) < ratio
            continue
        if key == "handoff":
            hit = _check_handoff(session)
        elif key == "tool_error":
            hit = _check_tool_error(traces)
        elif key == "repeat_question":
            threshold = int(params.get("threshold", 2) or 2)
            hit = threshold > 0 and _check_repeat_question(messages, threshold)
        elif key == "ticket_rejected":
            hit = _check_ticket_rejected(db, session.session_id)
        elif key == "negative_feedback":
            keywords = params.get("keywords") or DEFAULT_NEGATIVE_KEYWORDS
            hit = _check_negative_feedback(messages, keywords)
        elif key == "low_confidence":
            threshold = float(params.get("threshold", 0.6) or 0.6)
            hit = _check_low_confidence(traces, threshold)
        elif key == "fact_error":
            hit = _check_fact_error(traces)
        elif key == "no_knowledge":
            hit = _check_no_knowledge(traces)
        elif key == "ai_repeat":
            ratio = float(params.get("similar_ratio", 0.82) or 0.82)
            min_chars = int(params.get("min_chars", 8) or 8)
            hit = _check_ai_repeat(traces, ratio, min_chars)
        elif key == "escalation":
            keywords = params.get("keywords") or []
            min_turns = int(params.get("min_customer_turns", 2) or 2)
            hit = _check_escalation(messages, keywords, min_turns)
        elif key == "unhelpful":
            hit = _check_unhelpful(messages, params.get("keywords") or [])
        elif key == "over_turns":
            max_turns = int(params.get("max_bot_turns", 10) or 10)
            hit = _check_over_turns(messages, max_turns)
        elif key == "slow_first_reply":
            timeout_sec = int(params.get("timeout_sec", 30) or 30)
            hit = _check_slow_first_reply(messages, timeout_sec)
        elif key == "safety_block":
            hit = _check_safety_block(traces)
        elif key == "customer_handoff_request":
            keywords = params.get("keywords") or []
            skip_first = bool(params.get("skip_first", True))
            hit = _check_customer_handoff_request(messages, keywords, skip_first)
        elif key == "ask_real_person":
            hit = _check_ask_real_person(messages, params.get("keywords") or [])
        elif key == "repeat_contact":
            window_hours = int(params.get("window_hours", 24) or 24)
            min_sessions = int(params.get("min_sessions", 2) or 2)
            hit = _check_repeat_contact(
                db, session, messages, window_hours, min_sessions
            )
        else:
            hit = False
        if hit:
            hits.append(key)

    # 抽样只在没命中任何信号时兜底，口径与规格一致。
    if not hits and sample_hit:
        hits.append("sample")
    return hits


def reevaluate_session(db: Session, session_id: str) -> None:
    """重算一个会话的信号并按需创建/更新诊断工单；幂等，可反复触发。"""
    if session_id.startswith(EVAL_SESSION_PREFIX):
        return
    session = db.get(ChatSession, session_id)
    if session is None:
        return
    # 同一事务里刚写入、还没 commit 的消息与轨迹，flush 后才对本函数的查询可见。
    db.flush()
    hits = evaluate_signals(db, session)
    session.signal_keys = hits
    if not hits:
        return
    # 局部导入：diagnosis 依赖 tickets，tickets 又会在工单流转时回算信号。
    from .diagnosis import sync_ticket_for_session

    sync_ticket_for_session(db, session)


def reevaluate_all(db: Session) -> int:
    """按当前规则重算全部线上会话的信号（改规则后调用，让存量标记立即对齐新口径）。"""
    sessions = db.query(ChatSession).all()
    processed = 0
    for session in sessions:
        if session.session_id.startswith(EVAL_SESSION_PREFIX):
            continue
        reevaluate_session(db, session.session_id)
        processed += 1
    db.commit()
    return processed


def backfill_signals(db: Session, force: bool = True) -> int:
    """给存量会话补算 signal_keys；force=True 时全部重算（新增信号后要用这个）。"""
    query = db.query(ChatSession).filter(
        ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%")
    )
    if not force:
        query = query.filter(ChatSession.signal_keys.is_(None))
    sessions = query.all()
    processed = 0
    for session in sessions:
        reevaluate_session(db, session.session_id)
        processed += 1
    db.commit()
    return processed
