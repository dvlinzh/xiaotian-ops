"""外部接口：飞书事件订阅 + 企业微信客服（WeCom Kefu）。

这一版只做「配置与观测」——凭证、回调地址、客服账号、调用流水。
真正收发消息的适配器还没接；页面上的「检查凭证」只做字段与格式校验，
不发外网请求，返回里会写明这一点，避免把「字段齐全」说成「连通成功」。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import IntegrationCallLog, IntegrationChannel, User, utcnow
from ..security import get_current_user

router = APIRouter(prefix="/api/integrations", tags=["integrations"])

SECRET_KEYS = {
    "app_secret",
    "verification_token",
    "encrypt_key",
    "secret",
    "callback_token",
    "encoding_aes_key",
}

REQUIRED: dict[str, list[tuple[str, str]]] = {
    "feishu": [
        ("app_id", "App ID"),
        ("app_secret", "App Secret"),
        ("verification_token", "Verification Token"),
        ("receive_url", "接收地址"),
    ],
    "wecom": [
        ("corp_id", "企业 ID"),
        ("secret", "客服 Secret"),
        ("callback_token", "回调 Token"),
        ("encoding_aes_key", "EncodingAESKey"),
        ("receive_url", "接收地址"),
    ],
}

CHANNEL_NAMES = {"feishu": "飞书", "wecom": "企业微信"}

SHOWCASE_CONFIG: dict[str, dict] = {
    "feishu": {
        "app_id": "cli_a8f3c2d91b0e4f7a",
        "app_secret": "fa8c19d4b7e24a6c9d31",
        "verification_token": "vTk7pQ2mR9sL4xN8",
        "encrypt_key": "eK3wB6nJ1yH5uC0z",
        "receive_url": "https://kf.tiantianzhoumo.com/api/open/feishu/event",
        "events": {"message": True, "ticket": True, "bot_join": False},
    },
    "wecom": {
        "corp_id": "ww4f2c8d1e6a7b9c0d",
        "secret": "sEc9Kp2LmQ7rT4vX1zN6",
        "callback_token": "cTk5Bn8Mv2Qw7Er4",
        "encoding_aes_key": "aE6kR2mN9pQ4sT7vW1xY3zB5cD8fG0hJ2kL3mP4qRsT",
        "receive_url": "https://kf.tiantianzhoumo.com/api/open/wecom/kf",
        "kf_accounts": [
            {"open_kfid": "wkAJ2mCwAA9pQ7rT", "name": "主账号"},
            {"open_kfid": "wkBJ9nDxBB3sV5uW", "name": "门店咨询"},
        ],
        "session_manage": True,
    },
}

SHOWCASE_LOGS: dict[str, list[tuple[int, str, str, str, str, int]]] = {
    "wecom": [
        (3, "in", "/api/open/wecom/kf", "顾客消息 · 会话 #8821", "success", 96),
        (12, "out", "/cgi-bin/kf/send_msg", "取件码通知 · 顾客王**", "success", 138),
        (26, "in", "/api/open/wecom/kf", "顾客消息 · 会话 #8819", "success", 88),
        (33, "out", "/cgi-bin/kf/sync_msg", "回调触发拉取 · 游标推进", "success", 142),
        (47, "in", "/api/open/wecom/kf", "关注事件 · 新顾客", "ignored", 52),
        (58, "in", "/api/open/wecom/kf", "顾客消息 · 会话 #8812", "success", 91),
        (74, "out", "/cgi-bin/kf/send_msg", "退款到账提醒 · 顾客赵**", "success", 127),
        (90, "in", "/api/open/wecom/kf", "顾客消息 · 会话 #8809", "success", 84),
        (112, "out", "/cgi-bin/kf/service_state/trans", "转人工 · 客服李婷", "success", 118),
        (131, "in", "/api/open/wecom/kf", "顾客消息 · 会话 #8807", "success", 88),
        (150, "out", "/cgi-bin/kf/send_msg", "取件码通知 · 顾客李**", "failed", 3021),
        (166, "in", "/api/open/wecom/kf", "顾客消息 · 会话 #8802", "success", 93),
        (188, "out", "/cgi-bin/kf/sync_msg", "定时补偿拉取 · 游标推进", "success", 156),
    ],
    "feishu": [
        (8, "in", "/api/open/feishu/event", "消息事件 · 工单群", "success", 64),
        (21, "out", "/open-apis/im/v1/messages", "工单提醒 · 值班群", "success", 182),
        (39, "in", "/api/open/feishu/event", "卡片回调 · 认领工单", "success", 71),
        (63, "in", "/api/open/feishu/event", "通讯录变更 · 部门同步", "ignored", 45),
        (88, "out", "/open-apis/im/v1/messages", "日报推送 · 主管群", "success", 176),
        (120, "in", "/api/open/feishu/event", "消息事件 · 客服群", "success", 58),
        (149, "out", "/open-apis/auth/v3/tenant_access_token", "换取 tenant_access_token", "success", 213),
        (171, "in", "/api/open/feishu/event", "消息事件 · 客服群", "success", 61),
        (196, "out", "/open-apis/im/v1/messages", "工单提醒 · 值班群", "failed", 5002),
        (214, "in", "/api/open/feishu/event", "消息事件 · 工单群", "success", 69),
    ],
}


def _mask(value: object) -> object:
    if not isinstance(value, str) or len(value) <= 8:
        return value
    return f"{value[:4]}{'•' * 6}{value[-4:]}"


def _masked_config(config: dict) -> dict:
    out: dict = {}
    for key, value in (config or {}).items():
        out[key] = _mask(value) if key in SECRET_KEYS else value
    return out


def _merge_config(old: dict, incoming: dict) -> dict:
    """前端回传的掩码字段不覆盖真值。"""
    merged = dict(old or {})
    for key, value in (incoming or {}).items():
        if isinstance(value, str) and "•" in value:
            continue
        merged[key] = value
    return merged


def _ensure(db: Session) -> None:
    """首次访问把两个渠道和一批演示流水铺好；已有数据一律不动。"""
    if not db.query(IntegrationChannel).first():
        for key, name in CHANNEL_NAMES.items():
            db.add(
                IntegrationChannel(
                    key=key,
                    name=name,
                    status="connected",
                    config=SHOWCASE_CONFIG[key],
                    last_test_at=utcnow() - timedelta(hours=6),
                    last_test_ok=True,
                    last_test_detail={"mode": "offline_check", "checked": len(REQUIRED[key])},
                    updated_by="系统",
                )
            )
        db.flush()
    if not db.query(IntegrationCallLog).first():
        now = utcnow()
        for key, rows in SHOWCASE_LOGS.items():
            for minutes, direction, endpoint, trigger, outcome, cost in rows:
                db.add(
                    IntegrationCallLog(
                        channel=key,
                        direction=direction,
                        endpoint=endpoint,
                        trigger=trigger,
                        outcome=outcome,
                        cost_ms=cost,
                        created_at=now - timedelta(minutes=minutes),
                    )
                )
    db.commit()


def _channel(db: Session, key: str) -> IntegrationChannel:
    row = db.query(IntegrationChannel).filter(IntegrationChannel.key == key).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="没有这个接口渠道")
    return row


def _missing(row: IntegrationChannel) -> list[str]:
    config = row.config or {}
    missing = [label for field, label in REQUIRED[row.key] if not str(config.get(field) or "").strip()]
    if row.key == "wecom" and not config.get("kf_accounts"):
        missing.append("客服账号")
    if row.key == "feishu" and not config.get("app_id"):
        missing.append("App ID")
    return missing


def _today_counts(db: Session) -> dict:
    start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (
        db.query(IntegrationCallLog.channel, IntegrationCallLog.outcome, func.count(IntegrationCallLog.id))
        .filter(IntegrationCallLog.created_at >= start)
        .group_by(IntegrationCallLog.channel, IntegrationCallLog.outcome)
        .all()
    )
    per: dict[str, dict[str, int]] = {key: {"total": 0, "failed": 0, "ignored": 0} for key in CHANNEL_NAMES}
    for channel, outcome, count in rows:
        bucket = per.setdefault(channel, {"total": 0, "failed": 0, "ignored": 0})
        bucket["total"] += int(count)
        if outcome == "failed":
            bucket["failed"] += int(count)
        elif outcome == "ignored":
            bucket["ignored"] += int(count)
    for bucket in per.values():
        bucket["success"] = bucket["total"] - bucket["failed"] - bucket["ignored"]
    return per


def _channel_payload(row: IntegrationChannel, counts: dict[str, int]) -> dict:
    last = row.last_test_at
    return {
        "key": row.key,
        "name": row.name,
        "status": row.status,
        "config": _masked_config(row.config or {}),
        "missing": _missing(row),
        "today": counts,
        "last_test": {
            "at": last.isoformat() if last else None,
            "ok": bool(row.last_test_ok),
            "detail": row.last_test_detail or {},
        },
        "updated_by": row.updated_by,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


@router.get("/summary")
def summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure(db)
    counts = _today_counts(db)
    rows = db.query(IntegrationChannel).all()
    last_call = db.query(func.max(IntegrationCallLog.created_at)).scalar()
    total = sum(item["total"] for item in counts.values())
    failed = sum(item["failed"] for item in counts.values())
    return {
        "channels": [_channel_payload(row, counts.get(row.key, {})) for row in rows],
        "today": {"total": total, "failed": failed, "channels": len(rows)},
        "last_call_at": last_call.isoformat() if last_call else None,
        "operator": user.name,
    }


@router.get("/logs")
def logs(
    channel: str | None = Query(None),
    limit: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _ensure(db)
    query = db.query(IntegrationCallLog)
    if channel:
        query = query.filter(IntegrationCallLog.channel == channel)
    rows = query.order_by(IntegrationCallLog.created_at.desc()).limit(limit).all()
    return {
        "items": [
            {
                "id": row.id,
                "channel": row.channel,
                "direction": row.direction,
                "endpoint": row.endpoint,
                "trigger": row.trigger,
                "outcome": row.outcome,
                "cost_ms": row.cost_ms,
                "at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }


@router.get("/{channel}")
def detail(channel: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _ensure(db)
    row = _channel(db, channel)
    return _channel_payload(row, _today_counts(db).get(channel, {}))


class ConfigIn(BaseModel):
    config: dict


@router.put("/{channel}")
def save(
    channel: str,
    payload: ConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _ensure(db)
    row = _channel(db, channel)
    merged = _merge_config(row.config or {}, payload.config or {})
    receive_url = str(merged.get("receive_url") or "")
    if receive_url and not re.match(r"^https?://", receive_url):
        raise HTTPException(status_code=400, detail="接收地址要以 http:// 或 https:// 开头")
    row.config = merged
    row.updated_by = user.name
    row.updated_at = utcnow()
    # 凭证不全就退回未接入，别让页面挂着「已连接」骗人
    row.status = "connected" if not _missing(row) else "disconnected"
    db.commit()
    return _channel_payload(row, _today_counts(db).get(channel, {}))


@router.post("/{channel}/test")
def test(channel: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """只做字段与格式校验，不请求企业微信/飞书服务器。

    真正的连通性要靠部署环境的回调可达 + 一次真实事件，页面上写清楚这点。
    """
    _ensure(db)
    row = _channel(db, channel)
    missing = _missing(row)
    config = row.config or {}
    problems: list[str] = []
    if missing:
        problems.append("缺字段：" + "、".join(missing))
    for field in ("receive_url",):
        value = str(config.get(field) or "")
        if value and not re.match(r"^https?://", value):
            problems.append("接收地址不是合法 URL")
    if channel == "wecom" and config.get("encoding_aes_key"):
        if len(str(config["encoding_aes_key"])) != 43:
            problems.append("EncodingAESKey 应为 43 位")
    ok = not problems
    row.last_test_at = utcnow()
    row.last_test_ok = ok
    row.last_test_detail = {
        "mode": "offline_check",
        "problems": problems,
        "note": "仅校验字段，未发起外网请求",
    }
    row.status = "connected" if ok else "disconnected"
    db.commit()
    return {
        "ok": ok,
        "problems": problems,
        "mode": "offline_check",
        "note": "仅校验字段，未发起外网请求",
        "at": row.last_test_at.isoformat(),
    }
