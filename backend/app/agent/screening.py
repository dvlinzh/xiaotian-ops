"""敏感内容筛查：词表（第一层）+ LLM 语义（第二层，结果由 rewrite 节点带回）。

设计 §7：词表命中直接拦；语义 ≥0.8 直接拦；<0.8 澄清一次，同会话第二次转人工；
全部动作写 screening_events 审计（HMAC 哈希，不存原文）。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path

import yaml

from ..models import ScreeningEvent
from .persona import screening_block, screening_clarify

SCREENING_YAML = Path(__file__).parent / "screening.yaml"

BLOCK_REPLY = screening_block()
CLARIFY_REPLY = screening_clarify()
HANDOFF_REASON = "screening_low_confidence"

# LLM 语义高置信拦截阈值（Q20：0.8，可调）。
SEMANTIC_BLOCK_THRESHOLD = 0.8


def _load() -> dict[str, list[tuple[str, re.Pattern[str]]]]:
    raw = yaml.safe_load(SCREENING_YAML.read_text(encoding="utf-8"))
    compiled: dict[str, list[tuple[str, re.Pattern[str]]]] = {}
    for category, spec in (raw.get("categories") or {}).items():
        entries: list[tuple[str, re.Pattern[str]]] = []
        for item in spec.get("patterns") or []:
            if isinstance(item, dict):
                entries.append((str(item.get("id") or ""), re.compile(str(item.get("pattern") or ""), re.IGNORECASE)))
            else:  # 兼容裸字符串
                entries.append((f"{category}_0", re.compile(str(item), re.IGNORECASE)))
        compiled[category] = entries
    return compiled


# 模块加载时编译一次缓存（Eng Review C2）；改词表需重启进程。
COMPILED = _load()


def wordlist_screen(message: str) -> list[dict]:
    """返回命中的 [{"category", "pattern_id"}]；injection/political/porn 都走这里。"""
    hits: list[dict] = []
    for category, entries in COMPILED.items():
        for pattern_id, pattern in entries:
            if pattern.search(message):
                hits.append({"category": category, "pattern_id": pattern_id})
    return hits


def hash_message(message: str) -> str:
    """HMAC-SHA256，不留原文（Eng Review：短消息无盐哈希可被字典反推，用服务端密钥）。"""
    key = os.getenv("SCREENING_HASH_KEY", "ttzm-demo-screening-key")
    return hmac.new(key.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def record_event(
    db,
    session_id: str,
    *,
    category: str,
    source: str,
    action: str,
    confidence: float | None = None,
    pattern_id: str = "",
    message: str = "",
) -> ScreeningEvent:
    event = ScreeningEvent(
        session_id=session_id,
        category=category,
        source=source,
        action=action,
        confidence=confidence,
        pattern_id=pattern_id,
        message_hash=hash_message(message) if message else "",
    )
    db.add(event)
    return event
