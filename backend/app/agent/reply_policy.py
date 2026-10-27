"""回复层级决策：R0 安全 / R1 事实 / R2 任务 / R3 开放，以及模型失败兜底。"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..config import settings
from .text import IDENTITY_HINTS

DETERMINISTIC_SAFETY = "deterministic_safety"
DETERMINISTIC_FACT = "deterministic_fact"
DETERMINISTIC_TASK = "deterministic_task"
LLM_TASK = "llm_task"
LLM_OPEN = "llm_open"
TEMPLATE_FALLBACK = "template_fallback"

MODE_LABELS = {
    DETERMINISTIC_SAFETY: "R0 安全与合规",
    DETERMINISTIC_FACT: "R1 事实",
    DETERMINISTIC_TASK: "R2 任务推进（确定性模板）",
    LLM_TASK: "R2 任务推进（模型措辞）",
    LLM_OPEN: "R3 开放对话",
    TEMPLATE_FALLBACK: "模型失败兜底",
}


@dataclass(frozen=True)
class ReplyPlan:
    mode: str
    facts: dict = field(default_factory=dict)
    template_key: str | None = None
    constraints: dict = field(default_factory=dict)
    temperature: float = 0.5

    @property
    def label(self) -> str:
        return MODE_LABELS.get(self.mode, self.mode)

    @property
    def uses_model(self) -> bool:
        return self.mode in (LLM_TASK, LLM_OPEN)


def _is_safety(state: dict) -> bool:
    if state.get("blocked") or state.get("screening_stop"):
        return True
    screening = state.get("screening") or {}
    if screening.get("action") in ("blocked", "clarified", "handoff"):
        return True
    message = (state.get("message") or "").lower()
    return any(hint in message for hint in IDENTITY_HINTS)


def _is_fact(state: dict) -> bool:
    return bool(
        state.get("quote")
        or state.get("verification")
        or state.get("ticket_id")
        or state.get("blocked")
    )


def decide_reply_plan(
    state: dict,
    *,
    facts: dict | None = None,
    v2_enabled: bool | None = None,
    model_available: bool = True,
) -> ReplyPlan:
    """决定本轮回复层级；不调模型，只做确定性判断。"""
    facts = facts or {}
    if _is_safety(state):
        return ReplyPlan(
            DETERMINISTIC_SAFETY, facts, "safety", {"guard": False, "retry": False}
        )
    if v2_enabled is None:
        v2_enabled = bool(getattr(settings, "reply_policy_v2", True))
    if not v2_enabled:
        # 回退路径：保留旧行为，便于一键关闭模型优先。
        if _is_fact(state):
            return ReplyPlan(
                DETERMINISTIC_FACT, facts, "fact", {"guard": False, "retry": False}
            )
        if state.get("reply"):
            return ReplyPlan(
                DETERMINISTIC_TASK,
                facts,
                "task_template",
                {"guard": False, "retry": False, "fallback_reply": state["reply"]},
            )
        if not model_available:
            return ReplyPlan(
                TEMPLATE_FALLBACK, facts, "no_model", {"guard": False, "retry": False}
            )
        mode = LLM_TASK if state.get("task_id") else LLM_OPEN
        return ReplyPlan(mode, facts, "model", {"guard": True, "retry": True})
    if not model_available:
        return ReplyPlan(
            TEMPLATE_FALLBACK, facts, "no_model", {"guard": False, "retry": False}
        )
    mode = LLM_TASK if state.get("task_id") else LLM_OPEN
    constraints = {"guard": True, "retry": True}
    if state.get("reply"):
        # handler 写的整句只做失败兜底，不再作为模型草稿。
        constraints["fallback_reply"] = state["reply"]
    # R1 事实轮次更稳，R2/R3 开放对话更多变化（设计 D8）。
    temperature = 0.4 if _is_fact(state) else 0.7
    return ReplyPlan(mode, facts, "model", constraints, temperature)
