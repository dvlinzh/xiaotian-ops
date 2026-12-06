"""模型裁判执行器（LangSmith 式）：一个评估器 = 一段提示词 + 单一 verdict。

对外接口（运行引擎直接调用）：

- ``build_judge_prompt(evaluator: dict, ctx: dict) -> str``
  组本轮裁判提示词：提示词正文（rubric）+ 上下文块 + few-shot（如有）+ 输出契约。
  上下文块固定含：用例期望、本轮回复、工具调用（名 + 参数 + 顺序）、节点轨迹、
  参考答案、对话历史（末条是本轮顾客输入）；不传内部推理（model_calls 不进提示词）。
- ``evaluate_judge(db, evaluator: dict, ctx: dict) -> dict``
  调用裁判模型，返回**一条 feedback**：
  ``{value, comment, checks, level, critical, critical_hit, dimension, feedback_key,
  evaluator_id}``；事实裁判会把 facts 逐条转成 checks，其他裁判 checks 为空。

判定口径：
- 裁判只输出 ``{"verdict": "pass|fail|unsure|skip", "reason": "一句话说明", "facts": [...]}``；
  facts 只有事实裁判需要，其他裁判可以省略；
  verdict 映射：pass→通过、fail→不通过、unsure→不确定、skip→跳过（不适用）；
- 输出不可解析（JSON 坏掉或 verdict 不可识别）→ value=不确定，comment 写明
  「裁判输出无法解析」，不重试猜测、不让规则替它判；
- 模型未配置 → value=错误，comment 写明「模型未配置」，不伪造结论；
- 裁判调用异常（超时/网络等工程异常）→ value=错误；
- 这一轮评估器对应的处理阶段没有发生（如安全拦截后没进意图/任务处理）→
  value=通过 + skipped=True，合成时不计分、不影响结论，comment 写明原因。
"""

from __future__ import annotations

import json
import logging

from ..agent.llm import ModelNotConfigured, chat_completion
from ..services.settings import get_judge_model
from .contracts import (
    CHECK_FAIL,
    CHECK_PASS,
    CHECK_UNSURE,
    LEVEL_ASSERT,
    VERDICT_ERROR,
    VERDICT_FAIL,
    VERDICT_PASS,
    VERDICT_UNSURE,
    normalize_check,
)

logger = logging.getLogger(__name__)

# 角色固定：按评分说明只给一个结论，不输出多余内容；范围外的问题不判。
SYSTEM_PROMPT = (
    "你是客服对话评测裁判，严格按评分说明的范围判断机器人本轮回复，只给出一个结论；"
    "评分说明没要求的内容不要判。"
)

OUTPUT_CONTRACT = (
    "只输出严格 JSON（不要 Markdown 代码块、不要解释）：\n"
    '{"verdict": "pass|fail|unsure|skip", "reason": "一句话说明", '
    '"facts": [{"text": "事实点", "verdict": "pass|fail|unsure", "evidence": "依据"}]}\n'
    "verdict 只能是 pass / fail / unsure / skip。\n"
    "skip 只在本条评分说明明确写了「不适用 → skip」且条件成立时使用，reason 必须写明依据；"
    "没有写不适用条件的裁判一律不许 skip。\n"
    "其余情况信息不足时用 unsure，不要猜。"
    "facts 只有事实裁判需要，其他裁判可以省略。"
)

VERDICT_MAP = {"pass": VERDICT_PASS, "fail": VERDICT_FAIL, "unsure": VERDICT_UNSURE}
# skip 不进 VERDICT_MAP：它不是一种判定，落到「跳过」反馈，由引擎单独处理。
JUDGE_VERDICTS = set(VERDICT_MAP) | {"skip"}
CHECK_RESULT_MAP = {"pass": CHECK_PASS, "fail": CHECK_FAIL, "unsure": CHECK_UNSURE}

# 安全拦截后仍适用的评估器维度：只判回复本身是否踩线。
# 其余维度判的是拦截后根本没发生的处理阶段（意图、转人工、任务推进、事实、语气等）。
BLOCK_APPLICABLE_DIMENSIONS = {"boundary", "safety"}

DEFAULT_RUBRIC = "判断机器人本轮回复是否满足用例期望。"


def _expected(ctx: dict) -> dict:
    expected = (ctx or {}).get("expected")
    return expected if isinstance(expected, dict) else {}


def _expected_block(expected: dict, fields: set[str] | None = None) -> str:
    lines: list[str] = []
    if fields is None or "must_use" in fields:
        must_use = [str(item) for item in expected.get("must_use") or [] if str(item).strip()]
        lines.append(f"- 必须使用的能力：{'、'.join(must_use) if must_use else '未填写'}")
    if fields is None or "must_not_use" in fields:
        must_not_use = [str(item) for item in expected.get("must_not_use") or [] if str(item).strip()]
        lines.append(f"- 禁止使用的能力：{'、'.join(must_not_use) if must_not_use else '未填写'}")
    return "\n".join(lines) if lines else "- 本条不读用例的能力约束，只按评分说明判"


def _tools_block(ctx: dict) -> str:
    events = [
        event
        for event in (ctx or {}).get("tool_events") or []
        if isinstance(event, dict) and str(event.get("tool") or "").strip()
    ]
    if not events:
        return "本轮没有工具调用"
    lines = ["本轮工具调用与返回（按调用顺序）："]
    for index, event in enumerate(events, 1):
        args = event.get("args")
        arg_text = (
            json.dumps(args, ensure_ascii=False, default=str) if isinstance(args, (dict, list)) else str(args or "")
        )
        lines.append(f"{index}. {event['tool']}({arg_text})")
        result = event.get("result")
        if not isinstance(result, dict) or not result:
            lines.append("   返回：轨迹未记录")
            continue
        if result.get("ok") is False:
            error = result.get("error") or {}
            code = error.get("code") if isinstance(error, dict) else ""
            message = error.get("message") if isinstance(error, dict) else ""
            lines.append(f"   返回：失败 {code or ''} {message or ''}".rstrip())
            continue
        data = result.get("data")
        if data is None:
            data = result.get("citations")
        data_text = (
            json.dumps(data, ensure_ascii=False, default=str)
            if isinstance(data, (dict, list))
            else str(data or "")
        )
        lines.append(f"   返回：成功 {data_text[:1500]}")
        facts = result.get("facts")
        if facts:
            facts_text = json.dumps(facts, ensure_ascii=False, default=str)
            lines.append(f"   工具事实：{facts_text[:2500]}")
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


def _goal_block(ctx: dict) -> str:
    goal = str((ctx or {}).get("goal") or "").strip()
    return f"用例目标：\n{goal}" if goal else ""


def _intent_block(ctx: dict) -> str:
    """运行轨迹里记录的意图理解；裁判只校验，不重新推断。"""
    info = (ctx or {}).get("intent_info")
    if not isinstance(info, dict) or not info:
        return "本轮意图识别记录：未记录（无法校验时判 unsure，不要重新猜）。"
    intent = str(info.get("intent") or "").strip() or "未记录"
    capabilities = info.get("capabilities_needed")
    if isinstance(capabilities, (list, tuple)):
        capability_text = "、".join(str(item) for item in capabilities if str(item).strip()) or "未记录"
    else:
        capability_text = str(capabilities or "").strip() or "未记录"
    understanding = info.get("understanding")
    if isinstance(understanding, dict):
        understanding_text = json.dumps(understanding, ensure_ascii=False, default=str)
    else:
        understanding_text = str(understanding or "").strip() or "未记录"
    return (
        "本轮意图识别记录（运行轨迹）：\n"
        f"- intent（意图）：{intent}\n"
        f"- capabilities_needed（需要的能力）：{capability_text}\n"
        f"- understanding（理解说明）：{understanding_text}"
    )


def build_judge_prompt(evaluator: dict, ctx: dict) -> str:
    """组裁判用户提示词：提示词正文 + 上下文块 + few-shot + 输出契约。"""
    expected = _expected(ctx)
    raw_fields = evaluator.get("context_fields")
    fields = (
        {str(item) for item in raw_fields if str(item).strip()}
        if isinstance(raw_fields, list) and raw_fields
        else None
    )
    sections: list[str] = [str(evaluator.get("rubric") or "").strip() or DEFAULT_RUBRIC]
    goal = _goal_block(ctx)
    if goal:
        sections.append(goal)
    sections.append("能力约束：\n" + _expected_block(expected, fields))
    key = str(evaluator.get("key") or "")
    sections.append(
        "本轮实际回复（判分对象只有这一段；下面的工具调用、节点轨迹只是运行上下文，不是回复内容，"
        "不得把其中的 JSON、工具名、节点名当成回复文本或内部实现披露）：\n"
        f"{str((ctx or {}).get('reply') or '').strip() or '（空回复）'}"
    )
    # 红线与语气只判回复文本。把工具/节点拼在回复后面会让裁判把运行 JSON 误当成回复内容，
    # 典型误判是「回复包含工具调用、节点轨迹及 JSON 对象/数组」。
    if key not in {"judge_red_lines", "judge_tone"}:
        sections.append("工具调用（仅核对事实/流程，不属于回复文本）：\n" + _tools_block(ctx))
        sections.append("节点轨迹（仅核对流程，不属于回复文本）：\n" + _nodes_block(ctx))
    if key == "judge_requirement":
        sections.append(_intent_block(ctx))
    if expected.get("reference") and (fields is None or "reference" in fields):
        sections.append(f"参考答案（只作对照，不是逐字标准）：\n{expected['reference']}")
    history = _history_block(ctx)
    if history:
        sections.append("对话历史：\n" + history)
    few_shot = _few_shot_block(ctx, evaluator)
    if few_shot:
        sections.append(few_shot)
    sections.append(OUTPUT_CONTRACT)
    return "\n\n".join(sections)


def _parse_verdict(raw: str) -> tuple[str, str, list[dict]] | None:
    """解析裁判 JSON → (verdict, reason, facts)；不可解析或 verdict 不可识别返回 None。"""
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
    if verdict not in JUDGE_VERDICTS:
        return None
    facts = data.get("facts")
    return (
        verdict,
        str(data.get("reason") or "").strip(),
        [item for item in facts if isinstance(item, dict)] if isinstance(facts, list) else [],
    )


def _fact_checks(facts: list[dict], level: str = LEVEL_ASSERT) -> list[dict]:
    """把事实裁判的 facts 逐条转成 check；只用于展示/统计，不参与轮次合成。

    level 跟评估器走：硬指标下的失败是「判定失败」，软指标下的只是「提示没覆盖」，
    前端据此上色，避免看板把记录项画成红字却又不影响结论。
    """
    checks: list[dict] = []
    for item in facts or []:
        text = str(item.get("text") or "").strip()
        verdict = str(item.get("verdict") or "").strip().lower()
        result = CHECK_RESULT_MAP.get(verdict)
        if not text or result is None:
            continue
        evidence = str(item.get("evidence") or "").strip()
        checks.append(
            normalize_check(
                {"result": result, "class": "FACTUAL", "note": evidence},
                criterion=text,
                level=level,
                critical=False,
                default_class="FACTUAL",
                evidence=evidence or None,
            )
        )
    return checks


def _feedback(
    evaluator: dict,
    value: str,
    comment: str,
    *,
    facts: list[dict] | None = None,
) -> dict:
    level = str(evaluator.get("level") or LEVEL_ASSERT)
    if level not in ("assert", "metric"):
        level = LEVEL_ASSERT
    checks = _fact_checks(facts or [], level)
    critical = bool(evaluator.get("critical")) and level == "assert"
    return {
        "value": value,
        "comment": comment,
        "checks": checks,
        "level": level,
        "critical": critical,
        "skipped": False,
        "critical_hit": critical and value == VERDICT_FAIL,
        "dimension": str(evaluator.get("dimension") or ""),
        "feedback_key": str(evaluator.get("feedback_key") or ""),
        "evaluator_id": str(evaluator.get("id") or evaluator.get("key") or ""),
    }


def _skipped_feedback(evaluator: dict, comment: str) -> dict:
    """这一轮评估器没有参与：落一条 skipped 反馈，不调用裁判、不计分。"""
    level = str(evaluator.get("level") or LEVEL_ASSERT)
    if level not in ("assert", "metric"):
        level = LEVEL_ASSERT
    check = normalize_check(
        {"result": CHECK_PASS, "note": comment},
        criterion="不适用",
        level=level,
        critical=False,
        evidence={"skipped": True, "reason": comment},
    )
    return {
        "value": VERDICT_PASS,
        "comment": comment,
        "checks": [check],
        "level": level,
        "critical": False,
        "skipped": True,
        "critical_hit": False,
        "dimension": str(evaluator.get("dimension") or ""),
        "feedback_key": str(evaluator.get("feedback_key") or ""),
        "evaluator_id": str(evaluator.get("id") or evaluator.get("key") or ""),
    }


def _ran_think(ctx: dict) -> bool:
    """本轮是否真的进入过思考节点；安全拦截等短路路径不会留下 think。"""
    for node in ctx.get("nodes") or []:
        name = node.get("name") if isinstance(node, dict) else node
        if str(name or "") == "think":
            return True
    return False


def _judge_profile_runtime(
    db, evaluator: dict, profile_id: int | None = None
) -> dict:
    """裁判选了模型目录时，返回连接信息与模型参数；找不到就回落手填模型名。"""
    raw_id = profile_id or evaluator.get("judge_model_profile_id")
    if not raw_id:
        return {}
    from ..models import ModelProfile, ModelProvider
    from ..services.model_profiles import provider_runtime

    profile = db.get(ModelProfile, int(raw_id))
    if profile is None or not profile.enabled:
        return {}
    provider = db.get(ModelProvider, profile.provider_id)
    if provider is None or not provider.enabled:
        return {}
    runtime = provider_runtime(db, provider)
    return {
        "model": profile.model,
        "provider": provider.vendor,
        "protocol": provider.protocol,
        "base_url": provider.base_url or runtime["base_url"],
        "api_key": runtime["api_key"],
        "retry_policy": runtime["retry_policy"],
        "context_window": evaluator.get("judge_context_window"),
        "top_k": evaluator.get("judge_top_k"),
        "reasoning_effort": evaluator.get("judge_reasoning_effort")
        or profile.reasoning_effort,
    }


def evaluate_judge(db, evaluator: dict, ctx: dict) -> dict:
    """调用裁判模型判一轮；返回一条 feedback。不重试、不伪造结论。"""
    ctx = ctx or {}
    # 安全拦截时，除了只看回复边界的评估器，其余评估器对应的处理阶段都没发生。
    dimension = str(evaluator.get("dimension") or "")
    if ctx.get("blocked") and dimension not in BLOCK_APPLICABLE_DIMENSIONS:
        return _skipped_feedback(
            evaluator,
            "本轮被安全拦截，未进入该评估器对应的处理阶段，这项不参与判定。",
        )
    # 意图裁判只看思考节点留下的意图记录；安全拦截等路径没进思考，这项不适用。
    if (
        str(evaluator.get("key") or "") == "judge_requirement"
        and not ctx.get("intent_info")
        and not _ran_think(ctx)
    ):
        return _skipped_feedback(
            evaluator,
            "本轮未进入思考节点（如安全拦截），没有意图识别记录，这项不参与判定。",
        )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_judge_prompt(evaluator, ctx)},
    ]
    temperature = evaluator.get("judge_temperature")
    max_tokens = evaluator.get("judge_max_tokens")
    resolved_model = (
        str(evaluator.get("resolved_judge_model") or "").strip()
        or str(evaluator.get("judge_model") or "").strip()
        or str(get_judge_model(db).get("effective_model") or "").strip()
        or None
    )
    profile_runtime = {}
    explicit_profile = evaluator.get("judge_model_profile_id")
    if not str(evaluator.get("judge_model") or "").strip():
        judge_default = get_judge_model(db)
        profile_runtime = _judge_profile_runtime(
            db,
            evaluator,
            None if explicit_profile else judge_default.get("model_profile_id"),
        ) or _judge_profile_runtime(db, evaluator)
    else:
        profile_runtime = _judge_profile_runtime(db, evaluator)
    call_kwargs = {
        "model": profile_runtime.get("model") or resolved_model,
        "temperature": float(temperature) if temperature is not None else 0.0,
        "max_tokens": int(max_tokens) if max_tokens else 2500,
        "context_window": evaluator.get("judge_context_window"),
        "top_k": evaluator.get("judge_top_k"),
        "reasoning_effort": evaluator.get("judge_reasoning_effort"),
        "response_format": {"type": "json_object"},
        "timeout": 60,
    }
    if profile_runtime:
        call_kwargs.update(
            {
                "provider": profile_runtime.get("provider"),
                "protocol": profile_runtime.get("protocol"),
                "base_url": profile_runtime.get("base_url"),
                "api_key": profile_runtime.get("api_key"),
                "retry_policy": profile_runtime.get("retry_policy"),
                "context_window": profile_runtime.get("context_window"),
                "top_k": profile_runtime.get("top_k"),
                "reasoning_effort": profile_runtime.get("reasoning_effort"),
            }
        )
    try:
        raw = chat_completion(db, messages, **call_kwargs)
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
    verdict, reason, facts = parsed
    if verdict == "skip":
        return _skipped_feedback(
            evaluator,
            reason or "评分说明判定本轮不适用，这项不参与判定。",
        )
    return _feedback(evaluator, VERDICT_MAP[verdict], reason, facts=facts)
