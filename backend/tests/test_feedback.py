from __future__ import annotations

from app.models import ChatSession, User
from app.security import create_access_token, hash_password


def _headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def test_feedback_submit_and_developer_flow(client, db, seeded):
    developer = User(
        employee_no="9000001",
        email="developer@test.local",
        password_hash=hash_password("showcase1234"),
        name="开发者",
        role="developer",
        status="online",
    )
    session = ChatSession(
        session_id="S-feedback-1",
        owner_id=seeded.agent.id,
        conversation_no="C-2043",
        handling_mode="ai",
        request_summary="顾客想退市动物园成人票",
    )
    db.add_all([developer, session])
    db.commit()

    submitted = client.post(
        "/api/feedback",
        headers=_headers(seeded.agent),
        json={
            "source": "workbench",
            "category": "答非所问",
            "description": "AI 说退款已提交，但订单里没有生成退款工单。",
            "session_id": "S-feedback-1",
            "page_path": "/admin/workbench",
            "page_label": "工作台",
            "context": {
                "customer_name": "陈先生",
                "order_no": "8712",
                "messages": [
                    {"role": "user", "content": "确认退款"},
                    {"role": "bot", "content": "行，退款申请提交了。"},
                ],
            },
        },
    )
    assert submitted.status_code == 201, submitted.text
    ticket = submitted.json()["ticket"]
    assert ticket["feedback_no"].startswith("FB-")
    assert ticket["source"] == "workbench"
    assert ticket["conversation_no"] == "C-2043"
    assert ticket["context"]["message_count"] == 2
    ticket_id = ticket["id"]

    forbidden = client.get("/api/feedback/admin/tickets", headers=_headers(seeded.agent))
    assert forbidden.status_code == 403

    listed = client.get(
        "/api/feedback/admin/tickets?status=pending",
        headers=_headers(developer),
    )
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["counts"]["pending"] >= 1
    assert body["tickets"][0]["id"] == ticket_id

    inbox = client.get("/api/inbox/summary", headers=_headers(developer))
    assert inbox.status_code == 200, inbox.text
    assert inbox.json()["items"]["feedback"]["count"] >= 1

    started = client.patch(
        f"/api/feedback/admin/tickets/{ticket_id}",
        headers=_headers(developer),
        json={"action": "start"},
    )
    assert started.status_code == 200, started.text
    assert started.json()["ticket"]["status"] == "in_progress"
    assert started.json()["ticket"]["handler"]["name"] == "开发者"

    resolved = client.patch(
        f"/api/feedback/admin/tickets/{ticket_id}",
        headers=_headers(developer),
        json={"action": "resolve", "note": "已补生成退款工单并修复落单逻辑。"},
    )
    assert resolved.status_code == 200, resolved.text
    resolved_ticket = resolved.json()["ticket"]
    assert resolved_ticket["status"] == "resolved"
    assert resolved_ticket["resolution"] == "已补生成退款工单并修复落单逻辑。"
    assert [event["action"] for event in resolved_ticket["events"]] == [
        "提交",
        "开始处理",
        "标记已解决",
    ]
