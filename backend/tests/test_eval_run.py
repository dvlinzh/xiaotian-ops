"""运行引擎测试：异步 run-case、多轮落库、四态、trace、基线、重判。

不调真实模型：``run_chat`` 用假函数替换，判分的模型裁判走「模型未配置 → 错误」，
规则裁判用真实实现。覆盖交接 §7.7 的必写测试项。
"""

from __future__ import annotations

import pytest

from app import api
from app.api import eval_cases
from app.models import (
    EvalCaseRun,
    EvalDataset,
    EvalEvaluator,
    EvalExample,
    EvalExampleVersion,
    EvalFeedback,
    EvalRunRepetition,
    User,
)
from app.security import hash_password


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
    dataset = EvalDataset(id="S-REFUND", name="退款", description="")
    db.add(dataset)
    db.flush()
    example = EvalExample(
        id="R-001",
        dataset_id=dataset.id,
        name="退款材料不全：先补材料",
        goal="验证材料不全时先补材料",
        input_payload={
            "history": [{"role": "customer", "text": "能退吗"}],
            "message": "能退吗",
        },
        expected_output={
            "should_do": [
                {"text": "核对订单", "level": "assert", "critical": False}
            ],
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
    return dataset, example


def _add_code_evaluator(db, dataset, *, code_key="rule_not_empty", critical=None):
    evaluator = EvalEvaluator(
        id=f"ev-{code_key}",
        key=code_key,
        name="回复非空",
        type="code",
        feedback_key=f"eval_{code_key}",
        dimension="reply_content",
        criteria=[],
        code_key=code_key,
        dataset_ids=[dataset.id],
        enabled=True,
    )
    db.add(evaluator)
    db.flush()
    return evaluator


def _add_judge_evaluator(db, dataset):
    evaluator = EvalEvaluator(
        id="ev-judge",
        key="judge_boundary_semantic",
        name="硬边界语义裁判",
        type="llm_judge",
        feedback_key="eval_boundary_semantic",
        dimension="boundary",
        criteria=[
            {
                "text": "没有暗示保证结果",
                "level": "assert",
                "critical": True,
                "class": "HARD_BOUNDARY",
                "note": "",
            }
        ],
        dataset_ids=[dataset.id],
        enabled=True,
    )
    db.add(evaluator)
    db.flush()
    return evaluator


class _PatchedSettings:
    """让 run-case 的模型配置预检查通过，但裁判/agent 的模型仍不可用。"""

    def __init__(self, monkeypatch, api_key="test-key"):
        self._api_key = api_key
        monkeypatch.setattr(
            eval_cases,
            "get_model_config",
            lambda _db: {
                "api_key": self._api_key,
                "model": "fake-model",
                "temperature": 0.0,
            },
        )


def _start_run(client, auth, example, **body):
    response = client.post(
        "/api/eval/run-case", json={"case_id": example.id, **body}, headers=auth
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    return client.get(f"/api/eval/runs/{run_id}", headers=auth).json()["run"]


def test_run_config(client, auth, db, base):
    dataset, example = base
    evaluator = _add_code_evaluator(db, dataset)
    disabled = EvalEvaluator(
        id="ev-disabled",
        key="rule_length",
        name="停用的评估器",
        type="code",
        feedback_key="eval_rule_length",
        dimension="reply_content",
        criteria=[],
        code_key="rule_length",
        enabled=False,
    )
    db.add(disabled)
    db.commit()
    response = client.get(
        f"/api/eval/run-config?case_id={example.id}", headers=auth
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert set(data["prompt_versions"]) == {"safety", "route", "think", "respond"}
    # 选项列全部评估器；默认勾选只含启用中的真实 id。
    options = {item["id"]: item for item in data["evaluator_options"]}
    assert set(options) == {evaluator.id, disabled.id}
    assert data["evaluator_ids"] == [evaluator.id]
    assert data["evaluator_source"] == "default"
    assert options[evaluator.id]["feedback_key"] == "eval_rule_not_empty"


def test_run_case_requires_configured_model(client, auth, db, base, monkeypatch):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch, api_key="")
    response = client.post(
        "/api/eval/run-case", json={"case_id": example.id}, headers=auth
    )
    assert response.status_code == 503
    assert "模型未配置" in response.json()["detail"]
    assert db.query(EvalCaseRun).count() == 0


def test_run_case_multi_round_persists_three_layers(
    client, auth, db, base, monkeypatch
):
    dataset, example = base
    evaluator = _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)

    def fake_run_chat(_db, session_id, _message):
        return {
            "reply": "好的，我先帮您核对订单。",
            "route": "slow",
            "reply_mode": "model",
        }

    # 真实 run_chat 把节点/用量/事件写进 agent_traces；假 agent 直接给 debug 数据。
    def fake_debug_turns(_db, _session_id, _limit):
        return [
            {
                "nodes": [{"name": "think", "ms": 12}, {"name": "respond", "ms": 8}],
                "model_calls": [
                    {"node_id": "think", "ms": 10, "prompt_tokens": 5, "completion_tokens": 3}
                ],
                "usages": [{"prompt_tokens": 5, "completion_tokens": 3}],
                "events": [
                    {
                        "type": "tool_call",
                        "payload": {
                            "tool": "get_order",
                            "args": {"order_no": "8821"},
                            "act_count": 1,
                        },
                    }
                ],
            }
        ]

    monkeypatch.setattr(eval_cases, "run_chat", fake_run_chat)
    monkeypatch.setattr(eval_cases, "_debug_turns", fake_debug_turns)
    response = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "evaluator_ids": [evaluator.id], "repetitions": 3},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]

    run = client.get(f"/api/eval/runs/{run_id}", headers=auth).json()["run"]
    assert run["status"] == "done"
    assert run["done_rounds"] == 3
    assert run["summary"]["scored_rounds"] == 3
    assert run["summary"]["pass_rate"] == 1.0
    assert run["summary"]["pass_at_k"] == 1.0
    assert run["summary"]["pass_pow_k"] == 1.0
    assert run["config_snapshot"]["repetitions"] == 3
    assert run["progress"]["phase"] == "done"
    assert run["progress"]["evaluators_total"] == 1

    reps = client.get(f"/api/eval/runs/{run_id}/repetitions", headers=auth).json()[
        "repetitions"
    ]
    assert len(reps) == 3
    for rep in reps:
        assert rep["verdict"] == "通过"
        assert rep["session_id"].startswith("EVAL-")
        # 输入快照跟着轮次出：页面按对话渲染上下文 + 本轮输入
        assert rep["input"]["message"] == "能退吗"
        assert rep["input"]["history"] == [{"role": "customer", "text": "能退吗"}]
        assert rep["feedbacks"], "每个评估器至少一条反馈"
        assert rep["feedbacks"][0]["feedback_key"] == evaluator.feedback_key
        assert rep["tool_events"][0]["tool"] == "get_order"
        assert rep["prompt_tokens"] == 5
        assert rep["rules_ms"] >= 0
    assert db.query(EvalFeedback).count() == 3

    # 运行记录、每轮、每轮每评估器三层都落库
    assert db.query(EvalCaseRun).count() == 1
    assert db.query(EvalRunRepetition).count() == 3

    # 该轮里的期望快照进 judge_input，供重判用
    judge_input = db.query(EvalRunRepetition).first().judge_input
    assert judge_input["expected"]["should_do"][0]["text"] == "核对订单"


def test_run_case_falls_back_to_default_evaluators(
    client, auth, db, base, monkeypatch
):
    _dataset, example = base  # 库里没有评估器
    _PatchedSettings(monkeypatch)

    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，收到。",
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    response = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    run = client.get(f"/api/eval/runs/{run_id}", headers=auth).json()["run"]
    assert run["config_snapshot"]["evaluator_source"] == "default"
    # 11 条规则 + 6 个模型裁判
    assert len(run["evaluators"]) == 17


def test_evaluator_resolution_rules(client, auth, db, base, monkeypatch):
    """不传 evaluator_ids：库里 enabled 优先，库空才 17 条内置默认；伪 id 可解析。"""
    dataset, example = base
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {"reply": "好的，收到。"},
    )

    # 库里一个评估器都没有 → 17 条内置默认，id 形如 default:<key>
    run = _start_run(client, auth, example)
    assert run["config_snapshot"]["evaluator_source"] == "default"
    assert len(run["evaluators"]) == 17
    assert all(item["id"].startswith("default:") for item in run["evaluators"])

    # 库里有评估器 → 默认用启用中的真实 id，停用的不勾
    enabled = _add_code_evaluator(db, dataset)
    db.add(
        EvalEvaluator(
            id="ev-disabled",
            key="rule_length",
            name="停用的评估器",
            type="code",
            feedback_key="eval_rule_length",
            dimension="reply_content",
            criteria=[],
            code_key="rule_length",
            enabled=False,
        )
    )
    db.commit()
    run = _start_run(client, auth, example)
    assert [item["id"] for item in run["evaluators"]] == [enabled.id]
    assert run["config_snapshot"]["evaluator_source"] == "default"

    # 显式 default:<key> 伪 id 可解析，也能与真实 id 混传
    run = _start_run(
        client,
        auth,
        example,
        evaluator_ids=["default:rule_not_empty", enabled.id],
    )
    assert {item["id"] for item in run["evaluators"]} == {
        "default:rule_not_empty",
        enabled.id,
    }
    assert run["config_snapshot"]["evaluator_source"] == "explicit"


def test_evaluator_resolution_by_dataset_mount(client, auth, db, base, monkeypatch):
    """不传 evaluator_ids：默认判定组 = 用例的家（数据集）上挂载的评估器；挂载是默认不是禁令。"""
    dataset, example = base
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {"reply": "好的，收到。"},
    )
    mounted_a = _add_code_evaluator(db, dataset)
    mounted_b = _add_code_evaluator(db, dataset, code_key="rule_no_promise")
    off_group = _add_code_evaluator(db, dataset, code_key="rule_tool_used")
    off_group.dataset_ids = ["S-PRESALE"]  # 挂在别的数据集：默认不带
    db.commit()

    run = _start_run(client, auth, example)
    assert {item["id"] for item in run["evaluators"]} == {mounted_a.id, mounted_b.id}
    assert run["config_snapshot"]["evaluator_source"] == "default"

    # 显式指定不受挂载限制：想用就能用（LangSmith 绑定语义）
    run = _start_run(client, auth, example, evaluator_ids=[off_group.id])
    assert [item["id"] for item in run["evaluators"]] == [off_group.id]
    assert run["config_snapshot"]["evaluator_source"] == "explicit"

    # 用例的家上没挂任何评估器 → 回落全部启用的
    off_group.dataset_ids = ["S-PRESALE"]
    mounted_a.dataset_ids = ["S-PRESALE"]
    mounted_b.dataset_ids = ["S-PRESALE"]
    db.commit()
    run = _start_run(client, auth, example)
    assert {item["id"] for item in run["evaluators"]} == {
        mounted_a.id,
        mounted_b.id,
        off_group.id,
    }


def test_evaluator_resolution_rejects_unknown_ids(
    client, auth, db, base, monkeypatch
):
    _dataset, example = base
    _PatchedSettings(monkeypatch)
    response = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "evaluator_ids": ["ev-nope"]},
        headers=auth,
    )
    assert response.status_code == 400


def test_agent_failure_marks_run_failed(client, auth, db, base, monkeypatch):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)

    def broken_run_chat(_db, _session_id, _message):
        raise RuntimeError("agent 崩了")

    monkeypatch.setattr(eval_cases, "run_chat", broken_run_chat)
    response = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 2},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    run = client.get(f"/api/eval/runs/{run_id}", headers=auth).json()["run"]
    assert run["status"] == "failed"
    assert "agent 崩了" in run["error"]
    reps = client.get(f"/api/eval/runs/{run_id}/repetitions", headers=auth).json()[
        "repetitions"
    ]
    assert len(reps) == 2
    assert {rep["verdict"] for rep in reps} == {"错误"}


def test_judge_not_configured_yields_error_verdict(
    client, auth, db, base, monkeypatch
):
    dataset, example = base
    _add_judge_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，收到。",
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    response = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    reps = client.get(f"/api/eval/runs/{run_id}/repetitions", headers=auth).json()[
        "repetitions"
    ]
    assert reps[0]["verdict"] == "错误"
    assert "模型" in reps[0]["error"] or "模型" in reps[0]["feedbacks"][0]["comment"]


def test_trace_endpoint_returns_round_data(client, auth, db, base, monkeypatch):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {"reply": "好的，收到。"},
    )
    monkeypatch.setattr(
        eval_cases,
        "_debug_turns",
        lambda *_args, **_kwargs: [
            {
                "usages": [{"prompt_tokens": 4, "completion_tokens": 2}],
                "events": [
                    {"type": "tool_call", "payload": {"tool": "get_order", "args": {}}}
                ],
                "nodes": [{"name": "think", "ms": 9}],
                "model_calls": [{"node_id": "think", "ms": 7}],
            }
        ],
    )
    run_id = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    ).json()["run_id"]
    trace = client.get(f"/api/eval/runs/{run_id}/trace/1", headers=auth).json()
    assert trace["repetition"] == 1
    assert trace["session_id"].startswith("EVAL-")
    assert trace["nodes"][0]["name"] == "think"
    assert trace["usages"][0]["prompt_tokens"] == 4


def test_rescore_adds_batch_and_keeps_history(client, auth, db, base, monkeypatch):
    dataset, example = base
    evaluator = _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    reply = {"reply": "好的，收到。"}
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            **reply,
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    run_id = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    ).json()["run_id"]
    rep = client.get(f"/api/eval/runs/{run_id}/repetitions", headers=auth).json()[
        "repetitions"
    ][0]
    assert rep["latest_batch"] == 1

    response = client.post(
        f"/api/eval/repetitions/{rep['id']}/rescore",
        json={"evaluator_ids": [evaluator.id]},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    updated = response.json()["repetition"]
    assert updated["latest_batch"] == 2
    assert {fb["batch"] for fb in updated["feedbacks"]} == {1, 2}
    assert len(updated["feedbacks"]) == 2
    # 新批次指向原反馈，历史不被覆盖
    new = [fb for fb in updated["feedbacks"] if fb["batch"] == 2][0]
    assert new["rescore_of"] is not None


def test_correct_feedback_adds_human_batch_and_collects_few_shot(
    client, auth, db, base, monkeypatch
):
    """人工纠错：落一条 human 反馈（新批次指回原条），判例自动攒进用例参考示例。"""
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，收到。",
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    run_id = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    ).json()["run_id"]
    rep = client.get(f"/api/eval/runs/{run_id}/repetitions", headers=auth).json()[
        "repetitions"
    ][0]
    original = rep["feedbacks"][0]

    response = client.post(
        f"/api/eval/feedbacks/{original['id']}/correct",
        json={"value": "不通过", "explanation": "材料没齐就建单，越权"},
        headers=auth,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    corrected = body["feedback"]
    assert corrected["source"] == "human"
    assert corrected["value"] == "不通过"
    assert corrected["comment"] == "材料没齐就建单，越权"
    assert corrected["batch"] == 2
    assert corrected["rescore_of"] == original["id"]
    assert corrected["reviewer"] == "小周"
    assert body["few_shot_count"] == 1

    example_body = client.get(
        f"/api/eval/examples/{example.id}", headers=auth
    ).json()["example"]
    assert example_body["few_shot"] == [
        {
            "input": "能退吗",
            "output": "好的，收到。",
            "verdict": "fail",
            "reason": "材料没齐就建单，越权",
        }
    ]


def test_correct_feedback_validates_payload(client, auth, db, base, monkeypatch):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，收到。",
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    run_id = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    ).json()["run_id"]
    rep = client.get(f"/api/eval/runs/{run_id}/repetitions", headers=auth).json()[
        "repetitions"
    ][0]
    feedback_id = rep["feedbacks"][0]["id"]

    bad_value = client.post(
        f"/api/eval/feedbacks/{feedback_id}/correct",
        json={"value": "错误", "explanation": "随便"},
        headers=auth,
    )
    assert bad_value.status_code == 400
    no_reason = client.post(
        f"/api/eval/feedbacks/{feedback_id}/correct",
        json={"value": "通过", "explanation": "  "},
        headers=auth,
    )
    assert no_reason.status_code == 400
    missing = client.post(
        "/api/eval/feedbacks/999999/correct",
        json={"value": "通过", "explanation": "不存在"},
        headers=auth,
    )
    assert missing.status_code == 404


def test_baseline_and_compare(client, auth, db, base, monkeypatch):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    calls = {"reply": "第一版回复"}

    def fake_run_chat(_db, _session_id, _message):
        return {
            "reply": calls["reply"],
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        }

    monkeypatch.setattr(eval_cases, "run_chat", fake_run_chat)
    first = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 1},
        headers=auth,
    ).json()["run_id"]
    marked = client.post(f"/api/eval/runs/{first}/baseline", headers=auth)
    assert marked.status_code == 200
    assert marked.json()["run"]["baseline_of"] == first

    calls["reply"] = "第二版回复"
    second = client.post(
        "/api/eval/run-case",
        json={
            "case_id": example.id,
            "repetitions": 1,
            "baseline_run_id": first,
        },
        headers=auth,
    ).json()["run_id"]
    run = client.get(f"/api/eval/runs/{second}", headers=auth).json()["run"]
    assert run["compared_to_run_id"] == first

    diff = client.get(
        f"/api/eval/runs/compare?base={first}&target={second}", headers=auth
    )
    assert diff.status_code == 200, diff.text
    data = diff.json()
    assert data["rounds"][0]["base_reply"] == "第一版回复"
    assert data["rounds"][0]["target_reply"] == "第二版回复"
    assert data["summary"]["base"]["scored_rounds"] == 1


def test_delete_run_removes_run_rounds_and_feedbacks(
    client, auth, db, base, monkeypatch
):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，收到。",
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    run_id = client.post(
        "/api/eval/run-case",
        json={"case_id": example.id, "repetitions": 2},
        headers=auth,
    ).json()["run_id"]
    assert db.query(EvalRunRepetition).count() == 2
    assert db.query(EvalFeedback).count() == 2

    response = client.delete(f"/api/eval/runs/{run_id}", headers=auth)
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted": run_id}
    # 运行、轮次、反馈三层都删干净
    assert db.query(EvalCaseRun).count() == 0
    assert db.query(EvalRunRepetition).count() == 0
    assert db.query(EvalFeedback).count() == 0
    assert client.get(f"/api/eval/runs/{run_id}", headers=auth).status_code == 404


def test_delete_run_not_found(client, auth):
    response = client.delete("/api/eval/runs/99999", headers=auth)
    assert response.status_code == 404
    assert response.json()["detail"] == "运行记录不存在"


def test_run_and_case_history_lists(client, auth, db, base, monkeypatch):
    dataset, example = base
    _add_code_evaluator(db, dataset)
    _PatchedSettings(monkeypatch)
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，收到。",
            "usages": [],
            "events": [],
            "nodes": [],
            "model_calls": [],
        },
    )
    client.post("/api/eval/run-case", json={"case_id": example.id}, headers=auth)
    recent = client.get("/api/eval/runs", headers=auth).json()["runs"]
    assert recent and recent[0]["case_id"] == example.id
    case_runs = client.get(
        f"/api/eval/cases/{example.id}/runs", headers=auth
    ).json()["runs"]
    assert len(case_runs) == 1
    latest = client.get("/api/eval/cases/latest", headers=auth).json()["cases"]
    assert latest[0]["case_id"] == example.id
    assert latest[0]["summary"]["passed"] == 1
