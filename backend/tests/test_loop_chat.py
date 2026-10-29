"""5.7 feature flag 接入：新 9 节点 loop 的端到端对话。"""

from __future__ import annotations

import json

import pytest

from app.agent.graph import run_chat
from app.models import ConversationMessage, Ticket


class FakeModel:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[list[dict]] = []

    def __call__(self, db, messages, **kwargs):
        self.calls.append(messages)
        if not self.responses:
            raise RuntimeError("模型无输出")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture()
def loop_v2(monkeypatch):
    from app.agent.loop import llm_config as loop_llm_config
    from app.config import settings

    monkeypatch.setattr(settings, "agent_loop_v2", True)
    fake = FakeModel()
    # 图按节点调用 complete_for → llm_config.chat_completion；替换即作用于全部节点。
    monkeypatch.setattr(loop_llm_config, "chat_completion", fake)
    return fake


SAFETY_PASS = json.dumps(
    {"category": None, "confidence": 0, "reason": ""}, ensure_ascii=False
)
ROUTE_FAST = json.dumps(
    {
        "route": "fast",
        "confidence": 0.95,
        "reason": "平台介绍文档可答",
        "risk_flags": [],
        "doc_query": "平台介绍",
    },
    ensure_ascii=False,
)
ROUTE_SLOW = json.dumps(
    {
        "route": "slow",
        "confidence": 0.95,
        "reason": "涉及订单与退款",
        "risk_flags": ["order", "refund"],
        "doc_query": "",
    },
    ensure_ascii=False,
)


def test_loop_fast_path_answers_doc_question(db, loop_v2):
    loop_v2.responses.append(SAFETY_PASS)
    loop_v2.responses.append(ROUTE_FAST)
    loop_v2.responses.append(
        "本地宝天天周末主要提供本地周末游和景区门票，您想了解哪方面的信息？"
    )
    result = run_chat(db, None, "你们平台是做什么的？")

    assert result["route"] == "fast"
    assert result["reply"]
    assert result["handling_mode"] == "ai"
    assert result["handoff"] is False
    # safety + route + respond 三次模型调用
    assert len(loop_v2.calls) == 3
    assert any(
        message.role == "bot" and message.content == result["reply"]
        for message in db.query(ConversationMessage).all()
    )


def _refund_quote_plan():
    return json.dumps(
        {
            "turn_kind": "new_request",
            "target_task_id": None,
            "sop": "refund_apply",
            "goal": "核对订单并报价",
            "reply_goal": "核对订单后告知可退金额并请顾客确认",
            "slots": [
                {"slot": "phone", "value": "13800008821", "quote": "13800008821"},
                {"slot": "order_no", "value": "8821", "quote": "8821"},
            ],
            "steps": [
                {
                    "kind": "read",
                    "tool": "get_order",
                    "args": {"order_no": "8821", "phone": "13800008821"},
                    "expect": "找到订单",
                },
                {
                    "kind": "read",
                    "tool": "quote_refund",
                    "args": {"order_no": "8821"},
                    "expect": "可退金额",
                },
                {
                    "kind": "ask",
                    "question": "按规则可退 128.00 元，是否确认提交退款申请？",
                    "args": {
                        "slots": ["confirm"],
                        "missing": ["confirm"],
                        "answer_type": "enum",
                    },
                },
            ],
            "task_updates": {
                "stage": "awaiting_confirmation",
                "next_step": "等待顾客确认退款",
            },
        },
        ensure_ascii=False,
    )


def _create_ticket_plan(task_id: int):
    return json.dumps(
        {
            "turn_kind": "answer",
            "target_task_id": task_id,
            "sop": "refund_apply",
            "goal": "提交退款申请",
            "reply_goal": "告知退款申请已提交，等待人工处理",
            "steps": [
                {
                    "kind": "write",
                    "tool": "create_refund_ticket",
                    "args": {
                        "order_no": "8821",
                        "confirmed": True,
                        "customer_request": "明天去不了了想退款",
                        "reason_category": "change_of_plan",
                    },
                    "expect": "建单成功",
                }
            ],
            "task_updates": {
                "stage": "waiting_supplier",
                "next_step": "等待人工处理退款申请",
            },
        },
        ensure_ascii=False,
    )


def test_loop_slow_path_quote_then_create_ticket(db, seeded, loop_v2):
    loop_v2.responses.extend([SAFETY_PASS, ROUTE_SLOW, _refund_quote_plan()])
    first = run_chat(db, None, "订单 8821，手机号 13800008821，明天去不了了想退款")

    assert first["route"] == "slow"
    assert first["task_id"] is not None
    assert first["intent"] == "refund"
    assert "128.00" in first["reply"]
    assert first["ticket_id"] is None
    assert first["handoff"] is False, {
        key: first.get(key) for key in ("handoff_reason", "verify_result", "reply_meta")
    }
    from app.models import ConversationTask

    task = db.get(ConversationTask, first["task_id"])
    assert task is not None
    assert task.stage == "awaiting_confirmation"
    assert task.pending_question["slots"] == ["confirm"]
    assert task.slots["order_no"] == "8821"

    loop_v2.responses.extend(
        [
            SAFETY_PASS,
            ROUTE_SLOW,
            _create_ticket_plan(task.id),
            "好的，已经为您提交退款申请，后续会有同事跟进处理。",
        ]
    )
    second = run_chat(db, first["session_id"], "确认退款")

    assert second["ticket_id"] is not None, {
        key: second.get(key)
        for key in (
            "route",
            "reply",
            "reply_mode",
            "handoff",
            "handoff_reason",
            "handling_mode",
            "task_id",
            "verify_result",
            "reply_meta",
        )
    }
    assert second["ticket_status"] == "new"
    assert second["handoff"] is False
    ticket = db.get(Ticket, second["ticket_id"])
    assert ticket is not None
    assert ticket.task_id == task.id
    db.refresh(task)
    assert task.status == "waiting"
    assert task.stage == "waiting_supplier"

    # 第二次仍不重复建单
    loop_v2.responses.extend(
        [
            SAFETY_PASS,
            ROUTE_SLOW,
            _create_ticket_plan(task.id),
            "已经为这单提交过退款申请了，请耐心等待处理。",
        ]
    )
    third = run_chat(db, first["session_id"], "确认退款，再提交一次")
    assert third["ticket_id"] == second["ticket_id"]
    assert db.query(Ticket).count() == 1


def test_flag_off_keeps_old_graph(db, deterministic_replies, monkeypatch):
    from app.agent.llm import ModelNotConfigured

    def raise_not_configured(*args, **kwargs):
        raise ModelNotConfigured("no key")

    monkeypatch.setattr("app.agent.graph.chat_completion", raise_not_configured)
    from app.config import settings

    assert settings.agent_loop_v2 is False

    result = run_chat(db, None, "你好")
    assert result["reply"]
    assert result["route"] != "fast"
