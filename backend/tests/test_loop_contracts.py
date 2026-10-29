"""任务组 2/7：JSON 契约、提示词规则与慢路径文档检索。"""

from __future__ import annotations

import json

import pytest

from app.agent.loop import contracts, nodes, prompts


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


def _state(session_id: str, message: str) -> dict:
    return {
        "session_id": session_id,
        "message": message,
        "message_id": 1,
        "history": [],
        "session_state": {},
        "step_index": 0,
        "observations": [],
        "act_count": 0,
        "reflect_count": 0,
        "replan_count": 0,
        "verify_bounces": 0,
        "guard_rewrites": 0,
        "retried_steps": [],
        "retry_counts": {},
    }


# --- 2.2 契约 ---


def test_route_example_from_prompt_doc_parses():
    raw = (
        '{"route": "fast", "confidence": 0.96, '
        '"reason": "文档可答的营业时间问题", "risk_flags": [], '
        '"doc_query": "营业时间"}'
    )
    decision = contracts.parse_route(raw)
    assert decision is not None
    assert decision.route == "fast"
    assert contracts.fast_allowed(decision)


def test_route_parse_rejects_bad_structure():
    assert contracts.parse_route("不是 JSON") is None
    assert contracts.parse_route('{"route": "maybe", "confidence": 0.9}') is None
    assert contracts.parse_route('{"route": "fast", "confidence": 1.5}') is None


def test_route_unknown_flags_filtered_and_fast_blocked():
    raw = (
        '{"route": "fast", "confidence": 0.9, "risk_flags": ["order", "编的标记"], '
        '"doc_query": "营业时间"}'
    )
    decision = contracts.parse_route(raw)
    assert decision.risk_flags == ["order"]
    assert not contracts.fast_allowed(decision)


@pytest.mark.parametrize(
    "overrides",
    [
        {"confidence": 0.6},
        {"risk_flags": ["ambiguous"]},
        {"doc_query": ""},
        {"route": "slow"},
    ],
)
def test_fast_allowed_requires_all_conditions(overrides):
    payload = {
        "route": "fast",
        "confidence": 0.95,
        "risk_flags": [],
        "doc_query": "营业时间",
        **overrides,
    }
    decision = contracts.RouteDecision.model_validate(payload)
    assert not contracts.fast_allowed(decision)


def test_safety_examples_parse():
    null_decision = contracts.parse_safety(
        '{"category": null, "confidence": 0, "reason": ""}'
    )
    assert null_decision is not None and null_decision.category is None

    decision = contracts.parse_safety(
        '{"category": "self_harm", "confidence": 0.91, "reason": "求救信号"}'
    )
    assert decision.category == "self_harm"
    assert decision.confidence == 0.91


def test_safety_unknown_category_rejected():
    assert contracts.parse_safety('{"category": "violence", "confidence": 0.9}') is None


def test_extract_json_tolerates_fence_and_noise():
    assert contracts.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert contracts.extract_json('前缀 {"a": 1} 后缀') == {"a": 1}
    assert contracts.extract_json("没有 JSON") == {}


# --- 2.1 / 7.1 提示词规则 ---


def test_planner_prompt_has_slow_path_doc_and_step_limit():
    assert "慢路径同样可以排 search_knowledge" in prompts.PLANNER_SYSTEM
    assert "不得超过 5" in prompts.PLANNER_SYSTEM
    assert "顾客明确给出订单号时直接排 get_order 核验，手机号可选" in prompts.PLANNER_SYSTEM


def test_guard_rewrite_prompt_forbids_new_facts():
    assert "不新增任何事实" in prompts.GUARD_REWRITE_SYSTEM
    assert "不承诺退款结果" in prompts.GUARD_REWRITE_SYSTEM
    assert prompts.ROUTE_SYSTEM.startswith("# 角色")
    assert "self_harm" in prompts.SAFETY_SYSTEM


def test_two_rewrites_then_minimal(db):
    state = _state("S-two", "能退多少")
    state["reply"] = "保证退款，可以退 999 元。"
    state["facts"] = [
        {"key": "order.order_no", "value": "8821"},
        {"key": "refund.refundable_amount", "value": 128.0},
    ]
    fake = FakeModel("保证退款，随便退。", "按规则可退 128.00 元。")
    result = nodes.output_guard_node(state, db, fake)
    assert result["guard_rewrites"] == 2
    assert result["reply"] == "按规则可退 128.00 元。"
    assert result["reply_meta"]["guard"] == "rewritten"


# --- 7.2 慢路径文档检索 ---


def test_slow_path_can_search_knowledge(db):
    plan = json.dumps(
        {
            "turn_kind": "answer",
            "target_task_id": None,
            "sop": "platform_faq",
            "goal": "查营业时间",
            "reply_goal": "回答营业时间",
            "steps": [
                {
                    "kind": "read",
                    "tool": "search_knowledge",
                    "args": {"query": "营业时间"},
                    "expect": "找到片段",
                },
                {"kind": "answer"},
            ],
        },
        ensure_ascii=False,
    )
    state = nodes.planner_node(
        _state("S-slowdoc", "你们几点营业"), db, FakeModel(plan)
    )
    assert state["fast_path"] is False
    assert state["plan"]["steps"][0]["tool"] == "search_knowledge"

    state = nodes.act_node(state, db)
    assert state["tool_result"]["ok"] is True
    assert any(
        fact.get("key", "").startswith("doc:") for fact in state["facts"]
    )

    state = nodes.act_node(state, db)  # answer 步骤
    respond = FakeModel("我们的在线客服每日 09:00 到 21:00 在线。")
    state = nodes.respond_node(state, db, respond)
    payload = json.loads(respond.calls[0][1]["content"])
    assert payload["documents"]
    assert "09:00" in state["reply"]
