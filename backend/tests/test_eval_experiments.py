"""Experiment 批跑测试：成员运行、进度与汇总、compare 五态 diff、删除级联。

不调真实模型：``run_chat`` 假函数替换；判分只挂规则裁判，行为确定。
"""

from __future__ import annotations

import pytest

from app.api import eval_cases, eval_experiments
from app.models import (
    EvalCaseRun,
    EvalDataset,
    EvalExample,
    EvalExperiment,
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
    for index in (1, 2):
        db.add(
            EvalExample(
                id=f"R-{index:03d}",
                dataset_id=dataset.id,
                name=f"退款用例 {index}",
                input_payload={
                    "history": [],
                    "message": "能退吗",
                },
                expected_output={
                    "should_do": [{"text": "核对订单", "level": "assert", "critical": False}],
                    "reply_points": [],
                    "boundaries": [],
                    "must_use": [],
                    "must_not_use": [],
                    "risk_expect": "",
                    "reference": "",
                },
            )
        )
    db.flush()
    return dataset


def _patch_model_config(monkeypatch, api_key="test-key"):
    fake = lambda _db: {"api_key": api_key, "model": "fake-model", "temperature": 0.0}
    monkeypatch.setattr(eval_cases, "get_model_config", fake)
    monkeypatch.setattr(eval_experiments, "get_model_config", fake)


def _fake_agent(monkeypatch):
    monkeypatch.setattr(
        eval_cases,
        "run_chat",
        lambda *_args, **_kwargs: {
            "reply": "好的，我先帮您核对订单。",
            "route": "slow",
            "reply_mode": "model",
        },
    )
    monkeypatch.setattr(
        eval_cases,
        "_debug_turns",
        lambda *_args, **_kwargs: [
            {
                "nodes": [{"name": "think", "ms": 1}],
                "model_calls": [],
                "usages": [],
                "events": [],
            }
        ],
    )


def _add_code_evaluator(db, dataset):
    from app.models import EvalEvaluator

    evaluator = EvalEvaluator(
        id="ev-rule",
        key="rule_not_empty",
        name="回复非空",
        type="code",
        feedback_key="eval_rule_not_empty",
        criteria=[],
        code_key="rule_not_empty",
        dataset_ids=[dataset.id],
        enabled=True,
    )
    db.add(evaluator)
    db.flush()
    return evaluator


def test_experiment_runs_all_cases_and_summarizes(
    client, auth, db, base, monkeypatch
):
    """批跑把数据集里的用例全跑一遍：成员运行挂 experiment_id，进度与汇总同口径。"""
    dataset = base
    _add_code_evaluator(db, dataset)
    db.commit()
    _patch_model_config(monkeypatch)
    _fake_agent(monkeypatch)

    response = client.post(
        "/api/eval/experiments",
        json={"name": "退款提示词 v2", "dataset_id": dataset.id, "repetitions": 1},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    experiment_id = response.json()["experiment_id"]

    detail = client.get(
        f"/api/eval/experiments/{experiment_id}", headers=auth
    ).json()
    experiment = detail["experiment"]
    assert experiment["status"] == "done"
    assert experiment["name"] == "退款提示词 v2"
    assert experiment["case_count"] == 2
    assert experiment["done_cases"] == 2
    assert experiment["finished_at"]
    # 池化多轮汇总：2 个用例各 1 轮，规则裁判判过 → 有通过率
    assert experiment["summary"]["scored_rounds"] == 2
    assert experiment["summary"]["pass_rate"] == 1.0

    members = detail["members"]
    assert [member["case_id"] for member in members] == ["R-001", "R-002"]
    for member in members:
        assert member["status"] == "done"
        assert member["done_rounds"] == 1

    # 成员运行在库里都挂 experiment_id
    rows = db.query(EvalCaseRun).filter(EvalCaseRun.experiment_id == experiment_id).all()
    assert len(rows) == 2
    assert db.query(EvalRunRepetition).count() == 2


def test_experiment_requires_dataset_and_cases(client, auth, db, monkeypatch):
    _patch_model_config(monkeypatch)
    missing = client.post(
        "/api/eval/experiments",
        json={"name": "v1", "dataset_id": "S-NONE"},
        headers=auth,
    )
    assert missing.status_code == 404
    db.add(EvalDataset(id="S-EMPTY", name="空集", description=""))
    db.commit()
    empty = client.post(
        "/api/eval/experiments",
        json={"name": "v1", "dataset_id": "S-EMPTY"},
        headers=auth,
    )
    assert empty.status_code == 400


def _seed_experiment(db, name, dataset_id, cases):
    """直接落库造实验 + 成员运行 + 1 轮结论（cases = [(case_id, verdict)]）。"""
    experiment = EvalExperiment(
        name=name,
        dataset_id=dataset_id,
        repetitions=1,
        status="done",
        progress={"done_cases": len(cases), "total": len(cases), "current_case": ""},
    )
    db.add(experiment)
    db.flush()
    for case_id, verdict in cases:
        run = EvalCaseRun(
            case_id=case_id,
            case_name=f"用例 {case_id}",
            status="done",
            stage="done",
            repetitions=1,
            experiment_id=experiment.id,
        )
        db.add(run)
        db.flush()
        db.add(
            EvalRunRepetition(
                run_id=run.id,
                repetition=1,
                verdict=verdict,
                criteria_version="v2.0",
            )
        )
    db.flush()
    return experiment


def test_compare_deltas(client, auth, db, base):
    """五态各一例：变好/变差/没变/新增/缺失，错误单列。"""
    base_exp = _seed_experiment(
        db,
        "v1",
        "S-REFUND",
        [
            ("R-001", "不通过"),
            ("R-002", "通过"),
            ("R-003", "通过"),
            ("R-004", "不通过"),
            ("R-005", "错误"),
        ],
    )
    target_exp = _seed_experiment(
        db,
        "v2",
        "S-REFUND",
        [
            ("R-001", "通过"),  # 变好
            ("R-002", "不通过"),  # 变差
            ("R-003", "通过"),  # 没变
            ("R-006", "通过"),  # 新增
            ("R-005", "通过"),  # 基线错误 → 错误单列
        ],
    )
    db.commit()

    response = client.get(
        f"/api/eval/experiments/{target_exp.id}/compare?baseline={base_exp.id}",
        headers=auth,
    )
    assert response.status_code == 200, response.text
    data = response.json()
    deltas = {row["case_id"]: row["delta"] for row in data["rows"]}
    assert deltas["R-001"] == "变好"
    assert deltas["R-002"] == "变差"
    assert deltas["R-003"] == "没变"
    assert deltas["R-006"] == "新增"
    assert deltas["R-005"] == "错误"
    assert deltas["R-004"] == "缺失"
    assert data["summary"] == {
        "变好": 1,
        "变差": 1,
        "没变": 1,
        "新增": 1,
        "缺失": 1,
        "错误": 1,
    }
    row = next(item for item in data["rows"] if item["case_id"] == "R-001")
    assert row["base_verdict"] == "不通过"
    assert row["new_verdict"] == "通过"


def test_compare_rejects_mismatched_datasets(client, auth, db):
    one = _seed_experiment(db, "a", "S-REFUND", [("R-001", "通过")])
    other = _seed_experiment(db, "b", "S-PRESALE", [("P-001", "通过")])
    db.commit()
    response = client.get(
        f"/api/eval/experiments/{other.id}/compare?baseline={one.id}", headers=auth
    )
    assert response.status_code == 400


def test_delete_experiment_cascades(client, auth, db):
    experiment = _seed_experiment(db, "v1", "S-REFUND", [("R-001", "通过")])
    run = db.query(EvalCaseRun).filter(EvalCaseRun.experiment_id == experiment.id).one()
    rep = db.query(EvalRunRepetition).filter(EvalRunRepetition.run_id == run.id).one()
    db.add(
        EvalFeedback(
            run_id=run.id,
            repetition_id=rep.id,
            feedback_key="eval_x",
            value="通过",
            source="evaluator",
        )
    )
    db.commit()

    response = client.delete(f"/api/eval/experiments/{experiment.id}", headers=auth)
    assert response.status_code == 200, response.text
    assert db.query(EvalFeedback).count() == 0
    assert db.query(EvalRunRepetition).count() == 0
    assert db.query(EvalCaseRun).count() == 0
    assert db.query(EvalExperiment).count() == 0


# ---------------------------------------------------------------------------
# 批跑用的配置与评估器（LangSmith：experiment = 一次配置 × 一个数据集）
# ---------------------------------------------------------------------------


def test_experiment_snapshots_requested_config_and_evaluators(
    client, auth, db, base, monkeypatch
):
    """发起时定的配置与评估器进快照：成员运行用的是同一份，之后改配置也不影响它。"""
    dataset = base
    evaluator = _add_code_evaluator(db, dataset)
    db.commit()
    _patch_model_config(monkeypatch)
    _fake_agent(monkeypatch)

    response = client.post(
        "/api/eval/experiments",
        json={
            "name": "退款提示词 v2",
            "dataset_id": dataset.id,
            "repetitions": 1,
            "evaluator_ids": [evaluator.id],
            "node_configs": {
                "respond": {
                    "model": "fake-model",
                    "temperature": 0.3,
                    "max_tokens": 512,
                    "timeout_s": 30,
                    "prompt_version": "respond-v9",
                }
            },
        },
        headers=auth,
    )
    assert response.status_code == 202, response.text
    experiment_id = response.json()["experiment_id"]

    detail = client.get(f"/api/eval/experiments/{experiment_id}", headers=auth).json()
    config = detail["experiment"]["config"]
    assert config["model"] == "fake-model"
    assert config["prompt_versions"]["respond"] == "respond-v9"
    assert config["node_configs"]["respond"]["temperature"] == 0.3
    assert config["evaluator_ids"] == [evaluator.id]
    assert config["evaluator_source"] == "explicit"

    member = detail["members"][0]
    assert member["config_snapshot"]["prompt_versions"]["respond"] == "respond-v9"
    assert member["config_snapshot"]["node_configs"]["respond"]["temperature"] == 0.3


def _add_feedback(db, experiment, case_id, feedback_key, value, repetition=1):
    run = (
        db.query(EvalCaseRun)
        .filter(
            EvalCaseRun.experiment_id == experiment.id,
            EvalCaseRun.case_id == case_id,
        )
        .one()
    )
    rep = (
        db.query(EvalRunRepetition)
        .filter(EvalRunRepetition.run_id == run.id, EvalRunRepetition.repetition == repetition)
        .one()
    )
    db.add(
        EvalFeedback(
            run_id=run.id,
            repetition_id=rep.id,
            feedback_key=feedback_key,
            value=value,
            source="evaluator",
            batch=1,
        )
    )
    db.flush()


def test_experiment_detail_returns_key_matrix(client, auth, db, base):
    """结果页的一行 = 一条用例 × 每个反馈键的结论；实验层再按键聚合通过率。"""
    experiment = _seed_experiment(
        db, "v1", "S-REFUND", [("R-001", "通过"), ("R-002", "不通过")]
    )
    _add_feedback(db, experiment, "R-001", "eval_rule", "通过")
    _add_feedback(db, experiment, "R-001", "eval_fact", "不通过")
    _add_feedback(db, experiment, "R-002", "eval_rule", "通过")
    db.commit()

    detail = client.get(f"/api/eval/experiments/{experiment.id}", headers=auth).json()
    rows = {row["case_id"]: row for row in detail["rows"]}
    assert rows["R-001"]["key_verdicts"]["eval_rule"]["value"] == "通过"
    assert rows["R-001"]["key_verdicts"]["eval_fact"]["value"] == "不通过"
    assert rows["R-001"]["key_verdicts"]["eval_rule"]["rounds"] == ["通过"]
    stats = detail["experiment"]["key_stats"]
    assert stats["eval_rule"]["通过"] == 2
    assert stats["eval_fact"]["不通过"] == 1
    assert stats["eval_rule"]["pass_rate"] == 1.0
    assert stats["eval_fact"]["pass_rate"] == 0.0


def test_compare_reports_key_deltas(client, auth, db, base):
    """逐反馈键各比各的：一个键变好不影响另一个键。"""
    base_exp = _seed_experiment(db, "v1", "S-REFUND", [("R-001", "通过")])
    target_exp = _seed_experiment(db, "v2", "S-REFUND", [("R-001", "通过")])
    _add_feedback(db, base_exp, "R-001", "eval_fact", "不通过")
    _add_feedback(db, base_exp, "R-001", "eval_rule", "通过")
    _add_feedback(db, target_exp, "R-001", "eval_fact", "通过")
    _add_feedback(db, target_exp, "R-001", "eval_rule", "不通过")
    db.commit()

    data = client.get(
        f"/api/eval/experiments/{target_exp.id}/compare?baseline={base_exp.id}",
        headers=auth,
    ).json()
    row = data["rows"][0]
    assert row["key_deltas"]["eval_fact"] == "变好"
    assert row["key_deltas"]["eval_rule"] == "变差"
    assert data["key_deltas"]["eval_fact"]["变好"] == 1
    assert data["key_deltas"]["eval_rule"]["变差"] == 1
    assert data["key_stats"]["base"]["eval_fact"]["通过"] == 0
    assert data["key_stats"]["target"]["eval_fact"]["通过"] == 1


def test_set_experiment_baseline(client, auth, db, base):
    """记住对比对象：列表页据此显示与基线的差；不能跨数据集或自己对自己。"""
    one = _seed_experiment(db, "v1", "S-REFUND", [("R-001", "通过")])
    two = _seed_experiment(db, "v2", "S-REFUND", [("R-001", "通过")])
    other = _seed_experiment(db, "v3", "S-PRESALE", [("P-001", "通过")])
    db.commit()

    ok = client.post(
        f"/api/eval/experiments/{two.id}/baseline",
        json={"baseline_experiment_id": one.id},
        headers=auth,
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["baseline_experiment_id"] == one.id

    itself = client.post(
        f"/api/eval/experiments/{two.id}/baseline",
        json={"baseline_experiment_id": two.id},
        headers=auth,
    )
    assert itself.status_code == 400

    cross = client.post(
        f"/api/eval/experiments/{two.id}/baseline",
        json={"baseline_experiment_id": other.id},
        headers=auth,
    )
    assert cross.status_code == 400
