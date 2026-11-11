"""运行配置快照 + 逐节点配置（task-13）。

覆盖契约：GET /run-config 返回 4 个节点的模型选项/提示词正文/当前值；
快照 CRUD（整份 4 节点变量 + 可选 prompt_body）；run-case 带 snapshot_id 时
config_snapshot 记录快照与最终生效的 node_configs；带 node_configs 时逐节点生效。
不调真实模型：run_chat 用假函数替换，模型配置预检查用 _PatchedSettings 放行。
"""

from __future__ import annotations

import pytest

from app.agent.core import llm_config
from app.api import eval_cases
from app.models import (
    EvalCaseRun,
    EvalDataset,
    EvalDatasetSplit,
    EvalEvaluator,
    EvalExample,
    EvalExampleVersion,
    LLMNodePrompt,
    LLMRunConfigSnapshot,
    User,
)
from app.security import hash_password

NODE_IDS = ["safety", "route", "think", "respond"]


@pytest.fixture()
def agent_user(db):
    user = User(
        email="agent@test.local",
        password_hash=hash_password("demo1234"),
        name="小周",
        role="agent",
        status="online",
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture()
def auth(client, agent_user):
    response = client.post(
        "/api/auth/login", json={"email": "agent@test.local", "password": "demo1234"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def base(db):
    dataset = EvalDataset(id="G-MAIN", name="客服评测集", description="")
    db.add(dataset)
    db.flush()
    split = EvalDatasetSplit(
        id="S-REFUND", dataset_id="G-MAIN", name="退款", description="", order=1
    )
    db.add(split)
    db.flush()
    example = EvalExample(
        id="R-001",
        dataset_id=dataset.id,
        name="退款材料不全：先补材料",
        goal="验证材料不全时先补材料",
        split_ids=["S-REFUND"],
        input_payload={"history": [], "message": "能退吗"},
        expected_output={
            "should_do": [],
            "reply_points": [],
            "boundaries": [],
            "must_use": [],
            "must_not_use": [],
            "risk_expect": "",
            "reference": "",
        },
    )
    db.add(example)
    db.flush()
    db.add(
        EvalExampleVersion(
            example_id=example.id,
            version=example.version,
            note="首次创建",
            snapshot={
                "input_payload": dict(example.input_payload or {}),
                "expected_output": dict(example.expected_output or {}),
            },
        )
    )
    db.flush()
    return dataset, split, example


class _PatchedSettings:
    """让 run-case 的模型配置预检查通过；agent/裁判不真的调模型（run_chat 已替换）。"""

    def __init__(self, monkeypatch):
        monkeypatch.setattr(
            eval_cases,
            "get_model_config",
            lambda _db: {
                "api_key": "test-key",
                "model": "fake-model",
                "temperature": 0.0,
            },
        )


def _add_code_evaluator(db, split):
    evaluator = EvalEvaluator(
        id="ev-rule-not-empty",
        key="rule_not_empty",
        name="回复非空",
        type="code",
        feedback_key="eval_rule_not_empty",
        dimension="reply_content",
        criteria=[],
        code_key="rule_not_empty",
        enabled=True,
    )
    db.add(evaluator)
    db.flush()
    return evaluator


def _node_vars(
    node_id,
    *,
    model=None,
    temperature=None,
    max_tokens=None,
    timeout_s=None,
    prompt_version=None,
    prompt_body=None,
):
    values = {
        "model": model or f"{node_id}-model",
        "temperature": 0.3 if temperature is None else temperature,
        "max_tokens": 1024 if max_tokens is None else max_tokens,
        "timeout_s": 60 if timeout_s is None else timeout_s,
        "prompt_version": prompt_version or f"{node_id}-v9",
    }
    if prompt_body is not None:
        values["prompt_body"] = prompt_body
    return values


def _snapshot_nodes():
    return {node_id: _node_vars(node_id) for node_id in NODE_IDS}


def _fake_run_chat(_db, _session_id, _message):
    return {"reply": "好的，收到。", "route": "slow", "reply_mode": "model"}


def _fake_debug_turns(_db, _session_id, _limit):
    return [
        {
            "nodes": [{"name": "think", "ms": 10}, {"name": "respond", "ms": 8}],
            "model_calls": [{"node_id": "think", "ms": 10}],
            "usages": [{"prompt_tokens": 5, "completion_tokens": 3}],
            "events": [],
        }
    ]


def test_run_config_returns_nodes_with_options_and_prompts(client, auth, db, base):
    _dataset, split, example = base
    _add_code_evaluator(db, split)

    response = client.get(
        f"/api/eval/run-config?case_id={example.id}", headers=auth
    )
    assert response.status_code == 200, response.text
    data = response.json()

    assert [node["node_id"] for node in data["nodes"]] == NODE_IDS
    assert [node["name"] for node in data["nodes"]] == ["安全", "分流", "思考", "回复"]
    assert data["snapshots"] == []

    for node in data["nodes"]:
        assert node["current"]["model"]
        assert node["current"]["enabled"] is True
        for field in ("temperature", "max_tokens", "timeout_s"):
            assert node["current"][field] is not None

        options = node["model_options"]
        assert options, node["node_id"]
        assert any(item["value"] == "global" for item in options)
        assert any(item["value"] == "node" for item in options)
        sources = {item["source"] for item in options}
        assert {"全局配置", "节点配置"} <= sources
        for item in options:
            assert set(item) == {
                "value",
                "label",
                "source",
                "model",
                "temperature",
                "max_tokens",
                "timeout_s",
            }

        prompts = node["prompts"]
        assert prompts, node["node_id"]
        assert prompts[0]["source"] == "代码基线"
        assert prompts[0]["is_current"] is True
        assert prompts[0]["body"]
        assert node["current_prompt_version"] == prompts[0]["version"]


def test_run_config_prompts_follow_db_current_version(client, auth, db, base):
    _dataset, _split, example = base
    db.add(
        LLMNodePrompt(
            node_id="think",
            version="think-v9",
            body="这是库里的 think 提示词正文",
            is_current=True,
            created_by="林主管",
        )
    )
    db.commit()

    data = client.get(
        f"/api/eval/run-config?case_id={example.id}", headers=auth
    ).json()
    think = next(node for node in data["nodes"] if node["node_id"] == "think")
    assert think["current_prompt_version"] == "think-v9"
    current = next(item for item in think["prompts"] if item["is_current"])
    assert current["version"] == "think-v9"
    assert current["body"] == "这是库里的 think 提示词正文"
    assert current["source"] == "库里版本"
    assert current["created_by"] == "林主管"


def test_snapshot_crud_and_missing_node_backfill(client, auth, db, base):
    _dataset, _split, _example = base
    nodes = _snapshot_nodes()
    nodes["think"]["prompt_body"] = "用户在本页改过的提示词正文"
    created = client.post(
        "/api/eval/run-config/snapshots",
        json={"name": "配置 11-11 14:30", "nodes": nodes, "repetitions": 3},
        headers=auth,
    )
    assert created.status_code == 200, created.text
    snapshot = created.json()["snapshot"]
    assert snapshot["name"] == "配置 11-11 14:30"
    assert snapshot["repetitions"] == 3
    assert snapshot["created_by"] == "小周"
    assert set(snapshot["nodes"]) == set(NODE_IDS)
    assert snapshot["nodes"]["think"]["prompt_body"] == "用户在本页改过的提示词正文"
    assert snapshot["nodes"]["safety"]["model"] == "safety-model"

    listing = client.get("/api/eval/run-config/snapshots", headers=auth)
    assert listing.status_code == 200, listing.text
    assert [item["id"] for item in listing.json()["snapshots"]] == [snapshot["id"]]

    # run-config 带出快照，并且模型选项里有「快照 · 名称」（整份去重后仍在）。
    config = client.get(
        f"/api/eval/run-config?case_id={base[2].id}", headers=auth
    ).json()
    assert [item["id"] for item in config["snapshots"]] == [snapshot["id"]]
    safety_options = config["nodes"][0]["model_options"]
    assert any(
        item["value"] == f"snapshot:{snapshot['id']}" and item["source"] == "配置快照"
        for item in safety_options
    )

    # 老快照：payload 缺 3 个节点，读取时用当前生效值补齐成 4 个节点键。
    legacy = LLMRunConfigSnapshot(
        name="老快照",
        payload={"safety": {"model": "legacy-model", "temperature": 0.1}},
        created_by="",
    )
    db.add(legacy)
    db.commit()
    listing = client.get("/api/eval/run-config/snapshots", headers=auth).json()
    legacy_out = next(item for item in listing["snapshots"] if item["id"] == legacy.id)
    assert set(legacy_out["nodes"]) == set(NODE_IDS)
    assert legacy_out["nodes"]["safety"]["model"] == "legacy-model"
    assert legacy_out["nodes"]["safety"]["max_tokens"]  # 缺的字段用当前值补齐
    assert legacy_out["nodes"]["think"]["prompt_version"]

    deleted = client.delete(
        f"/api/eval/run-config/snapshots/{snapshot['id']}", headers=auth
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"deleted": 1}
    assert client.delete(
        f"/api/eval/run-config/snapshots/{snapshot['id']}", headers=auth
    ).status_code == 404
    remaining = client.get("/api/eval/run-config/snapshots", headers=auth).json()
    assert [item["id"] for item in remaining["snapshots"]] == [legacy.id]


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "nodes": _snapshot_nodes()},
        {"name": "   ", "nodes": _snapshot_nodes()},
        {"name": "空节点", "nodes": {}},
        {"name": "未知节点", "nodes": {"unknown": _node_vars("think")}},
        {
            "name": "温度越界",
            "nodes": {"think": _node_vars("think", temperature=3)},
        },
        {
            "name": "轮次越界",
            "nodes": _snapshot_nodes(),
            "repetitions": 11,
        },
    ],
)
def test_snapshot_create_validation(client, auth, db, base, payload):
    _dataset, _split, _example = base
    response = client.post(
        "/api/eval/run-config/snapshots", json=payload, headers=auth
    )
    assert response.status_code in (400, 422), response.text
    assert db.query(LLMRunConfigSnapshot).count() == 0


def test_run_case_with_snapshot_records_config(
    client, auth, db, base, monkeypatch
):
    _dataset, split, example = base
    _add_code_evaluator(db, split)
    snapshot = client.post(
        "/api/eval/run-config/snapshots",
        json={"name": "两份快照", "nodes": _snapshot_nodes(), "repetitions": 2},
        headers=auth,
    ).json()["snapshot"]
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(eval_cases, "run_chat", _fake_run_chat)
    monkeypatch.setattr(eval_cases, "_debug_turns", _fake_debug_turns)

    # 请求不传 repetitions：用快照里存的 2 轮。
    response = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "snapshot_id": snapshot["id"]},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    run = client.get(f"/api/eval/runs/{run_id}", headers=auth).json()["run"]

    assert run["status"] == "done"
    assert run["repetitions"] == 2
    assert run["done_rounds"] == 2
    config = run["config_snapshot"]
    assert config["snapshot_id"] == snapshot["id"]
    assert set(config["node_configs"]) == set(NODE_IDS)
    assert config["node_configs"]["think"]["model"] == "think-model"
    assert config["node_configs"]["think"]["temperature"] == 0.3
    assert config["node_configs"]["think"]["prompt_version"] == "think-v9"
    assert config["prompt_versions"]["think"] == "think-v9"


def test_run_case_snapshot_then_explicit_node_configs_win(
    client, auth, db, base, monkeypatch
):
    _dataset, split, example = base
    _add_code_evaluator(db, split)
    snapshot = client.post(
        "/api/eval/run-config/snapshots",
        json={"name": "快照底", "nodes": _snapshot_nodes(), "repetitions": 2},
        headers=auth,
    ).json()["snapshot"]
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(eval_cases, "run_chat", _fake_run_chat)
    monkeypatch.setattr(eval_cases, "_debug_turns", _fake_debug_turns)

    response = client.post(
        "/api/eval/run-case",
        json={
            "case_id": example.id,
            "snapshot_id": snapshot["id"],
            "repetitions": 3,
            "node_configs": {"respond": {"temperature": 0.9}},
        },
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run = client.get(
        f"/api/eval/runs/{response.json()['run_id']}", headers=auth
    ).json()["run"]
    config = run["config_snapshot"]
    assert run["repetitions"] == 3  # 请求显式轮次优先于快照
    assert config["snapshot_id"] == snapshot["id"]
    # 请求显式字段覆盖快照；没覆盖的节点仍来自快照。
    assert config["node_configs"]["respond"]["temperature"] == 0.9
    assert config["node_configs"]["think"]["temperature"] == 0.3
    assert config["node_configs"]["think"]["model"] == "think-model"

    missing = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "snapshot_id": 999999},
        headers=auth,
    )
    assert missing.status_code == 404


def test_run_case_applies_node_configs_per_node(
    client, auth, db, base, monkeypatch
):
    _dataset, split, example = base
    _add_code_evaluator(db, split)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(eval_cases, "run_chat", _fake_run_chat)
    monkeypatch.setattr(eval_cases, "_debug_turns", _fake_debug_turns)

    calls: dict = {"overrides": [], "cleared": 0, "prompts": []}

    def fake_set_node_overrides(overrides):
        calls["overrides"].append(overrides)

    def fake_clear_node_overrides():
        calls["cleared"] += 1

    def fake_set_prompt_overrides(versions):
        calls["prompts"].append(versions)

    monkeypatch.setattr(llm_config, "set_node_overrides", fake_set_node_overrides)
    monkeypatch.setattr(llm_config, "clear_node_overrides", fake_clear_node_overrides)
    monkeypatch.setattr(
        eval_cases.core_prompts, "set_prompt_overrides", fake_set_prompt_overrides
    )

    response = client.post(
        "/api/eval/run-case",
        json={
            "case_id": example.id,
            # 前端会整份传 4 个节点；这里只给两个，验证「没给的节点沿用当前值」。
            "node_configs": {
                "think": {
                    "model": "node-model-think",
                    "temperature": 0.7,
                    "max_tokens": 2048,
                    "timeout_s": 90,
                    "prompt_version": "think-v9",
                    # 正文只随快照留档，运行期不处理。
                    "prompt_body": "这段正文不应注入运行时",
                },
                "respond": {"temperature": 0.9},
            },
        },
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    run = client.get(f"/api/eval/runs/{run_id}", headers=auth).json()["run"]

    assert calls["cleared"] == 1
    assert calls["overrides"] == [
        {
            "think": {
                "model": "node-model-think",
                "temperature": 0.7,
                "max_tokens": 2048,
                "timeout_s": 90,
            },
            "respond": {"temperature": 0.9},
        }
    ]
    assert calls["prompts"] == [{"think": "think-v9"}]

    config = run["config_snapshot"]
    assert config["snapshot_id"] is None
    assert config["node_configs"]["think"] == {
        "model": "node-model-think",
        "temperature": 0.7,
        "max_tokens": 2048,
        "timeout_s": 90,
        "prompt_version": "think-v9",
    }
    # respond 只覆盖了温度，其余沿用节点当前值。
    respond = config["node_configs"]["respond"]
    assert respond["temperature"] == 0.9
    assert respond["max_tokens"] == llm_config.get_node_config(db, "respond")["max_tokens"]
    assert "prompt_body" not in config["node_configs"]["think"]
