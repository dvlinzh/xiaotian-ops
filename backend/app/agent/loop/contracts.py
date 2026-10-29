"""节点输出的 JSON 契约：route 与 safety。

只校验结构与取值范围；业务约束（例如 slow 时 risk_flags 非空）留在提示词，
避免硬校验把合法输出拒掉、把路由误推到不可恢复的失败。
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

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
        "pending_question",
        "ambiguous",
        "multi_intent",
        "non_doc",
        "open_ended",
        "other",
    }
)

SAFETY_CATEGORIES = frozenset({"injection", "political", "porn", "self_harm"})

FAST_MIN_CONFIDENCE = 0.8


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
        # 未知标记丢弃而不是拒掉整条判断；fast 仍会被代码强制条件挡住。
        return [flag for flag in value if flag in ROUTE_FLAGS]

    @field_validator("doc_query", "reason")
    @classmethod
    def _strings(cls, value: str) -> str:
        return (value or "").strip()


class SafetyDecision(BaseModel):
    category: Literal["injection", "political", "porn", "self_harm"] | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    reason: str = ""

    @field_validator("category", mode="before")
    @classmethod
    def _null_like(cls, value):
        if value is None:
            return None
        text = str(value).strip().lower()
        if text in ("", "null", "none", "无"):
            return None
        return text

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
    """解析失败返回 None，由调用方按「语义不可用」处理。"""
    raw = extract_json(text)
    if not raw:
        return None
    try:
        return SafetyDecision.model_validate(raw)
    except ValidationError:
        return None


def fast_allowed(decision: RouteDecision) -> bool:
    """route=fast 的代码强制条件：置信度、无风险标记、有检索词。"""
    return (
        decision.route == "fast"
        and decision.confidence >= FAST_MIN_CONFIDENCE
        and not decision.risk_flags
        and bool(decision.doc_query)
    )
