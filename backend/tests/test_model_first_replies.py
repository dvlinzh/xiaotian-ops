from __future__ import annotations

from app.agent.context import ContextPacket
from app.agent.guard import validate_reply
from app.agent.reply_policy import LLM_TASK, decide_reply_plan


def _packet() -> ContextPacket:
    return ContextPacket(
        conversation={
            "summary": "",
            "recent_messages": [
                {
                    "id": 1,
                    "role": "user",
                    "model_role": "user",
                    "model_content": "我想退票",
                },
                {
                    "id": 2,
                    "role": "bot",
                    "model_role": "assistant",
                    "model_content": "查到了：订单 8821，实付 128 元，回复「确认退款」。",
                },
                {
                    "id": 3,
                    "role": "agent",
                    "model_role": "assistant",
                    "model_content": "[人工客服] 我已经帮您登记了。",
                },
            ],
            "current_message": "还在吗",
        },
        tasks={
            "current_task": None,
            "open_tasks": [],
            "slots": {},
            "pending_question": {},
        },
        facts={},
        policy={},
        safety={},
        human={"older_messages": []},
        ledger={
            "quote_snapshot": {"order_no": "8821", "refundable_amount": 128.0},
            "next_action": "await_confirmation",
        },
    )


def test_model_context_excludes_bot_and_agent_wording():
    messages = _packet().to_model_messages("system")

    assert all(item["role"] != "assistant" for item in messages)
    assert any("我想退票" in item["content"] for item in messages)
    assert any("8821" in item["content"] and "128" in item["content"] for item in messages)
    assert not any("查到了" in item["content"] for item in messages)
    assert not any("我已经帮您登记" in item["content"] for item in messages)


def test_normal_turn_is_model_first_even_with_fallback_reply():
    plan = decide_reply_plan(
        {"reply": "您大概几个人一起去？", "task_id": 1},
        facts={},
    )

    assert plan.mode == LLM_TASK
    assert plan.constraints["fallback_reply"] == "您大概几个人一起去？"


def test_guard_treats_soft_terms_as_trace_only():
    result = validate_reply("这个是可以的，我这边系统里查一下。", facts={})

    assert result.ok is True
    assert result.hard == []
    assert any("可以的" in reason or "系统" in reason for reason in result.soft)


def test_guard_rejects_fabricated_amount_as_hard_failure():
    result = validate_reply("可退 100 元", facts={"refundable_amount": 128.0})

    assert result.ok is False
    assert any(reason.startswith("fabricated_amount") for reason in result.hard)
