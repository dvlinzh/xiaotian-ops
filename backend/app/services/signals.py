"""观察信号：按可配置规则给会话打信号标记，并自动送入评审队列。

对齐 LangSmith 的分层：trace 全量采集不动，评审队列只收被信号、手动或抽样挑出的会话。
规则读库（signal_rules），缺哪条回落代码默认值；评估幂等，可反复重算。
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from sqlalchemy.orm import Session

from ..models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    SessionReview,
    SignalRule,
    Ticket,
)

# 评测会话前缀：与 services.tickets 同一口径；这里不 import tickets，避免循环依赖。
EVAL_SESSION_PREFIX = "EVAL-"

# 顾客消息归一化：去标点空白、转小写，用于「重复追问」的确定性粗判。
_NORMALIZE_RE = re.compile(r"[\s，。？！、,.?!;；:：\"'“”‘’()（）\[\]【】]+")

DEFAULT_NEGATIVE_KEYWORDS = ["投诉", "要投诉", "骗子", "垃圾", "态度差", "差评", "忽悠", "坑人", "12315"]

# 六条内置规则；表里缺哪条就按这份默认值评估（写入由 ensure_default_signal_rules 完成）。
DEFAULT_SIGNAL_RULES = [
    {
        "key": "handoff",
        "name_zh": "转人工",
        "description": "会话进入转人工等待",
        "params": {},
        "sort_order": 1,
    },
    {
        "key": "tool_error",
        "name_zh": "工具异常",
        "description": "任意一轮工具调用报错、超时或返回为空",
        "params": {},
        "sort_order": 2,
    },
    {
        "key": "repeat_question",
        "name_zh": "重复追问",
        "description": "顾客对同一问题重复发言达到阈值，bot 可能没接住",
        "params": {"threshold": 2},
        "sort_order": 3,
    },
    {
        "key": "ticket_rejected",
        "name_zh": "工单被驳回",
        "description": "会话关联的工单被客服驳回",
        "params": {},
        "sort_order": 4,
    },
    {
        "key": "negative_feedback",
        "name_zh": "顾客不满",
        "description": "顾客消息命中不满词表",
        "params": {"keywords": DEFAULT_NEGATIVE_KEYWORDS},
        "sort_order": 5,
    },
    {
        "key": "sample",
        "name_zh": "抽样兜底",
        "description": "未命中信号时按比例抽样入队，防止「看起来正常」的坏会话漏网",
        "params": {"ratio": 5},
        "sort_order": 6,
    },
]


def ensure_default_signal_rules(db: Session) -> None:
    """规则表一条都没有时写入默认六条；已有内容一律不动（与默认评分项同模式）。"""
    if db.query(SignalRule).count():
        return
    for spec in DEFAULT_SIGNAL_RULES:
        db.add(
            SignalRule(
                key=spec["key"],
                name_zh=spec["name_zh"],
                description=spec["description"],
                enabled=True,
                params=dict(spec["params"]),
                sort_order=spec["sort_order"],
            )
        )
    db.flush()


def load_rules(db: Session) -> list[dict]:
    """合并默认规则与库内规则；库里有哪条就覆盖哪条，缺失的回落默认值。"""
    ensure_default_signal_rules(db)
    merged = {spec["key"]: dict(spec, enabled=True) for spec in DEFAULT_SIGNAL_RULES}
    for row in db.query(SignalRule).all():
        merged[row.key] = {
            "key": row.key,
            "name_zh": row.name_zh,
            "description": row.description,
            "enabled": bool(row.enabled),
            "params": dict(row.params or {}),
            "sort_order": row.sort_order,
        }
    return sorted(merged.values(), key=lambda rule: (rule["sort_order"], rule["key"]))


def _stable_bucket(session_id: str) -> int:
    """会话 → 0..99 的稳定桶；用 md5 而不是内置 hash（PYTHONHASHSEED 会让重跑结果漂移）。"""
    digest = hashlib.md5(session_id.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100


def _check_handoff(session: ChatSession) -> bool:
    return (session.handling_mode or "") == "waiting_human"


def _check_tool_error(db: Session, session_id: str) -> bool:
    traces = db.query(AgentTrace).filter(AgentTrace.session_id == session_id).all()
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


def _customer_texts(db: Session, session_id: str) -> list[str]:
    rows = (
        db.query(ConversationMessage.content)
        .filter(
            ConversationMessage.session_id == session_id,
            ConversationMessage.role == "user",
        )
        .all()
    )
    return [(row[0] or "") for row in rows]


def _check_repeat_question(db: Session, session_id: str, threshold: int) -> bool:
    counts = Counter(
        text
        for text in (_NORMALIZE_RE.sub("", content).lower() for content in _customer_texts(db, session_id))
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


def _check_negative_feedback(db: Session, session_id: str, keywords: list[str]) -> bool:
    for content in _customer_texts(db, session_id):
        if any(keyword in content for keyword in keywords):
            return True
    return False


def evaluate_signals(db: Session, session: ChatSession) -> list[str]:
    """算一个会话命中的信号集合；顺序跟规则展示顺序一致，结果幂等。"""
    hits: list[str] = []
    sample_hit = False
    for rule in load_rules(db):
        if not rule["enabled"]:
            continue
        params = rule["params"] or {}
        key = rule["key"]
        if key == "handoff":
            hit = _check_handoff(session)
        elif key == "tool_error":
            hit = _check_tool_error(db, session.session_id)
        elif key == "repeat_question":
            threshold = int(params.get("threshold", 2) or 2)
            hit = threshold > 0 and _check_repeat_question(db, session.session_id, threshold)
        elif key == "ticket_rejected":
            hit = _check_ticket_rejected(db, session.session_id)
        elif key == "negative_feedback":
            keywords = params.get("keywords") or DEFAULT_NEGATIVE_KEYWORDS
            hit = _check_negative_feedback(db, session.session_id, keywords)
        elif key == "sample":
            ratio = int(params.get("ratio", 5) or 0)
            sample_hit = 0 < ratio <= 100 and _stable_bucket(session.session_id) < ratio
            continue
        else:
            hit = False
        if hit:
            hits.append(key)
    # 抽样只在没命中任何信号时兜底，口径与规格一致。
    if not hits and sample_hit:
        hits.append("sample")
    return hits


def reevaluate_session(db: Session, session_id: str) -> None:
    """重算一个会话的信号并按需自动入队；幂等，可随每轮 trace / 工单变更反复触发。"""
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
    existing = db.query(SessionReview).filter(SessionReview.session_id == session_id).first()
    if existing is not None:
        return
    db.add(
        SessionReview(
            session_id=session_id,
            status="pending",
            source="sample" if hits == ["sample"] else "signal",
            signal_keys=list(hits),
        )
    )
    db.flush()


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


def backfill_signals(db: Session) -> int:
    """给存量会话补算 signal_keys（只处理还没评估过的）；返回处理条数。"""
    sessions = db.query(ChatSession).filter(ChatSession.signal_keys.is_(None)).all()
    processed = 0
    for session in sessions:
        reevaluate_session(db, session.session_id)
        processed += 1
    db.commit()
    return processed
