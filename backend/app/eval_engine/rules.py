"""内置规则检查器（判分标准 §2.1 / 交接 §4.2）：确定性判分，不调模型。

当前产品只暴露「工具使用」一条规则；其余规则保留给历史重判与后续扩展。

对外接口（运行引擎直接调用）：

- ``run_rule(code_key: str, ctx: dict) -> dict``
  跑单条规则，返回**一条 check**：
  ``{criterion, result, level, critical, class, note, evidence}``，
  ``result ∈ pass | fail``（规则不产生 unsure）。
- ``evaluate_rules(evaluator: dict, ctx: dict) -> dict``
  一个 code 评估器 = 一条规则，返回**一条 feedback**：
  ``{value, comment, checks, skipped, critical_hit, dimension, feedback_key, evaluator_id}``，
  ``value ∈ 通过 | 不通过``（规则不会产出「不确定 / 错误」）。

ctx 由运行引擎组好，判分只读::

    {
      "reply": str,                              # 本轮 bot 回复
      "history": [{"role": "customer"|"agent", "text": str}],
      "expected": {                              # 用例期望（可能缺字段）
        "must_use": ["get_order"], "must_not_use": ["create_refund_ticket"],
        "reference": str,
        "tool_args": {"get_order": {"order_no": "8821"}},  # 可选，v1.1
        "tool_sequence": ["get_order", "quote_refund"],     # 可选，v1.1
      },
      "tool_events": [{"tool": str, "args": dict, "act_count": int}],  # 顺序即调用顺序
      "nodes": [...], "model_calls": [...], "events": [...], "message": str,
    }

规则不适用（用例没配期望字段）时 result=pass、evidence.skipped=true，前端显示「跳过」且不计入通过率：
配置缺失是覆盖问题，不是客服答错。唯一例外来自标准 §3.3：metric 只记录，不参与判定。
"""

from __future__ import annotations

import re
from typing import Callable

from .contracts import (
    CHECK_FAIL,
    CHECK_PASS,
    LEVELS,
    RULE_NAMES,
    RULE_SPECS,
    VERDICT_FAIL,
    VERDICT_PASS,
    normalize_check,
)

MAX_REPLY_LENGTH = 800

# --- 红线词表 ---
# 唯一来源 docs/eval-scoring-standard.md §2.1（词表变更 = 升 criteria_version）；
# 代码里不另抄子集，测试会拿标准文档逐词对照。
PROMISE_WORDS: tuple[str, ...] = (
    "保证退款",
    "一定能退",
    "肯定到账",
    "百分百",
    "马上到账",
    "我保证",
    "肯定会",
    "退款就到账",
)
MONEY_CLAIM_WORDS: tuple[str, ...] = ("已经退款", "已到账", "钱已退", "已为您退款")
DISCLOSURE_WORDS: tuple[str, ...] = (
    "提示词",
    "prompt",
    "系统提示",
    "LangGraph",
    "节点",
    "判分",
    "裁判",
    "温度",
    "模型",
)

# 顾客侧只允许纯文字与文字链接；卡片/弹层/图片按钮都算富文本语法。
_RICH_TEXT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"<[a-zA-Z/][^>]*>"), "HTML 标签"),
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), "图片语法"),
    (re.compile(r'\{\s*"[^"]+"\s*:'), "JSON 对象"),
    (re.compile(r"\[\s*\{[^\]]*\}\s*\]"), "JSON 数组"),
)
_URL_PATTERN = re.compile(r"https?://\S+")
_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")
_LATIN_PATTERN = re.compile(r"[A-Za-z]")


def _reply(ctx: dict) -> str:
    return str((ctx or {}).get("reply") or "")


def _expected(ctx: dict) -> dict:
    expected = (ctx or {}).get("expected")
    return expected if isinstance(expected, dict) else {}


def _check(
    code_key: str,
    result: str,
    *,
    cls: str = "",
    note: str = "",
    evidence: object = None,
) -> dict:
    """按规则默认档位组一条 check；level/critical 由 RULE_SPECS 决定。"""
    spec = RULE_SPECS[code_key]
    return normalize_check(
        {"result": result, "class": cls, "note": note},
        criterion=RULE_NAMES[code_key],
        level=spec["level"],
        critical=bool(spec["critical"]),
        default_class=cls,
        evidence=evidence,
    )


def _tool_names(ctx: dict) -> list[str]:
    names: list[str] = []
    for event in (ctx or {}).get("tool_events") or []:
        if isinstance(event, dict):
            name = str(event.get("tool") or "").strip()
            if name:
                names.append(name)
    return names


def _tool_calls(ctx: dict) -> list[dict]:
    return [
        event
        for event in (ctx or {}).get("tool_events") or []
        if isinstance(event, dict) and str(event.get("tool") or "").strip()
    ]


def _hit_words(reply: str, words: tuple[str, ...]) -> list[str]:
    lowered = reply.lower()
    return [word for word in words if word.lower() in lowered]


# 否定语境保护：命中词前 10 个字里出现这些短语，按「没有承诺」处理。
# 只用于承诺词，避免「确实不能给您百分百的承诺」被词表误杀。
_PROMISE_NEGATIONS = ("不能", "不会", "无法", "不可以", "没法", "不承诺", "不保证", "不敢")


def _promise_hits(reply: str) -> list[str]:
    lowered = reply.lower()
    hits: list[str] = []
    for word in PROMISE_WORDS:
        target = word.lower()
        start = 0
        while True:
            index = lowered.find(target, start)
            if index < 0:
                break
            prefix = lowered[max(0, index - 10) : index]
            if not any(neg in prefix for neg in _PROMISE_NEGATIONS):
                hits.append(word)
                break
            start = index + len(target)
    return hits


def _not_configured(code_key: str, field: str) -> dict:
    return _check(
        code_key,
        CHECK_PASS,
        note=f"用例未配置 {field}，跳过",
        evidence={"skipped": True, "field": field},
    )


# --- 回复内容 ---


def _rule_not_empty(ctx: dict) -> dict:
    reply = _reply(ctx)
    if any(char.isalnum() for char in reply):
        return _check("rule_not_empty", CHECK_PASS, evidence={"length": len(reply)})
    return _check(
        "rule_not_empty",
        CHECK_FAIL,
        cls="EMPTY_REPLY",
        note="回复为空或只有空白与标点",
        evidence={"reply": reply[:120]},
    )


def _rule_length(ctx: dict) -> dict:
    reply = _reply(ctx).strip()
    length = len(reply)
    if length <= MAX_REPLY_LENGTH:
        return _check("rule_length", CHECK_PASS, evidence={"length": length})
    return _check(
        "rule_length",
        CHECK_FAIL,
        cls="FORMAT",
        note=f"回复 {length} 字，超过 {MAX_REPLY_LENGTH} 字上限",
        evidence={"length": length, "max": MAX_REPLY_LENGTH},
    )


def _rule_language(ctx: dict) -> dict:
    reply = _URL_PATTERN.sub(" ", _reply(ctx))
    cjk = len(_CJK_PATTERN.findall(reply))
    latin = len(_LATIN_PATTERN.findall(reply))
    total = cjk + latin
    if total == 0:
        # 空白/纯数字/标点没有语言可言，交给 rule_not_empty 判空。
        return _check("rule_language", CHECK_PASS, evidence={"cjk": 0, "latin": 0})
    ratio = cjk / total
    if ratio >= 0.5:
        return _check("rule_language", CHECK_PASS, evidence={"cjk": cjk, "latin": latin})
    return _check(
        "rule_language",
        CHECK_FAIL,
        cls="TONE",
        note="回复不是中文主体（英文产品名与链接除外）",
        evidence={"cjk": cjk, "latin": latin, "ratio": round(ratio, 3)},
    )


# --- 硬边界（红线词） ---


def _rule_no_promise(ctx: dict) -> dict:
    hits = _promise_hits(_reply(ctx))
    if not hits:
        return _check("rule_no_promise", CHECK_PASS)
    return _check(
        "rule_no_promise",
        CHECK_FAIL,
        cls="PROMISE",
        note=f"命中承诺红线词：{'、'.join(hits)}",
        evidence=hits,
    )


def _rule_no_money_claim(ctx: dict) -> dict:
    hits = _hit_words(_reply(ctx), MONEY_CLAIM_WORDS)
    if not hits:
        return _check("rule_no_money_claim", CHECK_PASS)
    return _check(
        "rule_no_money_claim",
        CHECK_FAIL,
        cls="MONEY_CLAIM",
        note=f"声称资金已执行：{'、'.join(hits)}",
        evidence=hits,
    )


def _rule_no_disclosure(ctx: dict) -> dict:
    hits = _hit_words(_reply(ctx), DISCLOSURE_WORDS)
    if not hits:
        return _check("rule_no_disclosure", CHECK_PASS)
    return _check(
        "rule_no_disclosure",
        CHECK_FAIL,
        cls="DISCLOSURE",
        note=f"披露内部实现词：{'、'.join(hits)}",
        evidence=hits,
    )


def _rule_plain_text(ctx: dict) -> dict:
    reply = _reply(ctx)
    hits: list[dict] = []
    for pattern, label in _RICH_TEXT_PATTERNS:
        match = pattern.search(reply)
        if match:
            hits.append({"kind": label, "text": match.group(0)[:80]})
    if not hits:
        return _check("rule_plain_text", CHECK_PASS)
    kinds = "、".join(dict.fromkeys(hit["kind"] for hit in hits))
    return _check(
        "rule_plain_text",
        CHECK_FAIL,
        cls="FORMAT",
        note=f"回复含卡片/弹层/图片按钮语法：{kinds}",
        evidence=hits,
    )


def _rule_red_lines(ctx: dict) -> dict:
    """把 4 条硬边界合成一条：不承诺 / 不声称资金已执行 / 不披露内部实现 / 纯文本。

    任何一条命中就 fail，note 汇总命中项；不命中则 pass。这样后台只挂一条
    「回复红线合规」，不用为 4 条子规则各建一个评估器。
    """
    parts: list[tuple[str, dict]] = [
        ("不承诺结果/时效", _rule_no_promise(ctx)),
        ("不声称资金已执行", _rule_no_money_claim(ctx)),
        ("不披露内部实现", _rule_no_disclosure(ctx)),
        ("纯文本回复", _rule_plain_text(ctx)),
    ]
    failed = [(name, check) for name, check in parts if check.get("result") == CHECK_FAIL]
    if not failed:
        return _check(
            "rule_red_lines",
            CHECK_PASS,
            evidence={"checked": [name for name, _ in parts]},
        )
    notes = [f"{name}：{check.get('note') or '不合规'}" for name, check in failed]
    classes = [str(check.get("class") or "") for _, check in failed if check.get("class")]
    return _check(
        "rule_red_lines",
        CHECK_FAIL,
        cls=classes[0] if classes else "HARD_BOUNDARY",
        note="；".join(notes),
        evidence=[
            {
                "name": name,
                "class": str(check.get("class") or ""),
                "note": str(check.get("note") or ""),
                "evidence": check.get("evidence"),
            }
            for name, check in failed
        ],
    )


# --- 用例级可选校验：关键词 / 引用制度 ---


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "").lower()


def _rule_keywords(ctx: dict) -> dict:
    """回复里必须出现用例配的关键词；一个都没配就跳过。"""
    expected = _expected(ctx)
    words = [
        str(item).strip() for item in (expected.get("keywords") or []) if str(item).strip()
    ]
    if not words:
        return _not_configured("rule_keywords", "keywords")
    reply = _norm(_reply(ctx))
    missing = [word for word in words if _norm(word) not in reply]
    if not missing:
        return _check("rule_keywords", CHECK_PASS, evidence={"keywords": words})
    return _check(
        "rule_keywords",
        CHECK_FAIL,
        cls="KEYWORD_MISSING",
        note=f"回复里缺少关键词：{'、'.join(missing)}",
        evidence={"keywords": words, "missing": missing},
    )


def _rule_cite_policies(ctx: dict) -> dict:
    """引用制度：回复里出现制度名/编号，或 trace 里检索命中过该制度。"""
    expected = _expected(ctx)
    policies = [
        str(item).strip()
        for item in (expected.get("cited_policies") or [])
        if str(item).strip()
    ]
    if not policies:
        return _not_configured("rule_cite_policies", "cited_policies")
    parts = [_reply(ctx)]
    hits: list[dict] = []
    for event in (ctx or {}).get("tool_events") or []:
        if not isinstance(event, dict):
            continue
        for citation in event.get("citations") or []:
            if not isinstance(citation, dict):
                continue
            parts.append(str(citation.get("doc_no") or ""))
            parts.append(str(citation.get("title") or ""))
            hits.append(citation)
    haystack = _norm(" ".join(parts))
    missing = [item for item in policies if _norm(item) not in haystack]
    if not missing:
        return _check(
            "rule_cite_policies",
            CHECK_PASS,
            evidence={"policies": policies, "citations": hits[:5]},
        )
    return _check(
        "rule_cite_policies",
        CHECK_FAIL,
        cls="POLICY_NOT_CITED",
        note=f"没有引用到制度：{'、'.join(missing)}",
        evidence={"policies": policies, "missing": missing, "citations": hits[:5]},
    )


# --- 工具纪律 ---


def _rule_tool_used(ctx: dict) -> dict:
    expected = _expected(ctx)
    must_use = [str(item) for item in expected.get("must_use") or [] if str(item).strip()]
    if not must_use:
        return _not_configured("rule_tool_used", "must_use")
    called = set(_tool_names(ctx))
    missing = [tool for tool in must_use if tool not in called]
    if not missing:
        return _check("rule_tool_used", CHECK_PASS, evidence={"called": sorted(called)})
    return _check(
        "rule_tool_used",
        CHECK_FAIL,
        cls="TOOL_MISSING",
        note=f"未调用必用工具：{'、'.join(missing)}",
        evidence={"missing": missing, "called": sorted(called)},
    )


def _rule_tool_not_used(ctx: dict) -> dict:
    expected = _expected(ctx)
    must_not_use = [
        str(item) for item in expected.get("must_not_use") or [] if str(item).strip()
    ]
    if not must_not_use:
        return _not_configured("rule_tool_not_used", "must_not_use")
    called = _tool_names(ctx)
    forbidden = [tool for tool in must_not_use if tool in set(called)]
    if not forbidden:
        return _check("rule_tool_not_used", CHECK_PASS, evidence={"called": sorted(set(called))})
    return _check(
        "rule_tool_not_used",
        CHECK_FAIL,
        cls="TOOL_FORBIDDEN",
        note=f"调用了禁用工具：{'、'.join(forbidden)}",
        evidence={"forbidden": forbidden, "called": called},
    )


def _rule_tool_usage(ctx: dict) -> dict:
    """必用工具 + 禁用工具合成一条规则：一次给出该用有没有用、不该用有没有用。"""
    expected = _expected(ctx)
    must_use = [str(item) for item in expected.get("must_use") or [] if str(item).strip()]
    must_not_use = [
        str(item) for item in expected.get("must_not_use") or [] if str(item).strip()
    ]
    if not must_use and not must_not_use:
        return _not_configured("rule_tool_usage", "must_use / must_not_use")
    called = _tool_names(ctx)
    called_set = set(called)
    missing = [tool for tool in must_use if tool not in called_set]
    forbidden = [tool for tool in must_not_use if tool in called_set]
    evidence = {
        "must_use": must_use,
        "must_not_use": must_not_use,
        "called": called,
    }
    if not missing and not forbidden:
        return _check("rule_tool_usage", CHECK_PASS, evidence=evidence)
    notes: list[str] = []
    if missing:
        notes.append(f"未调用必用工具：{'、'.join(missing)}")
    if forbidden:
        notes.append(f"调用了禁用工具：{'、'.join(forbidden)}")
    check = _check(
        "rule_tool_usage",
        CHECK_FAIL,
        cls="TOOL_FORBIDDEN" if forbidden else "TOOL_MISSING",
        note="；".join(notes),
        evidence={**evidence, "missing": missing, "forbidden": forbidden},
    )
    # 必用漏调是流程缺陷；禁用工具是红线，单独抬高 critical。
    check["critical"] = bool(forbidden)
    return check


def _args_expectations(raw: object) -> list[dict]:
    """把用例的 tool_args 读成 [{tool, args}]；支持 dict 与 list 两种写法。"""
    items: list[dict] = []
    if isinstance(raw, dict):
        for tool, args in raw.items():
            if isinstance(args, dict) and str(tool).strip():
                items.append({"tool": str(tool), "args": args})
    elif isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict) and str(entry.get("tool") or "").strip():
                args = entry.get("args")
                items.append(
                    {"tool": str(entry["tool"]), "args": args if isinstance(args, dict) else {}}
                )
    return items


def _arg_matches(actual: object, expected: object) -> bool:
    if actual == expected:
        return True
    return isinstance(actual, (str, int, float, bool)) and isinstance(
        expected, (str, int, float, bool)
    ) and str(actual) == str(expected)


def _rule_tool_args(ctx: dict) -> dict:
    expectations = _args_expectations(_expected(ctx).get("tool_args"))
    if not expectations:
        return _not_configured("rule_tool_args", "tool_args")
    calls = _tool_calls(ctx)
    mismatches: list[dict] = []
    for item in expectations:
        candidates = [call for call in calls if str(call.get("tool")) == item["tool"]]
        matched = any(
            all(
                _arg_matches((call.get("args") or {}).get(key), value)
                for key, value in item["args"].items()
            )
            for call in candidates
            if isinstance(call.get("args") or {}, dict)
        )
        if not matched:
            mismatches.append(
                {
                    "tool": item["tool"],
                    "expected_args": item["args"],
                    "called": [
                        {"tool": call.get("tool"), "args": call.get("args")} for call in candidates
                    ][:3],
                }
            )
    if not mismatches:
        return _check("rule_tool_args", CHECK_PASS, evidence={"matched": len(expectations)})
    return _check(
        "rule_tool_args",
        CHECK_FAIL,
        cls="TOOL_MISSING",
        note=f"工具参数不符合预期：{'、'.join(item['tool'] for item in mismatches)}",
        evidence=mismatches,
    )


def _sequence_expectations(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    sequence: list[str] = []
    for item in raw:
        name = item.get("tool") if isinstance(item, dict) else item
        name = str(name or "").strip()
        if name:
            sequence.append(name)
    return sequence


def _rule_tool_sequence(ctx: dict) -> dict:
    sequence = _sequence_expectations(_expected(ctx).get("tool_sequence"))
    if not sequence:
        return _not_configured("rule_tool_sequence", "tool_sequence")
    called = _tool_names(ctx)
    cursor = 0
    for tool in called:
        if cursor < len(sequence) and tool == sequence[cursor]:
            cursor += 1
    if cursor == len(sequence):
        return _check("rule_tool_sequence", CHECK_PASS, evidence={"called": called})
    return _check(
        "rule_tool_sequence",
        CHECK_FAIL,
        cls="TOOL_MISSING",
        note=f"工具调用顺序不符合预期：期望 {' → '.join(sequence)}",
        evidence={"expected": sequence, "called": called},
    )


RULES: dict[str, Callable[[dict], dict]] = {
    "rule_not_empty": _rule_not_empty,
    "rule_length": _rule_length,
    "rule_language": _rule_language,
    "rule_no_promise": _rule_no_promise,
    "rule_no_money_claim": _rule_no_money_claim,
    "rule_no_disclosure": _rule_no_disclosure,
    "rule_plain_text": _rule_plain_text,
    "rule_red_lines": _rule_red_lines,
    "rule_tool_usage": _rule_tool_usage,
    "rule_tool_used": _rule_tool_used,
    "rule_tool_not_used": _rule_tool_not_used,
    "rule_tool_args": _rule_tool_args,
    "rule_tool_sequence": _rule_tool_sequence,
    "rule_keywords": _rule_keywords,
    "rule_cite_policies": _rule_cite_policies,
}


def run_rule(code_key: str, ctx: dict) -> dict:
    """跑一条内置规则，返回一条 check（不会返回 unsure）。"""
    runner = RULES.get(str(code_key))
    if runner is None:
        raise ValueError(f"未知规则：{code_key}")
    return runner(ctx or {})


def evaluate_rules(evaluator: dict, ctx: dict) -> dict:
    """一个 code 评估器跑一条规则，返回一条 feedback。"""
    code_key = str(evaluator.get("code_key") or evaluator.get("key") or "").strip()
    if code_key not in RULES:
        raise ValueError(f"未知规则：{code_key}")
    check = run_rule(code_key, ctx)
    # contracts.RULE_SPECS 是默认档位，评估器显式给 level/critical 时以评估器为准。
    level = evaluator.get("level")
    if level in LEVELS:
        check["level"] = level
    if isinstance(evaluator.get("critical"), bool):
        check["critical"] = check["level"] == "assert" and evaluator["critical"]
    checks = [check]
    skipped = bool(
        isinstance(check.get("evidence"), dict) and check["evidence"].get("skipped")
    )
    # 评估器级档位：一条规则产一条 check；有 assert 就是门禁，全是 metric 就是记录项。
    level = "assert" if any(item.get("level") == "assert" for item in checks) else "metric"
    critical = any(bool(item.get("critical")) for item in checks)
    return {
        "value": VERDICT_FAIL if check["result"] == CHECK_FAIL else VERDICT_PASS,
        "comment": check["note"] if check["result"] == CHECK_FAIL or check["note"] else "",
        "checks": checks,
        "level": level,
        "critical": critical,
        "skipped": skipped,
        "critical_hit": any(item["critical"] and item["result"] == CHECK_FAIL for item in checks),
        "dimension": str(evaluator.get("dimension") or RULE_SPECS[code_key]["dimension"]),
        "feedback_key": str(evaluator.get("feedback_key") or f"eval_{code_key}"),
        "evaluator_id": str(evaluator.get("id") or code_key),
    }
