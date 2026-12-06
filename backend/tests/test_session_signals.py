"""观察信号服务测试：规则判定、幂等重算、诊断工单同步与存量补算。

全部直接写库驱动，不调模型、不联网；工单用 seeded 夹具里的订单直接建。
"""

from __future__ import annotations

from app.models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    DiagnosisTicket,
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
from app.services.signal_catalog import SIGNALS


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
    session.handling_mode = "human"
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


def test_customer_handoff_request_skips_first_message(db, seeded):
    session = _make_session(db, "S-sig-handoff-request")
    _add_message(db, "S-sig-handoff-request", "user", "我要转人工")
    assert "customer_handoff_request" not in evaluate_signals(db, session), (
        "一进来就要求转人工不算主动转人工信号"
    )
    _add_message(db, "S-sig-handoff-request", "user", "你好")
    _add_message(db, "S-sig-handoff-request", "user", "那帮我转人工吧")
    assert "customer_handoff_request" in evaluate_signals(db, session)


def test_ask_real_person_signal(db, seeded):
    session = _make_session(db, "S-sig-real-person")
    _add_message(db, "S-sig-real-person", "user", "你们是真人吗？")
    assert "ask_real_person" in evaluate_signals(db, session)


def test_safety_block_signal(db, seeded):
    session = _make_session(db, "S-sig-safety")
    db.add(
        AgentTrace(
            session_id="S-sig-safety",
            reply="这个问题我暂时不能回答。",
            reply_meta={"safety_action": "block"},
        )
    )
    db.flush()
    assert "safety_block" in evaluate_signals(db, session)


def test_repeat_contact_signal(db, seeded):
    _make_session(db, "S-sig-contact-1")
    _add_message(db, "S-sig-contact-1", "user", "我的手机是13800138000，订单查不到")
    session = _make_session(db, "S-sig-contact-2")
    _add_message(db, "S-sig-contact-2", "user", "还是我，13800138000，再问一次")
    assert "repeat_contact" in evaluate_signals(db, session)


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


# --- 重算与诊断 ---


def _ticket_for(db, session_id):
    return (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.session_id == session_id)
        .first()
    )


def test_reevaluate_marks_and_creates_diagnosis_once(db, seeded):
    session = _make_session(db, "S-sig-enqueue", handling_mode="waiting_human")
    reevaluate_session(db, "S-sig-enqueue")
    db.commit()
    assert session.signal_keys == ["handoff"]

    ticket = _ticket_for(db, "S-sig-enqueue")
    assert ticket is not None, "命中信号应创建诊断工单"
    assert ticket.status == "pending"
    assert ticket.problem_tags == ["handoff"]

    reevaluate_session(db, "S-sig-enqueue")
    db.commit()
    assert (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.session_id == "S-sig-enqueue")
        .count()
        == 1
    ), "重复评估不应产生第二张诊断工单"


def test_reevaluate_updates_keys_but_keeps_diagnosis(db, seeded):
    """信号会随状态消失而清空，但已生成的诊断工单保留当时快照。"""
    session = _make_session(db, "S-sig-clear", handling_mode="waiting_human")
    reevaluate_session(db, "S-sig-clear")
    db.commit()
    assert session.signal_keys == ["handoff"]
    assert _ticket_for(db, "S-sig-clear") is not None

    session.handling_mode = "ai"
    reevaluate_session(db, "S-sig-clear")
    db.commit()
    assert session.signal_keys == [], "信号消失后应重算为空集合"
    assert _ticket_for(db, "S-sig-clear") is not None, "已生成的诊断工单不因信号消失而删除"


def test_reevaluate_skips_eval_sessions(db, seeded):
    reevaluate_session(db, "EVAL-test-1")
    db.commit()
    assert db.get(ChatSession, "EVAL-test-1") is None
    assert db.query(DiagnosisTicket).count() == 0


def test_sample_enqueues_sample_diagnosis(db, seeded):
    ensure_default_signal_rules(db)
    db.flush()
    session = _make_session(db, "S-sig-sample-enqueue")
    rule = db.get(SignalRule, "sample")
    rule.params = {"ratio": 100}
    db.flush()
    reevaluate_session(db, "S-sig-sample-enqueue")
    db.commit()
    ticket = _ticket_for(db, "S-sig-sample-enqueue")
    assert ticket is not None
    assert ticket.problem_tags == ["sample"]


# --- 规则读取与回落 ---


def test_rules_fallback_when_table_emptied(db, seeded):
    """规则表被清空也能回落到内置默认目录，评估不中断。"""
    load_rules(db)  # 先触发默认写入
    db.query(SignalRule).delete()
    db.flush()
    rules = load_rules(db)
    assert [rule["key"] for rule in rules] == [spec["key"] for spec in SIGNALS]


def test_disabled_rule_not_evaluated(db, seeded):
    ensure_default_signal_rules(db)
    db.flush()
    session = _make_session(db, "S-sig-disabled", handling_mode="waiting_human")
    rule = db.get(SignalRule, "handoff")
    rule.enabled = False
    db.flush()
    assert evaluate_signals(db, session) == []


# --- 存量补算 ---


def test_backfill_modes(db, seeded):
    ensure_default_signal_rules(db)
    db.flush()
    evaluated = _make_session(db, "S-sig-backfilled", signal_keys=[])
    untouched = _make_session(db, "S-sig-backfill-me", handling_mode="waiting_human")

    processed = backfill_signals(db, force=False)
    assert processed == 1, "force=False 只应补算还没评估过的那条会话"
    assert evaluated.signal_keys == [], "已评估过的会话不应被重算"
    assert untouched.signal_keys == ["handoff"], "未评估的会话应被补算"

    evaluated.handling_mode = "waiting_human"
    processed = backfill_signals(db, force=True)
    assert processed == 2, "force=True 应重算全部线上会话"
    assert evaluated.signal_keys == ["handoff"], "已评估过的会话也应被重算"
