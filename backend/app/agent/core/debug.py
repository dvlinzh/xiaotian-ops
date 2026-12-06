"""过程轨迹采集：一轮对话内的节点耗时、模型调用与关键快照。

设计见 openspec/changes/showcase-debug-console/design.md：
- ``TurnRecorder`` 保存 ``nodes`` / ``model_calls`` / ``snapshots``；
- ``run_chat`` 在一轮开始时 ``new_turn_recorder()`` 并设置 contextvar，图执行完
  由 ``run_chat`` 汇总写入 ``agent_traces.reply_meta["debug"]``；
- 过程展示默认常驻：所有会话默认采集；``DEBUG_CONSOLE=0`` 关闭时零额外开销。

contextvar 在同一线程的同步调用链内共享；``current_recorder()`` 供 graph 埋点读取。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from time import perf_counter

from ...config import settings

# 单条文本（模型输入/输出）落库前的截断长度；完整内容前端可用下载兜底。
TEXT_LIMIT = 6000
# 模型调用最多保留的 messages 条数（避免系统提示词过长）。
MAX_MESSAGES = 8


def _clip_text(value: object, limit: int = TEXT_LIMIT) -> object:
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + f"…（已截断，共 {len(value)} 字）"
    return value


def _clip_messages(messages: object) -> list:
    if not isinstance(messages, list):
        return []
    return [
        {
            "role": str(item.get("role") or "") if isinstance(item, dict) else "",
            "content": _clip_text(
                item.get("content") if isinstance(item, dict) else str(item)
            ),
        }
        for item in messages[:MAX_MESSAGES]
    ]


def _round_ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


@dataclass
class TurnRecorder:
    """一轮内的调试轨迹；只记录，不影响节点返回。"""

    nodes: list[dict] = field(default_factory=list)
    model_calls: list[dict] = field(default_factory=list)
    snapshots: dict = field(default_factory=dict)
    # 模型返回的 token 用量（有的实现不返回 usage 时为空列表）
    usages: list[dict] = field(default_factory=list)

    def record_node(self, name: str, started: float, returned_keys=None) -> None:
        self.nodes.append(
            {"name": name, "ms": _round_ms(started), "keys": list(returned_keys or [])}
        )

    def record_usage(self, node_id: str, usage: object) -> None:
        if not isinstance(usage, dict):
            return
        self.usages.append(
            {
                "node_id": node_id,
                "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                "completion_tokens": int(usage.get("completion_tokens") or 0),
                "total_tokens": int(usage.get("total_tokens") or 0),
            }
        )

    def record_model_call(
        self,
        node_id: str,
        started: float,
        messages: object,
        raw: object,
        error: dict | None = None,
    ) -> None:
        self.model_calls.append(
            {
                "node_id": node_id,
                "ms": _round_ms(started),
                "messages": _clip_messages(messages),
                "raw": _clip_text(raw if raw is not None else ""),
                "error": error,
            }
        )

    def snapshot(self, key: str, value: object) -> None:
        self.snapshots[key] = value

    def to_dict(self) -> dict:
        return {
            "nodes": list(self.nodes),
            "model_calls": list(self.model_calls),
            "snapshots": dict(self.snapshots),
            "usages": list(self.usages),
        }


_current: ContextVar[TurnRecorder | None] = ContextVar(
    "debug_turn_recorder", default=None
)


def new_turn_recorder(*, enabled: bool = True) -> tuple[TurnRecorder | None, Token | None]:
    """创建并设置本轮 recorder；未启用返回 (None, None)。"""
    if not enabled:
        _current.set(None)
        return None, None
    recorder = TurnRecorder()
    return recorder, _current.set(recorder)


def current_recorder() -> TurnRecorder | None:
    return _current.get()


def reset_turn_recorder(token: Token | None) -> None:
    if token is not None:
        _current.reset(token)
    else:
        _current.set(None)


def dump() -> dict:
    """当前轮轨迹；没有 recorder 时返回空结构。"""
    recorder = current_recorder()
    return recorder.to_dict() if recorder is not None else {}


def debug_enabled_for(session_id: str | None = None, *, force: bool = False) -> bool:
    """过程展示采集开关：默认常驻（所有会话）；DEBUG_CONSOLE=0 统一关闭。

    ``session_id`` 保留为接口参数，便于后续按会话灰度；当前所有会话行为一致。
    """
    del session_id
    if force:
        return True
    return bool(getattr(settings, "debug_console", True))
