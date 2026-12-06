"""Experiment 批跑测试：成员运行、进度与汇总、compare 五态 diff、删除级联。

不调真实模型：``run_chat`` 假函数替换；判分只挂规则裁判，行为确定。
"""

from __future__ import annotations

import time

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


def test_skip_is_not_unsure_in_experiment_verdict():
    assert eval_experiments._aggregate_verdict(["跳过", "跳过"]) == "跳过"
    assert eval_experiments._aggregate_verdict(["通过", "跳过"]) == "通过"
    assert eval_experiments._aggregate_verdict(["不通过", "跳过"]) == "不通过"
    assert eval_experiments._delta_by_verdict("跳过", "通过") == "新增"
    assert eval_experiments._delta_by_verdict("不通过", "跳过") == "缺失"


def test_key_stats_excludes_skip_from_pass_rate():
    stats = eval_experiments._key_stats(
        [{"key_verdicts": {"k": {"rounds": ["通过", "跳过", "不通过"]}}}]
    )["k"]
    assert stats["跳过"] == 1
    assert stats["scored"] == 2
    assert stats["pass_rate"] == 0.5


@pytest.fixture()
def agent_user(db):
    user = User(
        employee_no="2000011",
        email="agent@test.local",
        password_hash=hash_password("demo1234"),
        name="小周",
        role="supervisor",
        permissions='{"evaluation": "edit", "config": "edit"}',
        status="online",
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture()
def auth(client, agent_user):
    response = client.post(
        "/api/auth/login", json={"employee_no": "2000011", "password": "demo1234"}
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
                    "must_use": [],
                    "must_not_use": [],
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


def _wait_experiment(client, auth, experiment_id: int, timeout: float = 10.0) -> dict:
    """批跑进了单机队列：轮询到终态再断言。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(
            f"/api/eval/experiments/{experiment_id}", headers=auth
        ).json()
        if detail["experiment"]["status"] in ("done", "failed"):
            return detail
        time.sleep(0.05)
    raise AssertionError(f"experiment {experiment_id} 没有在 {timeout}s 内跑完")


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

    detail = _wait_experiment(client, auth, experiment_id)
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


def test_pass_stats_excludes_unsure_and_error_from_denominator(db, base):
    """整体通过率的分母只算通过 + 不通过；不确定 / 错误单列。"""
    experiment = _seed_experiment(
        db,
        "v1",
        "S-REFUND",
        [
            ("R-001", "通过"),
            ("R-002", "不确定"),
        ],
    )
    members = [
        (run, db.query(EvalRunRepetition).filter(EvalRunRepetition.run_id == run.id).all())
        for run in db.query(EvalCaseRun)
        .filter(EvalCaseRun.experiment_id == experiment.id)
        .order_by(EvalCaseRun.id)
        .all()
    ]
    buckets, _reviewed = eval_experiments._pass_stats(db, members)
    assert buckets["overall"] == {
        "passed": 1,
        "total": 2,
        "failed": 0,
        "unsure": 1,
        "error": 0,
        "skipped": 0,
        "scored": 1,
        "rate": 1.0,
    }


def _add_fact_feedback(db, experiment, case_id: str, checks: list[dict]) -> None:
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
        .filter(EvalRunRepetition.run_id == run.id)
        .one()
    )
    db.add(
        EvalFeedback(
            run_id=run.id,
            repetition_id=rep.id,
            feedback_key="eval_fact",
            value="不通过",
            checks=checks,
            batch=rep.latest_feedback_batch,
        )
    )


def test_compare_reports_fact_point_accuracy(client, auth, db, base):
    """事实准确率按事实点算：对 ÷（对 + 错），不确定单列、不进分母。"""
    base_exp = _seed_experiment(db, "v1", "S-REFUND", [("R-001", "通过")])
    target_exp = _seed_experiment(db, "v2", "S-REFUND", [("R-001", "通过")])
    _add_fact_feedback(
        db,
        base_exp,
        "R-001",
        [
            {"class": "FACTUAL", "result": "pass"},
            {"class": "FACTUAL", "result": "fail"},
            {"class": "FACTUAL", "result": "unsure"},
        ],
    )
    _add_fact_feedback(
        db,
        target_exp,
        "R-001",
        [
            {"class": "FACTUAL", "result": "pass"},
            {"class": "FACTUAL", "result": "pass"},
        ],
    )
    db.commit()

    response = client.get(
        f"/api/eval/experiments/{target_exp.id}/compare?baseline={base_exp.id}",
        headers=auth,
    )
    assert response.status_code == 200, response.text
    facts = response.json()["fact_stats"]
    assert facts["base"] == {
        "total": 3,
        "correct": 1,
        "wrong": 1,
        "unsure": 1,
        "scored": 2,
        "rate": 0.5,
    }
    assert facts["target"]["total"] == 2
    assert facts["target"]["correct"] == 2
    assert facts["target"]["rate"] == 1.0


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


def test_cancel_queued_experiment_marks_members_cancelled(client, auth, db):
    """排队中的批跑可以直接取消：实验转 cancelled，没跑完的成员一起收成 cancelled。"""
    experiment = _seed_experiment(db, "排队中", "S-REFUND", [("R-001", "通过")])
    experiment.status = "queued"
    experiment.progress = {"done_cases": 0, "total": 2, "current_case": ""}
    member = db.query(EvalCaseRun).filter(EvalCaseRun.experiment_id == experiment.id).one()
    member.status = "queued"
    db.commit()

    response = client.post(f"/api/eval/experiments/{experiment.id}/cancel", headers=auth)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"

    db.refresh(experiment)
    db.refresh(member)
    assert experiment.status == "cancelled"
    assert experiment.finished_at is not None
    assert experiment.progress["cancel_requested"] is True
    assert member.status == "cancelled"
    assert member.stage == "done"
    assert member.reason == "任务已取消"


def test_cancel_finished_experiment_is_rejected(client, auth, db):
    """已经跑完的实验不再给取消，避免把历史结果改成已取消。"""
    experiment = _seed_experiment(db, "v1", "S-REFUND", [("R-001", "通过")])
    db.commit()

    response = client.post(f"/api/eval/experiments/{experiment.id}/cancel", headers=auth)
    assert response.status_code == 400, response.text


def test_retry_failed_experiment_keeps_finished_cases(client, auth, db, monkeypatch):
    """服务重启导致的失败可以原地重试：跑完的题保留，没跑完的清掉重建。"""
    experiment = _seed_experiment(
        db, "中断", "S-REFUND", [("R-001", "通过"), ("R-002", "不通过")]
    )
    kept, broken = (
        db.query(EvalCaseRun)
        .filter(EvalCaseRun.experiment_id == experiment.id)
        .order_by(EvalCaseRun.id.asc())
        .all()
    )
    kept_id, broken_id = kept.id, broken.id
    broken.status = "failed"
    broken.stage = "done"
    broken.reason = "服务重启，任务中断（可直接重新发起）"
    experiment.status = "failed"
    db.commit()
    monkeypatch.setattr(
        eval_experiments, "_enqueue_experiments", lambda ids, engine: None
    )

    response = client.post(f"/api/eval/experiments/{experiment.id}/retry", headers=auth)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "experiment_id": experiment.id,
        "status": "queued",
        "kept_cases": 1,
        "retry_cases": 1,
    }

    db.expire_all()
    assert db.get(EvalCaseRun, kept_id) is not None
    assert db.get(EvalCaseRun, broken_id) is None
    experiment = db.get(EvalExperiment, experiment.id)
    assert experiment.status == "queued"
    assert experiment.finished_at is None
    assert experiment.progress["done_cases"] == 1


def test_retry_done_experiment_is_rejected(client, auth, db):
    """已经跑完的实验没有可补的题，不给重试。"""
    experiment = _seed_experiment(db, "v1", "S-REFUND", [("R-001", "通过")])
    db.commit()

    response = client.post(f"/api/eval/experiments/{experiment.id}/retry", headers=auth)
    assert response.status_code == 400, response.text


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

    detail = _wait_experiment(client, auth, experiment_id)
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
    """结果页的一行 = 一条用例 × 每个指标的结论；实验层再按键聚合通过率。"""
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
    """逐指标各比各的：一个键变好不影响另一个键。"""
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


def test_prompt_ab_runs_batch_with_note_and_isolated_prompt(
    client, auth, db, base, monkeypatch
):
    """Prompt A/B：4 个节点打包成批次，A 线上 / B 草稿，其余同一套题。"""
    from app.models import LLMNodePromptDraft

    _patch_model_config(monkeypatch)
    _fake_agent(monkeypatch)
    db.add(
        LLMNodePromptDraft(
            node_id="respond",
            body="你是退款客服。先共情，再给结论。",
            base_version="respond-v1",
            updated_by="林主管",
        )
    )
    db.commit()

    response = client.post(
        "/api/eval/prompt-ab",
        json={"dataset_id": base.id},
        headers=auth,
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["node_count"] == 4
    assert body["changed_nodes"] == ["respond"]
    assert body["batch_no"] >= 1
    assert len(body["prompt_batch"]["nodes"]) == 4

    deadline = time.time() + 45
    latest = None
    while time.time() < deadline:
        latest = client.get("/api/eval/prompt-ab/latest", headers=auth).json()
        if latest["status"] in ("done", "failed"):
            break
        time.sleep(0.05)
    assert latest is not None
    assert latest["status"] == "done", {
        "status": latest.get("status"),
        "a": (latest.get("a") or {}).get("status"),
        "a_progress": (latest.get("a") or {}).get("progress"),
        "b": (latest.get("b") or {}).get("status"),
        "b_progress": (latest.get("b") or {}).get("progress"),
    }
    assert latest["a"]["id"] == body["a_experiment_id"]
    assert latest["b"]["id"] == body["b_experiment_id"]
    assert latest["batch_no"] == body["batch_no"]
    assert len(latest["batch_nodes"]) == 4
    assert {node["node_id"] for node in latest["batch_nodes"]} == {
        "safety",
        "route",
        "think",
        "respond",
    }
    assert {node["node_id"] for node in latest["batch_nodes"] if node["changed"]} == {
        "respond"
    }
    assert latest["a"]["config"]["prompt_versions"]["respond"] != latest["b"][
        "config"
    ]["prompt_versions"]["respond"]
    assert latest["b"]["config"]["prompt_versions"]["respond"].endswith("草稿")
    # A/B 两侧都记录完整 4 个节点，不能只记录被改的那个。
    assert latest["a"]["config"]["prompt_versions"].keys() == latest["b"]["config"][
        "prompt_versions"
    ].keys()
    assert len(latest["a"]["config"]["prompt_versions"]) == 4
    # 除提示词外，检索参数与评估器也必须是同一份快照。
    assert latest["a"]["config"]["retrieval"] == latest["b"]["config"]["retrieval"]
    assert latest["a"]["config"]["retrieval"]["params"]
    assert latest["a"]["config"]["evaluator_ids"] == latest["b"]["config"]["evaluator_ids"]
    assert latest["note"] == "Prompt A/B 测试"
    assert latest["compare"] is not None

    runs = client.get("/api/eval/experiments", headers=auth).json()["experiments"]
    pair = [row for row in runs if row["ab_group"] == body["group"]]
    assert len(pair) == 2
    assert {row["note"] for row in pair} == {"Prompt A/B 测试"}
    assert {row["ab_node"] for row in pair} == {"batch"}
    assert {row["ab_batch_no"] for row in pair} == {body["batch_no"]}

    # 只测提示词，不落正式版本：版本表里不应出现「草稿」版本。
    from app.models import LLMNodePrompt

    assert (
        db.query(LLMNodePrompt)
        .filter(
            LLMNodePrompt.node_id == "respond",
            LLMNodePrompt.version.like("%草稿%"),
        )
        .count()
        == 0
    )


def test_prompt_draft_is_single_and_publish_switches_online(client, auth, db):
    """草稿只存一份、不动线上；发布后线上切新版本、草稿清空。"""
    workspace = client.get(
        "/api/settings/llm-nodes/respond/prompts", headers=auth
    )
    assert workspace.status_code == 200, workspace.text
    before = workspace.json()
    online_body = before["online"]["body"]
    online_version = before["online"]["version"]
    assert before["draft"] is None

    saved = client.put(
        "/api/settings/llm-nodes/respond/prompt-draft",
        json={"body": "草稿一：先共情，再给处理结论。", "base_version": online_version},
        headers=auth,
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["draft"]["updated_by"] == "小周"

    again = client.put(
        "/api/settings/llm-nodes/respond/prompt-draft",
        json={"body": "草稿二：先共情，再给处理结论并说时效。", "base_version": online_version},
        headers=auth,
    )
    assert again.status_code == 200, again.text

    mid = client.get("/api/settings/llm-nodes/respond/prompts", headers=auth).json()
    assert mid["online"]["body"] == online_body
    assert mid["online"]["version"] == online_version
    assert mid["draft"]["body"].startswith("草稿二")

    # 代码基线版本号是保留名，发布不能和它撞名（哪怕线上已经切到 DB 版本）。
    conflict = client.post(
        "/api/settings/llm-nodes/respond/prompt-publish",
        json={"version": "respond-v3"},
        headers=auth,
    )
    assert conflict.status_code == 409, conflict.text

    published = client.post(
        "/api/settings/llm-nodes/respond/prompt-publish",
        json={"version": "respond-v99"},
        headers=auth,
    )
    assert published.status_code == 200, published.text
    assert published.json()["prompt"]["is_current"] is True
    assert published.json()["prompt"]["status"] == "online"
    assert published.json()["prompt"]["published_by"] == "小周"

    after = client.get("/api/settings/llm-nodes/respond/prompts", headers=auth).json()
    assert after["online"]["version"] == "respond-v99"
    assert after["online"]["body"].startswith("草稿二")
    assert after["draft"] is None
    assert after["current_version"] == "respond-v99"
    assert after["prompts"][0]["status"] == "online"
