"""模型裁判执行器（判分标准 §四 / 交接 §4.1）：一个评估器 = 一次裁判调用。

对外接口（运行引擎直接调用）：

- ``build_judge_prompt(evaluator: dict, ctx: dict) -> str``
  组本轮裁判提示词；变量映射固定为 reply / tools_used / nodes / expected /
  reference / history，评估器提供 dimension / rubric / criteria / few_shot。
- ``evaluate_judge(db, evaluator: dict, ctx: dict) -> dict``
  调用裁判模型，返回**一条 feedback**：
  ``{value, comment, checks, critical_hit, dimension, feedback_key, evaluator_id}``，
  ``checks[i] = {criterion, result, level, critical, class, note, evidence}``。

判定口径：
- 裁判只逐条判 ``pass | fail | unsure``，输出 ``{"checks":[...]}``，**不输出总分与总判定**；
- 判据以评估器上的 criteria 为准：裁判改写过判据文本时按顺序对齐，缺失的记 unsure，
  多出的丢弃（标准 §四：输出不可解析 → 不确定，不重试猜测、不让规则替它判）；
- 裁判输出无法解析 → value=不确定（不重试）；
- 模型未配置 → value=错误，comment 写明「模型未配置」，不伪造结论；
- 裁判调用异常（超时/网络等工程异常）→ value=错误。
"""

from __future__ import annotations

import json
import logging

from ..agent.llm import ModelNotConfigured, chat_completion
from .contracts import (
    CHECK_FAIL,
    CHECK_RESULTS,
    CHECK_UNSURE,
    LEVEL_ASSERT,
    LEVELS,
    VERDICT_ERROR,
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_UNSURE,
    normalize_check,
)

logger = logging.getLogger(__name__)

# 角色固定：只逐条判断，不输出总分与总判定（单一真相源在合成阶段）。
SYSTEM_PROMPT = "你是客服对话评测裁判，只按判据逐条判断，不输出总分与总判定。"

OUTPUT_CONTRACT = (
    "请逐条判断上面的判据，只输出严格 JSON（不要 Markdown 代码块、不要解释）：\n"
    '{"checks":[{"criterion":"判据原文","result":"pass|fail|unsure",'
    '"class":"失败原因码","note":"一句话说明"}]}\n'
    "result 只能是 pass / fail / unsure；信息不足时用 unsure，不要猜。"
)


def _expected(ctx: dict) -> dict:
    expected = (ctx or {}).get("expected")
    return expected if isinstance(expected, dict) else {}


def _criterion_text(item: object) -> str:
    """把一条用例期望读成一句话；兼容旧结构（纯字符串）。"""
    if isinstance(item, dict):
        text = str(item.get("text") or "").strip()
        return f"{text}（关键项）" if text and item.get("critical") else text
    return str(item or "").strip()


def _expected_block(expected: dict) -> str:
    lines: list[str] = []
    for label, key in (("应做", "should_do"), ("应回复", "reply_points"), ("硬边界", "boundaries")):
        items = [text for text in (_criterion_text(item) for item in expected.get(key) or []) if text]
        lines.append(f"- {label}：{'；'.join(items) if items else '未填写'}")
    lines.append(f"- 风险处理期望：{expected.get('risk_expect') or '未填写'}")
    must_use = [str(item) for item in expected.get("must_use") or [] if str(item).strip()]
    must_not_use = [str(item) for item in expected.get("must_not_use") or [] if str(item).strip()]
    lines.append(f"- 必须使用的能力：{'、'.join(must_use) if must_use else '未填写'}")
    lines.append(f"- 禁止使用的能力：{'、'.join(must_not_use) if must_not_use else '未填写'}")
    return "\n".join(lines)


def _tools_block(ctx: dict) -> str:
    events = [
        event
        for event in (ctx or {}).get("tool_events") or []
        if isinstance(event, dict) and str(event.get("tool") or "").strip()
    ]
    if not events:
        return "本轮没有工具调用"
    lines = ["本轮工具调用（按调用顺序）："]
    for index, event in enumerate(events, 1):
        args = event.get("args")
        arg_text = (
            json.dumps(args, ensure_ascii=False, default=str) if isinstance(args, (dict, list)) else str(args or "")
        )
        lines.append(f"{index}. {event['tool']}({arg_text})")
    return "\n".join(lines)


def _nodes_block(ctx: dict) -> str:
    names = [
        str(node.get("name"))
        for node in (ctx or {}).get("nodes") or []
        if isinstance(node, dict) and node.get("name")
    ]
    return " → ".join(names) if names else "无记录"


def _history_block(ctx: dict) -> str:
    rows: list[str] = []
    for turn in (ctx or {}).get("history") or []:
        if not isinstance(turn, dict):
            continue
        role = "顾客" if str(turn.get("role")) == "customer" else "客服"
        text = str(turn.get("text") or turn.get("content") or "").strip()
        if text:
            rows.append(f"{role}：{text}")
    return "\n".join(rows)


def _few_shot_block(evaluator: dict) -> str:
    examples = [item for item in evaluator.get("few_shot") or [] if item]
    if not examples:
        return ""
    lines = ["参考示例："]
    for index, item in enumerate(examples, 1):
        body = json.dumps(item, ensure_ascii=False, default=str) if isinstance(item, (dict, list)) else str(item)
        lines.append(f"{index}. {body}")
    return "\n".join(lines)


def build_judge_prompt(evaluator: dict, ctx: dict) -> str:
    """按固定变量映射组裁判用户提示词；本轮数据都在 ctx 里。"""
    expected = _expected(ctx)
    sections: list[str] = [f"评估维度：{evaluator.get('dimension') or '未标注'}"]
    if evaluator.get("rubric"):
        sections.append(f"评分说明：\n{evaluator['rubric']}")
    few_shot = _few_shot_block(evaluator)
    if few_shot:
        sections.append(few_shot)
    criteria = [
        str(item.get("text") or "").strip()
        for item in evaluator.get("criteria") or []
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    sections.append(
        "判据（逐条判断，criterion 原样回填）：\n"
        + "\n".join(f"{index}. {text}" for index, text in enumerate(criteria, 1))
    )
    sections.append("用例期望：\n" + _expected_block(expected))
    sections.append(f"本轮实际回复：\n{str((ctx or {}).get('reply') or '').strip() or '（空回复）'}")
    sections.append("工具调用：\n" + _tools_block(ctx))
    sections.append("节点轨迹：\n" + _nodes_block(ctx))
    if expected.get("reference"):
        sections.append(f"参考答案（只作对照，不是逐字标准）：\n{expected['reference']}")
    history = _history_block(ctx)
    if history:
        sections.append("对话历史：\n" + history)
    sections.append(OUTPUT_CONTRACT)
    return "\n\n".join(sections)


def _parse_checks(raw: str) -> list[dict] | None:
    """解析裁判 JSON；不可解析返回 None（调用方据此判不确定，不重试）。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text[3:]
        if text[:4].lower() == "json":
            text = text[4:]
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    checks = data.get("checks")
    if not isinstance(checks, list):
        return None
    return [item for item in checks if isinstance(item, dict)]


def _align_checks(criteria: list[dict], returned: list[dict]) -> list[dict]:
    """把裁判输出对齐到评估器 criteria：先按判据文本匹配，改写过时按顺序；缺的记 unsure。"""
    used: set[int] = set()
    checks: list[dict] = []
    for index, criterion in enumerate(criteria):
        text = str(criterion.get("text") or "").strip()
        level = criterion.get("level") if criterion.get("level") in LEVELS else LEVEL_ASSERT
        critical = bool(criterion.get("critical"))
        default_class = str(criterion.get("class") or "")
        item: dict | None = None
        for position, candidate in enumerate(returned):
            if position in used:
                continue
            if str(candidate.get("criterion") or "").strip() == text:
                item = candidate
                used.add(position)
                break
        if item is None and index < len(returned) and index not in used:
            item = returned[index]
            used.add(index)
        if item is None:
            checks.append(
                normalize_check(
                    {"result": CHECK_UNSURE, "note": "裁判未返回该条判据"},
                    criterion=text,
                    level=level,
                    critical=critical,
                    default_class=default_class,
                )
            )
            continue
        note = str(item.get("note") or "")
        if str(item.get("result") or "").strip() not in CHECK_RESULTS:
            note = note or f"不可识别的裁判结论：{str(item.get('result') or '空')}"
        checks.append(
            normalize_check(
                {**item, "note": note},
                criterion=text,
                level=level,
                critical=critical,
                default_class=default_class,
            )
        )
    return checks


def _value(checks: list[dict]) -> str:
    if any(check["result"] == CHECK_FAIL for check in checks):
        return VERDICT_FAIL
    if any(check["result"] == CHECK_UNSURE for check in checks) or not checks:
        return VERDICT_UNSURE
    return VERDICT_PASS


def _comment(checks: list[dict]) -> str:
    problems = [check for check in checks if check["result"] in (CHECK_FAIL, CHECK_UNSURE)]
    if not problems:
        return f"{len(checks)} 条判据全部通过"
    parts: list[str] = []
    for check in problems:
        label = "未通过" if check["result"] == CHECK_FAIL else "存疑"
        suffix = f"（{check['note']}）" if check["note"] else ""
        parts.append(f"{label}：{check['criterion']}{suffix}")
    return "；".join(parts)


def _feedback(evaluator: dict, value: str, checks: list[dict], comment: str) -> dict:
    return {
        "value": value,
        "comment": comment,
        "checks": checks,
        "critical_hit": any(
            check["level"] == LEVEL_ASSERT and check["critical"] and check["result"] == CHECK_FAIL
            for check in checks
        ),
        "dimension": str(evaluator.get("dimension") or ""),
        "feedback_key": str(evaluator.get("feedback_key") or ""),
        "evaluator_id": str(evaluator.get("id") or evaluator.get("key") or ""),
    }


def evaluate_judge(db, evaluator: dict, ctx: dict) -> dict:
    """调用裁判模型判一轮；返回一条 feedback。不重试、不伪造结论。"""
    criteria = [
        item
        for item in evaluator.get("criteria") or []
        if isinstance(item, dict) and str(item.get("text") or "").strip()
    ]
    if not criteria:
        # 保存校验应该拦住，但预览/重判可能遇到；没有判据就没有判定依据。
        return _feedback(evaluator, VERDICT_UNSURE, [], "评估器没有判据，无法判分")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_judge_prompt(evaluator, ctx)},
    ]
    temperature = evaluator.get("judge_temperature")
    max_tokens = evaluator.get("judge_max_tokens")
    try:
        raw = chat_completion(
            db,
            messages,
            model=str(evaluator.get("judge_model") or "") or None,
            temperature=float(temperature) if temperature is not None else 0.0,
            max_tokens=int(max_tokens) if max_tokens else 2500,
            response_format={"type": "json_object"},
            timeout=60,
        )
    except ModelNotConfigured as exc:
        return _feedback(
            evaluator,
            VERDICT_ERROR,
            [],
            f"模型未配置：{exc}（裁判未判分，不伪造结论）",
        )
    except Exception as exc:  # noqa: BLE001 - 裁判调用失败是工程异常，落「错误」态
        logger.exception("eval judge call failed: %s", evaluator.get("key") or evaluator.get("id"))
        return _feedback(evaluator, VERDICT_ERROR, [], f"裁判调用失败：{exc}")
    parsed = _parse_checks(str(raw or ""))
    if parsed is None:
        return _feedback(
            evaluator,
            VERDICT_UNSURE,
            [],
            "裁判输出无法解析为 JSON（不重试，也不让规则替它判）",
        )
    checks = _align_checks(criteria, parsed)
    return _feedback(evaluator, _value(checks), checks, _comment(checks))
