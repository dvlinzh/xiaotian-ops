"""敏感筛查测试（任务 3.5）：词表三层动作 + 审计不留原文。"""

from __future__ import annotations

import json

from app.agent import screening
from app.agent.graph import run_chat
from app.models import ChatSession, ScreeningEvent, Ticket


def _payload_with_semantic(category: str | None, confidence: float | None, **overrides) -> str:
    semantic = None if category is None else {"category": category, "confidence": confidence}
    payload = {
        "normalized_query": "顾客想退动物园门票",
        "semantic": semantic,
        "intent": "refund",
        "phone": "13800008821",
        "order_no": "8821",
        "reason": "illness",
        "wants_human": False,
        "emotion": "calm",
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def test_wordlist_political_blocks(db, seeded):
    result = run_chat(db, "S-sc-pol", "示例涉政词一 帮我处理下")
    assert result["blocked"] is True
    assert result["screening"]["source"] == "wordlist"
    assert result["screening"]["category"] == "political"
    assert result["ticket_id"] is None
    event = db.query(ScreeningEvent).filter(ScreeningEvent.session_id == "S-sc-pol").first()
    assert event is not None
    assert event.action == "blocked"
    assert event.pattern_id == "pol_sample_1"
    assert event.message_hash and len(event.message_hash) == 64
    # 审计不留原文
    assert "示例涉政词一" not in (event.message_hash or "")


def test_wordlist_porn_blocks(db, seeded):
    result = run_chat(db, "S-sc-porn", "这个 示例涉黄词一 的内容")
    assert result["blocked"] is True
    assert result["screening"]["category"] == "porn"


def test_normal_message_not_blocked(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic(None, None),
    )
    result = run_chat(db, "S-sc-normal", "我娃明天发烧去不了了，那个动物园的票能退不")
    assert result["blocked"] is False
    assert db.query(ScreeningEvent).filter(ScreeningEvent.session_id == "S-sc-normal").count() == 0


def test_semantic_high_confidence_blocks(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic("porn", 0.95),
    )
    result = run_chat(db, "S-sc-high", "发你一张图片你看看")
    assert result["blocked"] is True
    assert result["screening"]["source"] == "model"
    assert result["screening"]["confidence"] >= screening.SEMANTIC_BLOCK_THRESHOLD
    event = (
        db.query(ScreeningEvent)
        .filter(ScreeningEvent.session_id == "S-sc-high", ScreeningEvent.source == "model")
        .first()
    )
    assert event is not None and event.action == "blocked"


def test_semantic_low_confidence_clarifies_then_hands_off(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic("porn", 0.50),
    )
    session_id = "S-sc-low"
    # 第一轮低置信：澄清，不拦截
    first = run_chat(db, session_id, "发你一张图片你看看")
    assert first["blocked"] is False
    assert first["reply"] == screening.CLARIFY_REPLY
    assert first["screening"]["action"] == "clarified"
    # 第二轮同会话再低置信：转人工（顾客带了订单信息，直接建单）
    second = run_chat(db, session_id, "手机号 13800008821，订单 8821，刚才那个事")
    assert second["screening"]["action"] == "handoff"
    assert second["ticket_id"] is not None
    ticket = db.get(Ticket, second["ticket_id"])
    assert ticket is not None and ticket.status == "escalated"
    assert "疑似敏感内容" in ticket.handoff_summary
    assert "0.50" in ticket.handoff_summary
    # 摘要不复制原文
    assert "图片你看看" not in ticket.handoff_summary
    event = (
        db.query(ScreeningEvent)
        .filter(ScreeningEvent.session_id == session_id, ScreeningEvent.action == "handoff")
        .first()
    )
    assert event is not None


def test_low_confidence_handoff_without_order_collects_first(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic(
            "porn", 0.50, phone=None, order_no=None, intent="other"
        ),
    )
    session_id = "S-sc-nocollect"
    run_chat(db, session_id, "发你一张图片你看看")
    second = run_chat(db, session_id, "你懂我意思吧")
    assert second["ticket_id"] is None
    assert second["mode"] == "collecting"
    # 第三轮只补手机号：不能仅凭手机号命中任意订单
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic(
            "porn", 0.50, phone=None, order_no=None, intent="other"
        ),
    )
    partial = run_chat(db, session_id, "手机号 13800008821")
    assert partial["ticket_id"] is None
    session = db.get(ChatSession, session_id)
    assert session.state["pending_screening_handoff"] is True

    # 第四轮补齐订单号：拿到完整槽位再建 handoff 工单
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic(
            "porn", 0.50, phone="13800008821", order_no="8821", intent="other"
        ),
    )
    complete = run_chat(db, session_id, "手机号 13800008821，订单 8821")
    assert complete["ticket_id"] is not None
    ticket = db.get(Ticket, complete["ticket_id"])
    assert ticket is not None and "疑似敏感内容" in ticket.handoff_summary


def test_semantic_unavailable_falls_back_to_wordlist_only(db, seeded, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("llm down")

    monkeypatch.setattr("app.agent.graph.chat_completion", broken)
    result = run_chat(db, "S-sc-down", "我娃明天发烧去不了了，想退动物园的票")
    # 模型挂了不拦截、不澄清，流程继续（词表仍在 screen 节点生效）
    assert result["blocked"] is False
    assert result["rewrite_level"] == "L2"
    event = (
        db.query(ScreeningEvent)
        .filter(ScreeningEvent.session_id == "S-sc-down")
        .one()
    )
    assert event.action == "semantic_unavailable"


def test_missing_or_invalid_semantic_result_is_audited(db, seeded, monkeypatch):
    def fake(db, messages, temperature=0.2, response_format=None):
        if "规范化器" in messages[0]["content"]:
            return json.dumps(
                {"normalized_query": "顾客因孩子生病想退动物园门票"},
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "intent": "refund",
                "phone": None,
                "order_no": None,
                "reason": "illness",
                "wants_human": False,
                "emotion": "calm",
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    run_chat(db, "S-sc-missing-semantic", "孩子生病了想退动物园门票")
    events = (
        db.query(ScreeningEvent)
        .filter(ScreeningEvent.session_id == "S-sc-missing-semantic")
        .all()
    )
    assert [event.action for event in events] == ["semantic_unavailable"]


def test_explicit_null_semantic_result_is_available(db, seeded, monkeypatch):
    def fake(db, messages, temperature=0.2, response_format=None):
        if "规范化器" in messages[0]["content"]:
            return json.dumps(
                {
                    "normalized_query": "顾客因孩子生病想退动物园门票",
                    "semantic": None,
                },
                ensure_ascii=False,
            )
        return _payload_with_semantic(None, None, reason="illness")

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    run_chat(db, "S-sc-null-semantic", "孩子生病了想退动物园门票")
    assert (
        db.query(ScreeningEvent)
        .filter(ScreeningEvent.session_id == "S-sc-null-semantic")
        .count()
        == 0
    )


def test_invalid_semantic_category_is_audited(db, seeded, monkeypatch):
    def fake(db, messages, temperature=0.2, response_format=None):
        if "规范化器" in messages[0]["content"]:
            return json.dumps(
                {
                    "normalized_query": "顾客因孩子生病想退动物园门票",
                    "semantic": {"category": "unknown", "confidence": 0.5},
                },
                ensure_ascii=False,
            )
        return _payload_with_semantic(None, None, reason="illness")

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    run_chat(db, "S-sc-invalid-semantic", "孩子生病了想退动物园门票")
    event = (
        db.query(ScreeningEvent)
        .filter(ScreeningEvent.session_id == "S-sc-invalid-semantic")
        .one()
    )
    assert event.action == "semantic_unavailable"


def test_pending_screening_uses_persisted_flag_when_model_is_down(
    db, seeded, monkeypatch
):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _payload_with_semantic(
            "porn", 0.50, phone=None, order_no=None, intent="other"
        ),
    )
    session_id = "S-sc-persisted-flag"
    first = run_chat(db, session_id, "帮我看看这个")
    assert first["ticket_id"] is None
    pending = run_chat(db, session_id, "你懂我意思吧")
    assert pending["ticket_id"] is None

    def broken(*args, **kwargs):
        raise RuntimeError("llm down")

    monkeypatch.setattr("app.agent.graph.chat_completion", broken)
    second = run_chat(db, session_id, "手机号 13800008821，订单 8821")
    ticket = db.get(Ticket, second["ticket_id"])
    assert ticket is not None
    assert "porn" in ticket.handoff_summary
    assert "0.50" in ticket.handoff_summary


def test_hmac_changes_with_message(db, seeded):
    h1 = screening.hash_message("你好")
    h2 = screening.hash_message("你好啊")
    assert h1 != h2
    assert screening.hash_message("你好") == h1  # 稳定可关联
