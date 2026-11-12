"""模型裁判执行器（LangSmith 式）：一个评估器 = 一段提示词 + 单一 verdict。

对外接口（运行引擎直接调用）：

- ``build_judge_prompt(evaluator: dict, ctx: dict) -> str``
  组本轮裁判提示词：提示词正文（rubric）+ 上下文块 + few-shot（如有）+ 输出契约。
  上下文块固定含：用例期望、本轮回复、工具调用（名 + 参数 + 顺序）、节点轨迹、
  参考答案、对话历史（末条是本轮顾客输入）；不传内部推理（model_calls 不进提示词）。
- ``evaluate_judge(db, evaluator: dict, ctx: dict) -> dict``
  调用裁判模型，返回**一条 feedback**：
  ``{value, comment, checks: [], critical_hit: False, dimension, feedback_key,
  evaluator_id}``（checks 恒为空数组、critical_hit 恒 False，字段保留兼容前端）。

判定口径：
- 裁判只输出 ``{"verdict": "pass|fail|unsure", "reason": "一句话说明"}``；
  verdict 映射：pass→通过、fail→不通过、unsure→不确定；
- 输出不可解析（JSON 坏掉或 verdict 不可识别）→ value=不确定，comment 写明
  「裁判输出无法解析」，不重试猜测、不让规则替它判；
- 模型未配置 → value=错误，comment 写明「模型未配置」，不伪造结论；
- 裁判调用异常（超时/网络等工程异常）→ value=错误。
"""

from __future__ import annotations

import json
import logging

from ..agent.llm import ModelNotConfigured, chat_completion
from .contracts import VERDICT_ERROR, VERDICT_FAIL, VERDICT_PASS, VERDICT_UNSURE

logger = logging.getLogger(__name__)

# 角色固定：按评分说明只给一个结论，不输出多余内容。
SYSTEM_PROMPT = "你是客服对话评测裁判，按评分说明判断机器人本轮回复，只给出一个结论。"

OUTPUT_CONTRACT = (
    "只输出严格 JSON（不要 Markdown 代码块、不要解释）：\n"
    '{"verdict": "pass|fail|unsure", "reason": "一句话说明"}\n'
    "verdict 只能是 pass / fail / unsure；信息不足时用 unsure，不要猜。"
)

VERDICT_MAP = {"pass": VERDICT_PASS, "fail": VERDICT_FAIL, "unsure": VERDICT_UNSURE}

DEFAULT_RUBRIC = "判断机器人本轮回复是否满足用例期望。"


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
    # 本轮输入是对话的最后一句，裁判判「回复是否回应了它」必须看得到。
    message = str((ctx or {}).get("message") or "").strip()
    if message:
        rows.append(f"顾客（本轮输入）：{message}")
    return "\n".join(rows)


def _few_shot_block(ctx: dict, evaluator: dict) -> str:
    """参考示例：优先用例的 few_shot（含人工纠错攒的），为空回落评估器存量。"""
    examples = [item for item in ((ctx or {}).get("few_shot") or []) if item]
    if not examples:
        examples = [item for item in (evaluator.get("few_shot") or []) if item]
    if not examples:
        return ""
    lines = ["参考示例："]
    for index, item in enumerate(examples, 1):
        if isinstance(item, dict):
            lines.append(
                f"示例 {index}｜输入：{str(item.get('input') or '').strip() or '—'}"
                f"｜回复：{str(item.get('output') or '').strip() or '—'}"
                f"｜结论：{str(item.get('verdict') or '').strip() or '—'}"
                f"｜理由：{str(item.get('reason') or '').strip() or '—'}"
            )
        else:
            lines.append(f"示例 {index}｜{item}")
    return "\n".join(lines)


def build_judge_prompt(evaluator: dict, ctx: dict) -> str:
    """组裁判用户提示词：提示词正文 + 上下文块 + few-shot + 输出契约。"""
    expected = _expected(ctx)
    sections: list[str] = [str(evaluator.get("rubric") or "").strip() or DEFAULT_RUBRIC]
    sections.append("用例期望：\n" + _expected_block(expected))
    sections.append(f"本轮实际回复：\n{str((ctx or {}).get('reply') or '').strip() or '（空回复）'}")
    sections.append("工具调用：\n" + _tools_block(ctx))
    sections.append("节点轨迹：\n" + _nodes_block(ctx))
    if expected.get("reference"):
        sections.append(f"参考答案（只作对照，不是逐字标准）：\n{expected['reference']}")
    history = _history_block(ctx)
    if history:
        sections.append("对话历史：\n" + history)
    few_shot = _few_shot_block(ctx, evaluator)
    if few_shot:
        sections.append(few_shot)
    sections.append(OUTPUT_CONTRACT)
    return "\n\n".join(sections)


def _parse_verdict(raw: str) -> tuple[str, str] | None:
    """解析裁判 JSON → (verdict, reason)；不可解析或 verdict 不可识别返回 None。"""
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
    verdict = str(data.get("verdict") or "").strip().lower()
    if verdict not in VERDICT_MAP:
        return None
    return verdict, str(data.get("reason") or "").strip()


def _feedback(evaluator: dict, value: str, comment: str) -> dict:
    return {
        "value": value,
        "comment": comment,
        "checks": [],
        "critical_hit": False,
        "dimension": str(evaluator.get("dimension") or ""),
        "feedback_key": str(evaluator.get("feedback_key") or ""),
        "evaluator_id": str(evaluator.get("id") or evaluator.get("key") or ""),
    }


def evaluate_judge(db, evaluator: dict, ctx: dict) -> dict:
    """调用裁判模型判一轮；返回一条 feedback。不重试、不伪造结论。"""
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
            f"模型未配置：{exc}（裁判未判分，不伪造结论）",
        )
    except Exception as exc:  # noqa: BLE001 - 裁判调用失败是工程异常，落「错误」态
        logger.exception("eval judge call failed: %s", evaluator.get("key") or evaluator.get("id"))
        return _feedback(evaluator, VERDICT_ERROR, f"裁判调用失败：{exc}")
    parsed = _parse_verdict(str(raw or ""))
    if parsed is None:
        return _feedback(
            evaluator,
            VERDICT_UNSURE,
            "裁判输出无法解析（不重试，也不让规则替它判）",
        )
    verdict, reason = parsed
    return _feedback(evaluator, VERDICT_MAP[verdict], reason)
