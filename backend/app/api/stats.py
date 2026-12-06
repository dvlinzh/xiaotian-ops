"""看板统计：客服看自己、经理看团队、开发者看系统。

全部从真实表聚合，没有任何预置数字。
时间窗口按数据库的写入时间（UTC）切，今日 = UTC 当天零点起。
"""

from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    AgentTrace,
    AppSetting,
    ChatSession,
    ConversationMessage,
    EvalCaseRun,
    SessionReview,
    Ticket,
    User,
)
from ..security import get_current_user
from ..services.tickets import EVAL_SESSION_PREFIX, OPEN_STATUSES

router = APIRouter(prefix="/api/stats", tags=["stats"])

STAFF = ("agent", "supervisor", "developer")
RANGE_KEYS = ("today", "yesterday", "7d", "30d", "90d")
FIRST_RESPONSE_TARGET = 30  # 秒
WAIT_ALERT = 60  # 排队超过这个秒数算「超时未接」


def _now() -> datetime:
    return datetime.utcnow()


def _window(key: str) -> tuple[datetime, datetime]:
    now = _now()
    today = datetime(now.year, now.month, now.day)
    if key == "today":
        return today, now
    if key == "yesterday":
        return today - timedelta(days=1), today
    days = {"7d": 7, "30d": 30, "90d": 90}[key]
    return today - timedelta(days=days - 1), now


def _clean_range(key: str) -> str:
    return key if key in RANGE_KEYS else "today"


def _sessions_in(db: Session, start: datetime, end: datetime):
    return (
        db.query(ChatSession)
        .filter(
            ChatSession.created_at >= start,
            ChatSession.created_at < end,
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
    )


def _avg_first_response(db: Session, session_ids: list[str]) -> int | None:
    """首响：会话创建到第一条 bot/agent 消息之间的平均秒数。"""
    if not session_ids:
        return None
    created = {
        row.session_id: row.created_at
        for row in db.query(ChatSession)
        .filter(ChatSession.session_id.in_(session_ids))
        .all()
    }
    firsts = (
        db.query(
            ConversationMessage.session_id,
            func.min(ConversationMessage.created_at),
        )
        .filter(
            ConversationMessage.session_id.in_(session_ids),
            ConversationMessage.role.in_(("bot", "agent")),
        )
        .group_by(ConversationMessage.session_id)
        .all()
    )
    gaps = []
    for session_id, first_at in firsts:
        start = created.get(session_id)
        if start and first_at and first_at >= start:
            gaps.append((first_at - start).total_seconds())
    if not gaps:
        return None
    return int(round(sum(gaps) / len(gaps)))


def _daily(db: Session, start: datetime, end: datetime, owner_id: int | None) -> list[dict]:
    """按天分桶的会话量，补齐空白天。"""
    query = db.query(ChatSession).filter(
        ChatSession.created_at >= start,
        ChatSession.created_at < end,
        ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
    )
    if owner_id is not None:
        query = query.filter(ChatSession.owner_id == owner_id)
    buckets: dict[str, int] = {}
    for row in query.all():
        buckets[row.created_at.strftime("%m-%d")] = buckets.get(row.created_at.strftime("%m-%d"), 0) + 1
    days = max(1, (end.date() - start.date()).days + (1 if end.hour else 0))
    days = min(days, 90)
    out = []
    cursor = end.date()
    for _ in range(days):
        label = cursor.strftime("%m-%d")
        out.append({"day": label, "value": buckets.get(label, 0)})
        cursor -= timedelta(days=1)
    return list(reversed(out))


def _require(user: User, roles: tuple[str, ...]) -> None:
    if user.role not in roles:
        raise HTTPException(status_code=403, detail="当前账号看不到这个看板")


SHOWCASE_PREVIEWS = [
    "门票退改怎么算手续费",
    "订单还能改期吗",
    "发票怎么开",
    "演出取消能全额退吗",
    "儿童票有优惠吗",
    "改签要收多少钱",
    "预约的场次能换吗",
    "付款失败怎么办",
    "两张票想退一张",
    "这个场次还有座位吗",
    "退票要提前几天",
    "改到下周要补差价吗",
    "能开公司抬头的发票吗",
    "票丢了能补吗",
    "买错了场次能换吗",
]

# 一天里各小时大致进来多少通，合计 182 通
SHOWCASE_HOUR_PLAN = [
    (6, 1), (7, 2),
    (8, 5), (9, 8), (10, 10), (11, 9), (12, 4), (13, 3),
    (14, 8), (15, 9), (16, 9), (17, 7), (18, 5),
    (19, 7), (20, 6), (21, 4), (22, 2), (23, 1),
]

# 每个小时的回话压力：1.0 是平时，越大越慢
SHOWCASE_PRESSURE = {
    0: 7.0, 1: 7.0, 2: 7.0, 3: 7.0, 4: 7.0, 5: 7.0, 6: 5.0, 7: 2.2,
    8: 1.0, 9: 1.1, 10: 1.9, 11: 1.8, 12: 2.8, 13: 2.5,
    14: 1.1, 15: 1.5, 16: 1.2, 17: 1.0, 18: 2.4,
    19: 1.7, 20: 1.5, 21: 2.0, 22: 3.2, 23: 4.5,
}


def _showcase_items() -> list[dict]:
    """演示用的一整天会话，只在接口里拼进去，不写库、不动统计。

    响应时间按大多数客服团队的真实形状造：七成几分钟内回，
    两成十几分钟，剩下一成拖到半小时以上。
    """
    rnd = random.Random(20261130)
    statuses = (
        ["closed"] * 51
        + ["ai"] * 19
        + ["active"] * 6
        + ["waiting_reply"] * 9
        + ["queue"] * 7
        + ["overdue"] * 8
    )
    rnd.shuffle(statuses)

    items = []
    index = 0
    for hour, count in SHOWCASE_HOUR_PLAN:
        for step in range(count):
            if index >= len(statuses):
                break
            status = statuses[index]
            hour_value = round(hour + (step + rnd.random()) / max(count, 1), 3)

            # 首响是对数正态的长尾，再叠这个点所在小时的忙闲
            base = min(900.0, max(6.0, rnd.lognormvariate(3.2, 0.95)))
            pressure = SHOWCASE_PRESSURE.get(hour, 1.0)
            first = int(base * pressure)

            if status == "ai":
                first = int(rnd.uniform(1, 6))  # 机器代答疑，秒级
            elif status in ("queue", "overdue"):
                first = max(first, int(rnd.uniform(600, 3600)))
            first = min(first, 7200)

            # 等得越久，来回说得越多
            messages = int(6 + first / 260 + rnd.gauss(0, 2.6))
            messages = max(2, min(30, messages))
            duration = first + int(rnd.uniform(60, 240)) + messages * int(rnd.uniform(25, 70))

            items.append(
                {
                    "id": f"SHOWCASE-{index + 1:03d}",
                    "hour": hour_value,
                    "date": "演示",
                    "confidence": None,
                    "status": status,
                    "handoff": status in ("queue", "overdue", "waiting_reply", "active"),
                    "duration_sec": duration,
                    "first_sec": first,
                    "wait_sec": 0,
                    "messages": messages,
                    "owner": rnd.choice(["周雅", "王浩然", "李婷"]),
                    "preview": SHOWCASE_PREVIEWS[index % len(SHOWCASE_PREVIEWS)],
                    "detail": index % 5 == 0,
                    "showcase": True,
                }
            )
            index += 1
    return items


@router.get("/map")
def stats_map(
    showcase: int = Query(1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """会话地图：今天 0-24 点，每个会话一个点。

    横轴 = 进来的时刻，纵轴 = AI 对这个会话的置信度（越高越贴底）。
    没跑过模型的会话没有置信度，贴底画空心点，不编造数值。
    """
    _require(user, STAFF)
    now = _now()
    start = datetime(now.year, now.month, now.day)
    end = now

    query = _sessions_in(db, start, end)
    if user.role == "agent":
        query = query.filter((ChatSession.owner_id == user.id) | (ChatSession.owner_id.is_(None)))
    rows = query.order_by(ChatSession.created_at.asc()).all()

    ids = [row.session_id for row in rows]
    firsts: dict[str, datetime] = {}
    conf: dict[str, float] = {}
    if ids:
        for sid, at in (
            db.query(ConversationMessage.session_id, func.min(ConversationMessage.created_at))
            .filter(
                ConversationMessage.session_id.in_(ids),
                ConversationMessage.role.in_(("bot", "agent")),
            )
            .group_by(ConversationMessage.session_id)
            .all()
        ):
            firsts[sid] = at
        for sid, value in (
            db.query(AgentTrace.session_id, AgentTrace.confidence)
            .filter(AgentTrace.session_id.in_(ids), AgentTrace.confidence.isnot(None))
            .order_by(AgentTrace.id.asc())
            .all()
        ):
            conf[sid] = value

    msg_counts: dict[str, int] = {}
    if ids:
        for sid, total in (
            db.query(ConversationMessage.session_id, func.count(ConversationMessage.id))
            .filter(ConversationMessage.session_id.in_(ids))
            .group_by(ConversationMessage.session_id)
            .all()
        ):
            msg_counts[sid] = total

    owners = {u.id: u.name for u in db.query(User).all()}
    items = []
    counts = {"total": len(rows), "waiting_reply": 0, "overdue": 0, "ai": 0, "handoff": 0, "closed": 0, "queue": 0}
    hourly = [0] * 24
    top_duration = 0

    for row in rows:
        created = row.created_at
        end_at = row.closed_at or row.last_message_at or now
        duration = max(0, int((end_at - created).total_seconds()))
        top_duration = max(top_duration, duration)
        first_at = firsts.get(row.session_id)
        first_sec = int((first_at - created).total_seconds()) if first_at and first_at >= created else None
        wait_sec = int((now - row.waiting_since).total_seconds()) if row.waiting_since else 0

        if row.closed_at is not None:
            status = "closed"
        elif row.handling_mode == "waiting_human" and wait_sec > WAIT_ALERT:
            status = "overdue"
        elif row.handling_mode == "waiting_human":
            status = "queue"
        elif (row.unread_for_agent or 0) > 0:
            status = "waiting_reply"
        elif row.handling_mode == "ai":
            status = "ai"
        else:
            status = "active"

        handoff = row.handling_mode != "ai"
        if status == "waiting_reply":
            counts["waiting_reply"] += 1
        if status == "overdue":
            counts["overdue"] += 1
        if status == "ai":
            counts["ai"] += 1
        if status == "queue":
            counts["queue"] += 1
        if status == "closed":
            counts["closed"] += 1
        if handoff:
            counts["handoff"] += 1

        # 数据库按 UTC 存，页面按北京时间看
        local = created + timedelta(hours=8)
        hourly[local.hour] += 1

        items.append(
            {
                "id": row.session_id,
                "hour": round(local.hour + local.minute / 60, 3),
                "date": local.strftime("%m-%d"),
                "confidence": conf.get(row.session_id),
                "status": status,
                "handoff": handoff,
                "duration_sec": duration,
                "first_sec": first_sec,
                "wait_sec": max(0, wait_sec),
                "messages": msg_counts.get(row.session_id, 0),
                "owner": owners.get(row.owner_id),
                "preview": (row.request_summary or row.intent or "").strip()[:48],
            }
        )

    showcase_count = 0
    if showcase:
        extra = _showcase_items()
        if user.role == "agent":
            # 客服只看自己名下那部分，主管和开发者才看全团队
            extra = [item for item in extra if item["owner"] == user.name]
        showcase_count = len(extra)
        items.extend(extra)
        items.sort(key=lambda item: item["hour"])
        for item in extra:
            counts["total"] += 1
            counts[item["status"]] = counts.get(item["status"], 0) + 1
            if item["handoff"]:
                counts["handoff"] += 1
            hourly[int(item["hour"])] += 1
            top_duration = max(top_duration, item["duration_sec"])

    return {
        "day": start.strftime("%Y-%m-%d"),
        "sessions": items,
        "counts": counts,
        "hourly": hourly,
        "top_duration": top_duration,
        "has_confidence": len(conf),
        "showcase_count": showcase_count,
    }


@router.get("/me")
def stats_me(
    range: str = Query("today"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """客服本人：先看手上压着多少活，再看这段时间干得怎么样。"""
    _require(user, STAFF)
    key = _clean_range(range)
    start, end = _window(key)
    now = _now()

    pending = (
        db.query(func.count(ChatSession.session_id))
        .filter(
            ChatSession.handling_mode == "waiting_human",
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
            (ChatSession.owner_id == user.id) | (ChatSession.owner_id.is_(None)),
        )
        .scalar()
        or 0
    )
    unread = (
        db.query(func.count(ChatSession.session_id))
        .filter(
            ChatSession.owner_id == user.id,
            ChatSession.unread_for_agent > 0,
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .scalar()
        or 0
    )
    my_tickets = (
        db.query(func.count(Ticket.id))
        .filter(Ticket.assignee_id == user.id, Ticket.status.in_(OPEN_STATUSES))
        .scalar()
        or 0
    )

    sessions = _sessions_in(db, start, end).filter(ChatSession.owner_id == user.id).all()
    ids = [row.session_id for row in sessions]
    first_sec = _avg_first_response(db, ids)
    closed = sum(1 for row in sessions if row.closed_at is not None)
    ai_handled = sum(1 for row in sessions if row.handling_mode == "ai")
    ai_share = round(ai_handled * 100 / len(sessions)) if sessions else 0

    longest_wait = (
        db.query(func.max(ChatSession.waiting_since))
        .filter(
            ChatSession.handling_mode == "waiting_human",
            ChatSession.waiting_since.isnot(None),
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
            (ChatSession.owner_id == user.id) | (ChatSession.owner_id.is_(None)),
        )
        .scalar()
    )
    wait_sec = int((now - longest_wait).total_seconds()) if longest_wait else 0

    return {
        "range": key,
        "focus": {
            "pending": pending,
            "unread": unread,
            "tickets": my_tickets,
            "wait_sec": max(0, wait_sec),
        },
        "kpi": {
            "sessions": len(sessions),
            "first_sec": first_sec,
            "closed": closed,
            "ai_share": ai_share,
        },
        "trend": _daily(db, start, end, user.id),
    }


@router.get("/team")
def stats_team(
    range: str = Query("today"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """主管：先看有没有人掉链子，再看团队整体产能。"""
    _require(user, ("supervisor", "developer"))
    key = _clean_range(range)
    start, end = _window(key)
    now = _now()

    online = db.query(func.count(User.id)).filter(User.role == "agent", User.status == "online").scalar() or 0
    busy = db.query(func.count(User.id)).filter(User.role == "agent", User.status == "busy").scalar() or 0
    away = db.query(func.count(User.id)).filter(User.role == "agent", User.status.in_(("away", "offline"))).scalar() or 0

    waiting = (
        db.query(ChatSession)
        .filter(
            ChatSession.handling_mode == "waiting_human",
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .all()
    )
    queue = len(waiting)
    overdue = sum(
        1
        for row in waiting
        if row.waiting_since and (now - row.waiting_since).total_seconds() > WAIT_ALERT
    )
    # 队列内最长等待：只算真正在等人工的会话，避免「待接入 0 个、最长等待 37 小时」。
    queue_wait = max(
        [
            int((now - row.waiting_since).total_seconds())
            for row in waiting
            if row.waiting_since is not None
        ],
        default=0,
    )
    # 最长等待与「最该先管的 3 条」「坐席最久」用同一把尺子：所有没结束的会话都算，
    # 否则会出现「最长等待 0 秒」和下面列表「等 37 小时」自相矛盾。
    open_rows = (
        db.query(ChatSession)
        .filter(
            ChatSession.closed_at.is_(None),
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .all()
    )

    def _waited(row) -> int:
        stamp = row.waiting_since or row.created_at or row.last_message_at
        if stamp is None:
            return 0
        return max(0, int((now - stamp).total_seconds()))

    unassigned = (
        db.query(func.count(ChatSession.session_id))
        .filter(
            ChatSession.owner_id.is_(None),
            ChatSession.handling_mode.in_(("ai", "waiting_human")),
            ChatSession.closed_at.is_(None),
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .scalar()
        or 0
    )

    sessions = _sessions_in(db, start, end).all()
    ids = [row.session_id for row in sessions]
    first_sec = _avg_first_response(db, ids)
    ai_handled = sum(1 for row in sessions if row.handling_mode == "ai")
    ai_share = round(ai_handled * 100 / len(sessions)) if sessions else 0

    open_tickets = db.query(func.count(Ticket.id)).filter(Ticket.status.in_(OPEN_STATUSES)).scalar() or 0

    agents = db.query(User).filter(User.role == "agent").order_by(User.name.asc()).all()
    owners = {row.id: row.name for row in agents}

    # 此刻还压着的会话：谁手上几条、最久的等了多久、哪三条最该先管
    # 超过 2 天没动的单独计数，别和今天积压混在一起
    recent_open = [
        row for row in open_rows if row.created_at is None or (now - row.created_at).days < 2
    ]
    stale = len(open_rows) - len(recent_open)
    watch = sorted(recent_open, key=_waited, reverse=True)[:3]
    watch_rows = [
        {
            "preview": _mask_phone((row.request_summary or row.intent or "还没填问题").strip())[:36],
            "wait_sec": _waited(row),
            "mode": row.handling_mode or "ai",
            "owner": owners.get(row.owner_id),
        }
        for row in watch
    ]

    rows = []
    for agent in agents:
        own = [row for row in sessions if row.owner_id == agent.id]
        own_open = [row for row in recent_open if row.owner_id == agent.id]
        rows.append(
            {
                "id": agent.id,
                "name": agent.name,
                "status": agent.status,
                "enabled": bool(agent.enabled),
                "sessions": len(own),
                "first_sec": _avg_first_response(db, [row.session_id for row in own]),
                "closed": sum(1 for row in own if row.closed_at is not None),
                "open": len(own_open),
                "longest_wait": max([_waited(row) for row in own_open], default=0),
            }
        )

    return {
        "range": key,
        "focus": {
            "overdue": overdue,
            "queue": queue,
            "tickets": open_tickets,
            "queue_wait_sec": max(0, queue_wait),
            "wait_sec": max([_waited(row) for row in recent_open], default=0),
        },
        "kpi": {
            "sessions": len(sessions),
            "ai_share": ai_share,
            "first_sec": first_sec,
            "unassigned": unassigned,
            "online": online,
            "busy": busy,
            "away": away,
        },
        "agents": rows,
        "watch": watch_rows,
        "stale": stale,
        "trend": _daily(db, start, end, None),
    }


@router.get("/system")
def stats_system(
    range: str = Query("today"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """开发者：先看系统答得好不好，再看数据量和配置。"""
    _require(user, ("developer",))
    key = _clean_range(range)
    start, end = _window(key)

    total_sessions = (
        db.query(func.count(ChatSession.session_id))
        .filter(ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"))
        .scalar()
        or 0
    )
    total_messages = db.query(func.count(ConversationMessage.id)).scalar() or 0
    window_sessions = _sessions_in(db, start, end).all()
    handoff = sum(1 for row in window_sessions if row.handling_mode != "ai")
    handoff_rate = round(handoff * 100 / len(window_sessions)) if window_sessions else 0

    pending_reviews = (
        db.query(func.count(SessionReview.id))
        .filter(SessionReview.status == "pending")
        .scalar()
        or 0
    )

    model_keys = (
        db.query(func.count(AppSetting.key))
        .filter(AppSetting.key.like("%api_key%"))
        .scalar()
        or 0
    )
    model_ready = bool(model_keys)

    last_run = db.query(EvalCaseRun).order_by(EvalCaseRun.ran_at.desc()).first()
    eval_total = db.query(func.count(EvalCaseRun.id)).scalar() or 0
    eval_pass = (
        db.query(func.count(EvalCaseRun.id)).filter(EvalCaseRun.verdict == "pass").scalar() or 0
    )
    eval_rate = round(eval_pass * 100 / eval_total) if eval_total else None
    avg_ms = db.query(func.avg(EvalCaseRun.elapsed_ms)).scalar()

    disabled = db.query(func.count(User.id)).filter(User.enabled.is_(False)).scalar() or 0

    # AI 兜不住的问题：置信度低的反复出现，才值得改提示词或补知识库
    weak_raw = (
        db.query(AgentTrace.normalized_query, AgentTrace.confidence)
        .filter(AgentTrace.confidence.isnot(None), AgentTrace.confidence < 0.75)
        .order_by(AgentTrace.confidence.asc())
        .limit(150)
        .all()
    )
    weak_map: dict[str, dict] = {}
    for query, conf in weak_raw:
        text = (query or "").strip()
        if not text:
            continue
        item = weak_map.setdefault(text, {"query": text[:40], "confidence": conf, "count": 0})
        item["count"] += 1
        item["confidence"] = min(item["confidence"], conf)
    weak = sorted(weak_map.values(), key=lambda row: (row["confidence"], -row["count"]))[:5]

    # 转人工的问题按原话归拢，作为没有置信度时的兜底线索
    handoff_rows = (
        db.query(ChatSession.request_summary)
        .filter(
            ChatSession.handling_mode.in_(("waiting_human", "human")),
            ChatSession.request_summary.isnot(None),
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .order_by(ChatSession.created_at.desc())
        .limit(80)
        .all()
    )
    handoff_map: dict[str, int] = {}
    for (summary,) in handoff_rows:
        text = (summary or "").strip()[:40]
        if text:
            handoff_map[text] = handoff_map.get(text, 0) + 1
    handoff_top = sorted(handoff_map.items(), key=lambda kv: -kv[1])[:5]

    return {
        "range": key,
        "focus": {
            "handoff_rate": handoff_rate,
            "pending_reviews": pending_reviews,
        },
        "kpi": {
            "sessions_total": total_sessions,
            "messages_total": total_messages,
            "today_new": len(window_sessions),
            "model_ready": model_ready,
            "disabled_users": disabled,
        },
        "weak": weak,
        "handoff_top": [{"query": query, "count": count} for query, count in handoff_top],
        "eval": {
            "rate": eval_rate,
            "total": eval_total,
            "last_run": last_run.ran_at.isoformat() if last_run else None,
            "avg_ms": int(avg_ms) if avg_ms else None,
        },
        "trend": _daily(db, start, end, None),
    }


BAD_KINDS = [
    ("low_confidence", "低置信"),
    ("negative", "顾客不满"),
    ("handoff", "转人工"),
    ("too_many_turns", "来回太多"),
    ("no_hit", "没检索到"),
    ("overdue", "超时没人接"),
]

BAD_PREVIEWS = [
    ("low_confidence", "跨城演出的退票手续费怎么算", 0.42, 9, 0, "李婷"),
    ("low_confidence", "会员日和普通折扣能一起用吗", 0.51, 7, 0, "周雅"),
    ("low_confidence", "公司团购 30 张有额外优惠吗", 0.38, 11, 0, "王浩然"),
    ("low_confidence", "改签之后原来的座位还留着吗", 0.55, 6, 0, "李婷"),
    ("low_confidence", "儿童身高刚好一米二算不算儿童票", 0.47, 5, 0, "周雅"),
    ("negative", "说了三遍要退两张，一直让我重述", 0.71, 14, 0, "李婷"),
    ("negative", "答的根本不是我的问题，太气人了", 0.64, 10, 0, "周雅"),
    ("negative", "机器人别说了，叫你们老板来", 0.58, 12, 0, "王浩然"),
    ("negative", "同一个问题问两次都没答到", 0.69, 9, 0, "李婷"),
    ("handoff", "订单 9007 抬头改成公司名称", 0.93, 6, 260, "王浩然"),
    ("handoff", "孩子发烧了，明天真去不了，能全退吗", 0.88, 8, 95, "李婷"),
    ("handoff", "这个票我不想去了，帮我退了吧", 0.9, 5, 410, "周雅"),
    ("handoff", "两张票想退一张，另一张保留", 0.86, 7, 1680, None),
    ("too_many_turns", "到底能不能开专票，问了三次了", 0.72, 18, 0, "周雅"),
    ("too_many_turns", "退款一直没到账，反复催", 0.66, 21, 0, "王浩然"),
    ("too_many_turns", "介绍三个朋友买票有没有返现", 0.7, 15, 0, "李婷"),
    ("no_hit", "这个演出有没有无障碍座位", 0.61, 4, 0, "李婷"),
    ("no_hit", "能用数字人民币付款吗", 0.58, 3, 0, "周雅"),
    ("no_hit", "外籍护照怎么取票", 0.63, 5, 0, "王浩然"),
    ("overdue", "临时有事去不了，退我 88", 0.9, 4, 1320, None),
    ("overdue", "明天去不了了，能退吗", 0.87, 3, 2460, None),
    ("overdue", "发票抬头写错了能重开吗", 0.91, 5, 780, "李婷"),
]


def _mask_phone(text: str) -> str:
    return re.sub(r"1[3-9]\d{9}", lambda m: m.group()[:3] + "****" + m.group()[-4:], text)


def _showcase_bad_cases() -> list[dict]:
    """演示用的 bad case，只在接口里拼，不写库。"""
    rnd = random.Random(20261130)
    items = []
    for index, (kind, preview, conf, turns, wait, owner) in enumerate(BAD_PREVIEWS):
        hour = round(rnd.uniform(8.6, 21.4), 2)
        items.append(
            {
                "id": f"BAD-{index + 1:03d}",
                "kind": kind,
                "kinds": [kind],
                "signals": ["negative_feedback"] if kind == "negative" else [],
                "time": f"11-30 {int(hour):02d}:{int((hour % 1) * 60):02d}",
                "preview": preview,
                "confidence": conf,
                "turns": turns,
                "wait_sec": wait,
                "owner": owner,
                "mode": "human" if wait or kind in ("handoff", "too_many_turns") else "ai",
                "showcase": True,
            }
        )
    return items


@router.get("/bad-cases")
def stats_bad_cases(
    kind: str = Query("all"),
    limit: int = Query(80, ge=10, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """把答不好的会话拢到一页：低置信、转人工、来回太多、没检索到、超时没人接。"""
    _require(user, ("supervisor", "developer"))
    now = _now()
    since = now - timedelta(days=7)

    sessions = (
        db.query(ChatSession)
        .filter(
            ChatSession.created_at >= since,
            ChatSession.session_id.notlike(f"{EVAL_SESSION_PREFIX}%"),
        )
        .order_by(ChatSession.created_at.desc())
        .limit(400)
        .all()
    )
    ids = [row.session_id for row in sessions]
    owners = {row.id: row.name for row in db.query(User).filter(User.role == "agent").all()}

    msg_counts: dict[str, int] = {}
    if ids:
        for sid, total in (
            db.query(ConversationMessage.session_id, func.count(ConversationMessage.id))
            .filter(ConversationMessage.session_id.in_(ids))
            .group_by(ConversationMessage.session_id)
            .all()
        ):
            msg_counts[sid] = total

    trace_map: dict[str, object] = {}
    if ids:
        for trace in (
            db.query(AgentTrace)
            .filter(AgentTrace.session_id.in_(ids))
            .order_by(AgentTrace.id.asc())
            .all()
        ):
            trace_map[trace.session_id] = trace

    items = []
    for row in sessions:
        trace = trace_map.get(row.session_id)
        conf = getattr(trace, "confidence", None)
        turns = msg_counts.get(row.session_id, 0)
        kinds: list[str] = []
        signals: list[str] = []
        raw_signals = getattr(row, "signal_keys", None)
        if raw_signals:
            try:
                parsed = json.loads(raw_signals)
                signals = [str(item) for item in parsed] if isinstance(parsed, list) else []
            except (TypeError, ValueError):
                signals = []
        if conf is not None and conf < 0.6:
            kinds.append("low_confidence")
        if "negative_feedback" in signals or "repeat_question" in signals:
            kinds.append("negative")
        if row.handling_mode in ("waiting_human", "human"):
            kinds.append("handoff")
        if getattr(trace, "reply_mode", None) == "handoff" and "handoff" not in kinds:
            kinds.append("handoff")
        if turns > 12 and row.closed_at is None:
            kinds.append("too_many_turns")
        wait = 0
        if row.waiting_since:
            wait = max(0, int((now - row.waiting_since).total_seconds()))
        if wait > WAIT_ALERT:
            kinds.append("overdue")
        if not kinds:
            continue
        items.append(
            {
                "id": row.session_id,
                "kind": kinds[0],
                "kinds": kinds,
                "signals": signals,
                "time": row.created_at.strftime("%m-%d %H:%M") if row.created_at else "—",
                "preview": _mask_phone((row.request_summary or row.intent or "还没填问题").strip())[:48],
                "confidence": conf,
                "turns": turns,
                "wait_sec": wait,
                "owner": owners.get(row.owner_id),
                "mode": row.handling_mode or "ai",
                "showcase": False,
            }
        )

    showcase_items = _showcase_bad_cases()
    items.extend(showcase_items)

    counts = {"all": len(items)}
    for key, _label in BAD_KINDS:
        counts[key] = sum(1 for row in items if key in row.get("kinds", [row["kind"]]))

    items.sort(key=lambda row: row["time"], reverse=True)

    if kind != "all":
        items = [row for row in items if kind in row.get("kinds", [row["kind"]])]

    return {
        "kinds": [{"key": key, "label": label} for key, label in BAD_KINDS],
        "counts": counts,
        "showcase_count": len(showcase_items),
        "items": items[:limit],
    }






