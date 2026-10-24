"""语言重写四级降级（L1 → L1b → L2 → L3）。

只为意图识别服务：不写工单字段、不向顾客复述（设计 §6 / ADR-010）。
rewrite 节点在 graph.py 中调用 run_rewrite，complete 参数注入 chat_completion，
保证测试打桩点与现有契约一致（tests monkeypatch app.agent.graph.chat_completion）。
"""

from __future__ import annotations

import re

from .prompts import L1_SYSTEM, L1B_SYSTEM
from .text import parse_json

LEVEL_L1 = "L1"
LEVEL_L1B = "L1b"
LEVEL_L2 = "L2"
LEVEL_L3 = "L3"
LEVEL_SKIPPED = "skipped"

# 校验参照窗口 = 当前消息 + 历史 + 会话已有槽位（设计 §6）。
NEGATION_WORDS = ("不退", "取消", "算了", "先不")
DIGITS_RE = re.compile(r"\d+")

# L2 词典：只做替换与规范化，不新增数字、不改变否定（设计 §6）。
L2_REPLACEMENTS = (
    ("娃", "孩子"),
    ("去不了", "无法前往"),
    ("去不成", "无法前往"),
    ("能退不", "能否退款"),
    ("能不能退", "能否退款"),
    ("咋", "怎么"),
    ("俺", "我"),
)
L2_FILLERS = ("那个", "就是", "呃", "嗯", "哈", "呗", "啦", "呀", "哦")


def _source_text(message: str, history: list[dict], slots: dict) -> str:
    parts = [message]
    parts.extend(str(item.get("content") or "") for item in history)
    parts.extend(str(value) for value in slots.values())
    return "\n".join(parts)


def _validate(normalized: str, message: str, history: list[dict], slots: dict) -> str | None:
    """返回失败原因；None 表示通过。"""
    if not normalized or not normalized.strip():
        return "empty"
    if len(normalized) > 2 * len(message) + 50:
        return "too_long"
    source = _source_text(message, history, slots)
    source_digits = set(DIGITS_RE.findall(source))
    for run in DIGITS_RE.findall(normalized):
        if run not in source_digits:
            return f"new_digits:{run}"
    for word in NEGATION_WORDS:
        if word in normalized and word not in source:
            return f"new_negation:{word}"
    return None


def _semantic_of(data: dict | None) -> dict | None:
    if not data:
        return None
    semantic = data.get("semantic")
    if not isinstance(semantic, dict):
        return None
    category = semantic.get("category")
    if category not in ("political", "porn"):
        return None
    try:
        confidence = float(semantic.get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    return {"category": category, "confidence": confidence}


def _call_llm(complete, db, system: str, message: str, history: list[dict]) -> dict | None:
    messages = [{"role": "system", "content": system}]
    for item in history[-10:]:
        messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": message})
    raw = complete(db, messages, temperature=0, response_format={"type": "json_object"})
    return parse_json(raw)


def _rewrite_l2(message: str) -> str:
    text = message
    for word in L2_FILLERS:
        text = text.replace(word, "")
    for old, new in L2_REPLACEMENTS:
        text = text.replace(old, new)
    return re.sub(r"\s+", " ", text).strip() or message.strip()


def run_rewrite(
    db,
    message: str,
    history: list[dict],
    slots: dict,
    complete,
) -> dict:
    """执行四级降级，返回 {normalized_query, level, reason, text, semantic}。

    text 是该级产出的改写文本；semantic 是 LLM 语义筛查结果（可能为 None）。
    """
    # L1 主路径
    try:
        data = _call_llm(complete, db, L1_SYSTEM, message, history)
    except Exception as exc:  # noqa: BLE001 - 模型未配置/超时/异常都走降级
        return {
            "normalized_query": _rewrite_l2(message),
            "level": LEVEL_L2,
            "reason": f"model_unavailable:{exc.__class__.__name__}",
            "text": _rewrite_l2(message),
            "semantic": None,
        }
    semantic = _semantic_of(data)
    normalized = str((data or {}).get("normalized_query") or "").strip()
    failure = _validate(normalized, message, history, slots)
    if data is not None and failure is None:
        return {
            "normalized_query": normalized,
            "level": LEVEL_L1,
            "reason": "ok",
            "text": normalized,
            "semantic": semantic,
        }

    # L1b 严格重试（L1 调用成功但校验失败）
    reason = failure or "parse_failed"
    try:
        retry_data = _call_llm(complete, db, L1B_SYSTEM, message, history)
        retry_text = str((retry_data or {}).get("normalized_query") or "").strip()
        retry_failure = _validate(retry_text, message, history, slots)
        if retry_data is not None and retry_failure is None:
            return {
                "normalized_query": retry_text,
                "level": LEVEL_L1B,
                "reason": f"l1_failed:{reason}",
                "text": retry_text,
                "semantic": semantic,
            }
    except Exception:  # noqa: BLE001 - 重试失败继续降级
        pass

    # L2 规则改写
    return {
        "normalized_query": _rewrite_l2(message),
        "level": LEVEL_L2,
        "reason": f"l1_failed:{reason}",
        "text": _rewrite_l2(message),
        "semantic": semantic,
    }
