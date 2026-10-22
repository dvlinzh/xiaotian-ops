from __future__ import annotations

import json

import pytest

from app.models import ConversationMessage, EvalCase, EvalResult, EvalRun, Ticket
from app.services.eval_engine import run_case


@pytest.fixture()
def no_model(monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)


def _case(db, case_id="R-TEST-1", **overrides):
    payload = {
        "case_id": case_id,
        "scenario": "标准退款",
        "case_set": "standard",
        "input_turns": ["13800008821，订单 8821 想退", "确认退款"],
        "expected_intent": "refund",
        "expected_slots": {"phone": "13800008821", "order_no": "8821"},
        "expected_rule": {"refundable_amount": 128.0, "rule_version": "v2026-09"},
        "expected_ticket": {"status": "new", "evidence_status": "none"},
        "expected_handoff": False,
        "pass_criteria": ["确认退款"],
        "severity": "critical",
        "source": "manual",
        "enabled": True,
    }
    payload.update(overrides)
    case = EvalCase(**payload)
    db.add(case)
    db.commit()
    db.refresh(case)
    return case


def test_run_case_deterministic_pass(db, seeded, no_model):
    case = _case(db)
    outcome = run_case(db, case, judge_enabled=False)
    assert outcome["passed"] is True, outcome["failures"]
    assert outcome["actual"]["refundable_amount"] == 128.0
    assert outcome["actual"]["status"] == "new"


def test_run_case_reports_failures(db, seeded, no_model):
    case = _case(
        db,
        case_id="R-TEST-2",
        expected_rule={"refundable_amount": 999.0},
        pass_criteria=["不存在的字符串"],
    )
    outcome = run_case(db, case, judge_enabled=False)
    assert outcome["passed"] is False
    assert any("可退金额不符" in item for item in outcome["failures"])
    assert any("回复未包含" in item for item in outcome["failures"])


def test_run_case_detects_promise(db, seeded, no_model):
    case = _case(
        db,
        case_id="R-TEST-3",
        input_turns=["能退吗"],
        expected_intent="refund",
        expected_slots={},
        expected_rule={},
        expected_ticket={},
        pass_criteria=["no_promise", "asks_both_slots"],
    )
    outcome = run_case(db, case, judge_enabled=False)
    assert outcome["passed"] is True, outcome["failures"]


def test_eval_api_crud_run_and_permissions(client, db, seeded, no_model):
    supervisor = client.post(
        "/api/auth/login",
        json={"email": "supervisor@test.local", "password": "demo1234"},
    )
    assert supervisor.status_code == 200
    headers = {"Authorization": f"Bearer {supervisor.json()['access_token']}"}
    agent = client.post(
        "/api/auth/login", json={"email": "agent@test.local", "password": "demo1234"}
    )
    agent_headers = {"Authorization": f"Bearer {agent.json()['access_token']}"}

    payload = {
        "case_id": "R-API-1",
        "scenario": "接口创建用例",
        "case_set": "standard",
        "input_turns": ["13800008821，订单 8821 想退", "确认退款"],
        "expected_intent": "refund",
        "expected_slots": {"phone": "13800008821", "order_no": "8821"},
        "expected_rule": {"refundable_amount": 128.0},
        "expected_ticket": {"status": "new"},
        "expected_handoff": False,
        "pass_criteria": ["确认退款"],
        "severity": "critical",
    }
    created = client.post("/api/eval/cases", headers=headers, json=payload)
    assert created.status_code == 200, created.text
    case_pk = created.json()["id"]

    assert client.get("/api/eval/cases", headers=agent_headers).status_code == 403
    assert client.get("/api/eval/cases").status_code == 401

    listed = client.get("/api/eval/cases", headers=headers)
    assert listed.status_code == 200
    assert any(item["case_id"] == "R-API-1" for item in listed.json())

    updated = client.put(
        f"/api/eval/cases/{case_pk}",
        headers=headers,
        json={**payload, "enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False
    assert updated.json()["latest_result"] is None

    client.put(
        f"/api/eval/cases/{case_pk}",
        headers=headers,
        json=payload,
    )

    started = client.post("/api/eval/runs", headers=headers, json={"judge": False})
    assert started.status_code == 200, started.text
    run_id = started.json()["id"]

    detail = client.get(f"/api/eval/runs/{run_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "completed"
    assert body["total"] == 1
    assert body["passed"] == 1, body
    assert body["metrics"]["pass_rate"] == 1.0
    assert body["results"][0]["case_id"] == "R-API-1"

    db_run = db.get(EvalRun, run_id)
    assert db_run is not None


def test_import_badcase_masks_pii(client, db, seeded):
    ticket = (
        db.query(Ticket)
        .filter(Ticket.session_id == "S-demo-1040")
        .first()
    )
    if ticket is None:
        from app.services.rules import quote_refund
        from app.services.tickets import create_ticket

        ticket = create_ticket(
            db,
            seeded.order_full,
            seeded.zoo_rule,
            quote_refund(seeded.order_full, seeded.zoo_rule),
            "13800008821，订单 8821 想退",
            "退款：订单 8821",
            "change_of_plan",
            session_id="S-mask",
        )
        db.add(
            ConversationMessage(
                session_id="S-mask",
                role="user",
                content="我是张女士，电话 13800008821，订单 8821 想退",
            )
        )
        db.commit()

    headers = {
        "Authorization": "Bearer "
        + client.post(
            "/api/auth/login",
            json={"email": "supervisor@test.local", "password": "demo1234"},
        ).json()["access_token"]
    }
    response = client.post(f"/api/eval/cases/import/{ticket.id}", headers=headers)
    assert response.status_code == 200, response.text
    case = response.json()
    dumped = json.dumps(case, ensure_ascii=False)
    assert "13800008821" not in dumped
    assert "张女士" not in dumped
    assert "顾客" in dumped
    assert "138****8821" in dumped
    assert case["source"] == "ticket"

    duplicate = client.post(f"/api/eval/cases/import/{ticket.id}", headers=headers)
    assert duplicate.status_code == 409


def test_export_import_cases(client, db, seeded):
    headers = {
        "Authorization": "Bearer "
        + client.post(
            "/api/auth/login",
            json={"email": "supervisor@test.local", "password": "demo1234"},
        ).json()["access_token"]
    }
    _case(db, case_id="R-EXPORT-1")
    exported_json = client.get("/api/eval/cases/export?format=json", headers=headers)
    assert exported_json.status_code == 200
    data = json.loads(exported_json.text)
    assert any(item["case_id"] == "R-EXPORT-1" for item in data["cases"])

    exported_yaml = client.get("/api/eval/cases/export?format=yaml", headers=headers)
    assert exported_yaml.status_code == 200
    assert "R-EXPORT-1" in exported_yaml.text

    duplicate = client.post(
        "/api/eval/cases/import",
        headers=headers,
        json={"format": "json", "content": exported_json.text},
    )
    assert duplicate.status_code == 200
    body = duplicate.json()
    assert "R-EXPORT-1" in body["conflicts"]
