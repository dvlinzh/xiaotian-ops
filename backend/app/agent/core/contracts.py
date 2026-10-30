"""节点输出的 JSON 契约：safety / route 结构校验与 think JSON 抽取。

只校验结构与取值范围；think 的语义校验（action 枚举、SOP/工具白名单、
slot quote）在 ``nodes.think_node`` 里结合会话上下文做。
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
