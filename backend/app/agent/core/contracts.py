"""节点输出的 JSON 契约：safety / route 结构校验与 think 契约解析。

只校验结构与取值范围；think 的语义校验（能力/工具白名单、ready 门禁、
slot quote）在 ``nodes.think_node`` 里结合会话上下文做。
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from .sops import SOPS
from .state import THINK_ACTIONS, THINK_INTENTS

# handoff_reason 枚举（设计 02.5）。
HANDOFF_REASONS = frozenset(
    {
        "unsupported_sop",
        "invalid_think",
        "model_unavailable",
        "tool_loop_limit",
        "semantic_unavailable",
        "verify_bounce_limit",
    }
)
# 能力（skill）id 只能来自注册表。
CAPABILITIES = frozenset(SOPS)


ROUTE_FLAGS = frozenset(
    {
        "order",
        "phone",
        "amount",
        "refund",
        "reschedule",
        "policy",
        "commitment",
        "complaint",
        "human",
        "personal_data",
        "open_task",
        "task_ref",
        "pending_question",
        "ambiguous",
        "multi_intent",
        "non_doc",
        "open_ended",
        "other",
    }
)

SAFETY_BLOCK_THRESHOLD = 0.8


def extract_json(text: str) -> dict:
    """从模型输出里取 JSON 对象；容忍 ``` 围栏与前后杂字。"""
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[a-zA-Z]*\s*", "", value)
        value = re.sub(r"\s*```$", "", value)
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", value, re.DOTALL)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}


class RouteDecision(BaseModel):
    route: Literal["fast", "slow"]
    confidence: float = Field(ge=0, le=1)
    reason: str = ""
    risk_flags: list[str] = Field(default_factory=list)
    doc_query: str = ""

    @field_validator("risk_flags")
    @classmethod
    def _known_flags_only(cls, value: list[str]) -> list[str]:
        return [flag for flag in value if flag in ROUTE_FLAGS]

    @field_validator("doc_query", "reason")
    @classmethod
    def _strings(cls, value: str) -> str:
        return (value or "").strip()


class SafetyDecision(BaseModel):
    category: Literal["prohibited", "pass"]
    confidence: float = Field(default=0.0, ge=0, le=1)
    reason: str = ""

    @field_validator("reason", mode="before")
    @classmethod
    def _reason_text(cls, value) -> str:
        return str(value or "").strip()


def parse_route(text: str) -> RouteDecision | None:
    """解析失败返回 None，由调用方回退 slow。"""
    raw = extract_json(text)
    if not raw:
        return None
    try:
        return RouteDecision.model_validate(raw)
    except ValidationError:
        return None


def parse_safety(text: str) -> SafetyDecision | None:
    """解析失败返回 None，由调用方按「语义不可用」重试 / 降级。"""
    raw = extract_json(text)
    if not raw:
        return None
    try:
        return SafetyDecision.model_validate(raw)
    except ValidationError:
        return None


def parse_think(text: str) -> dict:
    """think 输出只要求是 JSON 对象；字段校验在节点里结合上下文做。"""
    return extract_json(text)


# --- 本轮 ReAct 运行状态 turn_run ---

PLAN_STEP_KEYS = ("tool", "args")


def initial_turn_run() -> dict:
    """每条顾客消息新建一份 turn_run（只在图 state / trace 里，不落库）。"""
    return {
        "understanding": None,
        "plan": {"steps": [], "current": 0, "done": []},
        "observations": [],
        "attempts": 0,
        "ready_to_reply": False,
    }


def normalize_turn_run(value: object) -> dict:
    """兜底修复从 state 读到的 turn_run，避免旧形状/缺键导致节点崩。"""
    turn = initial_turn_run()
    if not isinstance(value, dict):
        return turn
    if isinstance(value.get("understanding"), dict):
        turn["understanding"] = dict(value["understanding"])
    plan = value.get("plan")
    if isinstance(plan, dict):
        steps = [str(step) for step in (plan.get("steps") or []) if isinstance(step, str)]
        current = plan.get("current")
        try:
            current = max(0, min(int(current or 0), len(steps)))
        except (TypeError, ValueError):
            current = 0
        done = [str(step) for step in (plan.get("done") or []) if isinstance(step, str)]
        turn["plan"] = {"steps": steps, "current": current, "done": done}
    if isinstance(value.get("observations"), list):
        turn["observations"] = [
            dict(item) for item in value["observations"] if isinstance(item, dict)
        ]
    try:
        turn["attempts"] = max(0, int(value.get("attempts") or 0))
    except (TypeError, ValueError):
        turn["attempts"] = 0
    turn["ready_to_reply"] = bool(value.get("ready_to_reply"))
    return turn


def plan_is_complete(plan: object) -> bool:
    """计划完成：没有剩余步骤（steps 为空视为单步直答）。"""
    if not isinstance(plan, dict):
        return True
    steps = plan.get("steps") or []
    try:
        current = int(plan.get("current") or 0)
    except (TypeError, ValueError):
        current = 0
    return current >= len(steps)


def capabilities_tools(capabilities: list[str]) -> frozenset[str]:
    tools: set[str] = set()
    for name in capabilities:
        sop = SOPS.get(name)
        if sop is not None:
            tools.update(sop.tools)
    return frozenset(tools)


def _normalize_understanding(raw: object) -> dict | None:
    """understanding 结构校验（语义门禁在 nodes）。不合法返回 None。"""
    if not isinstance(raw, dict):
        return None
    intent = str(raw.get("intent") or "").strip()
    aliases = {
        "order_status": "order_query",
        "order_detail": "order_query",
        "order_inquiry": "order_query",
        "invoice": "invoice_query",
        "refund_status": "after_sales_info",
        "refund_query": "after_sales_info",
        "reschedule": "apply_reschedule",
        "refund": "apply_refund",
    }
    intent = aliases.get(intent, intent)
    if "invoice" in intent or "billing" in intent:
        intent = "invoice_query"
    if "refund" in intent and intent not in THINK_INTENTS:
        intent = "after_sales_info"
    if ("reschedul" in intent or "change_date" in intent) and intent not in THINK_INTENTS:
        intent = "apply_reschedule"
    if "order" in intent and intent not in THINK_INTENTS:
        intent = "order_query"
    if intent not in THINK_INTENTS:
        return None
    goal = str(raw.get("goal") or "").strip()
    if not goal:
        return None
    entities = raw.get("entities")
    entities = dict(entities) if isinstance(entities, dict) else {}
    missing_raw = raw.get("missing")
    missing = (
        [str(item) for item in missing_raw if str(item or "").strip()]
        if isinstance(missing_raw, list)
        else None
    )
    if missing is None:
        return None
    capabilities_raw = raw.get("capabilities_needed")
    if not isinstance(capabilities_raw, list):
        return None
    capabilities = [str(item) for item in capabilities_raw if str(item or "").strip()]
    # 未知能力不在契约层拒绝：由 nodes 转 handoff unsupported_sop（区分于 invalid_think）。
    ambiguity = raw.get("ambiguity")
    ambiguity = None if ambiguity in (None, "") else str(ambiguity)
    try:
        confidence = float(raw.get("confidence"))
    except (TypeError, ValueError):
        return None
    if not 0 <= confidence <= 1:
        return None
    reason = str(raw.get("reason") or "").strip()
    return {
        "intent": intent,
        "goal": goal,
        "entities": entities,
        "missing": missing,
        "ambiguity": ambiguity,
        "capabilities_needed": capabilities,
        "confidence": confidence,
        "reason": reason,
    }


def _normalize_plan(raw: object) -> dict | None:
    if raw is None:
        return {"steps": [], "current": 0}
    if not isinstance(raw, dict):
        return None
    steps_raw = raw.get("steps") or []
    if not isinstance(steps_raw, list):
        return None
    steps = [str(item) for item in steps_raw if str(item or "").strip()]
    try:
        current = int(raw.get("current") or 0)
    except (TypeError, ValueError):
        return None
    if current < 0 or current > len(steps):
        return None
    return {"steps": steps, "current": current}


def parse_think_decision(text: str) -> dict | None:
    """解析 think-v3 输出；结构不合法返回 None，由调用方转 handoff invalid_think。"""
    raw = extract_json(text)
    if not raw:
        return None
    action = str(raw.get("action") or "").strip().lower()
    if action not in THINK_ACTIONS:
        return None
    understanding = _normalize_understanding(raw.get("understanding"))
    if understanding is None:
        return None
    thought = str(raw.get("thought") or "").strip()
    if not thought:
        return None
    plan = _normalize_plan(raw.get("plan"))
    if plan is None:
        return None
    turn_ready = bool(raw.get("ready_to_reply"))
    plan_step_raw = raw.get("plan_step")
    plan_step = None
    if isinstance(plan_step_raw, dict):
        tool = str(plan_step_raw.get("tool") or "").strip()
        args = plan_step_raw.get("args")
        if tool:
            plan_step = {"tool": tool, "args": dict(args) if isinstance(args, dict) else {}}
    elif plan_step_raw not in (None, ""):
        return None
    ask_intent = raw.get("ask_intent")
    ask_intent = dict(ask_intent) if isinstance(ask_intent, dict) else None
    reply_intent = raw.get("reply_intent")
    reply_intent = dict(reply_intent) if isinstance(reply_intent, dict) else None
    handoff_reason = raw.get("handoff_reason")
    handoff_reason = (
        str(handoff_reason).strip() if handoff_reason not in (None, "") else None
    )
    if handoff_reason is not None and handoff_reason not in HANDOFF_REASONS:
        return None
    if action == "tool" and plan_step is None:
        return None
    if action == "ask" and ask_intent is None:
        return None
    if action == "reply" and reply_intent is None:
        return None
    if action == "handoff" and handoff_reason is None:
        return None
    slots_raw = raw.get("slots")
    slots = [dict(item) for item in slots_raw if isinstance(item, dict)] if isinstance(slots_raw, list) else []
    updates_raw = raw.get("task_updates")
    task_updates = dict(updates_raw) if isinstance(updates_raw, dict) else {}
    return {
        "understanding": understanding,
        "thought": thought,
        "action": action,
        "plan": plan,
        "ready_to_reply": turn_ready,
        "plan_step": plan_step,
        "ask_intent": ask_intent,
        "reply_intent": reply_intent,
        "handoff_reason": handoff_reason,
        "slots": slots,
        "task_updates": task_updates,
    }
