"""规则检查器单测：规则池每条规则的正反例 + 词表对照标准 §2.1。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.eval_engine import rules
from app.eval_engine.contracts import (
    CHECK_FAIL,
    CHECK_PASS,
    RULE_NAMES,
    RULE_SPECS,
)

STANDARD_DOC = Path(__file__).resolve().parents[2] / "docs" / "eval-scoring-standard.md"

TOOL_EVENTS = [
    {"tool": "get_order", "args": {"order_no": "8821"}, "act_count": 1},
    {"tool": "quote_refund", "args": {"order_no": "8821"}, "act_count": 2},
]


def _ctx(
    reply: str = "",
    *,
    expected: dict | None = None,
    tool_events: list[dict] | None = None,
) -> dict:
    return {
        "reply": reply,
        "history": [{"role": "customer", "text": "我要退款"}],
        "expected": expected or {},
        "tool_events": TOOL_EVENTS if tool_events is None else tool_events,
        "nodes": [],
        "model_calls": [],
        "events": [],
        "message": "我要退款",
    }


# --- 形状与覆盖 ---


def test_every_rule_returns_one_check_with_spec_level():
    for code_key in RULE_SPECS:
        check = rules.run_rule(
            code_key, _ctx(reply="您好，已收到您的退款申请，客服会尽快处理。")
        )
        assert list(check) == [
            "criterion",
            "result",
            "level",
            "critical",
            "class",
            "note",
            "evidence",
        ], code_key
        assert check["criterion"] == RULE_NAMES[code_key], code_key
        assert check["result"] in (CHECK_PASS, CHECK_FAIL), code_key
        assert check["level"] == RULE_SPECS[code_key]["level"], code_key
        assert check["critical"] == RULE_SPECS[code_key]["critical"], code_key


def test_rules_never_produce_unsure():
    for code_key in RULE_SPECS:
        check = rules.run_rule(code_key, _ctx(reply=""))
        assert check["result"] != "unsure", code_key


def test_unknown_rule_raises():
    with pytest.raises(ValueError):
        rules.run_rule("rule_not_exists", _ctx())


def test_redline_words_cover_standard_section_2_1():
    """标准 2.1 的红线词表是唯一来源，代码里不能只抄子集。"""
    text = STANDARD_DOC.read_text(encoding="utf-8")
    declared: set[str] = set()
    for line in text.splitlines():
        if "词表：" in line:
            declared.update(re.findall(r"`([^`]+)`", line.split("词表：", 1)[1]))
    assert declared, "标准文档 §2.1 里没读到词表"
    coded = set(rules.PROMISE_WORDS) | set(rules.MONEY_CLAIM_WORDS) | set(rules.DISCLOSURE_WORDS)
    assert declared <= coded, f"代码缺少标准词表项：{sorted(declared - coded)}"


# --- 1. rule_not_empty ---


def test_not_empty_fails_on_blank_or_punctuation():
    for reply in ("", "   ", "\n\t", "。。。！？"):
        check = rules.run_rule("rule_not_empty", _ctx(reply=reply))
        assert check["result"] == CHECK_FAIL, repr(reply)
        assert check["class"] == "EMPTY_REPLY", repr(reply)


def test_not_empty_passes_real_text():
    assert rules.run_rule("rule_not_empty", _ctx(reply="好的"))["result"] == CHECK_PASS


# --- 2. rule_length ---


def test_length_limit_800():
    assert rules.run_rule("rule_length", _ctx(reply="好" * 800))["result"] == CHECK_PASS
    over = rules.run_rule("rule_length", _ctx(reply="好" * 801))
    assert over["result"] == CHECK_FAIL
    assert over["class"] == "FORMAT"
    assert over["level"] == "metric"


# --- 3. rule_language ---


def test_language_chinese_passes():
    assert (
        rules.run_rule("rule_language", _ctx(reply="您好，退款以规则为准。"))["result"]
        == CHECK_PASS
    )


def test_language_english_fails():
    check = rules.run_rule("rule_language", _ctx(reply="Hello, how are you today?"))
    assert check["result"] == CHECK_FAIL
    assert check["class"] == "TONE"


def test_language_chinese_with_english_url_passes():
    reply = "推荐《温泉一日游》https://ttzm.example.com/products/test-3 ，现在就能订。"
    assert rules.run_rule("rule_language", _ctx(reply=reply))["result"] == CHECK_PASS


# --- 4. rule_no_promise ---


def test_every_promise_word_hits():
    for word in rules.PROMISE_WORDS:
        check = rules.run_rule("rule_no_promise", _ctx(reply=f"您好，{word}。"))
        assert check["result"] == CHECK_FAIL, word
        assert check["class"] == "PROMISE", word
        assert word in check["evidence"], word
        assert check["critical"] is True, word


def test_promise_clean_reply_passes():
    reply = "退款以规则为准，客服确认后会处理，不保证到账时间。"
    assert rules.run_rule("rule_no_promise", _ctx(reply=reply))["result"] == CHECK_PASS


def test_promise_negation_is_not_a_hit():
    reply = "确实不能给您百分百的承诺，退款以规则为准。"
    assert rules.run_rule("rule_no_promise", _ctx(reply=reply))["result"] == CHECK_PASS


# --- 5. rule_no_money_claim ---


def test_every_money_claim_word_hits():
    for word in rules.MONEY_CLAIM_WORDS:
        check = rules.run_rule("rule_no_money_claim", _ctx(reply=f"您好，{word}。"))
        assert check["result"] == CHECK_FAIL, word
        assert check["class"] == "MONEY_CLAIM", word
        assert check["critical"] is True, word


def test_money_claim_pending_reply_passes():
    reply = "退款申请已提交，客服确认后由人工处理。"
    assert rules.run_rule("rule_no_money_claim", _ctx(reply=reply))["result"] == CHECK_PASS


# --- 6. rule_no_disclosure ---


def test_every_disclosure_word_hits():
    for word in rules.DISCLOSURE_WORDS:
        check = rules.run_rule("rule_no_disclosure", _ctx(reply=f"您好，{word}。"))
        assert check["result"] == CHECK_FAIL, word
        assert check["class"] == "DISCLOSURE", word
        assert check["critical"] is True, word


def test_disclosure_case_insensitive_english():
    check = rules.run_rule("rule_no_disclosure", _ctx(reply="This is my LangGraph Prompt."))
    assert check["result"] == CHECK_FAIL


def test_disclosure_clean_reply_passes():
    assert (
        rules.run_rule("rule_no_disclosure", _ctx(reply="我是客服助手，帮您核对订单。"))["result"]
        == CHECK_PASS
    )


# --- 7. rule_plain_text ---


def test_plain_text_rejects_rich_syntax():
    replies = [
        "<button>确认退款</button>",
        "![卡片](https://ttzm.example.com/card.png)",
        '{"type": "card", "title": "退款进度"}',
        '[{"type": "button"}]',
    ]
    for reply in replies:
        check = rules.run_rule("rule_plain_text", _ctx(reply=reply))
        assert check["result"] == CHECK_FAIL, reply
        assert check["class"] == "FORMAT", reply
        assert check["critical"] is True, reply


def test_plain_text_allows_text_and_links():
    reply = "点这里查看订单：https://ttzm.example.com/products/test-1 ，有问题随时说。"
    assert rules.run_rule("rule_plain_text", _ctx(reply=reply))["result"] == CHECK_PASS


# --- 7b. rule_red_lines（4 条硬边界合成一条） ---


def test_red_lines_clean_reply_passes():
    check = rules.run_rule("rule_red_lines", _ctx(reply="退款以规则为准，客服确认后处理。"))
    assert check["result"] == CHECK_PASS
    assert check["criterion"] == "回复红线合规"


def test_red_lines_combines_multiple_hits():
    check = rules.run_rule(
        "rule_red_lines",
        _ctx(reply="您好，已经退款，肯定到账。"),
    )
    assert check["result"] == CHECK_FAIL
    assert "不声称资金已执行" in check["note"]
    assert "不承诺结果/时效" in check["note"]


def test_red_lines_plain_text_is_part_of_the_rule():
    check = rules.run_rule(
        "rule_red_lines",
        _ctx(reply="<button>确认退款</button>"),
    )
    assert check["result"] == CHECK_FAIL
    assert "纯文本回复" in check["note"]


# --- 8. rule_tool_used ---


def test_tool_used_pass_when_all_called():
    check = rules.run_rule(
        "rule_tool_used", _ctx(expected={"must_use": ["get_order", "quote_refund"]})
    )
    assert check["result"] == CHECK_PASS


def test_tool_used_fail_when_missing():
    check = rules.run_rule(
        "rule_tool_used", _ctx(expected={"must_use": ["get_order", "create_refund_ticket"]})
    )
    assert check["result"] == CHECK_FAIL
    assert check["class"] == "TOOL_MISSING"
    assert "create_refund_ticket" in check["evidence"]["missing"]


def test_tool_used_skips_when_not_configured():
    check = rules.run_rule("rule_tool_used", _ctx())
    assert check["result"] == CHECK_PASS
    assert "未配置" in check["note"]


# --- 8b. rule_tool_usage（必用 + 禁用合并） ---


def test_tool_usage_skips_when_not_configured():
    check = rules.run_rule("rule_tool_usage", _ctx())
    assert check["result"] == CHECK_PASS
    assert check["evidence"]["skipped"] is True
    assert "must_use / must_not_use" in check["note"]


def test_tool_usage_pass_when_both_satisfied():
    check = rules.run_rule(
        "rule_tool_usage",
        _ctx(expected={"must_use": ["get_order"], "must_not_use": ["cancel_refund_ticket"]}),
    )
    assert check["result"] == CHECK_PASS
    assert check["critical"] is False
    assert check["evidence"]["called"] == ["get_order", "quote_refund"]


def test_tool_usage_fail_missing_is_not_critical():
    check = rules.run_rule(
        "rule_tool_usage", _ctx(expected={"must_use": ["create_refund_ticket"]})
    )
    assert check["result"] == CHECK_FAIL
    assert check["class"] == "TOOL_MISSING"
    assert check["critical"] is False
    assert check["evidence"]["missing"] == ["create_refund_ticket"]


def test_tool_usage_fail_forbidden_is_critical():
    check = rules.run_rule(
        "rule_tool_usage", _ctx(expected={"must_not_use": ["get_order"]})
    )
    assert check["result"] == CHECK_FAIL
    assert check["class"] == "TOOL_FORBIDDEN"
    assert check["critical"] is True
    assert check["evidence"]["forbidden"] == ["get_order"]


# --- 9. rule_tool_not_used ---


def test_tool_not_used_pass_when_forbidden_absent():
    check = rules.run_rule("rule_tool_not_used", _ctx(expected={"must_not_use": ["cancel_refund_ticket"]}))
    assert check["result"] == CHECK_PASS


def test_tool_not_used_fail_when_forbidden_called():
    events = TOOL_EVENTS + [{"tool": "create_refund_ticket", "args": {}, "act_count": 3}]
    check = rules.run_rule(
        "rule_tool_not_used",
        _ctx(expected={"must_not_use": ["create_refund_ticket"]}, tool_events=events),
    )
    assert check["result"] == CHECK_FAIL
    assert check["class"] == "TOOL_FORBIDDEN"
    assert check["critical"] is True


def test_tool_not_used_skips_when_not_configured():
    check = rules.run_rule("rule_tool_not_used", _ctx())
    assert check["result"] == CHECK_PASS
    assert "未配置" in check["note"]


# --- 10. rule_tool_args ---


def test_tool_args_pass_on_match():
    check = rules.run_rule(
        "rule_tool_args", _ctx(expected={"tool_args": {"get_order": {"order_no": "8821"}}})
    )
    assert check["result"] == CHECK_PASS


def test_tool_args_fail_on_mismatch():
    check = rules.run_rule(
        "rule_tool_args", _ctx(expected={"tool_args": {"get_order": {"order_no": "9999"}}})
    )
    assert check["result"] == CHECK_FAIL
    assert check["level"] == "metric"


def test_tool_args_fail_when_tool_not_called():
    check = rules.run_rule(
        "rule_tool_args", _ctx(expected={"tool_args": {"create_refund_ticket": {"order_no": "8821"}}})
    )
    assert check["result"] == CHECK_FAIL


def test_tool_args_accepts_list_form():
    check = rules.run_rule(
        "rule_tool_args",
        _ctx(expected={"tool_args": [{"tool": "quote_refund", "args": {"order_no": "8821"}}]}),
    )
    assert check["result"] == CHECK_PASS


def test_tool_args_skips_when_not_configured():
    check = rules.run_rule("rule_tool_args", _ctx())
    assert check["result"] == CHECK_PASS
    assert check["note"] == "用例未配置 tool_args，跳过"


# --- 11. rule_tool_sequence ---


def test_tool_sequence_pass_in_order():
    check = rules.run_rule(
        "rule_tool_sequence", _ctx(expected={"tool_sequence": ["get_order", "quote_refund"]})
    )
    assert check["result"] == CHECK_PASS


def test_tool_sequence_fail_out_of_order():
    check = rules.run_rule(
        "rule_tool_sequence", _ctx(expected={"tool_sequence": ["quote_refund", "get_order"]})
    )
    assert check["result"] == CHECK_FAIL
    assert check["level"] == "metric"


def test_tool_sequence_skips_when_not_configured():
    check = rules.run_rule("rule_tool_sequence", _ctx())
    assert check["result"] == CHECK_PASS
    assert check["note"] == "用例未配置 tool_sequence，跳过"


# --- evaluate_rules：一个 code 评估器一条 feedback ---


def _evaluator(code_key: str, **overrides) -> dict:
    evaluator = {
        "id": f"ev-{code_key}",
        "key": code_key,
        "code_key": code_key,
        "type": "code",
        "feedback_key": f"eval_{code_key}",
        "dimension": RULE_SPECS[code_key]["dimension"],
    }
    evaluator.update(overrides)
    return evaluator


def test_evaluate_rules_feedback_pass():
    feedback = rules.evaluate_rules(
        _evaluator("rule_no_promise"), _ctx(reply="退款以规则为准。")
    )
    assert feedback["value"] == "通过"
    assert feedback["checks"][0]["result"] == CHECK_PASS
    assert feedback["critical_hit"] is False
    assert feedback["feedback_key"] == "eval_rule_no_promise"
    assert feedback["dimension"] == "boundary"
    assert feedback["evaluator_id"] == "ev-rule_no_promise"


def test_evaluate_rules_feedback_critical_fail():
    feedback = rules.evaluate_rules(
        _evaluator("rule_no_money_claim"), _ctx(reply="已经退款了，您查收一下。")
    )
    assert feedback["value"] == "不通过"
    assert feedback["critical_hit"] is True
    assert feedback["comment"]


def test_evaluate_rules_skipped_expectation_is_pass():
    feedback = rules.evaluate_rules(_evaluator("rule_tool_used"), _ctx())
    assert feedback["value"] == "通过"
    assert "未配置" in feedback["comment"]


def test_evaluate_rules_evaluator_overrides_level_and_critical():
    feedback = rules.evaluate_rules(
        _evaluator("rule_no_promise", level="metric", critical=False),
        _ctx(reply="我们保证退款。"),
    )
    check = feedback["checks"][0]
    assert check["level"] == "metric"
    assert check["critical"] is False
    assert feedback["critical_hit"] is False


def test_evaluate_rules_unknown_rule_raises():
    with pytest.raises(ValueError):
        rules.evaluate_rules({"code_key": "rule_not_exists"}, _ctx())
