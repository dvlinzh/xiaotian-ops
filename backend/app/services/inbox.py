"""统一提醒：所有红点和数字都从这里出。

只有两种形式：
- dot：有变化，进过这个页面就清；
- num：有几件，进过这个页面也清，之后再出现新的才重新计数。

因此每个 key 的计数口径都一样：只数「我上次看过之后」发生的事。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import (
    AppSetting,
    DiagnosisTicket,
    FeatureSeen,
    FeedbackTicket,
    IntegrationCallLog,
    IntegrationChannel,
    KnowledgeDoc,
    ReleasePublication,
    ReleaseRun,
    User,
)
from . import conversations as conversation_service

DUTY_STAGES_KEY = "duty_stages"
DUTY_NOTICE_KEY = "duty_notice"

# 需要计数提醒的功能；跟前端导航一一对应
INBOX_KEYS = (
    "chat",
    "duty",
    "schedule",
    "release",
    "integration",
    "diagnosis",
    "feedback",
    "knowledge",
)

# 每个提醒挂在哪个功能权限上：没权限的人连页面都看不到，也就不该带角标
KEY_FEATURE = {
    "chat": "workbench",
    "duty": "workbench",
    "schedule": "admin",
    "release": "release",
    "integration": "integrations",
    "diagnosis": "diagnosis",
    "feedback": "feedback",
    "knowledge": "knowledge_admin",
}


def _now() -> datetime:
    return datetime.utcnow()


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def seen_map(db: Session, user_id: int) -> dict[str, datetime]:
    rows = db.query(FeatureSeen).filter(FeatureSeen.user_id == user_id).all()
    return {row.key: row.seen_at for row in rows}


def mark_seen(db: Session, user_id: int, key: str) -> None:
    """记下「这个功能我看过了」。之后只数这之后的新变化。"""
    row = (
        db.query(FeatureSeen)
        .filter(FeatureSeen.user_id == user_id, FeatureSeen.key == key)
        .one_or_none()
    )
    if row is None:
        db.add(FeatureSeen(user_id=user_id, key=key, seen_at=_now()))
    else:
        row.seen_at = _now()
    db.flush()


def _load_setting(db: Session, key: str) -> dict:
    row = db.get(AppSetting, key)
    if row is None or not row.value:
        return {}
    try:
        data = json.loads(row.value)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_setting(db: Session, key: str, payload: dict, user: User) -> None:
    value = json.dumps(payload, ensure_ascii=False)
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value, updated_by_id=user.id))
        return
    row.value = value
    row.updated_by_id = user.id


def duty_stages(db: Session) -> dict:
    """每个月排班走到哪一步：draft / confirmed / published。"""
    return _load_setting(db, DUTY_STAGES_KEY)


def set_duty_stage(db: Session, month: str, stage: str, user: User) -> dict:
    stages = duty_stages(db)
    stages[month] = {"stage": stage, "updated_at": _now().isoformat()}
    _save_setting(db, DUTY_STAGES_KEY, stages, user)
    if stage == "published":
        _save_setting(
            db,
            DUTY_NOTICE_KEY,
            {"month": month, "at": _now().isoformat(), "by": user.name, "by_id": user.id},
            user,
        )
    db.flush()
    return stages


def _since(seen: dict[str, datetime], key: str) -> datetime:
    return seen.get(key) or datetime.min


def _chat(db: Session, user: User) -> int:
    return conversation_service.attention_counts(db, user)["total"]


def _duty(db: Session, user: User, seen: dict[str, datetime]) -> int:
    notice = _load_setting(db, DUTY_NOTICE_KEY)
    if notice.get("by_id") == user.id:
        return 0  # 自己发布的不提醒自己
    at = _parse(notice.get("at"))
    return 1 if at and at > _since(seen, "duty") else 0


def _schedule(db: Session, seen: dict[str, datetime]) -> int:
    floor = _since(seen, "schedule")
    total = 0
    for info in duty_stages(db).values():
        if not isinstance(info, dict):
            continue
        if info.get("stage") != "confirmed":
            continue
        changed = _parse(info.get("updated_at"))
        if changed and changed > floor:
            total += 1
    return total


def _release(db: Session, seen: dict[str, datetime]) -> int:
    floor = _since(seen, "release")
    runs = (
        db.query(ReleaseRun)
        .filter(ReleaseRun.status.in_(("done", "failed")))
        .order_by(ReleaseRun.id.desc())
        .limit(10)
        .all()
    )
    failed_runs = [
        run
        for run in runs
        if (run.gate_result or {}).get("passed") is False
        and run.finished_at is not None
        and run.finished_at > floor
    ]
    pubs = (
        db.query(ReleasePublication)
        .order_by(ReleasePublication.id.desc())
        .limit(10)
        .all()
    )
    failed_pubs = [
        pub
        for pub in pubs
        if pub.status == "failed" and pub.finished_at is not None and pub.finished_at > floor
    ]
    return len(failed_runs) + len(failed_pubs)


def _integration(db: Session, seen: dict[str, datetime]) -> int:
    floor = _since(seen, "integration")
    disconnected = (
        db.query(IntegrationChannel)
        .filter(IntegrationChannel.status == "disconnected")
        .all()
    )
    # 断连只在「断的那一刻之后没看过」时提醒一次，不做常驻
    opened = sum(1 for ch in disconnected if ch.updated_at and ch.updated_at > floor)
    recent = max(floor, _now() - timedelta(days=1))
    failed_calls = (
        db.query(func.count(IntegrationCallLog.id))
        .filter(
            IntegrationCallLog.outcome == "failed",
            IntegrationCallLog.created_at > recent,
        )
        .scalar()
        or 0
    )
    return opened + min(int(failed_calls), 99)


def _diagnosis(db: Session, user: User, seen: dict[str, datetime]) -> int:
    floor = _since(seen, "diagnosis")
    query = db.query(DiagnosisTicket).filter(
        DiagnosisTicket.status.in_(("pending", "in_progress"))
    )
    if user.role == "agent":
        query = query.filter(DiagnosisTicket.assignee_id == user.id)
    return sum(1 for ticket in query.all() if ticket.updated_at > floor)


def _feedback(db: Session, seen: dict[str, datetime]) -> int:
    """待处理 / 处理中的反馈；开发者进过页面后只数新变化。"""
    floor = _since(seen, "feedback")
    rows = (
        db.query(FeedbackTicket)
        .filter(FeedbackTicket.status.in_(("pending", "in_progress")))
        .all()
    )
    return sum(1 for ticket in rows if ticket.updated_at > floor)


def _knowledge(db: Session, seen: dict[str, datetime]) -> int:
    floor = _since(seen, "knowledge")
    docs = (
        db.query(KnowledgeDoc)
        .filter(
            KnowledgeDoc.status.in_(("queued", "parsing", "draft", "failed")),
            KnowledgeDoc.archived_at.is_(None),
        )
        .all()
    )
    return sum(1 for doc in docs if doc.updated_at > floor)


def summary(db: Session, user: User) -> dict:
    """一次返回全部 key，前端按导航取自己那一份。

    没有对应功能权限的人，这里直接不给这一项——看不见页面的人不该背角标。
    """
    from ..permissions import clean_permissions, level_of
    from ..security import permissions_of

    # 库里的旧权限表可能是残缺的，先按角色补齐锁定项（如开发者的发布管理）
    perms = clean_permissions(permissions_of(user), user.role)
    seen = seen_map(db, user.id)
    items = {
        "chat": {"count": _chat(db, user), "kind": "num"},
        "duty": {"count": _duty(db, user, seen), "kind": "dot"},
        "schedule": {"count": _schedule(db, seen), "kind": "num"},
        "release": {"count": _release(db, seen), "kind": "num"},
        "integration": {"count": _integration(db, seen), "kind": "num"},
        "diagnosis": {"count": _diagnosis(db, user, seen), "kind": "num"},
        "feedback": {"count": _feedback(db, seen), "kind": "num"},
        "knowledge": {"count": _knowledge(db, seen), "kind": "num"},
    }
    visible = {key: value for key, value in items.items() if level_of(perms, KEY_FEATURE[key])}
    return {"items": visible}
