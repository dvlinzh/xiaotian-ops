"""P3 行程占位卡：独立任务组，当前不实现行程生成，如实说明并给出下一步。"""

from __future__ import annotations

from . import questions
from .base import ScenarioCard, ScenarioTurn, set_session

PLACEHOLDER_REPLY = "行程规划我这边暂时做不了，我先帮您登记，稍后请供应商/领导帮您看～"


def resolve(turn: ScenarioTurn) -> None:
    state = turn.state
    state["reply"] = PLACEHOLDER_REPLY
    state["mode"] = "done"
    state["route"] = "deterministic"
    state["handoff_reason"] = "行程能力未实现，已登记转人工"
    state["handoff"] = True
    questions.clear(turn.task)
    session = set_session(turn, "done")
    questions.sync_session(session, turn.task)


CARD = ScenarioCard(
    id="P3",
    name="行程",
    triggers=("行程", "路线", "规划", "怎么安排", "几天"),
    required_slots=("city", "days"),
    optional_slots=("budget", "companions", "date"),
    resolve=resolve,
    handoff_rules=("行程能力未实现",),
    status="placeholder",
)
