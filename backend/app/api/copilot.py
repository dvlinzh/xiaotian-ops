"""Copilot 配置：全局开关、个人开关与交付参数。

Copilot 没有自己的提示词和版本，始终跟随线上 think / respond。
这里只存「交付方式」相关的配置，不碰 Agent 主链。
"""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..agent.core import prompts as core_prompts
from ..agent.toolbox import search_knowledge
from ..db import get_db
from ..models import ChatSession, User
from ..security import get_current_user, require_roles
from ..services import conversations as conversation_service
from ..services.settings import get_setting, set_setting

router = APIRouter(prefix="/api/copilot", tags=["copilot"])

CONFIG_KEY = "copilot.config"
PREFERENCE_KEY = "copilot.preference"

DEFAULT_CONFIG = {
    "enabled": True,
    "suggestion_limit": 2,
    "show_evidence_link": True,
}


class CopilotConfigIn(BaseModel):
    enabled: bool = True
    suggestion_limit: int = Field(default=2, ge=1, le=3)
    show_evidence_link: bool = True


class CopilotPreferenceIn(BaseModel):
    enabled: bool = True


def _read_config(db: Session) -> dict:
    raw = get_setting(db, CONFIG_KEY)
    if not raw:
        return dict(DEFAULT_CONFIG)
    try:
        saved = json.loads(raw)
    except (TypeError, ValueError):
        return dict(DEFAULT_CONFIG)
    if not isinstance(saved, dict):
        return dict(DEFAULT_CONFIG)
    return {
        "enabled": bool(saved.get("enabled", DEFAULT_CONFIG["enabled"])),
        "suggestion_limit": min(
            3, max(1, int(saved.get("suggestion_limit", DEFAULT_CONFIG["suggestion_limit"])))
        ),
        "show_evidence_link": bool(
            saved.get("show_evidence_link", DEFAULT_CONFIG["show_evidence_link"])
        ),
    }


def _read_preference(db: Session, user_id: int) -> bool:
    raw = get_setting(db, f"{PREFERENCE_KEY}.{user_id}")
    if not raw:
        return True
    try:
        saved = json.loads(raw)
    except (TypeError, ValueError):
        return True
    return bool(saved.get("enabled", True)) if isinstance(saved, dict) else True


def _prompt_versions(db: Session) -> dict:
    return {
        "think": core_prompts.get_system_prompt(db, "think")[1],
        "respond": core_prompts.get_system_prompt(db, "respond")[1],
    }


def _overview(db: Session, user: User) -> dict:
    config = _read_config(db)
    personal_enabled = _read_preference(db, user.id)
    return {
        "config": config,
        "personal_enabled": personal_enabled,
        "effective_enabled": bool(config["enabled"] and personal_enabled),
        "online": _prompt_versions(db),
        "can_manage": user.role == "developer",
    }


_HIGHLIGHT_WORDS = (
    "退款",
    "退票",
    "手续费",
    "可退",
    "不可退",
    "原路退回",
    "退款时限",
    "出行前",
    "工作日",
)
_HIGHLIGHT_RE = re.compile(r"\d+(?:\.\d+)?\s*%|出行前\s*\d+\s*小时|提前\s*\d+\s*小时|\d+\s*个工作日")

# 知识库检索不能直接拿顾客口语去搜，先按意图收窄到制度主题。
_INTENT_QUERY = {
    "refund": "平台通用 退款 手续费 原路退回",
    "reschedule": "平台通用 改期 退票 规则",
    "complaint": "平台通用 投诉 处理 时效",
    "invoice": "平台通用 发票 开票",
    "order_query": "平台通用 订单 查询 状态",
    "presale": "平台通用 售前 退改 规则",
    "inquiry": "平台通用 售前 退改 规则",
    "after_sales_info": "平台通用 售后 退款 规则",
}


def _highlights(text: str, extra: list[str] | None = None) -> list[str]:
    """给前端标黄用：只返回确实出现在片段里的重点词，不猜原文。"""
    values: list[str] = []
    for word in (*_HIGHLIGHT_WORDS, *(extra or [])):
        if word and word in text and word not in values:
            values.append(word)
    for match in _HIGHLIGHT_RE.findall(text):
        if match not in values:
            values.append(match)
    return values


def _evidence_item(
    *,
    item_id: str,
    title: str,
    source: str,
    text: str,
    kind: str,
    extra_highlights: list[str] | None = None,
) -> dict:
    return {
        "id": item_id,
        "title": title,
        "source": source,
        "text": text,
        "kind": kind,
        "highlights": _highlights(text, extra_highlights),
    }


@router.get("/evidence/{session_id}")
def get_evidence(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """右栏制度依据：产品规则 + 已发布知识库切片，不拿会话原话冒充制度。"""
    overview = _overview(db, user)
    if not overview["effective_enabled"]:
        return {"enabled": False, "items": []}

    session = (
        db.query(ChatSession)
        .filter(ChatSession.session_id == session_id)
        .first()
    )
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if user.role not in ("supervisor", "developer") and session.owner_id != user.id:
        raise HTTPException(status_code=403, detail="只能查看自己会话的依据")

    detail = conversation_service.conversation_detail(db, session)
    order = detail.get("order") or {}
    quote = order.get("quote") or {}
    product = str(order.get("product_name") or "")
    items: list[dict] = []

    policy_text = str(quote.get("policy_text") or "").strip()
    if policy_text:
        version = str(quote.get("rule_version") or "").strip()
        items.append(
            _evidence_item(
                item_id="product-rule",
                title="产品退款规则",
                source=f"产品规则{(' · ' + version) if version else ''}",
                text=policy_text,
                kind="product_rule",
                extra_highlights=[product] if product else None,
            )
        )

    request = str(detail.get("request_summary") or "").strip()
    intent = str(detail.get("intent") or "").strip()
    # 会话意图有时是笼统的 inquiry；有报价单 / 明确关键词时以业务动作为准。
    if quote:
        intent = "refund"
    elif "投诉" in request or "有没有人管" in request or "经理" in request:
        intent = "complaint"
        intent = "complaint"
    elif "发票" in request:
        intent = "invoice"
    elif "改" in request:
        intent = "reschedule"
    elif "退" in request:
        intent = "refund"
    query = _INTENT_QUERY.get(intent) or request
    if not query:
        return {"enabled": True, "items": items}

    result = search_knowledge(db, query, limit=4)
    for index, chunk in enumerate((result.data or [])[:3]):
        text = str(chunk.get("text") or "").strip()
        if not text or any(item["text"] == text for item in items):
            continue
        title = str(chunk.get("title") or "制度")
        section = str(chunk.get("section_path") or "").strip()
        source_parts = [
            str(chunk.get("doc_no") or "").strip(),
            str(chunk.get("version") or "").strip(),
            section,
        ]
        source = " · ".join(part for part in source_parts if part)
        items.append(
            _evidence_item(
                item_id=f"knowledge-{chunk.get('doc_id') or index}-{index}",
                title=title,
                source=source or "知识库",
                text=text,
                kind="knowledge",
                extra_highlights=[product] if product else None,
            )
        )

    return {"enabled": True, "items": items[:3]}


@router.get("/overview")
def get_overview(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return _overview(db, user)


@router.put("/config")
def update_config(
    payload: CopilotConfigIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("developer")),
) -> dict:
    set_setting(
        db,
        CONFIG_KEY,
        json.dumps(payload.model_dump(), ensure_ascii=False),
        user=user,
    )
    db.commit()
    return _overview(db, user)


@router.put("/preference")
def update_preference(
    payload: CopilotPreferenceIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    set_setting(
        db,
        f"{PREFERENCE_KEY}.{user.id}",
        json.dumps({"enabled": payload.enabled}, ensure_ascii=False),
        user=user,
    )
    db.commit()
    return _overview(db, user)
