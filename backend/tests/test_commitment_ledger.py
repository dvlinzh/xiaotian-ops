from __future__ import annotations

import json
from datetime import datetime

import pytest

from app.agent.context import build_context_packet
from app.agent.graph import run_chat
from app.agent.guard import validate_reply
from app.config import settings
from app.models import ChatSession, ConversationMessage, ConversationTask
from app.services import ledger as ledger_service
from app.services import summaries, tasks as task_service

pytestmark = pytest.mark.usefixtures("deterministic_replies")


def _fake_chat(intent: str = "refund", phone: str | None = None, order_no: str | None = None):
    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps(
                {
                    "intent": intent,
                    "phone": phone,
                    "order_no": order_no,
                    "reason": "change_of_plan",
                    "wants_human": False,
                    "emotion": "calm",
                },
                ensure_ascii=False,
            )
        return "好的，我帮您看看。"

    return fake


def test_quote_writes_commitment_ledger(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        _fake_chat("refund", "13800008821", "8821"),
    )

    result = run_chat(db, None, "13800008821，订单 8821，想退款")

    task = db.get(ConversationTask, result["task_id"])
    ledger = task.commitment_ledger
    assert ledger["quote_snapshot"]["order_no"] == "8821"
    assert ledger["quote_snapshot"]["refundable_amount"] == 128.0
    assert ledger["known_slots"]["order_no"] == "8821"
    assert ledger["next_action"] == "await_confirmation"
    last_turn = ledger["last_bot_turn_summary"]
    assert last_turn["told"]
    assert last_turn["waiting_for"] == "顾客回复"


def test_ticket_writes_commitment_ledger(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        _fake_chat("refund", "13800008821", "8821"),
    )

    first = run_chat(db, None, "13800008821，订单 8821，想退款")
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_chat("refund", None, None)
    )
    second = run_chat(db, first["session_id"], "确认退款")

    task = db.get(ConversationTask, second["task_id"])
    ledger = task.commitment_ledger
    assert ledger["ticket_no"]
    assert ledger["ticket_status"] == "new"
    assert ledger["next_action"] == "waiting_supplier"


def test_handoff_writes_commitment_ledger(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        _fake_chat("refund", "13700008764", "8764"),
    )

    result = run_chat(db, None, "13700008764，订单 8764，生病了想退款")

    task = db.get(ConversationTask, result["task_id"])
    ledger = task.commitment_ledger
    assert ledger["handoff_status"] == "waiting_human"
    assert ledger["handoff_reason"]


def test_neutral_summary_excludes_bot_and_agent_wording(db, seeded):
    session = ChatSession(session_id="S-summary", handling_mode="ai")
    db.add(session)
    now = datetime.utcnow()
    for index in range(6):
        db.add(
            ConversationMessage(
                session_id="S-summary",
                role="user",
                content=f"顾客第 {index} 个问题",
                created_at=now,
            )
        )
        db.add(
            ConversationMessage(
                session_id="S-summary",
                role="bot",
                content=f"客服模板第 {index} 句",
                created_at=now,
            )
        )
    db.commit()

    summaries.maybe_update_summaries(db, "S-summary")
    summary = summaries.latest_summary(db, "S-summary")

    assert summary is not None
    assert "顾客：" in summary.content
    assert "客服：" not in summary.content
    assert "客服模板" not in summary.content


def test_context_includes_last_turn_summary_and_reopened(db):
    task = task_service.create_task(db, "S-ledger-ctx", "A4", status="active")
    ledger_service.record_last_turn(
        task,
        told="订单 8821 可退 128 元",
        waiting_for="顾客确认",
        next_step="生成退款申请",
    )
    db.commit()

    packet = build_context_packet(
        db,
        {
            "session_id": "S-ledger-ctx",
            "message": "还在吗",
            "history": [],
            "task_id": task.id,
            "session_state": {"reopened": True},
        },
    )
    messages = packet.to_model_messages("SYS")

    assert any("上一轮已告知" in item["content"] for item in messages)
    assert any("会话已重开" in item["content"] for item in messages)
    assert packet.reopened is True


def test_ledger_records_recent_bot_lines_and_confirmed_facts(db):
    task = task_service.create_task(db, "S-ledger-more", "P2")

    ledger_service.record_bot_line(task, "您大概几个人一起去？")
    ledger_service.record_bot_line(task, "您想逛街还是看展？")
    ledger_service.record_confirmed(task, {"city": "深圳", "people": 2})
    db.commit()

    ledger = task.commitment_ledger
    assert ledger["recent_bot_lines"][-1] == "您想逛街还是看展？"
    assert ledger["confirmed_facts"]["city"] == "深圳"
    assert ledger["confirmed_facts"]["people"] == 2


def test_context_includes_recent_bot_lines_without_assistant_role(db):
    state = {
        "session_id": "S-bot-lines",
        "message": "ni'm",
        "history": [
            {"id": 1, "role": "user", "content": "你好"},
            {"id": 2, "role": "bot", "content": "您好，请问有什么可以帮您的？"},
            {"id": 3, "role": "user", "content": "深圳有什么好玩的"},
            {"id": 4, "role": "bot", "content": "您大概几个人一起去？"},
            {"id": 5, "role": "agent", "content": "我在，您说"},
        ],
        "session_state": {},
    }

    packet = build_context_packet(db, state)
    messages = packet.to_model_messages("SYS")
    text = "\n".join(item["content"] for item in messages)

    assert any("你最近说过的话" in item["content"] for item in messages)
    assert "您好，请问有什么可以帮您的？" in text
    assert "您大概几个人一起去？" in text
    assert all(item["role"] != "assistant" for item in messages)
    assert packet.to_meta()["recent_bot_message_ids"] == [2, 4, 5]


def test_context_can_disable_recent_bot_lines(db, monkeypatch):
    monkeypatch.setattr(settings, "context_recent_bot_messages", 0)
    state = {
        "session_id": "S-bot-lines-off",
        "message": "你好",
        "history": [
            {"id": 1, "role": "user", "content": "你好"},
            {"id": 2, "role": "bot", "content": "您好，请问有什么可以帮您的？"},
        ],
        "session_state": {},
    }

    packet = build_context_packet(db, state)
    text = "\n".join(item["content"] for item in packet.to_model_messages("SYS"))

    assert "你最近说过的话" not in text


def test_guard_blocks_repeated_bot_line():
    result = validate_reply(
        "您大概几个人一起去？",
        {},
        recent_bot_lines=["您大概几个人一起去？"],
    )

    assert result.ok is False
    assert any(reason.startswith("repetition:recent_bot_line") for reason in result.hard)

    allowed = validate_reply(
        "您大概几个人一起去？",
        {},
        recent_bot_lines=["您大概几个人一起去？"],
        allow_repeat=True,
    )
    assert allowed.ok is True


def _fake_presale(city: str = "深圳", people: int = 2):
    def fake(db, messages, temperature=0.2, response_format=None):
        system = messages[0]["content"]
        if "规范化器" in system:
            return json.dumps(
                {"normalized_query": messages[-1]["content"], "semantic": None},
                ensure_ascii=False,
            )
        if "对话理解器" in system:
            return json.dumps(
                {
                    "intent": "other",
                    "slot_updates": {"travel": {"city": city, "people": people}},
                },
                ensure_ascii=False,
            )
        return "好的，我帮您看看。"

    return fake


def test_quote_writes_confirmed_facts(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        _fake_chat("refund", "13800008821", "8821"),
    )

    result = run_chat(db, None, "13800008821，订单 8821，想退款")

    task = db.get(ConversationTask, result["task_id"])
    confirmed = task.commitment_ledger["confirmed_facts"]
    assert confirmed["order_no"] == "8821"
    assert confirmed["refundable_amount"] == 128.0


def test_presale_writes_confirmed_facts(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_presale("深圳", 2)
    )

    result = run_chat(db, None, "深圳有什么好玩的")

    task = db.get(ConversationTask, result["task_id"])
    confirmed = task.commitment_ledger["confirmed_facts"]
    assert confirmed["city"] == "深圳"
    assert confirmed["people"] == 2


def test_respond_exposes_confirmed_task_spec(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_presale("深圳", 2)
    )

    result = run_chat(db, None, "深圳有什么好玩的")

    task_spec = result["reply_meta"]["task_spec"]
    assert task_spec["confirmed"]["city"] == "深圳"
    assert task_spec["confirmed"]["people"] == 2
    assert "city" not in task_spec["missing"]


def test_guard_blocks_reconfirming_confirmed_slot():
    ledger = {"confirmed_facts": {"city": "深圳", "people": 2}}

    result = validate_reply("您大概几个人一起去？", {}, ledger=ledger)
    assert result.ok is False
    assert any(
        reason.startswith("repetition:confirmed:people") for reason in result.hard
    )

    allowed = validate_reply(
        "您大概几个人一起去？",
        {},
        ledger=ledger,
        allow_repeat=True,
    )
    assert allowed.ok is True


def test_ledger_records_recent_openings(db):
    task = task_service.create_task(db, "S-openings", "P2")

    ledger_service.record_opening(task, "您是想找深圳的玩处吧？")
    ledger_service.record_opening(task, "那我按两个人帮您找。")
    db.commit()

    openings = task.commitment_ledger["recent_openings"]
    assert openings[-1].startswith("那我按两个人")


def test_guard_blocks_invented_condition():
    result = validate_reply(
        "深圳两个人周末玩，您想当天来回还是住一晚？",
        {},
        customer_message="深圳，2个人，有什么好玩的",
    )
    assert result.ok is False
    assert any(reason.startswith("invented_condition") for reason in result.hard)

    allowed = validate_reply(
        "深圳两个人周末玩，您想当天来回还是住一晚？",
        {},
        customer_message="深圳，2个人，周末有什么好玩的",
    )
    assert allowed.ok is True

    product_ok = validate_reply(
        "推荐周末亲子票。",
        {"products": [{"name": "周末亲子票"}]},
        customer_message="深圳2个人",
    )
    assert product_ok.ok is True


def test_guard_blocks_invented_people_and_budget():
    result = validate_reply(
        "你们3个人，人均500，可以看这个。",
        {},
        customer_message="深圳，2个人，有什么好玩的",
    )
    assert result.ok is False
    reasons = " ".join(result.hard)
    assert "invented_condition:people" in reasons
    assert "invented_condition:budget" in reasons

    allowed = validate_reply(
        "你们2个人，人均300，可以看这个。",
        {},
        customer_message="深圳，2个人，预算300",
    )
    assert allowed.ok is True


def test_context_excludes_identity_lines(db):
    packet = build_context_packet(
        db,
        {
            "session_id": "S-identity-lines",
            "message": "深圳有什么好玩的",
            "history": [
                {"id": 1, "role": "user", "content": "你是真人吗"},
                {
                    "id": 2,
                    "role": "bot",
                    "content": "我是智能客服，不是真人哦～",
                },
            ],
            "session_state": {},
        },
    )

    assert all("智能客服" not in line for line in packet.recent_bot_lines)
    assert packet.recent_bot_lines == []


def test_quote_clears_pending_question(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_chat("refund", None, None)
    )
    first = run_chat(db, None, "我想退款")
    task = db.get(ConversationTask, first["task_id"])
    assert task.pending_question

    monkeypatch.setattr(
        "app.agent.graph.chat_completion",
        _fake_chat("refund", "13800008821", "8821"),
    )
    run_chat(db, first["session_id"], "13800008821，订单 8821")
    db.refresh(task)

    assert task.pending_question == {}


def test_guard_blocks_invented_date_and_external_domain():
    result = validate_reply(
        "11月2日去博物馆，详情看 example.com",
        {},
        customer_message="深圳2个人，有什么好玩的",
    )

    assert result.ok is False
    reasons = " ".join(result.hard)
    assert "invented_condition:date" in reasons
    assert "external_url" in reasons


def test_missing_slots_writes_pending_question(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_chat("refund", None, None)
    )

    result = run_chat(db, None, "我想退款")

    task = db.get(ConversationTask, result["task_id"])
    assert task.pending_question
    assert "order_no" in task.pending_question["slots"]


def test_respond_exposes_do_not_repeat(db, seeded, monkeypatch):
    monkeypatch.setattr(
        "app.agent.graph.chat_completion", _fake_presale("深圳", 2)
    )
    first = run_chat(db, None, "深圳有什么好玩的")

    second = run_chat(db, first["session_id"], "两个人")

    assert second["reply_meta"]["task_spec"]["do_not_repeat"]


def test_guard_blocks_repetition_of_any_phrase():
    result = validate_reply(
        "深圳这边玩的地方不少，您想先逛街还是看展？",
        {},
        recent_bot_lines=["深圳这边玩的地方不少，您大概几个人一起去？"],
    )

    assert result.ok is False
    assert any(
        reason in ("repetition:phrase", "repetition:recent_bot_line")
        for reason in result.hard
    )

    allowed = validate_reply(
        "深圳这边玩的地方不少，您想先逛街还是看展？",
        {},
        recent_bot_lines=["深圳这边玩的地方不少，您大概几个人一起去？"],
        allow_repeat=True,
    )
    assert allowed.ok is True
