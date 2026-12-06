"""评审队列与信号 API 测试：队列筛选与流转、手动入队、统计、规则权限。

全部写库驱动，不调模型、不联网；登录方式与 test_observe 相同。
"""

from __future__ import annotations

import pytest

from app.models import ChatSession, DiagnosisTicket, SessionReview, User
from app.security import hash_password
from app.services.signal_catalog import SIGNALS
from app.services.signals import reevaluate_session

BASE_TIME = "2026-11-01T10:00:00"


def _auth(client, employee_no, password="showcase1234"):
    response = client.post("/api/auth/login", json={"employee_no": employee_no, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _make_session(db, session_id, *, handling_mode="ai"):
    session = ChatSession(
        session_id=session_id,
        state={},
        conversation_no=f"C-{session_id}",
        handling_mode=handling_mode,
        intent="order_query",
        request_summary="顾客咨询订单状态",
    )
    db.add(session)
    db.flush()
    return session


@pytest.fixture()
def agent_headers(client, seeded):
    """队列与信号接口只放行主管，这里统一用主管令牌。"""
    return _auth(client, "1000001")


@pytest.fixture()
def supervisor_headers(client, seeded):
    return _auth(client, "1000001")


@pytest.fixture()
def queued_sessions(db, seeded):
    """两条信号命中的会话，按旧版队列的展示口径补上评审记录。"""
    from app.models import ConversationMessage

    _make_session(db, "S-queue-handoff", handling_mode="waiting_human")
    _make_session(db, "S-queue-angry")
    db.add(ConversationMessage(session_id="S-queue-angry", role="user", content="我要投诉！"))
    db.flush()
    reevaluate_session(db, "S-queue-handoff")
    reevaluate_session(db, "S-queue-angry")
    for session_id in ("S-queue-handoff", "S-queue-angry"):
        session = db.get(ChatSession, session_id)
        db.add(
            SessionReview(
                session_id=session_id,
                status="pending",
                source="signal",
                signal_keys=list(session.signal_keys or []),
            )
        )
    db.commit()
    return {"handoff": "S-queue-handoff", "angry": "S-queue-angry"}


# --- 队列列表 ---


def test_queue_lists_signal_hits_with_counts(client, db, seeded, agent_headers, queued_sessions):
    response = client.get("/api/observe/queue", headers=agent_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["counts"] == {"pending": 2, "done": 0, "dismissed": 0}
    rows = {row["session_id"]: row for row in body["queue"]}
    assert set(rows) == {"S-queue-handoff", "S-queue-angry"}
    assert rows["S-queue-handoff"]["source"] == "signal"
    assert "handoff" in rows["S-queue-handoff"]["signal_keys"]
    assert rows["S-queue-angry"]["status"] == "pending"
    assert rows["S-queue-angry"]["session"]["request_summary"] != ""


def test_queue_filters_by_status_source_signal(client, db, seeded, agent_headers, queued_sessions):
    pending = client.get("/api/observe/queue?status=pending", headers=agent_headers)
    assert {row["session_id"] for row in pending.json()["queue"]} == {
        "S-queue-handoff",
        "S-queue-angry",
    }

    by_signal = client.get("/api/observe/queue?signal=handoff", headers=agent_headers)
    assert [row["session_id"] for row in by_signal.json()["queue"]] == ["S-queue-handoff"]

    # 先忽略一条，再按状态与来源筛选
    client.patch(
        "/api/observe/queue/S-queue-angry",
        headers=agent_headers,
        json={"action": "dismiss", "dismiss_reason": "false_positive"},
    )
    dismissed = client.get("/api/observe/queue?status=dismissed", headers=agent_headers)
    assert [row["session_id"] for row in dismissed.json()["queue"]] == ["S-queue-angry"]
    still_pending = client.get("/api/observe/queue?status=pending", headers=agent_headers)
    assert [row["session_id"] for row in still_pending.json()["queue"]] == ["S-queue-handoff"]

    invalid = client.get("/api/observe/queue?status=whatever", headers=agent_headers)
    assert invalid.status_code == 422


# --- 手动入队 ---


def test_manual_enqueue_is_idempotent(client, db, seeded, agent_headers):
    _make_session(db, "S-queue-manual")
    db.commit()

    first = client.post("/api/observe/queue/S-queue-manual", headers=agent_headers)
    assert first.status_code == 200, first.text
    assert first.json()["created"] is True
    assert first.json()["review"]["source"] == "manual"

    second = client.post("/api/observe/queue/S-queue-manual", headers=agent_headers)
    assert second.status_code == 200
    assert second.json()["created"] is False, "已在队列的会话不应重复创建"
    assert db.query(SessionReview).count() == 1


def test_manual_enqueue_rejects_unknown_and_eval_sessions(client, db, seeded, agent_headers):
    missing = client.post("/api/observe/queue/S-not-exist", headers=agent_headers)
    assert missing.status_code == 404

    _make_session(db, "EVAL-observe-1")
    db.commit()
    eval_response = client.post("/api/observe/queue/EVAL-observe-1", headers=agent_headers)
    assert eval_response.status_code == 422, "评测会话不应进评审队列"


# --- 状态流转 ---


def test_queue_patch_complete_dismiss_restore(client, db, seeded, agent_headers, queued_sessions):
    # 提交评审：pending → done，记录完成人与时间
    completed = client.patch(
        "/api/observe/queue/S-queue-handoff",
        headers=agent_headers,
        json={"action": "complete"},
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["review"]["status"] == "done"
    assert completed.json()["review"]["completed_by"] == seeded.supervisor.name

    # 忽略不选原因 → 422
    no_reason = client.patch(
        "/api/observe/queue/S-queue-angry",
        headers=agent_headers,
        json={"action": "dismiss"},
    )
    assert no_reason.status_code == 422
    assert "忽略原因" in no_reason.json()["detail"]

    # 带原因忽略 → dismissed
    dismissed = client.patch(
        "/api/observe/queue/S-queue-angry",
        headers=agent_headers,
        json={"action": "dismiss", "dismiss_reason": "false_positive", "dismiss_note": "只问了一次"},
    )
    assert dismissed.status_code == 200, dismissed.text
    assert dismissed.json()["review"]["dismiss_reason"] == "false_positive"

    # 已忽略 → 恢复回待处理；再忽略要走完整流程
    restored = client.patch(
        "/api/observe/queue/S-queue-angry",
        headers=agent_headers,
        json={"action": "restore"},
    )
    assert restored.status_code == 200
    assert restored.json()["review"]["status"] == "pending"
    assert restored.json()["review"]["dismiss_reason"] == ""

    # 状态不对时流转被拒
    conflict = client.patch(
        "/api/observe/queue/S-queue-handoff",
        headers=agent_headers,
        json={"action": "complete"},
    )
    assert conflict.status_code == 409

    unknown = client.patch(
        "/api/observe/queue/S-not-exist", headers=agent_headers, json={"action": "complete"}
    )
    assert unknown.status_code == 404

    bad_action = client.patch(
        "/api/observe/queue/S-queue-angry", headers=agent_headers, json={"action": "nope"}
    )
    assert bad_action.status_code == 422


# --- 信号统计 ---


def test_signal_stats_count_hits_enqueues_and_false_positives(
    client, db, seeded, agent_headers, queued_sessions
):
    client.patch(
        "/api/observe/queue/S-queue-angry",
        headers=agent_headers,
        json={"action": "dismiss", "dismiss_reason": "false_positive"},
    )
    response = client.get("/api/observe/signals/stats", headers=agent_headers)
    assert response.status_code == 200, response.text
    stats = {row["key"]: row for row in response.json()["signals"]}
    assert [rule["key"] for rule in response.json()["signals"]] == [
        spec["key"] for spec in SIGNALS
    ]
    assert stats["handoff"]["hits"] == 1
    assert stats["handoff"]["diagnosed"] >= 1
    assert stats["handoff"]["false_positives"] == 0
    assert stats["negative_feedback"]["hits"] == 1

    # 误报口径现在是「诊断工单里被忽略」：把这条会话的诊断工单标成已忽略。
    ticket = (
        db.query(DiagnosisTicket)
        .filter(DiagnosisTicket.session_id == "S-queue-angry")
        .first()
    )
    assert ticket is not None, "信号命中应创建诊断工单"
    ticket.status = "dismissed"
    db.commit()
    stats = {
        row["key"]: row
        for row in client.get("/api/observe/signals/stats", headers=agent_headers).json()["signals"]
    }
    assert stats["negative_feedback"]["false_positives"] == 1, "诊断里忽略应计入该信号的误报数"


# --- 规则读写与权限 ---


def test_signal_rules_list_defaults(client, seeded, agent_headers):
    response = client.get("/api/observe/signals/rules", headers=agent_headers)
    assert response.status_code == 200, response.text
    rules = response.json()["rules"]
    assert [rule["key"] for rule in rules] == [
        spec["key"] for spec in SIGNALS
    ], "表为空时应按信号目录补齐默认规则"


def test_signal_rule_update_requires_supervisor(
    client, db, seeded, supervisor_headers
):
    # 先拉一次规则列表，触发默认六条落库
    client.get("/api/observe/signals/rules", headers=supervisor_headers)

    agent_headers = _auth(client, "1000000")
    agent_update = client.put(
        "/api/observe/signals/rules/repeat_question",
        headers=agent_headers,
        json={"params": {"threshold": 3}},
    )
    assert agent_update.status_code == 403, "客服不应能改信号规则"

    updated = client.put(
        "/api/observe/signals/rules/repeat_question",
        headers=supervisor_headers,
        json={"params": {"threshold": 3}, "enabled": False},
    )
    assert updated.status_code == 200, updated.text
    rule = updated.json()["rule"]
    assert rule["params"] == {"threshold": 3}
    assert rule["enabled"] is False
    assert rule["updated_by"] == "林主管"

    missing = client.put(
        "/api/observe/signals/rules/nope", headers=supervisor_headers, json={"enabled": True}
    )
    assert missing.status_code == 404


def test_backfill_endpoint_processes_remaining_sessions(
    client, db, seeded, supervisor_headers
):
    _make_session(db, "S-backfill-waiting", handling_mode="waiting_human")
    db.commit()
    response = client.post("/api/observe/signals/backfill", headers=supervisor_headers)
    assert response.status_code == 200, response.text
    assert response.json()["processed"] >= 1
    db.expire_all()
    session = db.get(ChatSession, "S-backfill-waiting")
    assert "handoff" in (session.signal_keys or [])


# --- 会话列表的信号字段与筛选 ---


def test_sessions_list_carries_signal_keys_and_filter(
    client, db, seeded, agent_headers, queued_sessions
):
    listing = client.get("/api/observe/sessions", headers=agent_headers)
    assert listing.status_code == 200, listing.text
    rows = {row["session_id"]: row for row in listing.json()["sessions"]}
    assert rows["S-queue-handoff"]["signal_keys"] == ["handoff"]
    assert rows["S-queue-angry"]["signal_keys"] == ["negative_feedback"]

    by_signal = client.get("/api/observe/sessions?signal=handoff", headers=agent_headers)
    assert [row["session_id"] for row in by_signal.json()["sessions"]] == ["S-queue-handoff"]

    no_signal = client.get("/api/observe/sessions?signal=none", headers=agent_headers)
    assert "S-queue-handoff" not in [
        row["session_id"] for row in no_signal.json()["sessions"]
    ]


# --- 权限 ---


def test_queue_and_signals_require_roles(client, db, queued_sessions):
    assert client.get("/api/observe/queue").status_code == 401

    customer = User(
        email="customer2@test.local",
        employee_no="1000005",
        password_hash=hash_password("showcase1234"),
        name="顾客乙",
        role="customer",
        status="online",
    )
    db.add(customer)
    db.commit()
    customer_headers = _auth(client, "1000005")

    assert client.get("/api/observe/queue", headers=customer_headers).status_code == 403
    assert client.get("/api/observe/signals/stats", headers=customer_headers).status_code == 403
    assert (
        client.get("/api/observe/signals/rules", headers=customer_headers).status_code == 403
    )
    assert (
        client.post(
            "/api/observe/queue/S-queue-handoff", headers=customer_headers
        ).status_code
        == 403
    )
