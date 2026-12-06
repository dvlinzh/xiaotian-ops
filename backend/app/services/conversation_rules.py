"""会话生命周期规则引擎（R1–R7）：阈值可配置 + 定时扫描。

- 规则元数据在 `RULE_SPECS`；生效阈值 = settings 默认值被 app_settings
  （key=`conversation_rules`，value 为 JSON）覆盖，改完立即生效，不用重启。
- `sweep()` 是唯一的规则执行入口：定时任务、工作台读列表、手动触发都走它。
- 幂等：每条规则都会把会话移出触发状态（改 handling_mode 或写状态标记），
  重复扫描不会重复处理；并发下靠带 where 条件的 UPDATE 兜底。
- 只写库，不调模型：bot 的回复链路只在顾客发消息时才跑，扫描不会自己发言。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting, ChatSession, ConversationMessage, Ticket, User
from . import conversations as conversation_service
from .settings import set_setting
from .tickets import OPEN_STATUSES, not_eval_session

RULES_KEY = "conversation_rules"
SWEEP_INTERVAL_SECONDS = 60

# 会话自动关闭原因（与工单 close_reason 分开：工单是另一张表另一套取值）。
AUTO_CLOSE_REASON_SILENT = "customer_silent"
AUTO_CLOSE_REASON_DONE = "customer_done"

THANKS_TEXT = "好的，谢谢您的耐心，祝您出行顺利！"

# R6 结束语：顾客明确表示本次咨询结束。
CLOSING_PHRASES = (
    "好了",
    "谢谢",
    "不用了",
    "谢谢啦",
    "辛苦了",
    "再见",
    "可以了",
    "搞定了",
    "结束了",
    "拜拜",
    "多谢",
    "麻烦了",
)
# 结束语里同时出现这些词，说明顾客还在提新诉求，不能当结束处理。
STILL_BUSY_KEYWORDS = (
    "退款",
    "退钱",
    "退票",
    "退",
    "开票",
    "发票",
    "改期",
    "改签",
    "投诉",
    "订单",
    "请问",
    "如何",
    "还想",
    "想问",
    "还有",
    "还要",
    "需要",
    "材料",
    "工单",
    "电话",
    "联系",
    "转人工",
    "多久",
    "在哪",
    "进度",
    "查",
    "帮我",
    "能不能",
    "可以吗",
    "怎么办",
)
# 结束语后面允许跟的尾巴（语气词、「麻烦你了」这类收尾）；其它尾巴说明顾客还在说事。
CLOSING_TAILS = (
    "了",
    "啦",
    "呀",
    "啊",
    "哦",
    "嗯",
    "哈",
    "呗",
    "咯",
    "呢",
    "嘛",
    "你",
    "您",
    "你们",
    "您们",
    "你了",
    "您了",
    "麻烦你了",
    "辛苦你了",
    "谢谢了",
)

RULE_SPECS: list[dict] = [
    {
        "key": "human_reassure",
        "name": "人工认领未回复安抚",
        "description": "客服认领后一直没回复，bot 插一句「还在帮您处理，请稍等」",
        "unit": "minutes",
        "setting": "conversation_human_reassure_minutes",
        "editable": True,
    },
    {
        "key": "human_return",
        "name": "人工认领超时退回",
        "description": "客服认领后一直没回复，退回待接管队列并释放负责人",
        "unit": "minutes",
        "setting": "conversation_human_return_minutes",
        "editable": True,
    },
    {
        "key": "bot_return",
        "name": "待接管超时交还 bot",
        "description": "退回队列后仍无人接管，交还 bot 自动接待（只改归属，不主动发言）",
        "unit": "minutes",
        "setting": "conversation_bot_return_minutes",
        "editable": True,
    },
    {
        "key": "silent",
        "name": "外发后无回复转静默",
        "description": "最后一条是 bot/agent 消息，之后顾客一直没回复，会话置为静默",
        "unit": "minutes",
        "setting": "conversation_silent_minutes",
        "editable": True,
    },
    {
        "key": "silent_close",
        "name": "外发后无回复自动关闭",
        "description": "bot 或客服发出消息后顾客一直没回复，超时自动暂时关闭会话（顾客再发言可重开）；有未完成工单则不关",
        "unit": "minutes",
        "setting": "conversation_silent_close_minutes",
        "editable": True,
    },
    {
        "key": "customer_done",
        "name": "顾客主动结束",
        "description": "顾客说「好了/谢谢/不用了」等结束语，bot 致谢后关闭；有未完成工单则转人工",
        "unit": "immediate",
        "setting": "",
        "editable": False,
    },
    {
        "key": "wait_timeout",
        "name": "等待接管超时",
        "description": "待接管队列里等待超过该时长，标记为逾期",
        "unit": "minutes",
        "setting": "conversation_wait_timeout_minutes",
        "editable": True,
    },
]


def _default_minutes(spec: dict) -> int:
    """默认阈值动态取 settings：环境变量与测试里的 monkeypatch 都能生效。"""
    if not spec["setting"]:
        return 0
    return int(getattr(settings, spec["setting"], 0))


def _stored_raw(db: Session) -> dict:
    row = db.get(AppSetting, RULES_KEY)
    if row is None or not row.value:
        return {}
    try:
        raw = json.loads(row.value)
    except (TypeError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def thresholds(db: Session) -> dict[str, dict]:
    """生效阈值：app_settings 覆盖 settings 默认值；脏数据一律回落默认值。"""
    result = {
        spec["key"]: {"minutes": _default_minutes(spec), "enabled": True}
        for spec in RULE_SPECS
    }
    raw = _stored_raw(db)
    minutes = raw.get("minutes") if isinstance(raw.get("minutes"), dict) else {}
    enabled = raw.get("enabled") if isinstance(raw.get("enabled"), dict) else {}
    for spec in RULE_SPECS:
        key = spec["key"]
        flag = enabled.get(key)
        if isinstance(flag, bool):
            result[key]["enabled"] = flag
        if not spec["editable"]:
            continue
        value = minutes.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            result[key]["minutes"] = value
    return result


def rules_out(db: Session) -> dict:
    """给设置页的规则清单：生效值 + 默认值 + 是否可改。"""
    current = thresholds(db)
    rules = []
    for spec in RULE_SPECS:
        key = spec["key"]
        rules.append(
            {
                "key": key,
                "name": spec["name"],
                "description": spec["description"],
                "minutes": current[key]["minutes"],
                "unit": spec["unit"],
                "default_minutes": _default_minutes(spec),
                "editable": spec["editable"],
                "enabled": current[key]["enabled"],
            }
        )
    return {
        "rules": rules,
        "raw": {
            "minutes": {key: value["minutes"] for key, value in current.items()},
            "enabled": {key: value["enabled"] for key, value in current.items()},
        },
    }


def save_thresholds(
    db: Session,
    minutes: dict | None,
    enabled: dict | None,
    user: User,
) -> dict:
    """保存阈值（局部更新）；非法值抛 ValueError，交给接口转 400。"""
    specs = {spec["key"]: spec for spec in RULE_SPECS}
    current = thresholds(db)
    new_minutes = {key: value["minutes"] for key, value in current.items()}
    new_enabled = {key: value["enabled"] for key, value in current.items()}
    for key, value in (minutes or {}).items():
        spec = specs.get(key)
        if spec is None:
            raise ValueError(f"未知规则：{key}")
        if not spec["editable"]:
            raise ValueError(f"规则「{spec['name']}」的阈值不可修改")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"规则「{spec['name']}」的分钟数必须是 ≥ 1 的整数")
        new_minutes[key] = value
    for key, value in (enabled or {}).items():
        spec = specs.get(key)
        if spec is None:
            raise ValueError(f"未知规则：{key}")
        new_enabled[key] = bool(value)
    raw = {"minutes": new_minutes, "enabled": new_enabled}
    set_setting(db, RULES_KEY, json.dumps(raw, ensure_ascii=False), user)
    db.commit()
    return raw


def is_closing_message(text: str | None) -> bool:
    """顾客是否明确表示结束：短句 + 结束语 + 后面没有新诉求。"""
    compact = re.sub(r"[\s，,。.!！?？~、；;：:]+", "", text or "")
    if not compact or len(compact) > 20:
        return False
    if any(word in compact for word in STILL_BUSY_KEYWORDS):
        return False
    # 取最后一个结束语；其后只允许语气词收尾，否则说明顾客还在说事。
    end = 0
    for phrase in CLOSING_PHRASES:
        index = compact.rfind(phrase)
        if index >= 0:
            end = max(end, index + len(phrase))
    if not end:
        return False
    tail = compact[end:]
    return tail == "" or tail in CLOSING_TAILS


def _last_user_messages(db: Session, session_ids: list[str]) -> dict[str, str]:
    """每个会话最后一条顾客消息（一条查询，避免按会话数放大查询量）。"""
    if not session_ids:
        return {}
    sub = (
        db.query(
            ConversationMessage.session_id,
            func.max(ConversationMessage.id).label("max_id"),
        )
        .filter(
            ConversationMessage.session_id.in_(session_ids),
            ConversationMessage.role == "user",
        )
        .group_by(ConversationMessage.session_id)
        .subquery()
    )
    rows = (
        db.query(ConversationMessage)
        .join(sub, ConversationMessage.id == sub.c.max_id)
        .all()
    )
    return {row.session_id: row.content for row in rows}


def _open_ticket_counts(db: Session, session_ids: list[str]) -> dict[str, int]:
    """每个会话的未完成工单数（一条查询）。"""
    if not session_ids:
        return {}
    rows = (
        db.query(Ticket.session_id, func.count(Ticket.id))
        .filter(
            Ticket.session_id.in_(session_ids),
            Ticket.status.in_(OPEN_STATUSES),
        )
        .group_by(Ticket.session_id)
        .all()
    )
    return {row[0]: int(row[1]) for row in rows}


def _action(
    session: ChatSession,
    rule: str,
    key: str,
    action: str,
    before: str,
    after: str,
    note: str,
) -> dict:
    return {
        "session_id": session.session_id,
        "conversation_no": session.conversation_no or "",
        "rule": rule,
        "key": key,
        "action": action,
        "before": before,
        "after": after,
        "note": note,
    }


def _apply_customer_done(
    db: Session,
    session: ChatSession,
    now: datetime,
    last_user_text: str,
    open_tickets: int,
) -> dict | None:
    """R6：顾客主动表示结束。"""
    if session.handling_mode not in ("ai", "silent", "waiting_human"):
        # 人工正在接待：由客服自己收尾，bot 不抢着关会话。
        return None
    if not is_closing_message(last_user_text):
        return None
    if open_tickets:
        # 有未完成工单：不自动关，转人工，避免把待处理的退款/改期丢掉。
        before = session.handling_mode
        applied = conversation_service.apply_mode_update(
            db,
            session,
            before,
            {
                "handling_mode": "waiting_human",
                "waiting_since": now,
                "owner_id": None,
            },
        )
        if not applied:
            return None
        conversation_service.add_event(
            db,
            session,
            None,
            "auto_handoff_human",
            before,
            "waiting_human",
            "顾客表示结束，但还有未完成工单，转人工处理",
        )
        conversation_service.refresh_session(db, session)
        return _action(
            session,
            "R6",
            "customer_done",
            "auto_handoff_human",
            before,
            "waiting_human",
            "顾客表示结束，但有未完成工单，不自动关闭，转人工",
        )
    before = session.handling_mode
    applied = conversation_service.apply_mode_update(
        db,
        session,
        before,
        {
            "handling_mode": "closed",
            "closed_at": now,
            "close_reason": AUTO_CLOSE_REASON_DONE,
            "waiting_since": None,
            "unread_for_agent": 0,
            "last_message_at": now,
        },
    )
    if not applied:
        return None
    db.add(
        ConversationMessage(
            session_id=session.session_id, role="bot", content=THANKS_TEXT
        )
    )
    conversation_service.add_event(
        db,
        session,
        None,
        "auto_close_done",
        before,
        "closed",
        "顾客主动表示结束，bot 致谢后关闭",
    )
    conversation_service.refresh_session(db, session)
    return _action(
        session,
        "R6",
        "customer_done",
        "auto_close_done",
        before,
        "closed",
        "顾客主动表示结束，bot 致谢后关闭",
    )


def _apply_silent_close(
    db: Session,
    session: ChatSession,
    now: datetime,
    outbound_at: datetime | None,
    customer_spoke_last: bool,
    open_tickets: int,
    minutes: int,
) -> dict | None:
    """R5：bot/客服外发后顾客超时未回复，自动暂时关闭会话。"""
    if session.handling_mode not in ("ai", "silent", "human", "waiting_human"):
        return None
    if outbound_at is None:
        return None
    # 最后一条是顾客消息：球在客服侧，不属于顾客静默。
    if customer_spoke_last:
        return None
    if now - outbound_at < timedelta(minutes=minutes):
        return None
    if open_tickets:
        # 有未完成工单不自动关闭：留给人工处理，工单不丢。
        return None
    before = session.handling_mode
    applied = conversation_service.apply_mode_update(
        db,
        session,
        before,
        {
            "handling_mode": "closed",
            "closed_at": now,
            "close_reason": AUTO_CLOSE_REASON_SILENT,
            "waiting_since": None,
            "unread_for_agent": 0,
        },
    )
    if not applied:
        return None
    conversation_service.add_event(
        db,
        session,
        None,
        "auto_close_silent",
        before,
        "closed",
        f"外发 {minutes} 分钟无顾客回复，自动关闭",
    )
    conversation_service.refresh_session(db, session)
    return _action(
        session,
        "R5",
        "silent_close",
        "auto_close_silent",
        before,
        "closed",
        f"外发 {minutes} 分钟无顾客回复，自动关闭",
    )


def _apply_overdue(
    db: Session, session: ChatSession, now: datetime, minutes: int
) -> dict | None:
    """R7：等待接管超时标记逾期（每个会话只记一次，保证幂等）。"""
    if session.handling_mode != "waiting_human" or session.waiting_since is None:
        return None
    if now - session.waiting_since < timedelta(minutes=minutes):
        return None
    state = dict(session.state or {})
    if state.get("overdue_at"):
        return None
    state["overdue_at"] = now.isoformat()
    applied = conversation_service.apply_mode_update(
        db, session, "waiting_human", {"state": state}
    )
    if not applied:
        return None
    conversation_service.add_event(
        db,
        session,
        None,
        "overdue",
        "waiting_human",
        "waiting_human",
        f"等待接管超过 {minutes} 分钟，标记逾期",
    )
    return _action(
        session,
        "R7",
        "wait_timeout",
        "overdue",
        "waiting_human",
        "waiting_human",
        f"等待接管超过 {minutes} 分钟，标记逾期",
    )


def _apply_bot_return(
    db: Session, session: ChatSession, now: datetime, minutes: int
) -> dict | None:
    """R3：退回队列后仍无人接管，交还 bot 自动接待。"""
    if session.handling_mode != "waiting_human":
        return None
    # waiting_since 缺失的旧会话退回用最后一条消息时间起算，避免永远卡在队列里。
    started = session.waiting_since or session.last_message_at or session.assigned_at
    if started is None or now - started < timedelta(minutes=minutes):
        return None
    before = session.handling_mode
    state = dict(session.state or {})
    state.pop("handoff", None)
    state.pop("pending_human_request", None)
    state.pop("screening_stop", None)
    state["mode"] = "collecting"
    state["auto_returned_at"] = now.isoformat()
    applied = conversation_service.apply_mode_update(
        db,
        session,
        before,
        {
            "handling_mode": "ai",
            "owner_id": None,
            "assigned_at": None,
            "waiting_since": None,
            "state": state,
        },
    )
    if not applied:
        return None
    conversation_service.add_event(
        db,
        session,
        None,
        "auto_return_to_bot",
        before,
        "ai",
        f"退回队列 {minutes} 分钟仍无人接管，交还 bot 自动接待",
    )
    conversation_service.refresh_session(db, session)
    return _action(
        session,
        "R3",
        "bot_return",
        "auto_return_to_bot",
        before,
        "ai",
        f"退回队列 {minutes} 分钟仍无人接管，交还 bot 自动接待",
    )


def sweep(
    db: Session,
    *,
    now: datetime | None = None,
    session_ids: list[str] | None = None,
    cfg: dict | None = None,
) -> dict:
    """执行 R1–R7，返回本次处理摘要。

    `session_ids` 为 None 表示扫全部未关闭会话；调用方负责 commit。
    """
    now = now or datetime.utcnow()
    cfg = cfg or thresholds(db)
    query = db.query(ChatSession).filter(
        ChatSession.handling_mode != "closed",
        # 评测会话不参与 R1–R7 扫描，避免规则改写评测状态。
        not_eval_session(ChatSession.session_id),
    )
    if session_ids is not None:
        query = query.filter(ChatSession.session_id.in_(session_ids))
    sessions = query.all()
    ids = [session.session_id for session in sessions]
    if not ids:
        return {"scanned": 0, "processed": 0, "by_rule": {}, "actions": []}

    last_user = _last_user_messages(db, ids)
    open_tickets = _open_ticket_counts(db, ids)
    actions: list[dict] = []

    # R6 先判：顾客已经说结束时会话该关，不要再被超时规则改写。
    if cfg["customer_done"]["enabled"]:
        for session in sessions:
            action = _apply_customer_done(
                db,
                session,
                now,
                last_user.get(session.session_id, ""),
                open_tickets.get(session.session_id, 0),
            )
            if action:
                actions.append(action)

    # R1/R2 与 R4 复用 services.conversations 里已有的实现。
    before_state = {
        session.session_id: (
            session.handling_mode,
            bool((session.state or {}).get("reassure_sent")),
        )
        for session in sessions
    }
    human_sessions = [s for s in sessions if s.handling_mode == "human"]
    if human_sessions:
        conversation_service.apply_human_timeouts(
            db,
            human_sessions,
            now,
            reassure_minutes=(
                cfg["human_reassure"]["minutes"]
                if cfg["human_reassure"]["enabled"]
                else 0
            ),
            return_minutes=(
                cfg["human_return"]["minutes"]
                if cfg["human_return"]["enabled"]
                else 0
            ),
        )
    ai_sessions = [s for s in sessions if s.handling_mode == "ai"]
    if ai_sessions:
        conversation_service.mark_silent(
            db,
            ai_sessions,
            now,
            minutes=cfg["silent"]["minutes"] if cfg["silent"]["enabled"] else 0,
        )
    for session in sessions:
        prev_mode, prev_reassure = before_state[session.session_id]
        mode = session.handling_mode
        reassured = bool((session.state or {}).get("reassure_sent"))
        if mode == prev_mode and reassured == prev_reassure:
            continue
        if prev_mode == "human" and mode == "waiting_human":
            actions.append(
                _action(
                    session,
                    "R2",
                    "human_return",
                    "timeout_return",
                    "human",
                    "waiting_human",
                    f"认领后 {cfg['human_return']['minutes']} 分钟未回复，退回待接管",
                )
            )
        elif reassured != prev_reassure:
            actions.append(
                _action(
                    session,
                    "R1",
                    "human_reassure",
                    "reassure",
                    "human",
                    "human",
                    f"认领后 {cfg['human_reassure']['minutes']} 分钟未回复，已安抚顾客",
                )
            )
        elif prev_mode == "ai" and mode == "silent":
            actions.append(
                _action(
                    session,
                    "R4",
                    "silent",
                    "silent",
                    "ai",
                    "silent",
                    f"{cfg['silent']['minutes']} 分钟无顾客回复",
                )
            )

    # R5：bot/客服外发后顾客超时未回复，自动暂时关闭（有未完成工单则不关）。
    if cfg["silent_close"]["enabled"]:
        outbound = conversation_service._last_role_at(db, ids, ("bot", "agent"))
        last_messages = conversation_service._last_messages(db, ids)
        for session in sessions:
            last_message = last_messages.get(session.session_id)
            action = _apply_silent_close(
                db,
                session,
                now,
                outbound.get(session.session_id),
                bool(last_message is not None and last_message.role == "user"),
                open_tickets.get(session.session_id, 0),
                cfg["silent_close"]["minutes"],
            )
            if action:
                actions.append(action)

    # R7：等待接管超时标记逾期。
    if cfg["wait_timeout"]["enabled"]:
        for session in sessions:
            if session.handling_mode != "waiting_human":
                continue
            action = _apply_overdue(
                db, session, now, cfg["wait_timeout"]["minutes"]
            )
            if action:
                actions.append(action)

    # R3：退回队列后仍无人接管，交还 bot（只改归属，bot 不会自己发言）。
    if cfg["bot_return"]["enabled"]:
        for session in sessions:
            if session.handling_mode != "waiting_human":
                continue
            action = _apply_bot_return(
                db, session, now, cfg["bot_return"]["minutes"]
            )
            if action:
                actions.append(action)

    by_rule: dict[str, int] = {}
    for action in actions:
        by_rule[action["rule"]] = by_rule.get(action["rule"], 0) + 1
    return {
        "scanned": len(sessions),
        "processed": len({action["session_id"] for action in actions}),
        "by_rule": by_rule,
        "actions": actions,
    }
