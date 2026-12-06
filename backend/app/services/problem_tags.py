"""会话问题标签：诊断页的标签字典。

标签不再单独算一套口径：信号目录是唯一来源，`signal_keys` 里有什么，
诊断就映射出对应的标签。这样信号规则页改开关/参数，诊断跟着变。
"""

from __future__ import annotations

from typing import Any

from .signal_catalog import GROUP_LABELS, GROUP_ORDER, diagnosis_tags

GROUPS: list[dict] = [
    {"key": key, "label": GROUP_LABELS[key]}
    for key in sorted(GROUP_LABELS, key=lambda item: GROUP_ORDER.get(item, 9))
]

TAGS: list[dict] = diagnosis_tags()

# 细则标签的 key 集合：列表按标签筛选时用来校验入参。
TAG_KEYS = frozenset(tag["key"] for tag in TAGS)


def tag_catalog() -> list[dict]:
    """给前端的标签字典：key / 中文名 / 分组 / 分组名，顺序即展示顺序。"""
    return [
        {
            "key": tag["key"],
            "label": tag["label"],
            "group": tag["group"],
            "group_label": tag["group_label"],
        }
        for tag in TAGS
    ]


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _summary_text(summary: Any) -> str:
    if not isinstance(summary, dict):
        return ""
    return "，".join(
        f"{key} {value}"
        for key, value in summary.items()
        if value not in (None, "", [], {})
    )


def knowledge_miss_from_traces(traces: list[Any]) -> bool:
    """检索工具调了但没带回结果：按「未检索到知识」算。"""
    for trace in traces:
        reply_meta = getattr(trace, "reply_meta", None)
        debug = reply_meta.get("debug") if isinstance(reply_meta, dict) else None
        if not isinstance(debug, dict):
            continue
        events = debug.get("events") or []
        calls = [
            event
            for event in events
            if isinstance(event, dict) and event.get("type") == "tool_call"
        ]
        results = [
            event
            for event in events
            if isinstance(event, dict) and event.get("type") == "tool_result"
        ]
        observations = (
            ((debug.get("snapshots") or {}).get("turn_run") or {}).get("observations")
            or []
        )
        for index, call in enumerate(calls):
            payload = call.get("payload") or {}
            if payload.get("tool") != "search_knowledge":
                continue
            observation = observations[index] if index < len(observations) else {}
            if isinstance(observation, dict) and observation.get("ok") is False:
                continue
            summary = observation.get("summary") if isinstance(observation, dict) else None
            if _summary_text(summary):
                continue
            result = results[index] if index < len(results) else {}
            if isinstance(result, dict) and str(result.get("summary") or ""):
                continue
            return True
    return False


def evaluate_problem_tags(
    session: Any,
    traces: list[Any] | None = None,
    messages: list[Any] | None = None,
    *,
    knowledge_miss: bool | None = None,
) -> list[str]:
    """把会话当前信号映射成诊断标签；traces/messages 保留参数只为兼容旧调用。"""
    signal_keys = set(getattr(session, "signal_keys", None) or [])
    return [tag["key"] for tag in TAGS if tag.get("signal_key") in signal_keys]
