"""rewrite 节点四级降级测试（任务 2.4）。

打桩点与现有契约一致：app.agent.graph.chat_completion。
"""

from __future__ import annotations

import json

from app.agent.llm import ModelNotConfigured
from app.agent.graph import run_chat
from app.agent.rewrite import extract_intent_slots
from app.models import ChatSession


def _understand_payload(**overrides) -> str:
    payload = {
        "normalized_query": "顾客想退动物园门票，原因是孩子生病",
        "semantic": None,
        "intent": "refund",
        "phone": "13800008821",
        "order_no": "8821",
        "reason": "illness",
        "wants_human": False,
        "emotion": "calm",
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def test_rewrite_l1_success(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _understand_payload(),
    )
    result = run_chat(db, "S-rw-l1", "我娃明天发烧去不了了，那个动物园的票能退不")
    assert result["rewrite_level"] == "L1"
    assert result["rewrite_reason"] == "ok"
    assert "孩子" in result["rewrite_text"]
    # 意图识别拿到的也是改写后的句子走出的意图
    assert result["intent"] == "refund"


def test_rewrite_validation_failure_falls_to_l1b(db, seeded, monkeypatch):
    calls = {"n": 0}

    def fake(db, messages, temperature=0.2, response_format=None):
        calls["n"] += 1
        if calls["n"] == 1:
            # L1 混入原话没有的数字串
            return _understand_payload(normalized_query="顾客订单号 99999 想退款，孩子生病")
        return _understand_payload()

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    result = run_chat(db, "S-rw-l1b", "我娃明天发烧去不了了，想退动物园的票")
    assert result["rewrite_level"] == "L1b"
    assert result["rewrite_reason"].startswith("l1_failed:")
    assert "99999" not in result["rewrite_text"]
    assert calls["n"] >= 2


def test_rewrite_l1b_failure_falls_to_l2(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _understand_payload(
            normalized_query="顾客订单号 99999 想退款，孩子生病"
        ),
    )
    result = run_chat(db, "S-rw-l2", "我娃明天发烧去不了了，那个动物园的票能退不")
    assert result["rewrite_level"] == "L2"
    # 词典改写生效
    assert "孩子" in result["rewrite_text"]
    assert "无法前往" in result["rewrite_text"]
    assert "99999" not in result["rewrite_text"]


def test_rewrite_model_unavailable_falls_to_l2(db, seeded, monkeypatch):
    def raise_no_model(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_no_model)
    result = run_chat(db, "S-rw-down", "我娃明天发烧去不了了，那个动物园的票能退不")
    assert result["rewrite_level"] == "L2"
    assert result["rewrite_reason"].startswith("model_unavailable:")
    # 流程不中断：继续退款收集
    assert result["blocked"] is False


def test_rewrite_rejects_new_negation(db, seeded, monkeypatch):
    calls = {"n": 0}

    def fake(db, messages, temperature=0.2, response_format=None):
        calls["n"] += 1
        if calls["n"] == 1:
            # 原话没有「不退」，改写不能加
            return _understand_payload(normalized_query="顾客说先不退了，想改期")
        return _understand_payload()

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    result = run_chat(db, "S-rw-neg", "我娃明天发烧去不了了，想退动物园的票")
    assert result["rewrite_level"] in ("L1b", "L2")
    assert "先不退" not in result["rewrite_text"]


def test_rewrite_rejects_changed_refund_polarity(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _understand_payload(
            normalized_query="顾客订单 8821 不准备退款"
        ),
    )
    result = run_chat(db, "S-rw-polarity", "订单 8821，我想退款")
    assert result["rewrite_level"] == "L3"
    assert result["rewrite_text"] == "订单 8821，我想退款"


def test_extractor_uses_spans_and_preserves_absent_fields():
    fields = extract_intent_slots("13800008821 8821 想退款")
    assert fields["phone"] == "13800008821"
    assert fields["order_no"] == "8821"
    assert fields["reason"] is None
    assert fields["wants_human"] is None
    assert fields["emotion"] is None


def test_rewrite_rejects_added_default_reason(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        lambda *args, **kwargs: _understand_payload(
            normalized_query="顾客订单 8821，临时去不了想退款"
        ),
    )
    result = run_chat(db, "S-rw-added-reason", "订单 8821，我想退款")
    assert result["rewrite_level"] == "L3"
    assert result["rewrite_text"] == "订单 8821，我想退款"


def test_rewrite_model_unavailable_uses_original_at_l3(db, seeded, monkeypatch):
    def raise_no_model(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_no_model)
    result = run_chat(db, "S-rw-down-l3", "你好")
    assert result["rewrite_level"] == "L3"
    assert result["rewrite_text"] == "你好"


def test_awaiting_mode_skips_rewrite(db, seeded, monkeypatch):
    calls = {"n": 0}

    def fake(db, messages, temperature=0.2, response_format=None):
        calls["n"] += 1
        return _understand_payload()

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    session_id = "S-rw-await"
    # 第一轮：病假属例外，走到材料等待阶段
    first = run_chat(db, session_id, "13800008821，订单 8821 想退")
    assert first["mode"] == "awaiting_evidence"
    calls["n"] = 0
    # 第二轮是材料阶段短答：不调模型，rewrite 跳过
    second = run_chat(db, session_id, "好的我知道了")
    assert second["rewrite_level"] == "skipped"
    assert calls["n"] == 0
    session = db.get(ChatSession, session_id)
    assert session is not None
