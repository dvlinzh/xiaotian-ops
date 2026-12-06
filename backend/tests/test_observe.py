"""Observe 模块接口测试：线上会话列表、详情消息流、人工标注与评分项。

全部靠往库里写数据驱动，不调模型、不联网：
ChatSession / ConversationMessage / AgentTrace 直接建，
AgentTrace.reply_meta["debug"] 的结构按 app/agent/graph.py 的 _debug_payload 仿造。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.models import (
    AgentTrace,
    ChatSession,
    ConversationMessage,
    EvalRubric,
    SessionAnnotation,
    User,
)
from app.security import hash_password

BASE_TIME = datetime(2026, 11, 1, 10, 0, 0)


# --- 通用工具 ---


def _auth(client, employee_no, password="showcase1234"):
    """登录取令牌；observe 的接口只放行 agent / supervisor。"""
    response = client.post(
        "/api/auth/login", json={"employee_no": employee_no, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _load_rubrics(client, headers):
    """拉一次评分项列表。

    默认两条（correctness / risk_handling）是在这张表为空时由 GET /rubrics 补写的，
    标注接口自己不会补，所以标注前先走这一步（与前端打开面板的顺序一致）。
    """
    response = client.get("/api/observe/rubrics", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["rubrics"]


def _make_session(db, session_id, *, minutes=0, handling_mode="ai", **kwargs):
    """建一个线上会话；last_message_at 决定列表里的排序。"""
    moment = BASE_TIME + timedelta(minutes=minutes)
    session = ChatSession(
        session_id=session_id,
        state={"mode": "ai"},
        conversation_no=kwargs.pop("conversation_no", f"C-{session_id}"),
        handling_mode=handling_mode,
        intent=kwargs.pop("intent", "order_query"),
        request_summary=kwargs.pop("request_summary", "顾客咨询订单状态"),
        created_at=moment,
        last_message_at=moment,
        **kwargs,
    )
    db.add(session)
    db.flush()
    return session


def _add_message(db, session_id, role, content, *, minutes=0, actor_id=None):
    message = ConversationMessage(
        session_id=session_id,
        role=role,
        content=content,
        actor_id=actor_id,
        created_at=BASE_TIME + timedelta(minutes=minutes),
    )
    db.add(message)
    db.flush()
    return message


def _debug_payload(
    user_message_id,
    reply_message_id,
    *,
    tool="get_order",
    args=None,
    summary=None,
):
    """仿 run_chat 写进 reply_meta["debug"] 的轨迹结构。"""
    args = dict(args or {"order_no": "8821"})
    summary = dict(summary or {"order_no": "8821", "status": "待出行"})
    return {
        "session_id": "S-observe",
        "message": "帮我查订单 8821",
        "message_id": user_message_id,
        "reply_message_id": reply_message_id,
        "reply": "订单 8821 当前状态是待出行。",
        "route": "slow",
        "handling_mode": "ai",
        "handoff": False,
        "nodes": [
            {"name": "safety", "ms": 12.5, "keys": ["route"]},
            {"name": "route", "ms": 30.0, "keys": ["route"]},
            {"name": "think", "ms": 8.0, "keys": ["think_decision"]},
            {"name": "act", "ms": 5.0, "keys": ["tool_result"]},
            {"name": "respond", "ms": 20.0, "keys": ["reply"]},
        ],
        "model_calls": [
            {
                "node_id": "safety",
                "ms": 10.0,
                "messages": [
                    {"role": "system", "content": "你是客服助手。"},
                    {"role": "user", "content": "帮我查订单 8821"},
                ],
                "raw": '{"category": "pass"}',
                "error": None,
            }
        ],
        "usages": [
            {
                "node_id": "safety",
                "prompt_tokens": 120,
                "completion_tokens": 8,
                "total_tokens": 128,
            }
        ],
        "snapshots": {
            "safety_action": "pass",
            "route": "slow",
            "think_decision": "reply",
            "reply_mode": "reply",
            "turn_run": {
                "understanding": {"intent": "order_query"},
                "plan": {"steps": [tool], "current": 1, "done": [tool]},
                "observations": [
                    {
                        "step": 1,
                        "tool": tool,
                        "args_summary": dict(args),
                        "ok": True,
                        "anomaly": None,
                        "facts": ["order.status"],
                        "summary": summary,
                    }
                ],
                "attempts": 1,
                "ready_to_reply": True,
            },
        },
        "tasks": [],
        "facts": [],
        "events": [
            {
                "id": 1,
                "type": "route_decision",
                "summary": "路由到订单查询",
                "payload": {"route": "slow"},
                "created_at": "2026-11-01T10:00:01",
            },
            {
                "id": 2,
                "type": "tool_call",
                "summary": f"调用工具 {tool}",
                "payload": {"tool": tool, "args": args, "act_count": 1},
                "created_at": "2026-11-01T10:00:02",
            },
            {
                "id": 3,
                "type": "tool_result",
                "summary": f"{tool}：成功",
                "payload": {
                    "tool": tool,
                    "ok": True,
                    "error": None,
                    "anomaly": None,
                    "facts": ["order.status"],
                    "step": 1,
                },
                "created_at": "2026-11-01T10:00:03",
            },
        ],
        "created_at": "2026-11-01T10:00:04",
    }


def _add_trace(db, session_id, *, user_message_id, reply_message_id, minutes=1):
    trace = AgentTrace(
        session_id=session_id,
        message_id=reply_message_id,
        reply="订单 8821 当前状态是待出行。",
        reply_mode="reply",
        reply_meta={
            "debug": _debug_payload(user_message_id, reply_message_id),
        },
        model="deepseek-chat",
        prompt_version="v1.0",
        created_at=BASE_TIME + timedelta(minutes=minutes),
    )
    db.add(trace)
    db.flush()
    return trace


def _seed_turn(db, session_id, *, minutes=0, handling_mode="ai", agent_id=None):
    """建一轮完整会话：顾客消息 → bot 回复 → 客服回复，并挂一条带工具调用的 trace。"""
    _make_session(db, session_id, minutes=minutes, handling_mode=handling_mode)
    user_message = _add_message(
        db, session_id, "user", "帮我查订单 8821", minutes=minutes
    )
    bot_message = _add_message(
        db, session_id, "bot", "订单 8821 当前状态是待出行。", minutes=minutes + 1
    )
    agent_message = _add_message(
        db,
        session_id,
        "agent",
        "已为您核实，订单可以正常出行。",
        minutes=minutes + 2,
        actor_id=agent_id,
    )
    trace = _add_trace(
        db,
        session_id,
        user_message_id=user_message.id,
        reply_message_id=bot_message.id,
        minutes=minutes + 1,
    )
    db.commit()
    return {
        "session_id": session_id,
        "user": user_message,
        "bot": bot_message,
        "agent": agent_message,
        "trace": trace,
    }


@pytest.fixture()
def agent_headers(client, seeded):
    """观察与标注令牌；评分项和人工标注只放行主管。"""
    return _auth(client, "1000001")


# --- 会话列表 ---


def test_sessions_list_counts_and_status_filters(client, db, seeded, agent_headers):
    """列表给出全量计数；pending / annotated / failed 三个筛选各自正确。"""
    _seed_turn(db, "S-observe-pending", minutes=0)
    _seed_turn(db, "S-observe-pass", minutes=1)
    _seed_turn(db, "S-observe-fail", minutes=2)
    rubrics = _load_rubrics(client, agent_headers)
    assert {rubric["key"] for rubric in rubrics} == {"correctness", "risk_handling"}

    for session_id, score in (
        ("S-observe-pass", "pass"),
        ("S-observe-fail", "fail"),
    ):
        response = client.post(
            f"/api/observe/sessions/{session_id}/annotations",
            headers=agent_headers,
            json={"scores": {"correctness": score}},
        )
        assert response.status_code == 200, response.text

    listing = client.get("/api/observe/sessions", headers=agent_headers)
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert len(body["sessions"]) == 3, "三个会话都应出现在列表里"
    assert body["counts"] == {"pending": 1, "annotated": 2, "failed": 1}, (
        f"计数应统计全量标注情况，实际 {body['counts']}"
    )

    # status 传空串等于不过滤
    everything = client.get(
        "/api/observe/sessions?status=", headers=agent_headers
    )
    assert everything.status_code == 200, everything.text
    assert len(everything.json()["sessions"]) == 3

    pending = client.get(
        "/api/observe/sessions?status=pending", headers=agent_headers
    )
    assert pending.status_code == 200, pending.text
    assert [row["session_id"] for row in pending.json()["sessions"]] == [
        "S-observe-pending"
    ], "pending 只应包含没有标注的会话"

    annotated = client.get(
        "/api/observe/sessions?status=annotated", headers=agent_headers
    )
    assert annotated.status_code == 200, annotated.text
    assert {row["session_id"] for row in annotated.json()["sessions"]} == {
        "S-observe-pass",
        "S-observe-fail",
    }, "annotated 应包含全部已标注会话（含不通过的）"

    failed = client.get(
        "/api/observe/sessions?status=failed", headers=agent_headers
    )
    assert failed.status_code == 200, failed.text
    assert [row["session_id"] for row in failed.json()["sessions"]] == [
        "S-observe-fail"
    ], "failed 只应包含标注为 correctness=fail 的会话"

    # 计数是全量统计，不随 status / limit 变化
    limited = client.get(
        "/api/observe/sessions?status=pending&limit=1", headers=agent_headers
    )
    assert limited.status_code == 200, limited.text
    assert len(limited.json()["sessions"]) == 1
    assert limited.json()["counts"] == {"pending": 1, "annotated": 2, "failed": 1}, (
        "counts 不应受 status / limit 影响"
    )

    # limit 生效时按最后一条消息时间倒序取最新
    newest = client.get("/api/observe/sessions?limit=1", headers=agent_headers)
    assert newest.status_code == 200, newest.text
    assert newest.json()["sessions"][0]["session_id"] == "S-observe-fail"


def test_sessions_list_filters_waiting_human(client, db, seeded, agent_headers):
    """waiting_human 筛选按会话的处理模式取。"""
    _seed_turn(db, "S-observe-waiting", minutes=0, handling_mode="waiting_human")
    _seed_turn(db, "S-observe-normal", minutes=1, handling_mode="ai")

    response = client.get(
        "/api/observe/sessions?status=waiting_human", headers=agent_headers
    )
    assert response.status_code == 200, response.text
    assert [row["session_id"] for row in response.json()["sessions"]] == [
        "S-observe-waiting"
    ], "waiting_human 只应包含转人工等待中的会话"


def test_sessions_list_rejects_invalid_status(client, seeded, agent_headers):
    """非法 status 直接 422。"""
    response = client.get("/api/observe/sessions?status=whatever", headers=agent_headers)
    assert response.status_code == 422, response.text
    assert "status 取值无效" in response.json()["detail"], (
        f"报错文案应说明 status 取值非法，实际 {response.json()['detail']}"
    )


# --- 会话详情 ---


def test_session_detail_returns_message_stream_with_tool_rows(
    client, db, seeded, agent_headers
):
    """详情把工具调用混进消息流，工具行排在它产出的那条 bot 消息前面。"""
    turn = _seed_turn(db, "S-observe-detail", minutes=0, agent_id=seeded.agent.id)

    response = client.get("/api/observe/sessions/S-observe-detail", headers=agent_headers)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["session"]["session_id"] == "S-observe-detail"
    assert body["session"]["turn_count"] == 1
    assert body["session"]["has_human_reply"] is True
    assert body["session"]["tool_used"] == ["get_order"]

    messages = body["messages"]
    assert [item["role"] for item in messages] == ["user", "tool", "bot", "agent"], (
        f"工具行应插在 bot 消息之前，实际角色顺序 {[item['role'] for item in messages]}"
    )

    tool_row = messages[1]
    assert tool_row["label"] == "工具"
    assert tool_row["tool_name"] == "get_order"
    assert tool_row["tool_args"] == {"order_no": "8821"}
    assert "订单号 8821" in tool_row["content"], (
        f"工具行内容应带上工具结果摘要，实际 {tool_row['content']}"
    )
    assert tool_row["trace_id"] == turn["trace"].id

    bot_row = messages[2]
    assert bot_row["content"] == "订单 8821 当前状态是待出行。"
    assert bot_row["trace_id"] == turn["trace"].id, "bot 消息应挂在产生它的 trace 上"

    agent_row = messages[3]
    assert agent_row["role"] == "agent"
    assert agent_row["label"] == "客服 小周", "客服行应带上客服姓名"

    assert [item["seq"] for item in messages] == ["m1", "m2", "m3", "m4"]
    assert len(body["traces"]) == 1
    assert body["traces"][0]["tool_used"] == ["get_order"]
    assert body["annotations"] == []


def test_session_detail_unknown_session_returns_404(client, seeded, agent_headers):
    """会话不存在 → 404。"""
    response = client.get("/api/observe/sessions/S-not-exist", headers=agent_headers)
    assert response.status_code == 404, response.text


# --- 人工标注 ---


def test_annotation_marks_session_annotated_then_failed(
    client, db, seeded, agent_headers
):
    """标注写入后列表变成 annotated；再标一次 correctness=fail 就进 failed 筛选。"""
    _seed_turn(db, "S-observe-annotate", minutes=0)
    _load_rubrics(client, agent_headers)

    created = client.post(
        "/api/observe/sessions/S-observe-annotate/annotations",
        headers=agent_headers,
        json={
            "scores": {"correctness": "pass"},
            "note": "回复与订单一致",
            "reference": "订单 8821 待出行",
        },
    )
    assert created.status_code == 200, created.text
    annotation = created.json()["annotation"]
    assert annotation["scores"] == {"correctness": "pass"}
    assert annotation["note"] == "回复与订单一致"
    assert annotation["reference"] == "订单 8821 待出行"
    assert annotation["annotator_name"] == seeded.supervisor.name

    listing = client.get("/api/observe/sessions", headers=agent_headers)
    assert listing.status_code == 200, listing.text
    row = listing.json()["sessions"][0]
    assert row["session_id"] == "S-observe-annotate"
    assert row["annotated"] is True, "标过就该算已标注"
    assert row["scores"] == {"correctness": "pass"}
    assert listing.json()["counts"] == {"pending": 0, "annotated": 1, "failed": 0}

    pending = client.get(
        "/api/observe/sessions?status=pending", headers=agent_headers
    )
    assert pending.json()["sessions"] == [], "已标注的会话不应再出现在 pending"

    # 再标一次不通过：进 failed 筛选
    second = client.post(
        "/api/observe/sessions/S-observe-annotate/annotations",
        headers=agent_headers,
        json={"scores": {"correctness": "fail"}, "note": "金额说错了"},
    )
    assert second.status_code == 200, second.text

    listing = client.get("/api/observe/sessions", headers=agent_headers)
    assert listing.json()["counts"] == {"pending": 0, "annotated": 1, "failed": 1}, (
        f"重新标注不通过后 failed 计数应为 1，实际 {listing.json()['counts']}"
    )
    failed = client.get(
        "/api/observe/sessions?status=failed", headers=agent_headers
    )
    assert [row["session_id"] for row in failed.json()["sessions"]] == [
        "S-observe-annotate"
    ], "标注 correctness=fail 的会话应出现在 failed 筛选里"

    detail = client.get(
        "/api/observe/sessions/S-observe-annotate", headers=agent_headers
    )
    assert detail.status_code == 200, detail.text
    annotations = detail.json()["annotations"]
    assert len(annotations) == 2, "两次标注都要留痕"
    assert annotations[0]["scores"] == {"correctness": "fail"}, "最新的标注排在前面"


def test_annotation_rejects_unknown_rubric_and_invalid_value(
    client, db, seeded, agent_headers
):
    """评分项不存在、或取值不在选项范围里 → 422，且不写库。"""
    _seed_turn(db, "S-observe-bad-annotation", minutes=0)
    _load_rubrics(client, agent_headers)

    unknown = client.post(
        "/api/observe/sessions/S-observe-bad-annotation/annotations",
        headers=agent_headers,
        json={"scores": {"not_exist": "pass"}},
    )
    assert unknown.status_code == 422, unknown.text
    assert "not_exist" in unknown.json()["detail"], (
        f"报错应指出不存在的评分项，实际 {unknown.json()['detail']}"
    )

    bad_value = client.post(
        "/api/observe/sessions/S-observe-bad-annotation/annotations",
        headers=agent_headers,
        json={"scores": {"correctness": "maybe"}},
    )
    assert bad_value.status_code == 422, bad_value.text
    assert "不在可选范围" in bad_value.json()["detail"], (
        f"报错应指出取值非法，实际 {bad_value.json()['detail']}"
    )

    assert db.query(SessionAnnotation).count() == 0, "校验失败不应写进库"


def test_annotation_allows_empty_scores(client, db, seeded, agent_headers):
    """scores 允许为空：先记一条批注，后面再补细项。"""
    _seed_turn(db, "S-observe-empty-annotation", minutes=0)
    _load_rubrics(client, agent_headers)

    response = client.post(
        "/api/observe/sessions/S-observe-empty-annotation/annotations",
        headers=agent_headers,
        json={"scores": {}, "note": "先记一句，回头补细项"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["annotation"]["scores"] == {}

    listing = client.get("/api/observe/sessions", headers=agent_headers)
    row = listing.json()["sessions"][0]
    assert row["annotated"] is True, "空 scores 的标注也算一次标注"


def test_annotation_on_unknown_session_returns_404(client, seeded, agent_headers):
    """给不存在的会话写标注 → 404。"""
    response = client.post(
        "/api/observe/sessions/S-not-exist/annotations",
        headers=agent_headers,
        json={"scores": {}},
    )
    assert response.status_code == 404, response.text


def test_annotation_works_without_loading_rubrics_first(client, db, seeded, agent_headers):
    """新库上第一次标注就该能成功：评分项没建过由接口自己补默认值。"""
    _seed_turn(db, "S-observe-fresh", minutes=0)

    response = client.post(
        "/api/observe/sessions/S-observe-fresh/annotations",
        headers=agent_headers,
        json={"scores": {"correctness": "pass"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["annotation"]["scores"] == {"correctness": "pass"}
    assert db.query(EvalRubric).count() == 2, "默认两条评分项应被补上"


def test_failed_filter_follows_rubric_option_tone(client, db, seeded, agent_headers):
    """「有问题」按评分项选项的语气判定，改了失败档取值也认。"""
    _seed_turn(db, "S-observe-tone", minutes=0)
    _load_rubrics(client, agent_headers)

    # 把正确性评分项的失败档取值改掉，只留 tone 标记
    patched = client.patch(
        "/api/observe/rubrics/correctness",
        headers=agent_headers,
        json={
            "options": [
                {"value": "pass", "label_zh": "通过", "tone": "ok"},
                {"value": "not_ok", "label_zh": "不通过", "tone": "bad"},
            ]
        },
    )
    assert patched.status_code == 200, patched.text

    created = client.post(
        "/api/observe/sessions/S-observe-tone/annotations",
        headers=agent_headers,
        json={"scores": {"correctness": "not_ok"}},
    )
    assert created.status_code == 200, created.text

    listing = client.get("/api/observe/sessions", headers=agent_headers)
    assert listing.json()["counts"]["failed"] == 1, (
        f"失败档取值改了也应统计成有问题，实际 {listing.json()['counts']}"
    )
    failed = client.get(
        "/api/observe/sessions?status=failed", headers=agent_headers
    )
    assert [row["session_id"] for row in failed.json()["sessions"]] == [
        "S-observe-tone"
    ], "改过取值的失败档也应出现在 failed 筛选里"


# --- 评分项 ---


def test_rubrics_default_and_crud(client, db, seeded, agent_headers):
    """评分项：默认两条自动写入；可新建、改名、整份覆盖选项。"""
    listing = client.get("/api/observe/rubrics", headers=agent_headers)
    assert listing.status_code == 200, listing.text
    rubrics = listing.json()["rubrics"]
    assert [rubric["key"] for rubric in rubrics] == ["correctness", "risk_handling"], (
        f"表为空时应自动写入默认两条，实际 {[r['key'] for r in rubrics]}"
    )
    assert db.query(EvalRubric).count() == 2, "默认两条应已落库"

    created = client.post(
        "/api/observe/rubrics",
        headers=agent_headers,
        json={
            "key": "tone",
            "name_zh": "语气",
            "description": "回复语气是否得当",
            "options": [
                {"value": "good", "label_zh": "自然", "tone": "ok"},
                {"value": "bad", "label_zh": "生硬", "tone": "bad"},
            ],
            "order": 3,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["rubric"]["key"] == "tone"

    listing = client.get("/api/observe/rubrics", headers=agent_headers)
    assert "tone" in [rubric["key"] for rubric in listing.json()["rubrics"]], (
        "新建的评分项应出现在列表里"
    )

    # key 唯一：重复 → 409
    duplicated = client.post(
        "/api/observe/rubrics",
        headers=agent_headers,
        json={"key": "tone", "name_zh": "语气（重复）"},
    )
    assert duplicated.status_code == 409, duplicated.text

    # key 非法字符 → 422
    illegal = client.post(
        "/api/observe/rubrics",
        headers=agent_headers,
        json={"key": "bad key!", "name_zh": "非法"},
    )
    assert illegal.status_code == 422, illegal.text

    # PATCH 改名字
    patched = client.patch(
        "/api/observe/rubrics/tone",
        headers=agent_headers,
        json={"name_zh": "语气友好度"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["rubric"]["name_zh"] == "语气友好度"

    listing = client.get("/api/observe/rubrics", headers=agent_headers)
    tone = next(
        rubric for rubric in listing.json()["rubrics"] if rubric["key"] == "tone"
    )
    assert tone["name_zh"] == "语气友好度", "改名后列表要跟着变"

    # PATCH 的 options 是整份覆盖
    replaced = client.patch(
        "/api/observe/rubrics/tone",
        headers=agent_headers,
        json={"options": [{"value": "good", "label_zh": "自然", "tone": "ok"}]},
    )
    assert replaced.status_code == 200, replaced.text
    assert [option["value"] for option in replaced.json()["rubric"]["options"]] == [
        "good"
    ], "options 应被整份替换，而不是追加"

    # PATCH 不存在的评分项 → 404
    missing = client.patch(
        "/api/observe/rubrics/nope", headers=agent_headers, json={"name_zh": "无"}
    )
    assert missing.status_code == 404, missing.text


# --- 权限 ---


def test_observe_requires_agent_or_supervisor(client, db):
    """未登录 → 401；customer 角色 → 403。"""
    assert client.get("/api/observe/sessions").status_code == 401, (
        "未登录访问 observe 应返回 401"
    )

    customer = User(
        email="customer@test.local",
        employee_no="1000003",
        password_hash=hash_password("showcase1234"),
        name="顾客甲",
        role="customer",
        status="online",
    )
    db.add(customer)
    db.commit()
    customer_headers = _auth(client, "1000003")

    forbidden = client.get("/api/observe/sessions", headers=customer_headers)
    assert forbidden.status_code == 403, (
        f"customer 角色访问 observe 应返回 403，实际 {forbidden.status_code}"
    )
    assert (
        client.get("/api/observe/rubrics", headers=customer_headers).status_code == 403
    ), "customer 角色不应能读评分项"
    assert (
        client.post(
            "/api/observe/rubrics",
            headers=customer_headers,
            json={"key": "x", "name_zh": "x"},
        ).status_code
        == 403
    ), "customer 角色不应能新建评分项"


def test_supervisor_can_read_observe(client, db, seeded):
    """supervisor 也能看 observe。"""
    _seed_turn(db, "S-observe-supervisor", minutes=0)
    headers = _auth(client, "1000001")
    response = client.get("/api/observe/sessions", headers=headers)
    assert response.status_code == 200, response.text
    assert [row["session_id"] for row in response.json()["sessions"]] == [
        "S-observe-supervisor"
    ]
