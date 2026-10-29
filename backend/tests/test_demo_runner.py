"""演示器：场景目录、逐步执行、断言失败与一键重置。"""

from __future__ import annotations

import json

from app.demo import runner
from app.models import ChatSession, Ticket


class FakeModel:
    def __init__(self, *responses):
        self.responses = list(responses)

    def __call__(self, db, messages, **kwargs):
        if not self.responses:
            raise RuntimeError("模型无输出")
        return self.responses.pop(0)


SAFETY_PASS = json.dumps({"category": None, "confidence": 0, "reason": ""})
ROUTE_SLOW = json.dumps(
    {
        "route": "slow",
        "confidence": 0.95,
        "reason": "订单与退款",
        "risk_flags": ["order", "refund"],
        "doc_query": "",
    }
)


def _patch_model(monkeypatch, fake):
    from app.agent.loop import llm_config as loop_llm_config

    # 图按节点调用 complete_for → llm_config.chat_completion；替换即作用于全部节点。
    monkeypatch.setattr(loop_llm_config, "chat_completion", fake)


def _quote_plan():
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
        },
        ensure_ascii=False,
    )


def _create_plan(task_id: int):
    return json.dumps(
        {
            "turn_kind": "answer",
            "target_task_id": task_id,
            "sop": "refund_apply",
            "goal": "提交退款申请",
            "reply_goal": "告知退款申请已提交",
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


def _status_plan(task_id: int):
    return json.dumps(
        {
            "turn_kind": "answer",
            "target_task_id": task_id,
            "sop": "refund_apply",
            "goal": "同步退款进度",
            "reply_goal": "告知当前处理阶段",
            "steps": [
                {
                    "kind": "read",
                    "tool": "get_ticket_status",
                    "args": {"order_no": "8821"},
                    "expect": "工单状态",
                }
            ],
        },
        ensure_ascii=False,
    )


def test_demo_refund_main_runs_and_resets(db, seeded, monkeypatch):
    fake = FakeModel()
    _patch_model(monkeypatch, fake)

    reset = runner.reset_run(db, "refund-main")
    session_id = reset["session_id"]
    assert session_id.startswith("S-demo-run-refund-main-")

    fake.responses.extend([SAFETY_PASS, ROUTE_SLOW, _quote_plan()])
    first = runner.run_step(db, "refund-main", session_id, 0)
    assert first["ok"] is True, [c for c in first["checks"] if not c["ok"]]
    assert first["reply"]
    task_id = first["task"]["id"]
    assert first["task"]["pending_question"]["slots"] == ["confirm"]

    fake.responses.extend(
        [
            SAFETY_PASS,
            ROUTE_SLOW,
            _create_plan(task_id),
            "好的，已经为您提交退款申请，后续会有同事跟进处理。",
        ]
    )
    second = runner.run_step(db, "refund-main", session_id, 1)
    assert second["ok"] is True, [c for c in second["checks"] if not c["ok"]]
    assert second["tickets"]
    assert second["task"]["status"] == "waiting"
    ticket_id = second["tickets"][0]["id"]

    fake.responses.extend(
        [
            SAFETY_PASS,
            ROUTE_SLOW,
            _status_plan(task_id),
            "您的退款申请目前在待处理状态，工作人员会尽快跟进。",
        ]
    )
    third = runner.run_step(db, "refund-main", session_id, 2)
    assert third["ok"] is True, [c for c in third["checks"] if not c["ok"]]
    assert third["done"] is True
    assert third["handling_mode"] == "ai"

    # 一键重置：清理该场景的演示会话、任务与工单，可重复运行
    again = runner.reset_run(db, "refund-main")
    assert again["session_id"] != session_id
    assert db.get(ChatSession, session_id) is None
    assert db.get(Ticket, ticket_id) is None


def test_demo_step_reports_failed_assertion(db, seeded, monkeypatch):
    fake = FakeModel()
    _patch_model(monkeypatch, fake)
    reset = runner.reset_run(db, "order-query")
    fake.responses.extend(
        [
            SAFETY_PASS,
            ROUTE_SLOW,
            json.dumps(
                {
                    "turn_kind": "answer",
                    "target_task_id": None,
                    "sop": "order_query",
                    "reply_goal": "说明订单状态",
                    "steps": [],
                },
                ensure_ascii=False,
            ),
        ]
    )
    result = runner.run_step(db, "order-query", reset["session_id"], 0)
    assert result["ok"] is False
    failed = {check["name"] for check in result["checks"] if not check["ok"]}
    assert "expected_tools" in failed
    assert result["done"] is True


def test_demo_api_scenarios_and_reset(client, seeded):
    listing = client.get("/api/demo/scenarios")
    assert listing.status_code == 200
    scenarios = listing.json()["scenarios"]
    assert len(scenarios) == 17
    assert {item["category"] for item in scenarios} == {
        "after_sales",
        "presales",
        "non_sales",
        "dialogue",
    }

    reset = client.post("/api/demo/scenarios/greeting/reset")
    assert reset.status_code == 200
    session_id = reset.json()["session_id"]
    state = client.get(
        "/api/demo/scenarios/greeting/state",
        params={"session_id": session_id},
    )
    assert state.status_code == 200
    assert state.json()["handling_mode"] == "ai"
