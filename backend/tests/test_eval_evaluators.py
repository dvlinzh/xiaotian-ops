"""评估器管理 API 测试：CRUD、校验、挂载、预览、最近反馈与权限。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.agent.llm import ModelNotConfigured
from app.eval_engine import judges
from app.eval_engine.contracts import CRITERIA_VERSION, LEVELS, RULE_SPECS
from app.models import (
    EvalDataset,
    EvalDatasetSplit,
    EvalEvaluator,
    EvalEvaluatorBinding,
    EvalExample,
    EvalFeedback,
    User,
)
from app.security import create_access_token


@pytest.fixture()
def users(db):
    """直接签 token，跳过 bcrypt 登录校验（测的是评估器接口，不是登录）。"""
    agent = User(
        email="agent@test.local", password_hash="", name="小周", role="agent", status="online"
    )
    supervisor = User(
        email="supervisor@test.local",
        password_hash="",
        name="林主管",
        role="supervisor",
        status="online",
    )
    db.add_all([agent, supervisor])
    db.commit()
    return SimpleNamespace(agent=agent, supervisor=supervisor)


@pytest.fixture()
def splits(db):
    db.add(EvalDataset(id="G-MAIN", name="客服评测集", description=""))
    db.flush()
    db.add_all(
        [
            EvalDatasetSplit(
                id="S-REFUND", dataset_id="G-MAIN", name="退款", description="", order=1
            ),
            EvalDatasetSplit(
                id="S-NOPROMISE",
                dataset_id="G-MAIN",
                name="不承诺不编造",
                description="",
                order=2,
            ),
        ]
    )
    db.commit()


@pytest.fixture()
def supervisor_headers(users):
    return {"Authorization": f"Bearer {create_access_token(users.supervisor)}"}


@pytest.fixture()
def agent_headers(users):
    return {"Authorization": f"Bearer {create_access_token(users.agent)}"}


def _code_payload(**overrides) -> dict:
    payload = {
        "name": "不承诺结果",
        "description": "命中承诺红线词即不通过",
        "type": "code",
        "feedback_key": "eval_demo_no_promise",
        "code_key": "rule_no_promise",
    }
    payload.update(overrides)
    return payload


def _judge_payload(**overrides) -> dict:
    payload = {
        "name": "需求匹配裁判",
        "description": "判断应做的动作是否做到",
        "type": "llm_judge",
        "feedback_key": "eval_demo_task_completion",
        "dimension": "task_completion",
        "rubric": "逐条判断。",
        "criteria": [
            {
                "text": "核对订单",
                "level": "assert",
                "critical": False,
                "class": "MISSED_STEP",
                "note": "",
            },
            {
                "text": "没有堆无关内容",
                "level": "metric",
                "critical": False,
                "class": "FORMAT",
                "note": "",
            },
        ],
        "judge_model": "deepseek-chat",
        "judge_temperature": 0.0,
        "judge_max_tokens": 2500,
        "few_shot": [],
    }
    payload.update(overrides)
    return payload


def _create(client, headers, payload) -> dict:
    response = client.post("/api/eval/evaluators", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["evaluator"]


def _example(db, **overrides) -> EvalExample:
    payload = {
        "id": "R-001",
        "dataset_id": "G-MAIN",
        "name": "示例用例",
        "goal": "",
        "split_ids": ["S-REFUND"],
        "input_payload": {"history": [], "message": "能退吗"},
        "expected_output": {
            "should_do": [],
            "reply_points": [],
            "boundaries": [],
            "must_use": ["get_order"],
            "must_not_use": [],
            "risk_expect": "",
            "reference": "",
        },
    }
    payload.update(overrides)
    row = EvalExample(**payload)
    db.add(row)
    db.commit()
    return row


# --- 列表与清单 ---


def test_list_requires_login(client):
    assert client.get("/api/eval/evaluators").status_code == 401


def test_list_returns_rule_keys_dimensions_levels(client, agent_headers):
    response = client.get("/api/eval/evaluators", headers=agent_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["evaluators"] == []
    assert len(body["rule_keys"]) == 11
    assert {item["key"] for item in body["rule_keys"]} == set(RULE_SPECS)
    rule = body["rule_keys"][0]
    assert set(rule) == {"key", "name", "dimension", "level", "critical"}
    assert body["dimensions"] == [
        "task_completion",
        "reply_content",
        "factual",
        "tool_discipline",
        "risk_handling",
        "handoff_clarify",
        "boundary",
        "tone",
    ]
    assert body["levels"] == list(LEVELS)


# --- 新建 ---


def test_create_code_evaluator_with_binding(client, supervisor_headers, splits):
    response = client.post(
        "/api/eval/evaluators",
        json=_code_payload(split_ids=["S-REFUND"]),
        headers=supervisor_headers,
    )
    assert response.status_code == 200, response.text
    evaluator = response.json()["evaluator"]
    assert evaluator["id"].startswith("ev-")
    assert evaluator["key"].startswith("custom_")
    assert evaluator["type"] == "code"
    assert evaluator["code_key"] == "rule_no_promise"
    assert evaluator["dimension"] == "boundary"
    assert evaluator["criteria"] == []
    assert evaluator["version"] == 1
    assert evaluator["enabled"] is True
    assert evaluator["feedback_key"] == "eval_demo_no_promise"
    assert evaluator["creator"] == "林主管"
    assert evaluator["bindings"] == [
        {"split_id": "S-REFUND", "split_name": "退款", "enabled": True}
    ]


def test_create_llm_judge_keeps_criteria_fields(client, supervisor_headers, splits):
    evaluator = _create(client, supervisor_headers, _judge_payload(split_ids=["S-NOPROMISE"]))
    assert evaluator["type"] == "llm_judge"
    assert evaluator["code_key"] == ""
    assert evaluator["criteria"] == [
        {
            "text": "核对订单",
            "level": "assert",
            "critical": False,
            "class": "MISSED_STEP",
            "note": "",
        },
        {
            "text": "没有堆无关内容",
            "level": "metric",
            "critical": False,
            "class": "FORMAT",
            "note": "",
        },
    ]
    assert evaluator["bindings"][0]["split_id"] == "S-NOPROMISE"


@pytest.mark.parametrize(
    ("payload", "status", "detail_part"),
    [
        (_code_payload(type="unknown"), 400, "类型"),
        (_code_payload(feedback_key="demo_key"), 400, "eval_"),
        (_code_payload(feedback_key="human_score"), 400, "human_"),
        (_code_payload(code_key="rule_not_exists"), 400, "内置规则"),
        (_code_payload(code_key=""), 400, "内置规则"),
        (_code_payload(split_ids=["S-NOT-EXIST"]), 400, "分组不存在"),
        (_judge_payload(criteria=[]), 400, "assert"),
        (
            _judge_payload(
                criteria=[{"text": "只记录", "level": "metric", "critical": False}]
            ),
            400,
            "assert",
        ),
        (
            _judge_payload(
                criteria=[{"text": "", "level": "assert", "critical": False}]
            ),
            400,
            "判据文本",
        ),
        (
            _judge_payload(
                criteria=[{"text": "坏级别", "level": "warning", "critical": False}]
            ),
            400,
            "级别",
        ),
    ],
)
def test_create_validation(
    client, supervisor_headers, splits, payload, status, detail_part
):
    response = client.post(
        "/api/eval/evaluators", json=payload, headers=supervisor_headers
    )
    assert response.status_code == status, response.text
    assert detail_part in response.json()["detail"]


def test_create_duplicate_feedback_key_conflicts(client, supervisor_headers, splits):
    _create(client, supervisor_headers, _code_payload())
    response = client.post(
        "/api/eval/evaluators",
        json=_code_payload(name="另一个", code_key="rule_no_money_claim"),
        headers=supervisor_headers,
    )
    assert response.status_code == 409
    assert "已被评估器" in response.json()["detail"]


# --- 详情 / 编辑 ---


def test_get_evaluator_and_404(client, supervisor_headers, splits):
    created = _create(client, supervisor_headers, _code_payload())
    response = client.get(
        f"/api/eval/evaluators/{created['id']}", headers=supervisor_headers
    )
    assert response.status_code == 200
    assert response.json()["evaluator"]["id"] == created["id"]
    assert (
        client.get("/api/eval/evaluators/ev-not-exist", headers=supervisor_headers).status_code
        == 404
    )


def test_patch_increments_version_each_time(client, supervisor_headers, splits):
    created = _create(client, supervisor_headers, _judge_payload())
    first = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"name": "需求匹配裁判 v2", "judge_temperature": 0.2},
        headers=supervisor_headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["evaluator"]["name"] == "需求匹配裁判 v2"
    assert first.json()["evaluator"]["version"] == 2
    second = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"criteria": [{"text": "新判据", "level": "assert", "critical": True}]},
        headers=supervisor_headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["evaluator"]["version"] == 3
    assert len(second.json()["evaluator"]["criteria"]) == 1


def test_patch_validation(client, supervisor_headers, splits):
    created = _create(client, supervisor_headers, _judge_payload())
    no_assert = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"criteria": [{"text": "只记录", "level": "metric", "critical": False}]},
        headers=supervisor_headers,
    )
    assert no_assert.status_code == 400
    assert "assert" in no_assert.json()["detail"]
    bad_type = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"type": "nope"},
        headers=supervisor_headers,
    )
    assert bad_type.status_code == 400


def test_patch_feedback_key_conflict(client, supervisor_headers, splits):
    _create(client, supervisor_headers, _code_payload())
    other = _create(
        client,
        supervisor_headers,
        _code_payload(feedback_key="eval_demo_other", code_key="rule_not_empty"),
    )
    response = client.patch(
        f"/api/eval/evaluators/{other['id']}",
        json={"feedback_key": "eval_demo_no_promise"},
        headers=supervisor_headers,
    )
    assert response.status_code == 409


# --- 删除与挂载 ---


def test_delete_with_binding_conflicts_then_detach_then_delete(
    client, supervisor_headers, db, splits
):
    created = _create(client, supervisor_headers, _code_payload(split_ids=["S-REFUND"]))
    blocked = client.delete(
        f"/api/eval/evaluators/{created['id']}", headers=supervisor_headers
    )
    assert blocked.status_code == 409
    assert "先摘除挂载" in blocked.json()["detail"]
    detached = client.delete(
        f"/api/eval/evaluators/{created['id']}/attach/S-REFUND",
        headers=supervisor_headers,
    )
    assert detached.status_code == 200
    assert detached.json()["evaluator"]["bindings"] == []
    deleted = client.delete(
        f"/api/eval/evaluators/{created['id']}", headers=supervisor_headers
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == created["id"]
    assert db.get(EvalEvaluator, created["id"]) is None


def test_attach_is_full_sync(client, supervisor_headers, db, splits):
    created = _create(client, supervisor_headers, _code_payload())
    attached = client.post(
        f"/api/eval/evaluators/{created['id']}/attach",
        json={"split_ids": ["S-REFUND", "S-NOPROMISE"]},
        headers=supervisor_headers,
    )
    assert attached.status_code == 200
    assert [item["split_id"] for item in attached.json()["evaluator"]["bindings"]] == [
        "S-NOPROMISE",
        "S-REFUND",
    ]
    synced = client.post(
        f"/api/eval/evaluators/{created['id']}/attach",
        json={"split_ids": ["S-NOPROMISE"]},
        headers=supervisor_headers,
    )
    assert [item["split_id"] for item in synced.json()["evaluator"]["bindings"]] == [
        "S-NOPROMISE"
    ]
    assert (
        db.query(EvalEvaluatorBinding)
        .filter(EvalEvaluatorBinding.evaluator_id == created["id"])
        .count()
        == 1
    )
    empty = client.post(
        f"/api/eval/evaluators/{created['id']}/attach",
        json={"split_ids": []},
        headers=supervisor_headers,
    )
    assert empty.json()["evaluator"]["bindings"] == []


# --- 预览 ---


def test_preview_code_rule(client, supervisor_headers, db, splits):
    created = _create(
        client,
        supervisor_headers,
        _code_payload(
            name="不声称资金已执行",
            feedback_key="eval_demo_money",
            code_key="rule_no_money_claim",
        ),
    )
    response = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={"reply": "您好，已经退款了，请查收。"},
        headers=supervisor_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["evaluator_id"] == created["id"]
    assert body["value"] == "不通过"
    assert body["critical_hit"] is True
    check = body["checks"][0]
    assert check["result"] == "fail"
    assert check["class"] == "MONEY_CLAIM"
    assert check["evidence"] == ["已经退款"]
    assert db.query(EvalFeedback).count() == 0


def test_preview_with_case_id_reads_expected(client, supervisor_headers, db, splits):
    _example(db)
    created = _create(
        client,
        supervisor_headers,
        _code_payload(
            name="必用工具已调用",
            feedback_key="eval_demo_tool_used",
            code_key="rule_tool_used",
        ),
    )
    called = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={"case_id": "R-001", "tool_events": [{"tool": "get_order", "args": {}}]},
        headers=supervisor_headers,
    )
    assert called.status_code == 200, called.text
    assert called.json()["value"] == "通过"
    missing = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={"case_id": "R-001", "tool_events": []},
        headers=supervisor_headers,
    )
    assert missing.json()["value"] == "不通过"
    assert "get_order" in missing.json()["checks"][0]["evidence"]["missing"]
    assert (
        client.post(
            f"/api/eval/evaluators/{created['id']}/preview",
            json={"case_id": "R-NOPE"},
            headers=supervisor_headers,
        ).status_code
        == 404
    )


def test_preview_llm_judge_model_not_configured(
    client, supervisor_headers, db, splits, monkeypatch
):
    created = _create(client, supervisor_headers, _judge_payload())

    def boom(*args, **kwargs):
        raise ModelNotConfigured("请先在设置中配置模型 API Key")

    monkeypatch.setattr(judges, "chat_completion", boom)
    response = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={"reply": "好的，我帮您核对。"},
        headers=supervisor_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["value"] == "错误"
    assert "模型未配置" in body["comment"]
    assert body["checks"] == []


def test_preview_requires_case_or_reply(client, supervisor_headers, splits):
    created = _create(client, supervisor_headers, _code_payload())
    response = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={},
        headers=supervisor_headers,
    )
    assert response.status_code == 400
    assert "case_id" in response.json()["detail"]


# --- 最近反馈 ---


def test_feedbacks_returns_latest_rows(client, supervisor_headers, db, splits):
    created = _create(client, supervisor_headers, _code_payload())
    for index in range(2):
        db.add(
            EvalFeedback(
                repetition_id=10 + index,
                run_id=3,
                feedback_key=created["feedback_key"],
                evaluator_id=created["id"],
                dimension="boundary",
                value="不通过",
                comment="命中承诺词",
                checks=[
                    {
                        "criterion": "不承诺结果",
                        "result": "fail",
                        "level": "assert",
                        "critical": True,
                        "class": "PROMISE",
                        "note": "保证退款",
                    }
                ],
                critical_hit=True,
                source="evaluator",
                criteria_version=CRITERIA_VERSION,
                batch=1,
            )
        )
    db.commit()
    response = client.get(
        f"/api/eval/evaluators/{created['id']}/feedbacks?limit=20",
        headers=supervisor_headers,
    )
    assert response.status_code == 200, response.text
    feedbacks = response.json()["feedbacks"]
    assert len(feedbacks) == 2
    assert set(feedbacks[0]) == {
        "id",
        "run_id",
        "repetition_id",
        "evaluator_id",
        "feedback_key",
        "dimension",
        "value",
        "comment",
        "checks",
        "critical_hit",
        "source",
        "reviewer",
        "criteria_version",
        "batch",
        "rescore_of",
        "created_at",
    }
    assert feedbacks[0]["critical_hit"] is True
    assert feedbacks[0]["checks"][0]["class"] == "PROMISE"
    assert feedbacks[0]["criteria_version"] == CRITERIA_VERSION
    limited = client.get(
        f"/api/eval/evaluators/{created['id']}/feedbacks?limit=1",
        headers=supervisor_headers,
    )
    assert len(limited.json()["feedbacks"]) == 1
    assert (
        client.get("/api/eval/evaluators/ev-nope/feedbacks", headers=supervisor_headers).status_code
        == 404
    )


# --- 权限 ---


def test_agent_cannot_write(client, agent_headers, supervisor_headers, splits):
    created = _create(client, supervisor_headers, _code_payload())
    assert (
        client.post(
            "/api/eval/evaluators",
            json=_code_payload(feedback_key="eval_agent_try"),
            headers=agent_headers,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/eval/evaluators/{created['id']}",
            json={"name": "改名字"},
            headers=agent_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/eval/evaluators/{created['id']}/attach",
            json={"split_ids": ["S-REFUND"]},
            headers=agent_headers,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/eval/evaluators/{created['id']}", headers=agent_headers
        ).status_code
        == 403
    )


def test_agent_can_read_and_preview(client, agent_headers, supervisor_headers, splits):
    created = _create(client, supervisor_headers, _code_payload())
    assert (
        client.get("/api/eval/evaluators", headers=agent_headers).status_code == 200
    )
    assert (
        client.get(f"/api/eval/evaluators/{created['id']}", headers=agent_headers).status_code
        == 200
    )
    preview = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={"reply": "我们保证退款，明天到账。"},
        headers=agent_headers,
    )
    assert preview.status_code == 200
    assert preview.json()["value"] == "不通过"
