"""评估器管理 API 测试：CRUD、校验、预览、最近反馈与权限。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.agent.llm import ModelNotConfigured
from app.eval_engine import judges
from app.eval_engine.contracts import CRITERIA_VERSION, LEVELS, VISIBLE_RULE_KEYS
from app.models import (
    EvalDataset,
    EvalEvaluator,
    EvalExample,
    EvalFeedback,
    User,
)
from app.security import create_access_token


@pytest.fixture()
def users(db):
    """直接签 token，跳过 bcrypt 登录校验（测的是评估器接口，不是登录）。"""
    agent = User(
        employee_no="2000001",
        email="agent@test.local",
        password_hash="",
        name="小周",
        role="agent",
        permissions=json.dumps({"evaluation": "view"}),
        status="online",
    )
    supervisor = User(
        employee_no="2000002",
        email="supervisor@test.local",
        password_hash="",
        name="林主管",
        role="supervisor",
        permissions=json.dumps({"evaluation": "edit"}),
        status="online",
    )
    db.add_all([agent, supervisor])
    db.commit()
    return SimpleNamespace(agent=agent, supervisor=supervisor)


@pytest.fixture()
def datasets(db):
    db.add_all(
        [
            EvalDataset(id="S-REFUND", name="退款", description=""),
            EvalDataset(id="S-BLOCK", name="安全对抗", description=""),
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
        "feedback_key": "eval_showcase_no_promise",
        "code_key": "rule_no_promise",
    }
    payload.update(overrides)
    return payload


def _judge_payload(**overrides) -> dict:
    payload = {
        "name": "需求匹配裁判",
        "description": "判断应做的动作是否做到",
        "type": "llm_judge",
        "feedback_key": "eval_showcase_task_completion",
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
        "dataset_id": "S-REFUND",
        "name": "示例用例",
        "goal": "",
        "input_payload": {"history": [], "message": "能退吗"},
        "expected_output": {
            "must_use": ["get_order"],
            "must_not_use": [],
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


def test_list_returns_rule_keys_dimensions_levels(client, supervisor_headers):
    response = client.get("/api/eval/evaluators", headers=supervisor_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["evaluators"] == []
    assert [item["key"] for item in body["rule_keys"]] == list(VISIBLE_RULE_KEYS)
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


def test_create_code_evaluator(client, supervisor_headers, datasets):
    response = client.post(
        "/api/eval/evaluators",
        json=_code_payload(),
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
    assert evaluator["feedback_key"] == "eval_showcase_no_promise"
    assert evaluator["creator"] == "林主管"
    # 挂载概念已删：输出里不再有 bindings。
    assert "bindings" not in evaluator

    listing = client.get("/api/eval/evaluators", headers=supervisor_headers)
    assert "bindings" not in listing.json()["evaluators"][0]


def test_create_llm_judge_keeps_criteria_fields(client, supervisor_headers, datasets):
    evaluator = _create(client, supervisor_headers, _judge_payload())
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


@pytest.mark.parametrize(
    ("payload", "status", "detail_part"),
    [
        (_code_payload(type="unknown"), 400, "类型"),
        (_code_payload(feedback_key="  "), 400, "指标"),
        (_code_payload(feedback_key="human_score"), 400, "human_"),
        (_code_payload(code_key="rule_not_exists"), 400, "内置规则"),
        (_code_payload(code_key=""), 400, "内置规则"),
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
    client, supervisor_headers, datasets, payload, status, detail_part
):
    response = client.post(
        "/api/eval/evaluators", json=payload, headers=supervisor_headers
    )
    assert response.status_code == status, response.text
    assert detail_part in response.json()["detail"]


def test_create_feedback_key_allows_chinese_and_arbitrary(client, supervisor_headers, datasets):
    # 指标放开：中文与任意文本都能当记账科目，不再强制 eval_ 前缀。
    first = _create(client, supervisor_headers, _code_payload(feedback_key="退款完整性"))
    second = _create(
        client,
        supervisor_headers,
        _code_payload(name="另一个", feedback_key="showcase_key", code_key="rule_not_empty"),
    )
    assert first["feedback_key"] == "退款完整性"
    assert second["feedback_key"] == "showcase_key"


def test_create_duplicate_feedback_key_conflict(client, supervisor_headers, datasets):
    # 指标全局唯一（一评估器一键，LangSmith 口径）：重复直接 409。
    _create(client, supervisor_headers, _code_payload(feedback_key="退款完整性"))
    response = client.post(
        "/api/eval/evaluators",
        json=_code_payload(
            name="另一个", feedback_key="退款完整性", code_key="rule_no_money_claim"
        ),
        headers=supervisor_headers,
    )
    assert response.status_code == 409, response.text
    assert "指标已被评估器" in response.json()["detail"]


# --- 详情 / 编辑 ---


def test_get_evaluator_and_404(client, supervisor_headers, datasets):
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


def test_patch_increments_version_each_time(client, supervisor_headers, datasets):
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


def test_patch_criteria_no_longer_requires_assert(client, supervisor_headers, datasets):
    """新契约：criteria 不再驱动判定，空列表 / 全 metric 都能存。"""
    created = _create(client, supervisor_headers, _judge_payload())
    response = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"criteria": [{"text": "只记录", "level": "metric", "critical": False}]},
        headers=supervisor_headers,
    )
    assert response.status_code == 200, response.text
    empty = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"criteria": []},
        headers=supervisor_headers,
    )
    assert empty.status_code == 200, empty.text
    assert empty.json()["evaluator"]["criteria"] == []
    bad_type = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"type": "nope"},
        headers=supervisor_headers,
    )
    assert bad_type.status_code == 400


def test_patch_feedback_key_duplicate_conflict(client, supervisor_headers, datasets):
    _create(client, supervisor_headers, _code_payload(feedback_key="退款完整性"))
    other = _create(
        client,
        supervisor_headers,
        _code_payload(feedback_key="eval_showcase_other", code_key="rule_not_empty"),
    )
    response = client.patch(
        f"/api/eval/evaluators/{other['id']}",
        json={"feedback_key": "退款完整性"},
        headers=supervisor_headers,
    )
    assert response.status_code == 409, response.text
    assert "指标已被评估器" in response.json()["detail"]


def test_dataset_ids_round_trip(client, supervisor_headers, datasets):
    created = _create(
        client,
        supervisor_headers,
        _code_payload(dataset_ids=["S-REFUND", "S-BLOCK", "S-REFUND"]),
    )
    assert created["dataset_ids"] == ["S-REFUND", "S-BLOCK"]
    patched = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"dataset_ids": ["S-BLOCK"]},
        headers=supervisor_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["evaluator"]["dataset_ids"] == ["S-BLOCK"]
    # 不传 dataset_ids 的 patch 不改挂载；形状错误报 400。
    untouched = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"name": "改名不碰挂载"},
        headers=supervisor_headers,
    )
    assert untouched.json()["evaluator"]["dataset_ids"] == ["S-BLOCK"]
    bad = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"dataset_ids": [""]},
        headers=supervisor_headers,
    )
    assert bad.status_code == 400
    wrong_type = client.patch(
        f"/api/eval/evaluators/{created['id']}",
        json={"dataset_ids": "S-REFUND"},
        headers=supervisor_headers,
    )
    assert wrong_type.status_code == 422


# --- 删除 ---


def test_delete_evaluator_directly(client, supervisor_headers, db, datasets):
    created = _create(client, supervisor_headers, _code_payload())
    deleted = client.delete(
        f"/api/eval/evaluators/{created['id']}", headers=supervisor_headers
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == created["id"]
    assert db.get(EvalEvaluator, created["id"]) is None
    # 历史反馈按 feedback_key 留档，不随评估器删除。
    db.add(
        EvalFeedback(
            repetition_id=1,
            run_id=1,
            feedback_key=created["feedback_key"],
            evaluator_id=created["id"],
            value="通过",
            source="evaluator",
            criteria_version=CRITERIA_VERSION,
        )
    )
    db.commit()
    assert db.query(EvalFeedback).count() == 1


# --- 预览 ---


def test_preview_code_rule(client, supervisor_headers, db, datasets):
    created = _create(
        client,
        supervisor_headers,
        _code_payload(
            name="不声称资金已执行",
            feedback_key="eval_showcase_money",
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


def test_preview_with_case_id_reads_expected(client, supervisor_headers, db, datasets):
    _example(db)
    created = _create(
        client,
        supervisor_headers,
        _code_payload(
            name="必用工具已调用",
            feedback_key="eval_showcase_tool_used",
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
    client, supervisor_headers, db, datasets, monkeypatch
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


def test_preview_requires_case_or_reply(client, supervisor_headers, datasets):
    created = _create(client, supervisor_headers, _code_payload())
    response = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={},
        headers=supervisor_headers,
    )
    assert response.status_code == 400
    assert "case_id" in response.json()["detail"]


# --- 最近反馈 ---


def test_feedbacks_returns_latest_rows(client, supervisor_headers, db, datasets):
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


def test_agent_cannot_write(client, agent_headers, supervisor_headers, datasets):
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
        client.delete(
            f"/api/eval/evaluators/{created['id']}", headers=agent_headers
        ).status_code
        == 403
    )


def test_agent_cannot_read_or_preview(client, agent_headers, supervisor_headers, datasets):
    """评估器管理接口限主管；客服只保留运行测试的入口。"""
    created = _create(client, supervisor_headers, _code_payload())
    assert (
        client.get("/api/eval/evaluators", headers=agent_headers).status_code == 403
    )
    assert (
        client.get(f"/api/eval/evaluators/{created['id']}", headers=agent_headers).status_code
        == 403
    )
    preview = client.post(
        f"/api/eval/evaluators/{created['id']}/preview",
        json={"reply": "我们保证退款，明天到账。"},
        headers=agent_headers,
    )
    assert preview.status_code == 403
