"""llm_config 逐节点运行期覆盖：只影响指定节点、优先序、clear 回落、非法字段忽略。"""

from __future__ import annotations

import pytest

from app.agent.core import llm_config


@pytest.fixture(autouse=True)
def _clean_overrides():
    yield
    llm_config.clear_node_overrides()
    llm_config.clear_run_override()


@pytest.fixture()
def chat_calls(monkeypatch):
    """收集每次 complete_for → chat_completion 的参数。"""

    calls: list[dict] = []

    def fake_chat_completion(db, messages, **kwargs):
        calls.append(kwargs)
        return "OK"

    monkeypatch.setattr(llm_config, "chat_completion", fake_chat_completion)
    return calls


def test_node_override_only_affects_target_node(db, chat_calls):
    llm_config.set_node_overrides(
        {
            "think": {
                "model": "think-model",
                "temperature": 0.2,
                "max_tokens": 2048,
                "timeout_s": 60,
            }
        }
    )
    llm_config.complete_for(db, [], node_id="think")
    llm_config.complete_for(db, [], node_id="respond")

    think, respond = chat_calls
    assert think["model"] == "think-model"
    assert think["temperature"] == 0.2
    assert think["max_tokens"] == 2048
    assert think["timeout"] == 60
    # respond 没被覆盖，仍是节点配置默认值
    assert respond["model"] is None
    assert respond["temperature"] == 0.4
    assert respond["max_tokens"] == 4096
    assert respond["timeout"] == 120


def test_per_node_override_beats_global_override(db, chat_calls):
    llm_config.set_run_override(
        {"temperature": 0.9, "max_tokens": 900, "timeout_s": 90}
    )
    llm_config.set_node_overrides({"think": {"temperature": 0.2}})
    llm_config.complete_for(db, [], node_id="think")
    llm_config.complete_for(db, [], node_id="route")

    think, route = chat_calls
    assert think["temperature"] == 0.2  # 逐节点优先
    assert think["max_tokens"] == 900  # 逐节点没给，回落到全局覆盖
    assert think["timeout"] == 90
    assert route["temperature"] == 0.9  # 未覆盖节点用全局覆盖
    assert route["max_tokens"] == 900


def test_explicit_kwargs_beat_node_override(db, chat_calls):
    llm_config.set_node_overrides(
        {"think": {"temperature": 0.1, "max_tokens": 500}}
    )
    llm_config.complete_for(db, [], node_id="think", temperature=0.7)
    assert chat_calls[0]["temperature"] == 0.7
    assert chat_calls[0]["max_tokens"] == 500


def test_node_override_model_beats_node_config(db, chat_calls):
    llm_config.save_node_config(db, "respond", {"model": "config-model"})
    llm_config.complete_for(db, [], node_id="respond")
    assert chat_calls[-1]["model"] == "config-model"

    llm_config.set_node_overrides({"respond": {"model": "run-model"}})
    llm_config.complete_for(db, [], node_id="respond")
    assert chat_calls[-1]["model"] == "run-model"

    # 逐节点覆盖只给参数不给模型：仍用节点配置的模型
    llm_config.set_node_overrides({"respond": {"temperature": 0.8}})
    llm_config.complete_for(db, [], node_id="respond")
    assert chat_calls[-1]["model"] == "config-model"
    assert chat_calls[-1]["temperature"] == 0.8


def test_clear_node_overrides_falls_back_to_node_config(db, chat_calls):
    llm_config.save_node_config(db, "think", {"temperature": 0.5, "max_tokens": 3000})
    llm_config.set_node_overrides({"think": {"temperature": 0.1}})
    llm_config.complete_for(db, [], node_id="think")
    assert chat_calls[-1]["temperature"] == 0.1

    llm_config.clear_node_overrides()
    llm_config.complete_for(db, [], node_id="think")
    assert chat_calls[-1]["temperature"] == 0.5
    assert chat_calls[-1]["max_tokens"] == 3000
    assert llm_config.get_node_overrides() == {}


def test_invalid_fields_and_nodes_ignored():
    llm_config.set_node_overrides(
        {
            "think": {
                "temperature": 0.2,
                "enabled": False,
                "foo": "bar",
                "max_tokens": None,
            },
            "unknown": {"temperature": 0.5},
            "route": None,
        }
    )
    assert llm_config.get_node_overrides() == {"think": {"temperature": 0.2}}
    assert llm_config.get_node_override("unknown") == {}
    assert llm_config.get_node_override("route") == {}
    assert llm_config.get_node_override("respond") == {}

    llm_config.set_node_overrides(None)
    assert llm_config.get_node_overrides() == {}


def test_node_override_snapshot_is_copy():
    llm_config.set_node_overrides({"think": {"temperature": 0.2}})
    snapshot = llm_config.get_node_overrides()
    snapshot["think"]["temperature"] = 1.5
    snapshot["respond"] = {"temperature": 1.0}
    assert llm_config.get_node_override("think") == {"temperature": 0.2}
    assert llm_config.get_node_override("respond") == {}
