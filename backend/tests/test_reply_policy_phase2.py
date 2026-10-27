from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from app.agent import reply_policy
from app.agent.context import MIN_RECENT_MESSAGES, RECENT_MESSAGES, build_context_packet
from app.agent.graph import run_chat
from app.agent.guard import validate_reply
from app.agent.llm import ModelNotConfigured
from app.agent.nodes.respond import respond_node
from app.agent.prompts import (
    FALLBACK_OPEN_REPLY,
    PERSONA_SYSTEM,
    PERSONA_VERSION,
    PROMPT_VERSION,
    compose_system,
)
from app.agent.reply_policy import (
    DETERMINISTIC_FACT,
    DETERMINISTIC_SAFETY,
    DETERMINISTIC_TASK,
    LLM_OPEN,
    LLM_TASK,
    TEMPLATE_FALLBACK,
    decide_reply_plan,
)
from app.models import AgentTrace, ConversationMessage, ConversationSummary
from app.services import tasks as task_service
from app.services.rules import quote_refund


def _raise_not_configured(*args, **kwargs):
    raise ModelNotConfigured("no key")


def _base_state(**extra):
    state = {
        "session_id": "S-resp",
        "message": "给我点建议吧",
        "history": [],
        "session_state": {},
    }
    state.update(extra)
    return state


def _auth(client, email, password="demo1234"):
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _fake_chat(respond_text: str):
    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps({"intent": "other"}, ensure_ascii=False)
        return respond_text

    return fake


# ---- 上下文包 -------------------------------------------------------------


def test_compose_system_injects_identity_only_when_asked():
    default = compose_system()
    assert "顾客本轮在问身份" not in default

    asked = compose_system(identity_question=True)
    assert "顾客本轮在问身份" in asked


def test_compose_system_renders_do_not_repeat():
    system = compose_system(
        task_spec={
            "goal": "推进售前",
            "do_not_repeat": ["订单 8821 可退 128 元"],
        }
    )

    assert "已说过" in system
    assert "128" in system


def test_context_packet_masks_phone_and_shows_agent_messages_as_history(db):
    history = [
        {"id": 1, "role": "user", "content": "我手机 13800008821"},
        {"id": 2, "role": "agent", "content": "我记下了 13800008821"},
        {"id": 3, "role": "bot", "content": "好的"},
    ]
    state = {
        "session_id": "S-ctx",
        "message": "订单 8821 呢",
        "history": history,
        "session_state": {"slots": {"phone": "13800008821"}},
    }
    packet = build_context_packet(db, state)
    messages = packet.to_model_messages("SYS")

    assert messages[0] == {"role": "system", "content": "SYS"}
    assert all(item["role"] in ("system", "user") for item in messages)
    assert any(
        "你最近说过的话" in item["content"] and "我记下了" in item["content"]
        for item in messages
    )
    assert all("13800008821" not in item["content"] for item in messages)
    assert packet.message_ids == [1, 2, 3]
    prompt = packet.context_prompt()
    assert "13800008821" not in prompt
    assert "138****8821" in prompt


def test_context_packet_carries_task_slots_pending_and_card(db):
    task = task_service.create_task(
        db,
        "S-ctx-task",
        "P2",
        status="active",
        slots={"travel": {"city": "深圳", "people": 2}},
    )
    task.pending_question = {
        "scenario": "P2",
        "slots": ["date"],
        "question": "您想哪天去？",
        "ask_count": 1,
    }
    db.flush()
    state = {
        "session_id": "S-ctx-task",
        "message": "周末",
        "history": [],
        "task_id": task.id,
        "scenario": "P2",
        "pending_question": task.pending_question,
        "session_state": {"slots": task.slots},
    }
    packet = build_context_packet(db, state)
    assert packet.tasks["current_task"]["scenario"] == "P2"
    assert packet.tasks["pending_question"]["question"] == "您想哪天去？"
    assert packet.policy["scenario_card"]["id"] == "P2"
    prompt = packet.context_prompt()
    assert "深圳" in prompt
    assert "正在等顾客回答：您想哪天去？" in prompt


def test_context_packet_lists_multiple_open_tasks(db):
    refund_task = task_service.create_task(
        db, "S-multi", "A4", status="queued", slots={"order_no": "8821"}
    )
    presale = task_service.create_task(
        db, "S-multi", "P2", status="active", slots={"travel": {"city": "深圳"}}
    )
    db.commit()
    state = {
        "session_id": "S-multi",
        "message": "深圳有什么好玩的",
        "history": [],
        "task_id": presale.id,
        "active_task_id": refund_task.id,
        "scenario": "P2",
        "session_state": {"slots": presale.slots},
    }
    packet = build_context_packet(db, state)
    ids = {item["id"] for item in packet.tasks["open_tasks"]}
    assert ids == {refund_task.id, presale.id}
    prompt = packet.context_prompt()
    assert "A4" in prompt and "P2" in prompt


def test_context_packet_contains_refund_facts(db, seeded):
    quote = quote_refund(seeded.order_full, seeded.zoo_rule)
    state = {
        "session_id": "S-ctx-refund",
        "message": "确认退款",
        "history": [],
        "order_id": seeded.order_full.id,
        "rule_id": seeded.zoo_rule.id,
        "quote": asdict(quote),
        "session_state": {
            "slots": {"order_no": "8821", "phone": "13800008821"}
        },
    }
    packet = build_context_packet(db, state)
    assert packet.facts["order_no"] == "8821"
    assert packet.facts["refundable_amount"] == 128.0
    assert packet.facts["policy_text"] == seeded.zoo_rule.policy_text
    sources = {item["source"] for item in packet.used_facts}
    assert "rules_engine.quote" in sources
    assert "13800008821" not in packet.context_prompt()


def test_long_conversation_uses_summary_and_keeps_pending(db):
    session_id = "S-long"
    for index in range(90):
        db.add(
            ConversationMessage(
                session_id=session_id,
                role="user" if index % 2 == 0 else "bot",
                content=f"消息 {index}",
            )
        )
    db.commit()
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    db.add(
        ConversationSummary(
            session_id=session_id,
            scope="session",
            content="顾客在咨询退款",
            message_id_start=rows[0].id,
            message_id_end=rows[40].id,
        )
    )
    task = task_service.create_task(
        db, session_id, "P2", status="active", slots={"travel": {"city": "深圳"}}
    )
    task.pending_question = {
        "scenario": "P2",
        "slots": ["people"],
        "question": "您大概几个人一起去？",
        "ask_count": 1,
    }
    db.commit()

    history = [{"id": row.id, "role": row.role, "content": row.content} for row in rows]
    state = {
        "session_id": session_id,
        "message": "继续",
        "history": history,
        "task_id": task.id,
        "scenario": "P2",
        "session_state": {"slots": task.slots},
    }
    packet = build_context_packet(db, state)
    assert packet.conversation["summary"] == "顾客在咨询退款"
    assert len(packet.conversation["recent_messages"]) == RECENT_MESSAGES
    assert packet.summary_range == (rows[0].id, rows[40].id)
    assert packet.tasks["pending_question"]["question"] == "您大概几个人一起去？"
    assert packet.tasks["current_task"]["slots"]["travel"]["city"] == "深圳"


def test_long_messages_use_char_budget_and_keep_pending(db):
    session_id = "S-budget"
    for index in range(10):
        db.add(
            ConversationMessage(
                session_id=session_id,
                role="user" if index % 2 == 0 else "bot",
                content="很长的消息" * 1500,
            )
        )
    db.commit()
    rows = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id.asc())
        .all()
    )
    task = task_service.create_task(
        db, session_id, "P2", status="active", slots={"travel": {"city": "深圳"}}
    )
    task.pending_question = {
        "scenario": "P2",
        "slots": ["people"],
        "question": "您大概几个人一起去？",
        "ask_count": 1,
    }
    db.commit()

    history = [{"id": row.id, "role": row.role, "content": row.content} for row in rows]
    state = {
        "session_id": session_id,
        "message": "继续",
        "history": history,
        "task_id": task.id,
        "scenario": "P2",
        "session_state": {"slots": task.slots},
    }
    packet = build_context_packet(db, state)
    assert len(packet.conversation["recent_messages"]) <= MIN_RECENT_MESSAGES
    assert "因长度省略" in packet.conversation["summary"]
    assert packet.tasks["pending_question"]["question"] == "您大概几个人一起去？"
    assert packet.tasks["current_task"]["slots"]["travel"]["city"] == "深圳"


def test_masked_phone_from_model_history_is_not_stored(db):
    from app.agent.nodes.understand import understand_message

    state = {
        "session_id": "S-mask",
        "message": "订单 8821",
        "history": [],
        "session_state": {"slots": {"phone": "13800008821"}},
    }

    def fake(db, messages, temperature=0, response_format=None):
        return json.dumps(
            {"intent": "refund", "phone": "138****8821"}, ensure_ascii=False
        )

    result = understand_message(db, state, complete=fake)
    assert result["phone"] == "13800008821"


# ---- 回复层级与人设 -------------------------------------------------------


def test_reply_policy_modes():
    assert decide_reply_plan({"blocked": True, "reply": "x"}).mode == DETERMINISTIC_SAFETY
    assert (
        decide_reply_plan({"message": "你是真人吗", "reply": "x"}).mode
        == DETERMINISTIC_SAFETY
    )
    # 回退路径：显式关闭 v2 时保留旧确定性行为。
    assert (
        decide_reply_plan({"quote": {"a": 1}, "reply": "x"}, v2_enabled=False).mode
        == DETERMINISTIC_FACT
    )
    assert (
        decide_reply_plan({"ticket_id": 3, "reply": "x"}, v2_enabled=False).mode
        == DETERMINISTIC_FACT
    )
    assert (
        decide_reply_plan({"reply": "x", "task_id": 1}, v2_enabled=False).mode
        == DETERMINISTIC_TASK
    )
    # 默认模型优先：事实轮次也走模型。
    assert decide_reply_plan({"quote": {"a": 1}, "reply": "x"}).mode == LLM_OPEN
    assert (
        decide_reply_plan({"quote": {"a": 1}, "task_id": 1, "reply": "x"}).mode
        == LLM_TASK
    )
    assert decide_reply_plan({"reply": "x", "task_id": 1}).mode == LLM_TASK
    assert decide_reply_plan({"task_id": 1}).mode == LLM_TASK
    assert decide_reply_plan({}).mode == LLM_OPEN
    assert decide_reply_plan({}, model_available=False).mode == TEMPLATE_FALLBACK


def test_persona_prompt_is_versioned_and_constrained():
    assert PERSONA_VERSION
    assert PROMPT_VERSION
    for phrase in (
        "这类承诺",
        "内部称谓",
        "不编造订单号",
        "不重复问已知信息",
        "不主动说明自己",
    ):
        assert phrase in PERSONA_SYSTEM
    system = compose_system(
        scenario_card={
            "id": "P2",
            "name": "售前",
            "status": "implemented",
            "required_slots": ["city", "people"],
        },
        facts={"refundable_amount": 128.0},
        constraints={"max_questions": 2},
    )
    assert "128.0" in system
    assert "必填槽位：city、people" in system
    assert "一次最多问 2 个问题" in system


# ---- 输出守卫 -------------------------------------------------------------


def test_guard_accepts_fact_reply_and_blocks_violations():
    facts = {"order_no": "8821", "refundable_amount": 128.0}
    assert validate_reply("查到订单 8821，可退 128 元。", facts).ok

    fabricated = validate_reply("查到订单 8821，可退 99 元。", facts)
    assert not fabricated.ok
    assert any(reason.startswith("fabricated_amount") for reason in fabricated.reasons)

    assert not validate_reply("我保证退款，肯定可以", facts).ok
    assert not validate_reply("这边帮您转人工处理", facts).ok
    assert not validate_reply("我是真人，我的工号 1234", facts).ok
    too_long = validate_reply("好的" * 100, facts, max_chars=50)
    assert too_long.ok
    assert any(reason.startswith("too_long") for reason in too_long.soft)

    sensitive = validate_reply("示例涉黄词一", facts)
    assert not sensitive.ok
    assert any(reason.startswith("sensitive") for reason in sensitive.reasons)


# ---- respond 降级与守卫重试 ----------------------------------------------


def test_respond_model_not_configured_uses_template(db):
    result = respond_node(_base_state(), db, complete=_raise_not_configured)
    assert result["route"] == "template"
    assert result["reply_mode"] == TEMPLATE_FALLBACK
    assert result["reply"]
    assert result["reply_meta"]["validation"]["ok"] is False


def test_respond_empty_model_output_retries_then_falls_back(db):
    calls: list[int] = []

    def empty(db, messages, temperature=0.5):
        calls.append(1)
        return "   "

    result = respond_node(_base_state(), db, complete=empty)
    assert len(calls) == 2
    assert result["route"] == "template"
    assert result["reply"]
    assert result["reply_meta"]["validation"]["attempts"] == 2


def test_respond_guard_retries_once_then_accepts(db):
    calls: list[int] = []

    def fake(db, messages, temperature=0.5):
        calls.append(1)
        return "可以退 99 元" if len(calls) == 1 else "您先说说具体情况，我帮您看看～"

    result = respond_node(_base_state(), db, complete=fake)
    assert len(calls) == 2
    assert result["route"] == "llm"
    assert result["reply"].startswith("您先说说")
    assert result["reply_meta"]["validation"]["attempts"] == 2


def test_respond_guard_failure_falls_back_to_minimal_fact(db, monkeypatch):
    monkeypatch.setattr(reply_policy.settings, "reply_policy_v2", True)
    draft = "您大概几个人一起去？"
    state = _base_state(session_id="S-draft", reply=draft, task_id=1)

    def bad(db, messages, temperature=0.5):
        return "我保证退款"

    result = respond_node(state, db, complete=bad)
    assert result["route"] == "template"
    assert result["reply"] != draft
    assert result["reply"] == FALLBACK_OPEN_REPLY
    assert result["reply_mode"] == TEMPLATE_FALLBACK
    assert result["reply_meta"]["validation"]["ok"] is False
    assert result["reply_meta"]["validation"]["fallback"] is True


def test_respond_model_failure_reuses_pending_question(db):
    task = task_service.create_task(db, "S-pending", "P2", status="active", slots={})
    task.pending_question = {
        "scenario": "P2",
        "slots": ["people"],
        "question": "您大概几个人一起去？",
        "ask_count": 1,
    }
    db.commit()
    state = _base_state(
        session_id="S-pending",
        task_id=task.id,
        scenario="P2",
        pending_question=task.pending_question,
    )
    result = respond_node(state, db, complete=_raise_not_configured)
    assert result["reply"] == "您大概几个人一起去？"
    assert result["route"] == "template"


# ---- v2 开关与 trace ------------------------------------------------------


def test_v2_rephrases_task_reply(db, seeded, monkeypatch):
    monkeypatch.setattr(reply_policy.settings, "reply_policy_v2", True)
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        _fake_chat("您几位一起去呀？我帮您找合适的项目～"),
    )
    result = run_chat(db, None, "深圳有什么好玩的")
    assert result["reply"] == "您几位一起去呀？我帮您找合适的项目～"
    assert result["reply_mode"] == "llm_task"


def test_v2_guard_failure_falls_back_to_deterministic_task_reply(db, seeded, monkeypatch):
    monkeypatch.setattr(reply_policy.settings, "reply_policy_v2", True)
    monkeypatch.setattr("app.agent.graph.chat_completion", _fake_chat("我保证退款"))
    result = run_chat(db, None, "深圳有什么好玩的")
    assert result["reply_mode"] == TEMPLATE_FALLBACK
    assert "几个人" in result["reply"]
    assert "保证" not in result["reply"]


def test_trace_records_reply_mode_and_context_ids(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_chat("在的亲，您说～")
    )
    first = run_chat(db, None, "随便聊聊吧")
    second = run_chat(db, first["session_id"], "再聊聊吧")
    trace = (
        db.query(AgentTrace)
        .filter(AgentTrace.session_id == first["session_id"])
        .order_by(AgentTrace.id.desc())
        .first()
    )
    assert second["reply_mode"] == LLM_OPEN
    assert trace.reply_mode == LLM_OPEN
    assert first["message_id"] in trace.reply_meta["context_message_ids"]
    assert first["reply_message_id"] in trace.reply_meta["context_message_ids"]
    assert trace.reply_meta["validation"]["ok"] is True
    assert trace.reply_meta["persona_version"] == PERSONA_VERSION
    assert trace.prompt_version == PROMPT_VERSION


# ---- 行为参数设置 ---------------------------------------------------------


def test_behavior_settings_permissions_and_validation(client, seeded):
    agent_headers = _auth(client, "agent@test.local")
    assert client.get("/api/settings/behavior", headers=agent_headers).status_code == 403
    assert (
        client.put(
            "/api/settings/behavior",
            headers=agent_headers,
            json={"max_tasks_per_turn": 1, "max_reply_chars": 120},
        ).status_code
        == 403
    )

    headers = _auth(client, "supervisor@test.local")
    current = client.get("/api/settings/behavior", headers=headers)
    assert current.status_code == 200
    assert current.json() == {"max_tasks_per_turn": 2, "max_reply_chars": 300}

    assert (
        client.put(
            "/api/settings/behavior",
            headers=headers,
            json={"max_tasks_per_turn": 4, "max_reply_chars": 300},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/settings/behavior",
            headers=headers,
            json={"max_tasks_per_turn": 2, "max_reply_chars": 10},
        ).status_code
        == 422
    )

    saved = client.put(
        "/api/settings/behavior",
        headers=headers,
        json={"max_tasks_per_turn": 1, "max_reply_chars": 120},
    )
    assert saved.status_code == 200
    assert saved.json() == {"max_tasks_per_turn": 1, "max_reply_chars": 120}
    assert client.get("/api/settings/behavior", headers=headers).json() == saved.json()
