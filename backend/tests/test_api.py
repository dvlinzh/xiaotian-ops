from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.main import app
from app.models import ChatSession, Ticket, TicketSupplement
from app.services.rules import quote_refund
from app.services.tickets import create_ticket, transition_ticket

pytestmark = pytest.mark.key


@pytest.fixture()
def client(db):
    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def _auth(client, employee_no="1000000", password="showcase1234"):
    response = client.post(
        "/api/auth/login", json={"employee_no": employee_no, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_chat_exposes_task_and_traces(client, seeded, monkeypatch):
    import json

    from app.agent.core import graph as core_graph

    calls = {"think": 0}

    def fake_complete(db, messages, node_id=None, **kwargs):
        if node_id == "safety":
            return json.dumps({"category": "pass", "confidence": 0.9, "reason": ""})
        if node_id == "route":
            return json.dumps(
                {
                    "route": "slow",
                    "confidence": 0.9,
                    "reason": "订单查询",
                    "risk_flags": ["order"],
                    "doc_query": "",
                }
            )
        if node_id == "think":
            calls["think"] += 1
            understanding = {
                "intent": "order_query",
                "goal": "查订单并告知状态",
                "entities": {"order_no": "8821"},
                "missing": [],
                "ambiguity": None,
                "capabilities_needed": ["order_query"],
                "confidence": 0.9,
                "reason": "顾客报了订单号 8821",
            }
            if calls["think"] == 1:
                return json.dumps(
                    {
                        "understanding": understanding,
                        "thought": "顾客报了订单号 8821，先查订单。",
                        "action": "tool",
                        "plan": {"steps": ["get_order"], "current": 0},
                        "plan_step": {
                            "tool": "get_order",
                            "args": {"order_no": "8821"},
                        },
                        "slots": [
                            {"slot": "order_no", "value": "8821", "quote": "订单 8821"}
                        ],
                        "ready_to_reply": False,
                    }
                )
            return json.dumps(
                {
                    "understanding": understanding,
                    "thought": "订单已查到，按 reply_intent 回状态与出行时间。",
                    "action": "reply",
                    "reply_intent": {
                        "order_no": "8821",
                        "fields": ["status", "travel_time"],
                    },
                    "plan": {"steps": [], "current": 0},
                    "ready_to_reply": True,
                }
            )
        if node_id == "respond":
            return "订单 8821 当前的订单状态是待出行。"
        return "{}"

    monkeypatch.setattr(core_graph, "complete_for", fake_complete)

    headers = _auth(client, "1000000")
    chat = client.post(
        "/api/chat", json={"message": "帮我查一下订单 8821"}, headers=headers
    )
    assert chat.status_code == 200, chat.text
    data = chat.json()
    assert data["scenario"] == "order_query"
    assert data["task_id"] is not None

    traces = client.get(
        f"/api/conversations/{data['session_id']}/traces", headers=headers
    )
    assert traces.status_code == 200, traces.text
    rows = traces.json()
    assert len(rows) == 1
    assert rows[0]["task_id"] == data["task_id"]
    assert rows[0]["reply"] == data["reply"]


def test_login_success_and_failure(client, seeded):
    response = client.post(
        "/api/auth/login",
        json={"employee_no": "1000000", "password": "showcase1234"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["role"] == "agent"
    assert body["token_type"] == "bearer"

    bad = client.post(
        "/api/auth/login",
        json={"employee_no": "1000000", "password": "wrong"},
    )
    assert bad.status_code == 401


def test_anonymous_cannot_list_tickets(client):
    assert client.get("/api/tickets").status_code == 401


def test_agent_can_list_and_read_ticket(client, db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
        summary="顾客想退票",
    )
    db.commit()
    headers = _auth(client, "1000000")

    listing = client.get("/api/tickets", headers=headers)
    assert listing.status_code == 200
    assert len(listing.json()) == 1

    detail = client.get(f"/api/tickets/{ticket.id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["ticket_no"] == ticket.ticket_no
    assert detail.json()["events"]


def test_agent_cannot_access_model_settings(client, seeded):
    headers = _auth(client, "1000000")
    assert client.get("/api/settings/model", headers=headers).status_code == 403


def test_supervisor_cannot_access_model_settings(client, seeded):
    headers = _auth(client, "1000001")
    assert client.get("/api/settings/model", headers=headers).status_code == 403


def test_ticket_action_permissions(client, db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
        summary="顾客想退票",
    )
    db.commit()
    headers = _auth(client, "1000000")

    # 分配后工单保持 new；客服打开后才进入 in_review
    opened = client.post(
        f"/api/tickets/{ticket.id}/actions",
        headers=headers,
        json={"action": "open"},
    )
    assert opened.status_code == 200
    assert opened.json()["status"] == "in_review"

    response = client.post(
        f"/api/tickets/{ticket.id}/actions",
        headers=headers,
        json={"action": "approve", "note": "双检通过", "rule_confirmed": True},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "refund_pending"

    executed = client.post(
        f"/api/tickets/{ticket.id}/actions",
        headers=headers,
        json={"action": "execute"},
    )
    assert executed.status_code == 200
    assert executed.json()["status"] == "refunded"
    assert executed.json()["execution_ref"].startswith("SIM-")


def test_blocked_ticket_cannot_be_approved_via_api(client, db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote,
        "想退票",
        "退款：订单 8821",
        "change_of_plan",
        summary="顾客想退票",
    )
    ticket.blocked = True
    ticket.blocked_reasons = [{"fact": "订单 9999", "source_ref": "order_no", "reason": "事实与订单字段 order_no 不一致"}]
    db.commit()
    headers = _auth(client, "1000000")

    client.post(
        f"/api/tickets/{ticket.id}/actions", headers=headers, json={"action": "open"}
    )
    response = client.post(
        f"/api/tickets/{ticket.id}/actions",
        headers=headers,
        json={"action": "approve", "note": "强行批准", "rule_confirmed": True},
    )
    assert response.status_code == 409
    assert "blocked" in response.json()["detail"] or "证据绑定" in response.json()["detail"]

    detail = client.get(f"/api/tickets/{ticket.id}", headers=headers)
    body = detail.json()
    assert body["blocked"] is True
    assert body["blocked_reasons"]
    assert body["judge_status"] == "not_run"


def test_customer_uploads_evidence_and_agent_downloads(
    client, db, seeded, tmp_path, monkeypatch
):
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    quote = quote_refund(seeded.order_no_refund, seeded.hot_rule)
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote,
        "孩子病了，明天去不了",
        "退款：订单 8764",
        "illness",
        session_id="S-evi",
        evidence_status="requested",
        status="evidence_needed",
    )
    db.commit()

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    upload = client.post(
        "/api/chat/S-evi/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("就诊记录.png", png, "image/png")},
    )
    assert upload.status_code == 200, upload.text
    body = upload.json()
    assert body["ok"] is True
    assert body["evidence_status"] == "provided"
    db.refresh(ticket)
    # 状态机：材料补齐后回到核对中，是否升级由人工判断
    assert ticket.status == "in_review"
    assert ticket.evidence_items[0]["file_name"] == "就诊记录.png"

    headers = _auth(client, "1000000")
    download = client.get(
        f"/api/tickets/{ticket.id}/evidence/{body['file_id']}", headers=headers
    )
    assert download.status_code == 200
    assert download.content == png

    # 未登录不能下载
    assert (
        client.get(f"/api/tickets/{ticket.id}/evidence/{body['file_id']}").status_code
        == 401
    )


def test_evidence_upload_rejects_bad_type(client, db, seeded, tmp_path, monkeypatch):
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    quote = quote_refund(seeded.order_no_refund, seeded.hot_rule)
    create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote,
        "孩子病了",
        "退款：订单 8764",
        "illness",
        session_id="S-evi-bad",
        evidence_status="requested",
        status="evidence_needed",
    )
    db.commit()
    response = client.post(
        "/api/chat/S-evi-bad/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("notes.txt", b"plain text", "text/plain")},
    )
    assert response.status_code == 400
    assert "图片" in response.json()["detail"]


def test_evidence_upload_rejects_oversized_file(
    client, db, seeded, tmp_path, monkeypatch
):
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    monkeypatch.setattr(app_settings, "evidence_max_bytes", 8)
    db.add(
        ChatSession(
            session_id="S-evi-too-large",
            state={"mode": "awaiting_evidence"},
            handling_mode="ai",
            conversation_no="C-3999",
        )
    )
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "孩子病了",
        "退款：订单 8764",
        "illness",
        session_id="S-evi-too-large",
        evidence_status="requested",
        status="evidence_needed",
        intent="refund",
    )
    db.commit()

    response = client.post(
        "/api/chat/S-evi-too-large/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("record.png", b"\x89PNG\r\n\x1a\n0", "image/png")},
    )
    assert response.status_code == 400
    db.refresh(ticket)
    assert ticket.evidence_items == []
    assert ticket.status == "evidence_needed"


def test_closed_conversation_rejects_evidence_upload(client, db, seeded, tmp_path, monkeypatch):
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    db.add(
        ChatSession(
            session_id="S-evi-closed",
            state={"mode": "awaiting_evidence"},
            handling_mode="closed",
            conversation_no="C-3998",
        )
    )
    ticket = create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "孩子病了",
        "退款：订单 8764",
        "illness",
        session_id="S-evi-closed",
        evidence_status="requested",
        status="evidence_needed",
        intent="refund",
    )
    db.commit()

    response = client.post(
        "/api/chat/S-evi-closed/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("record.png", b"\x89PNG\r\n\x1a\n", "image/png")},
    )
    assert response.status_code == 409
    assert "文字消息" in response.json()["detail"]
    db.refresh(ticket)
    assert ticket.evidence_items == []
    assert ticket.status == "evidence_needed"


def test_evidence_commit_failure_does_not_leak_exception(
    client, db, seeded, tmp_path, monkeypatch
):
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "evidence_dir", tmp_path / "evidence")
    db.add(
        ChatSession(
            session_id="S-evidence-commit",
            state={"mode": "awaiting_evidence"},
            handling_mode="ai",
            conversation_no="C-3001",
        )
    )
    create_ticket(
        db,
        seeded.order_no_refund,
        seeded.hot_rule,
        quote_refund(seeded.order_no_refund, seeded.hot_rule),
        "孩子病了",
        "退款：订单 8764",
        "illness",
        session_id="S-evidence-commit",
        evidence_status="requested",
        status="evidence_needed",
    )
    db.commit()

    headers = _auth(client, "1000000")

    def fail_commit():
        raise RuntimeError("secret database detail")

    monkeypatch.setattr(db, "commit", fail_commit)
    response = client.post(
        "/api/chat/S-evidence-commit/evidence",
        headers=headers,
        files={"file": ("record.png", b"\x89PNG\r\n", "image/png")},
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "材料保存失败，请稍后再试"
    assert "secret" not in response.text


def test_ticket_action_failure_does_not_leak_exception(client, db, seeded, monkeypatch):
    ticket = create_ticket(
        db,
        seeded.order_full,
        seeded.zoo_rule,
        quote_refund(seeded.order_full, seeded.zoo_rule),
        "退款",
        "退款：订单 8821",
        "change_of_plan",
        summary="退款",
        intent="refund",
    )
    db.commit()
    headers = _auth(client, "1000000")

    def fail_commit():
        raise RuntimeError("secret SQL statement")

    monkeypatch.setattr(db, "commit", fail_commit)
    response = client.post(
        f"/api/tickets/{ticket.id}/actions",
        headers=headers,
        json={"action": "open"},
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "工单操作失败，请稍后再试"
    assert "secret" not in response.text


def test_evidence_upload_requires_open_ticket(client, seeded):
    response = client.post(
        "/api/chat/S-no-ticket/evidence",
        headers=_auth(client, "1000000"),
        files={"file": ("a.png", b"\x89PNG", "image/png")},
    )
    assert response.status_code == 404


def test_agent_can_update_online_status(client, seeded):
    headers = _auth(client, "1000000")
    busy = client.patch("/api/auth/status", headers=headers, json={"status": "busy"})
    assert busy.status_code == 200
    assert busy.json()["status"] == "busy"

    online = client.patch("/api/auth/status", headers=headers, json={"status": "online"})
    assert online.status_code == 200
    assert online.json()["status"] == "online"

    invalid = client.patch("/api/auth/status", headers=headers, json={"status": "sleeping"})
    assert invalid.status_code == 422
    assert client.patch("/api/auth/status", json={"status": "online"}).status_code == 401


def test_manual_ticket_creation(client, db, seeded):
    headers = _auth(client, "1000000")
    response = client.post(
        "/api/tickets/manual",
        headers=headers,
        json={
            "order_no": "8821",
            "phone": "13800008821",
            "request": "顾客电话咨询，要求退款",
            "reason_category": "change_of_plan",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "new"
    assert body["intent"] == "refund"
    assert body["session_id"] is None
    ticket = db.get(Ticket, body["id"])
    assert ticket.created_by == "human"
    assert ticket.intent == "refund"
    assert ticket.ticket_no == f"T-{1042 + ticket.id}"

    repeated = client.post(
        "/api/tickets/manual",
        headers=headers,
        json={
            "order_no": "8821",
            "phone": "13800008821",
            "request": "客服电话再次补充说明",
            "reason_category": "change_of_plan",
        },
    )
    assert repeated.status_code == 200, repeated.text
    supplements = (
        db.query(TicketSupplement)
        .filter(TicketSupplement.ticket_id == ticket.id)
        .all()
    )
    assert len(supplements) == 1
    assert supplements[0].source == "human"

    missing = client.post(
        "/api/tickets/manual",
        headers=headers,
        json={"order_no": "0000", "phone": "13800000000", "request": "查不到"},
    )
    assert missing.status_code == 404
