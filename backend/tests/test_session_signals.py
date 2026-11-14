"""观察信号服务测试：六条规则的判定、幂等重算、自动入队与存量补算。

全部直接写库驱动，不调模型、不联网；工单用 seeded 夹具里的订单直接建。
"""

from __future__ import annotations

from app.models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    SessionReview,
    SignalRule,
    Ticket,
)
from app.services.signals import (
    backfill_signals,
    ensure_default_signal_rules,
    evaluate_signals,
    load_rules,
    reevaluate_session,
)


def _make_session(db, session_id, *, handling_mode="ai", signal_keys=None):
    # signal_keys=None 时不显式传参：JSON 列显式传 None 会落成 JSON 'null' 而不是 SQL NULL，
    # 会让「补算只处理未评估会话」的口径失真（线上新建会话就是不带这一列的）。
    values = dict(
        session_id=session_id,
        state={},
        conversation_no=f"C-{session_id}",
        handling_mode=handling_mode,
        intent="order_query",
        request_summary="顾客咨询订单状态",
    )
    if signal_keys is not None:
        values["signal_keys"] = signal_keys
    session = ChatSession(**values)
    db.add(session)
    db.flush()
    return session


def _add_message(db, session_id, role, content):
    db.add(ConversationMessage(session_id=session_id, role=role, content=content))
    db.flush()


def _add_trace_with_tool_error(db, session_id):
    """一条带工具失败事件的 trace（结构按 reply_meta.debug 仿造）。"""
    db.add(
        AgentTrace(
            session_id=session_id,
            reply="工具调用失败。",
            reply_meta={
                "debug": {
                    "events": [
                        {
                            "type": "tool_result",
                            "payload": {"tool": "get_order", "ok": False, "error": "工具超时"},
                        }
                    ]
                }
            },
        )
    )
    db.flush()


def _add_rejected_ticket(db, session_id, order):
    db.add(
        Ticket(
            order_id=order.id,
            session_id=session_id,
            status="rejected",
            intent="refund_apply",
            customer_request="能退吗",
        )
    )
    db.flush()


# --- 单条规则 ---


def test_handoff_signal(db, seeded):
    session = _make_session(db, "S-sig-handoff", handling_mode="waiting_human")
    assert evaluate_signals(db, session) == ["handoff"]


def test_tool_error_signal(db, seeded):
    session = _make_session(db, "S-sig-tool-error")
    _add_trace_with_tool_error(db, "S-sig-tool-error")
    assert "tool_error" in evaluate_signals(db, session)


def test_tool_error_not_hit_on_clean_trace(db, seeded):
    session = _make_session(db, "S-sig-tool-ok")
    db.add(
        AgentTrace(
            session_id="S-sig-tool-ok",
            reply="正常回复。",
            reply_meta={"debug": {"events": [{"type": "tool_result", "payload": {"tool": "get_order", "ok": True}}]}},
        )
    )
    db.flush()
    assert "tool_error" not in evaluate_signals(db, session)


def test_repeat_question_threshold(db, seeded):
    session = _make_session(db, "S-sig-repeat")
    _add_message(db, "S-sig-repeat", "user", "能退吗？")
    _add_message(db, "S-sig-repeat", "bot", "请提供订单号。")
    # 只问一次不命中
    assert "repeat_question" not in evaluate_signals(db, session)
    # 同一问题再问一次（归一化后相同）即命中
    _add_message(db, "S-sig-repeat", "user", "能退吗？")
    assert "repeat_question" in evaluate_signals(db, session)


def test_negative_feedback_keyword(db, seeded):
    session = _make_session(db, "S-sig-negative")
    _add_message(db, "S-sig-negative", "user", "一直转人工，我要投诉！")
    assert "negative_feedback" in evaluate_signals(db, session)


def test_ticket_rejected_signal(db, seeded):
    session = _make_session(db, "S-sig-rejected")
    _add_rejected_ticket(db, "S-sig-rejected", seeded.order_full)
    assert "ticket_rejected" in evaluate_signals(db, session)


def test_sample_deterministic_and_ratio(db, seeded):
    session = _make_session(db, "S-sig-sample")
    assert evaluate_signals(db, session) == evaluate_signals(db, session), (
        "同一会话重复评估，抽样结果必须一致"
    )

    # ratio=100 时未命中信号的会话必然进抽样
    rule = db.get(SignalRule, "sample")
    rule.params = {"ratio": 100}
    db.flush()
    assert evaluate_signals(db, session) == ["sample"]

    # ratio=0 时永不抽样
    rule.params = {"ratio": 0}
    db.flush()
    assert evaluate_signals(db, session) == []


def test_sample_only_kicks_in_without_other_signals(db, seeded):
    """命中了真实信号时就不再叠加抽样，来源保持 signal。"""
    ensure_default_signal_rules(db)
    db.flush()
    session = _make_session(db, "S-sig-handoff-plus", handling_mode="waiting_human")
    rule = db.get(SignalRule, "sample")
    rule.params = {"ratio": 100}
    db.flush()
    assert evaluate_signals(db, session) == ["handoff"]


# --- 重算与入队 ---


def test_reevaluate_marks_and_enqueues_once(db, seeded):
    session = _make_session(db, "S-sig-enqueue", handling_mode="waiting_human")
    reevaluate_session(db, "S-sig-enqueue")
    db.commit()
    assert session.signal_keys == ["handoff"]

    reviews = db.query(SessionReview).filter(SessionReview.session_id == "S-sig-enqueue").all()
    assert len(reviews) == 1, "重复评估不应产生第二条队列记录"
    assert reviews[0].status == "pending"
    assert reviews[0].source == "signal"
    assert reviews[0].signal_keys == ["handoff"]

    reevaluate_session(db, "S-sig-enqueue")
    db.commit()
    assert (
        db.query(SessionReview).filter(SessionReview.session_id == "S-sig-enqueue").count() == 1
    )


def test_reevaluate_updates_keys_but_keeps_review(db, seeded):
    """信号会随状态消失而清空，但队列记录保留（评审状态另行流转）。"""
    session = _make_session(db, "S-sig-clear", handling_mode="waiting_human")
    reevaluate_session(db, "S-sig-clear")
    db.commit()
    assert session.signal_keys == ["handoff"]

    session.handling_mode = "ai"
    reevaluate_session(db, "S-sig-clear")
    db.commit()
    assert session.signal_keys == [], "信号消失后应重算为空集合"
    assert (
        db.query(SessionReview).filter(SessionReview.session_id == "S-sig-clear").count() == 1
    ), "已入队的记录不因信号消失而删除"


def test_reevaluate_skips_eval_sessions(db, seeded):
    reevaluate_session(db, "EVAL-test-1")
    db.commit()
    assert db.get(ChatSession, "EVAL-test-1") is None
    assert db.query(SessionReview).count() == 0


def test_sample_enqueue_uses_sample_source(db, seeded):
    ensure_default_signal_rules(db)
    db.flush()
    session = _make_session(db, "S-sig-sample-enqueue")
    rule = db.get(SignalRule, "sample")
    rule.params = {"ratio": 100}
    db.flush()
    reevaluate_session(db, "S-sig-sample-enqueue")
    db.commit()
    review = (
        db.query(SessionReview).filter(SessionReview.session_id == "S-sig-sample-enqueue").one()
    )
    assert review.source == "sample"
    assert review.signal_keys == ["sample"]


# --- 规则读取与回落 ---


def test_rules_fallback_when_table_emptied(db, seeded):
    """规则表被清空也能回落到内置默认六条，评估不中断。"""
    load_rules(db)  # 先触发默认写入
    db.query(SignalRule).delete()
    db.flush()
    rules = load_rules(db)
    assert [rule["key"] for rule in rules] == [
        "handoff",
        "tool_error",
        "repeat_question",
        "ticket_rejected",
        "negative_feedback",
        "sample",
    ]


def test_disabled_rule_not_evaluated(db, seeded):
    ensure_default_signal_rules(db)
    db.flush()
    session = _make_session(db, "S-sig-disabled", handling_mode="waiting_human")
    rule = db.get(SignalRule, "handoff")
    rule.enabled = False
    db.flush()
    assert evaluate_signals(db, session) == []


# --- 存量补算 ---


def test_backfill_only_touches_unevaluated(db, seeded):
    ensure_default_signal_rules(db)
    db.flush()
    evaluated = _make_session(db, "S-sig-backfilled", signal_keys=[])
    untouched = _make_session(db, "S-sig-backfill-me", handling_mode="waiting_human")
    processed = backfill_signals(db)
    assert processed == 1, "只应补算还没评估过的那条会话"
    assert evaluated.signal_keys == [], "已评估过的会话不应被重算"
    assert untouched.signal_keys == ["handoff"], "未评估的会话应被补算"
