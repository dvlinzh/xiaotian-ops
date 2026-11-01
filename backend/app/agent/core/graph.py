"""新主链构图：safety → route → think ⇄ act → verify → respond / handoff。

拓扑（设计 03）：
    START → safety
    safety: pass → route；block → respond（固定话术）；error → handoff
    route → think（本变更恒 slow）
    think: tool → act；ask → respond；reply → verify；handoff → handoff
    act → think
    verify: 通过 → respond；打回 → think（到上限转 handoff）
    respond → END；handoff → END
"""

from __future__ import annotations

from functools import partial
from time import perf_counter

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from . import nodes
from .debug import current_recorder
from .llm_config import NODE_IDS, complete_for
from .state import AgentState


def _recorded_complete(node_id: str, call):
    """包一层模型调用记录：耗时、输入 messages、原始输出与异常（失败也记）。"""

    def wrapped(db, messages, **kwargs):
        recorder = current_recorder()
        started = perf_counter()
        raw = None
        error = None
        try:
            raw = call(db, messages, **kwargs)
            return raw
        except Exception as exc:  # noqa: BLE001 - 记录后原样抛出，不改变节点降级逻辑
            error = {"type": type(exc).__name__, "message": str(exc)[:500]}
            raise
        finally:
            if recorder is not None:
                recorder.record_model_call(
                    node_id, started, messages, raw, error
                )

    return wrapped


def _completers(complete=None) -> dict:
    """测试注入的 complete 同一份传给所有节点；否则按节点读取配置。

    注入形式：``complete(db, messages, node_id=..., **kwargs) -> str``；
    对不接受 node_id 的旧式 fake 兼容回退为 ``complete(db, messages, **kwargs)``。
    每个节点调用都会经过 ``_recorded_complete`` 记录调试轨迹。
    """
    if complete is None:
        return {
            node_id: _recorded_complete(
                node_id, partial(complete_for, node_id=node_id)
            )
            for node_id in NODE_IDS
        }

    def wrap(node_id: str):
        def call(db, messages, **kwargs):
            try:
                return complete(db, messages, node_id=node_id, **kwargs)
            except TypeError as exc:
                if "node_id" not in str(exc):
                    raise
                return complete(db, messages, **kwargs)

        return _recorded_complete(node_id, call)

    return {node_id: wrap(node_id) for node_id in NODE_IDS}


def _timed_node(name: str, node):
    """节点计时：记录节点名、耗时与返回的 state 键；不改变节点行为。"""

    def wrapped(state):
        recorder = current_recorder()
        started = perf_counter()
        result = node(state)
        if recorder is not None:
            keys = list(result.keys()) if isinstance(result, dict) else []
            recorder.record_node(name, started, keys)
        return result

    return wrapped


def build_core_graph(db: Session, complete=None):
    completes = _completers(complete)
    graph = StateGraph(AgentState)
    graph.add_node(
        "safety",
        _timed_node(
            "safety", partial(nodes.safety_node, db=db, complete=completes["safety"])
        ),
    )
    graph.add_node(
        "route",
        _timed_node(
            "route", partial(nodes.route_node, db=db, complete=completes["route"])
        ),
    )
    graph.add_node(
        "think",
        _timed_node(
            "think", partial(nodes.think_node, db=db, complete=completes["think"])
        ),
    )
    graph.add_node("act", _timed_node("act", partial(nodes.act_node, db=db)))
    graph.add_node(
        "verify", _timed_node("verify", partial(nodes.verify_node, db=db))
    )
    graph.add_node(
        "respond",
        _timed_node(
            "respond",
            partial(nodes.respond_node, db=db, complete=completes["respond"]),
        ),
    )
    graph.add_node(
        "handoff",
        _timed_node(
            "handoff",
            partial(nodes.handoff_node, db=db, complete=completes["respond"]),
        ),
    )

    graph.add_edge(START, "safety")
    graph.add_conditional_edges(
        "safety",
        nodes.safety_route,
        {"respond": "respond", "handoff": "handoff", "route": "route"},
    )
    graph.add_edge("route", "think")
    graph.add_conditional_edges(
        "think",
        nodes.think_route,
        {"act": "act", "respond": "respond", "verify": "verify", "handoff": "handoff"},
    )
    graph.add_edge("act", "think")
    graph.add_conditional_edges(
        "verify",
        nodes.verify_route,
        {"respond": "respond", "think": "think", "handoff": "handoff"},
    )
    graph.add_edge("respond", END)
    graph.add_edge("handoff", END)
    return graph.compile()


def run_core(db: Session, initial: AgentState, *, complete=None) -> dict:
    """执行一轮新图，返回最终状态（落库与响应映射在 agent/graph.py）。"""
    return build_core_graph(db, complete=complete).invoke(initial)
