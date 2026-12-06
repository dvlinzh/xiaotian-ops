"""评测会话隔离：EVAL- 前缀的会话与工单不进工作台、计数、派单、规则扫描与 Observe。

评测会话靠 EVAL- 前缀识别（全仓库定义在 app/services/tickets.py），
不靠 handling_mode=closed —— 评测跑完会把会话置 closed，但 counts 仍按状态统计，
所以这几个函数必须显式排除前缀。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.api.conversations import list_agents
from app.api.observe import _message_stats, _session_rows
from app.models import ChatSession, ConversationMessage, User
from app.security import hash_password
from app.services import conversations as svc
from app.services.conversation_rules import sweep
from app.services.rules import quote_refund
from app.services.tickets import (
    _open_count,
    assign_unassigned_tickets,
    create_ticket,
    list_tickets,
)

EVAL_SESSION = "EVAL-abc123def0"
EVAL_SESSION_2 = "EVAL-abc123def1"
NORMAL_SESSION = "S-normal-1"


def _auth(client, employee_no, password="showcase1234"):
    response = client.post(
        "/api/auth/login", json={"employee_no": employee_no, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _make_session(
    db,
    session_id,
    *,
    mode="ai",
    owner_id=None,
    state=None,
    minutes=0,
    assigned_at=None,
    **kwargs,
):
    moment = datetime.utcnow() - timedelta(minutes=minutes)
    session = ChatSession(
        session_id=session_id,
        state=state or {},
        handling_mode=mode,
        owner_id=owner_id,
        last_message_at=moment,
        created_at=moment,
        assigned_at=assigned_at,
        **kwargs,
    )
    db.add(session)
    db.flush()
    return session


def _make_ticket(db, seeded, *, session_id, order=None, rule=None):
    order = order or seeded.order_full
    rule = rule or seeded.zoo_rule
    return create_ticket(
        db,
        order,
        rule,
        quote_refund(order, rule),
        "想退票",
        "退款申请",
        "change_of_plan",
        session_id=session_id,
        summary="顾客申请退款",
        intent="refund",
    )


def _elsewhere_agent(db, seeded, *, assigned_at):
    other = User(
        email="agent2@test.local",
        password_hash=hash_password("showcase1234"),
        name="小陈",
        role="agent",
        status="online",
    )
    db.add(other)
    db.flush()
    return other


# --- 工单侧：列表 / 客服负载 / 自动分配 ---


def test_ticket_list_hides_eval_tickets(db, seeded):
    seeded.agent.status = "busy"  # 先不自动分配，保持三张工单可比较
    db.flush()
    _make_session(db, EVAL_SESSION)
    _make_session(db, NORMAL_SESSION)
    eval_ticket = _make_ticket(db, seeded, session_id=EVAL_SESSION)
    normal_ticket = _make_ticket(
        db, seeded, session_id=NORMAL_SESSION, order=seeded.order_fee
    )
    # 人工建单的 session_id 为空，不能被「排除 EVAL-」误伤（SQL NULL 不算 EVAL-）。
    manual_ticket = _make_ticket(
        db, seeded, session_id=None, order=seeded.order_past
    )
    db.commit()

    listed = {ticket.id for ticket in list_tickets(db)}
    assert eval_ticket.id not in listed
    assert normal_ticket.id in listed
    assert manual_ticket.id in listed
    # status 过滤同样生效
    assert {t.id for t in list_tickets(db, status="new")} == {normal_ticket.id, manual_ticket.id}


def test_agent_open_count_excludes_eval_tickets(db, seeded):
    _make_session(db, EVAL_SESSION, owner_id=seeded.agent.id)
    _make_session(db, NORMAL_SESSION, owner_id=seeded.agent.id)
    eval_ticket = _make_ticket(db, seeded, session_id=EVAL_SESSION)
    normal_ticket = _make_ticket(
        db, seeded, session_id=NORMAL_SESSION, order=seeded.order_fee
    )
    db.commit()

    assert eval_ticket.assignee_id == seeded.agent.id
    assert normal_ticket.assignee_id == seeded.agent.id
    assert _open_count(db, seeded.agent.id) == 1


def test_assign_unassigned_tickets_skips_eval_tickets(db, seeded):
    seeded.agent.status = "busy"
    db.flush()
    _make_session(db, EVAL_SESSION)
    _make_session(db, NORMAL_SESSION)
    eval_ticket = _make_ticket(db, seeded, session_id=EVAL_SESSION)
    normal_ticket = _make_ticket(
        db, seeded, session_id=NORMAL_SESSION, order=seeded.order_fee
    )
    db.commit()
    assert eval_ticket.assignee_id is None
    assert normal_ticket.assignee_id is None

    seeded.agent.status = "online"
    db.flush()
    assert assign_unassigned_tickets(db) == 1
    db.commit()
    assert normal_ticket.assignee_id == seeded.agent.id
    assert eval_ticket.assignee_id is None


# --- 会话侧：工作台列表 / 派单负载 / 概览计数 ---


def test_conversation_list_hides_eval_sessions(db, seeded):
    _make_session(db, EVAL_SESSION, owner_id=seeded.agent.id)
    _make_session(db, NORMAL_SESSION, owner_id=seeded.agent.id)
    db.commit()

    items = svc.list_conversations(db, seeded.agent, scope="mine")
    assert {item["session_id"] for item in items} == {NORMAL_SESSION}


def test_pick_conversation_agent_ignores_eval_session_load(db, seeded):
    other = _elsewhere_agent(db, seeded, assigned_at=datetime.utcnow())
    # 小周名下 2 个开着的评测会话（assigned_at 很近）；小陈名下 1 个普通会话。
    # 只按普通会话算负载：0 < 1 → 选小周；若把评测会话算进去会选小陈。
    _make_session(db, EVAL_SESSION, owner_id=seeded.agent.id, assigned_at=datetime.utcnow())
    _make_session(db, EVAL_SESSION_2, owner_id=seeded.agent.id, assigned_at=datetime.utcnow())
    _make_session(db, NORMAL_SESSION, owner_id=other.id, assigned_at=datetime.utcnow())
    db.commit()

    assert svc.pick_conversation_agent(db).id == seeded.agent.id


def test_summary_counts_exclude_eval_sessions(db, seeded):
    now = datetime.utcnow()
    # closed 的评测会话仍会被 counts 按 handling_mode 统计，必须显式排除。
    _make_session(db, EVAL_SESSION, mode="closed", closed_at=now, minutes=0)
    _make_session(db, EVAL_SESSION_2, mode="ai")
    _make_session(db, NORMAL_SESSION, mode="closed", closed_at=now, minutes=0)
    _make_session(db, "S-normal-2", mode="ai")
    db.commit()

    data = svc.summary(db)
    assert data["ai"] == 1
    assert data["closed"] == 1
    assert data["today_closed"] == 1


# --- 规则扫描 ---


def test_rule_sweep_skips_eval_sessions(db, seeded):
    now = datetime.utcnow()
    stale = now - timedelta(hours=3)
    eval_session = _make_session(
        db,
        EVAL_SESSION,
        mode="silent",
        state={"silent_at": stale.isoformat()},
        minutes=180,
    )
    normal_session = _make_session(
        db,
        NORMAL_SESSION,
        mode="silent",
        state={"silent_at": stale.isoformat()},
        minutes=180,
    )
    # R5 按「最后一条外发消息」计时：给两个会话都补一条 3 小时前的 bot 消息。
    # created_at 直接取 last_message_at，避免两次 utcnow() 的微秒差被当成顾客后发过言。
    for session in (eval_session, normal_session):
        db.add(
            ConversationMessage(
                session_id=session.session_id,
                role="bot",
                content="还在吗",
                created_at=session.last_message_at,
            )
        )
    db.commit()

    result = sweep(db)
    db.commit()
    assert result["scanned"] == 1  # 只扫到普通会话
    assert eval_session.handling_mode == "silent"
    assert normal_session.handling_mode == "closed"
    # 即便调用方显式传入评测会话 id，也不处理。
    assert sweep(db, session_ids=[EVAL_SESSION])["scanned"] == 0


# --- Observe ---


def test_observe_rows_and_message_stats_hide_eval_sessions(db, seeded):
    _make_session(db, EVAL_SESSION)
    _make_session(db, NORMAL_SESSION)
    db.add(ConversationMessage(session_id=EVAL_SESSION, role="user", content="评测消息"))
    db.add(ConversationMessage(session_id=NORMAL_SESSION, role="user", content="你好"))
    db.commit()

    rows = _session_rows(db)
    assert {row["session_id"] for row in rows} == {NORMAL_SESSION}
    stats = _message_stats(db)
    assert EVAL_SESSION not in stats
    assert stats[NORMAL_SESSION]["user"] == 1


# --- 接口冒烟：工作台/工单/Observe 接口都不返回评测数据 ---


def test_workbench_endpoints_hide_eval_data(client, db, seeded):
    _make_session(db, EVAL_SESSION, owner_id=seeded.agent.id)
    _make_session(db, NORMAL_SESSION, owner_id=seeded.agent.id)
    eval_ticket = _make_ticket(db, seeded, session_id=EVAL_SESSION)
    normal_ticket = _make_ticket(
        db, seeded, session_id=NORMAL_SESSION, order=seeded.order_fee
    )
    db.commit()
    headers = _auth(client, "1000001")

    tickets = client.get("/api/tickets", headers=headers)
    assert tickets.status_code == 200, tickets.text
    assert {row["id"] for row in tickets.json()} == {normal_ticket.id}
    assert eval_ticket.id not in {row["id"] for row in tickets.json()}

    conversations = client.get("/api/conversations?scope=all", headers=headers)
    assert conversations.status_code == 200, conversations.text
    assert {row["session_id"] for row in conversations.json()} == {NORMAL_SESSION}

    agents = client.get("/api/agents", headers=headers)
    assert agents.status_code == 200, agents.text
    agent_row = next(row for row in agents.json() if row["id"] == seeded.agent.id)
    assert agent_row["open_conversations"] == 1

    summary = client.get("/api/conversations/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    assert summary.json()["ai"] == 1

    observe = client.get("/api/observe/sessions", headers=headers)
    assert observe.status_code == 200, observe.text
    assert {row["session_id"] for row in observe.json()["sessions"]} == {NORMAL_SESSION}
