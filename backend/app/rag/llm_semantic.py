"""用全局配置的大模型做查询语义扩展。

检索时先把顾客问题改写成一组同义说法和业务词，再拿这些词去召回。
模型不可用（未配置 Key、超时、返回格式不对）时自动降级为本地同义词扩展，
检索不中断；结果里会标明本次语义通道用的是 llm 还是 local-fallback。
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict

from sqlalchemy.orm import Session

from ..agent.llm import chat_completion
from .embedding import expand_terms

_CACHE: OrderedDict[str, dict] = OrderedDict()
_CACHE_LIMIT = 200

SYSTEM_PROMPT = """你是票务客服知识库的检索助手。把顾客问题改写成检索词，只做改写，不回答问题，不编造制度。

只输出一个 JSON 对象：
{"keywords": ["8-12 个词"], "rewrites": ["2 条更书面的同义问法"]}

要求：
- keywords 要覆盖同义词、口语说法、业务术语（如「退票」「退款手续费」「改期」）；
- 不要放「怎么办」「可以吗」这类无检索价值的词；
- rewrites 保持原意，换一种客服/制度里的书面说法。"""


def _parse_json(text: str) -> dict:
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    match = re.search(r"\{.*\}", raw, re.S)
    if match:
        raw = match.group(0)
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _clean_keywords(value) -> list[str]:
    if not isinstance(value, list):
        return []
    words: list[str] = []
    for item in value:
        word = str(item or "").strip()
        if 1 < len(word) <= 20 and word not in words:
            words.append(word)
    return words[:12]


def expand_query(db: Session, query: str) -> dict:
    """返回 {text, keywords, rewrites, source}；result 始终可检索。"""
    text = (query or "").strip()
    cache_key = text.lower()
    if cache_key in _CACHE:
        cached = dict(_CACHE[cache_key])
        _CACHE.move_to_end(cache_key)
        return cached

    keywords: list[str] = []
    rewrites: list[str] = []
    source = "local"
    try:
        content = chat_completion(
            db,
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            temperature=0,
            max_tokens=400,
            timeout=12,
            response_format={"type": "json_object"},
            reasoning=False,
        )
        data = _parse_json(content)
        keywords = _clean_keywords(data.get("keywords"))
        if isinstance(data.get("rewrites"), list):
            rewrites = [str(item).strip() for item in data["rewrites"] if str(item).strip()][:3]
        if keywords:
            source = "llm"
    except Exception:  # noqa: BLE001 - 模型不可用就降级，不阻断检索
        keywords = []
        rewrites = []

    if not keywords:
        keywords = expand_terms(text)
        source = "local-fallback"
    semantic_text = " ".join(keywords + rewrites) or text
    payload = {
        "text": semantic_text,
        "keywords": keywords,
        "rewrites": rewrites,
        "source": source,
    }
    if source == "llm":
        _CACHE[cache_key] = payload
        if len(_CACHE) > _CACHE_LIMIT:
            _CACHE.popitem(last=False)
    return payload
