from __future__ import annotations

import json

import pytest

from app.agent import reply_policy
from app.agent.graph import run_chat
from app.agent.llm import ModelNotConfigured
from app.agent.prompts import FALLBACK_OPEN_REPLY
from app.models import AgentTrace


def _fake_chat(respond_text: str = "您几位一起去呀？", fail_respond: bool = False):
    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        if fail_respond:
            raise ModelNotConfigured("no key")
        return respond_text

    return fake


def _latest_trace(db, session_id: str) -> AgentTrace:
    return (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == session_id)
        .order_by(AgentTrace.id.desc())
        .first()
    )


@pytest.fixture()
def flags(monkeypatch):
    monkeypatch.setattr(reply_policy.settings, "reply_policy_v2", False)
    monkeypatch.setattr(reply_policy.settings, "reply_policy_shadow", False)
    return reply_policy.settings


def test_v2_flag_off_keeps_deterministic_task_reply(db, seeded, flags, monkeypatch):
    flags.reply_policy_shadow = False
    calls: list[str] = []

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        calls.append(system)
        return "模型改写后的追问"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    result = run_chat(db, None, "深圳有什么好玩的")
    assert result["route"] == "deterministic"
    assert result["reply_mode"] == "deterministic_task"
    assert "几个人" in result["reply"]
    assert calls == []


def test_shadow_mode_records_model_reply_without_sending(db, seeded, flags, monkeypatch):
    flags.reply_policy_shadow = True
    monkeypatch.setattr("app.agent.graph.chat_completion", _fake_chat("您几位一起去呀？"))
    result = run_chat(db, None, "深圳有什么好玩的")

    assert result["route"] == "deterministic"
    assert result["reply_mode"] == "deterministic_task"
    assert "几个人" in result["reply"]
    trace = _latest_trace(db, result["session_id"])
    shadow = trace.reply_meta["shadow"]
    assert shadow["model_reply"] == "您几位一起去呀？"
    assert shadow["template_reply"] == result["reply"]
    assert shadow["sent"] == "template"
    assert shadow["validation"]["ok"] is True


def test_shadow_mode_does_not_change_customer_reply(db, seeded, flags, monkeypatch):
    flags.reply_policy_shadow = False
    monkeypatch.setattr("app.agent.graph.chat_completion", _fake_chat("模型版本"))
    baseline = run_chat(db, None, "深圳有什么好玩的")

    flags.reply_policy_shadow = True
    shadowed = run_chat(db, None, "深圳有什么好玩的")
    assert shadowed["reply"] == baseline["reply"]
    assert shadowed["route"] == baseline["route"] == "deterministic"


def test_shadow_model_failure_is_recorded_without_breaking_reply(
    db, seeded, flags, monkeypatch
):
    flags.reply_policy_shadow = True
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_chat(fail_respond=True)
    )
    result = run_chat(db, None, "深圳有什么好玩的")
    assert "几个人" in result["reply"]
    trace = _latest_trace(db, result["session_id"])
    shadow = trace.reply_meta["shadow"]
    assert shadow["model_reply"] == ""
    assert shadow["validation"]["ok"] is False
    assert "model_not_configured" in shadow["validation"]["reasons"]


def test_presale_answer_wins_over_model_query_label(db, seeded, flags, monkeypatch):
    intents = iter(["other", "query", "query"])

    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": next(intents)}, ensure_ascii=False)
        return "在售候选"

    monkeypatch.setattr("app.agent.graph.chat_completion", fake)
    first = run_chat(db, None, "深圳有什么好玩的")
    second = run_chat(db, first["session_id"], "深圳，两个人，情侣约会")
    third = run_chat(db, first["session_id"], "不是说过了吗？深圳，两个人，情侣约会")

    assert first["scenario"] == "P2"
    assert second["scenario"] == "P2"
    assert third["scenario"] == "P2"
    assert second["task_id"] == first["task_id"]
    assert "哪天" in second["reply"] or "一天还是两天" in second["reply"]


def test_shadow_records_template_for_model_generated_reply(db, seeded, flags, monkeypatch):
    flags.reply_policy_shadow = True
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_chat("在的亲，您说～")
    )
    result = run_chat(db, None, "随便聊聊吧")
    assert result["route"] == "llm"
    trace = _latest_trace(db, result["session_id"])
    shadow = trace.reply_meta["shadow"]
    assert shadow["model_reply"] == "在的亲，您说～"
    assert shadow["template_reply"] == FALLBACK_OPEN_REPLY
    assert shadow["sent"] == "model"
