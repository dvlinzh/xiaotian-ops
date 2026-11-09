"""新主链按节点 LLM 配置：默认值、覆盖、审计、complete_for（safety/route/think/respond）。"""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

from app.agent import llm
from app.agent.core import llm_config
from app.models import LLMNodeConfigEvent


@pytest.fixture()
def model_cfg(monkeypatch):
    monkeypatch.setattr(
        llm,
        "get_model_config",
        lambda db: {
            "provider": "deepseek",
            "base_url": "https://api.example.com",
            "model": "global-model",
            "api_key": "sk-test-1234",
            "temperature": 0.2,
            "source": "test",
        },
    )


def _fake_openai(monkeypatch):
    captured: dict = {}

    class FakeCompletions:
        def create(self, **kwargs):
            captured["create"] = kwargs
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(message=SimpleNamespace(content="OK"))
                ]
            )

    class FakeChat:
        completions = FakeCompletions()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["init"] = kwargs
            self.chat = FakeChat()

    module = types.ModuleType("openai")
    module.OpenAI = FakeOpenAI
    monkeypatch.setitem(sys.modules, "openai", module)
    return captured


def _messages():
    return [{"role": "user", "content": "hi"}]


def test_node_defaults_cover_four_nodes(db):
    configs = {item["node_id"]: item for item in llm_config.list_node_configs(db)}
    assert set(configs) == {"safety", "route", "think", "respond"}
    assert configs["safety"]["timeout_s"] == 10
    assert configs["route"]["temperature"] == 0.0
    assert configs["route"]["max_tokens"] == 800
    assert configs["think"]["max_tokens"] == 8192
    assert configs["think"]["timeout_s"] == 180
    assert configs["respond"]["temperature"] == 0.4
    assert configs["respond"]["max_tokens"] == 4096
    assert configs["safety"]["enabled"] is True
    assert configs["safety"]["defaults"]["max_tokens"] == 800


def test_node_override_and_isolation(db, seeded):
    llm_config.save_node_config(
        db, "think", {"temperature": 0.5, "max_tokens": 4096}, seeded.supervisor
    )
    think = llm_config.get_node_config(db, "think")
    respond = llm_config.get_node_config(db, "respond")
    assert think["temperature"] == 0.5
    assert think["max_tokens"] == 4096
    assert think["timeout_s"] == 180  # 未覆盖字段仍用默认值
    assert respond["temperature"] == 0.4
    assert respond["max_tokens"] == 4096


def test_node_config_audit_records_before_after(db, seeded):
    llm_config.save_node_config(db, "route", {"max_tokens": 1000}, seeded.supervisor)
    events = db.query(LLMNodeConfigEvent).all()
    assert len(events) == 1
    assert events[0].node_id == "route"
    assert events[0].actor_id == seeded.supervisor.id
    assert events[0].before["max_tokens"] == 800
    assert events[0].after["max_tokens"] == 1000


@pytest.mark.parametrize(
    "values",
    [
        {"temperature": 3.0},
        {"temperature": -0.1},
        {"max_tokens": 10},
        {"max_tokens": 9000},
        {"timeout_s": 1},
        {"timeout_s": 999},
        {"enabled": "yes"},
        {"temperature": "hot"},
    ],
)
def test_node_config_invalid_values_rejected(db, seeded, values):
    with pytest.raises(ValueError):
        llm_config.save_node_config(db, "safety", values, seeded.supervisor)
    assert db.query(LLMNodeConfigEvent).count() == 0


@pytest.mark.parametrize("node_id", ["planner", "output_guard", "rewrite"])
def test_old_or_unknown_node_configs_ignored(db, node_id):
    """旧 planner/output_guard 配置行保留在库里，但新链路不再读取。"""
    with pytest.raises(KeyError):
        llm_config.get_node_config(db, node_id)
    with pytest.raises(KeyError):
        llm_config.save_node_config(db, node_id, {"temperature": 0.5})


def test_chat_completion_keeps_defaults(db, model_cfg, monkeypatch):
    captured = _fake_openai(monkeypatch)
    reply = llm.chat_completion(db, _messages())
    assert reply == "OK"
    assert captured["init"]["timeout"] == 30
    assert captured["create"]["model"] == "global-model"
    assert captured["create"]["max_tokens"] == 800
    assert captured["create"]["temperature"] == 0.2


def test_chat_completion_accepts_node_params(db, model_cfg, monkeypatch):
    captured = _fake_openai(monkeypatch)
    llm.chat_completion(
        db,
        _messages(),
        temperature=0.0,
        max_tokens=3000,
        timeout=90,
        model="node-model",
        response_format={"type": "json_object"},
    )
    assert captured["init"]["timeout"] == 90
    assert captured["create"]["model"] == "node-model"
    assert captured["create"]["max_tokens"] == 3000
    assert captured["create"]["temperature"] == 0.0
    assert captured["create"]["response_format"] == {"type": "json_object"}


def test_complete_for_uses_node_config(db, model_cfg, monkeypatch):
    captured = _fake_openai(monkeypatch)
    llm_config.save_node_config(db, "respond", {"temperature": 0.9, "max_tokens": 1200})
    llm_config.complete_for(db, _messages(), node_id="respond")
    assert captured["create"]["temperature"] == 0.9
    assert captured["create"]["max_tokens"] == 1200
    assert captured["init"]["timeout"] == 120


def test_complete_for_disabled_node_raises(db, model_cfg, monkeypatch):
    _fake_openai(monkeypatch)
    llm_config.save_node_config(db, "route", {"enabled": False})
    with pytest.raises(llm_config.NodeDisabled):
        llm_config.complete_for(db, _messages(), node_id="route")
