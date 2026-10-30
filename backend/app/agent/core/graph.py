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

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from . import nodes
from .llm_config import NODE_IDS, complete_for
from .state import AgentState


def _completers(complete=None) -> dict:
    """测试注入的 complete 同一份传给所有节点；否则按节点读取配置。

    注入形式：``complete(db, messages, node_id=..., **kwargs) -> str``；
    对不接受 node_id 的旧式 fake 兼容回退为 ``complete(db, messages, **kwargs)``。
    """
    if complete is None:
        return {node_id: partial(complete_for, node_id=node_id) for node_id in NODE_IDS}

    def wrap(node_id: str):
        def call(db, messages, **kwargs):
            try:
                return complete(db, messages, node_id=node_id, **kwargs)
            except TypeError as exc:
                if "node_id" not in str(exc):
                    raise
                return complete(db, messages, **kwargs)

        return call

    return {node_id: wrap(node_id) for node_id in NODE_IDS}


def build_core_graph(db: Session, complete=None):
    completes = _completers(complete)
    graph = StateGraph(AgentState)
    graph.add_node(
        "safety", partial(nodes.safety_node, db=db, complete=completes["safety"])
    )
    graph.add_node(
        "route", partial(nodes.route_node, db=db, complete=completes["route"])
    )
    graph.add_node(
        "think", partial(nodes.think_node, db=db, complete=completes["think"])
    )
    graph.add_node("act", partial(nodes.act_node, db=db))
    graph.add_node("verify", partial(nodes.verify_node, db=db))
    graph.add_node(
        "respond", partial(nodes.respond_node, db=db, complete=completes["respond"])
    )
    graph.add_node("handoff", partial(nodes.handoff_node, db=db))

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
