"""任务组 1：按节点 LLM 配置、chat_completion 参数透传、complete_for。"""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

from app.agent import llm
from app.agent.loop import llm_config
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


# --- 1.2 节点配置 ---


def test_node_defaults_cover_five_nodes(db):
    configs = {item["node_id"]: item for item in llm_config.list_node_configs(db)}
    assert set(configs) == {"safety", "route", "planner", "respond", "output_guard"}
    assert configs["route"]["temperature"] == 0.0
    assert configs["route"]["max_tokens"] == 800
    assert configs["planner"]["max_tokens"] == 3000
    assert configs["planner"]["timeout_s"] == 90
    assert configs["respond"]["temperature"] == 0.4
    assert configs["output_guard"]["timeout_s"] == 90
    assert configs["safety"]["enabled"] is True
    assert configs["safety"]["defaults"]["max_tokens"] == 800


def test_node_override_and_isolation(db, seeded):
    llm_config.save_node_config(
        db, "planner", {"temperature": 0.5, "max_tokens": 4096}, seeded.supervisor
    )
    planner = llm_config.get_node_config(db, "planner")
    respond = llm_config.get_node_config(db, "respond")
    assert planner["temperature"] == 0.5
    assert planner["max_tokens"] == 4096
    assert planner["timeout_s"] == 90  # 未覆盖字段仍用默认值
    assert respond["temperature"] == 0.4
    assert respond["max_tokens"] == 2000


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


def test_node_config_unknown_node_rejected(db):
    with pytest.raises(KeyError):
        llm_config.get_node_config(db, "rewrite")


# --- 1.3 chat_completion 参数 ---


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


# --- 1.4 complete_for ---


def test_complete_for_uses_node_config(db, model_cfg, monkeypatch):
    captured = _fake_openai(monkeypatch)
    llm_config.save_node_config(db, "respond", {"temperature": 0.9, "max_tokens": 1200})
    llm_config.complete_for(db, _messages(), node_id="respond")
    assert captured["create"]["temperature"] == 0.9
    assert captured["create"]["max_tokens"] == 1200
    assert captured["init"]["timeout"] == 90


def test_complete_for_disabled_node_raises(db, model_cfg, monkeypatch):
    _fake_openai(monkeypatch)
    llm_config.save_node_config(db, "route", {"enabled": False})
    with pytest.raises(llm_config.NodeDisabled):
        llm_config.complete_for(db, _messages(), node_id="route")
