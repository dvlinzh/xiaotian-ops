from __future__ import annotations

import json

import pytest

from app.agent.graph import run_chat
from app.agent.text import is_repeat_request, looks_like_question, needs_clarification
from app.agent.text import is_unclear_input
from app.config import settings

pytestmark = pytest.mark.usefixtures("deterministic_replies")


def test_unclear_input_detection():
    assert is_unclear_input("ni'm")
    assert is_unclear_input("hello")
    assert is_unclear_input("aaaa")
    assert not is_unclear_input("深圳有什么好玩的")
    assert not is_unclear_input("13800008821")
    assert not is_unclear_input("订单 8821 想退")


def test_unclear_input_routes_to_clarification(db, seeded, monkeypatch):
    monkeypatch.setattr(settings, "reply_policy_v2", True)

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        return "我没太看明白，您把想办的事跟我说说？"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)

    result = run_chat(db, None, "ni'm")

    assert result["reply"]
    assert "您好，请问有什么可以帮您的" not in result["reply"]
    assert "没太看明白" in result["reply"]
    assert "退款" not in result["reply"] and "玩的地方" not in result["reply"]
    assert "澄清" in result["reply_meta"]["task_spec"]["goal"]


def test_vague_chinese_input_routes_to_clarification(db, seeded, monkeypatch):
    monkeypatch.setattr(settings, "reply_policy_v2", True)

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        return "我没太看明白，您把想办的事跟我说说？"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)

    result = run_chat(db, None, "我想问一下那个东西")

    assert "澄清" in result["reply_meta"]["task_spec"]["goal"]


def test_open_chat_is_not_treated_as_clarification(db, seeded, monkeypatch):
    monkeypatch.setattr(settings, "reply_policy_v2", True)

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        return "您想聊点什么？"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)

    result = run_chat(db, None, "随便聊聊吧")

    assert "澄清" not in result["reply_meta"]["task_spec"]["goal"]


def test_acknowledgement_is_not_treated_as_clarification(db, seeded, monkeypatch):
    monkeypatch.setattr(settings, "reply_policy_v2", True)

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        return "好的，有需要随时说。"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)

    result = run_chat(db, None, "好的")

    assert "澄清" not in result["reply_meta"]["task_spec"]["goal"]


def test_unclear_punctuation_gets_clarification(db):
    result = run_chat(db, None, "？？？")

    assert "没太看明白" in result["reply"]
    assert "您好？" not in result["reply"]


def test_command_and_answers_are_not_clarified():
    assert needs_clarification("你查吧") is False
    assert needs_clarification("嗯，你查吧") is False
    assert needs_clarification("那个东西", bot_just_asked=True) is False
    assert needs_clarification("那个东西") is True


def test_looks_like_question():
    assert looks_like_question("方便说下是哪个景区的票吗？") is True
    assert looks_like_question("麻烦提供一下手机号和订单号") is True
    assert looks_like_question("好的，我记下了。") is False


def test_short_answer_after_question_is_not_clarified():
    assert needs_clarification("ok", bot_just_asked=True) is False
    assert needs_clarification("ok") is True
