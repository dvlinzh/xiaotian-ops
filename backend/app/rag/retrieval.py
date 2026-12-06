"""混合检索：关键词 BM25 + 本地语义向量，融合后按制度优先级重排。

检索范围只含「已发布且在有效期内、切片版本等于制度当前版本」的制度。
制度改版、下架或删除后，旧切片要么版本对不上、要么随重建被清掉，结果立即变化；
历史回答的引用快照留在 trace 里，不受后续变更影响。
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import KnowledgeDoc, RagChunk
from . import llm_semantic
from . import settings as rag_settings
from .embedding import KIND as EMBEDDING_KIND
from .embedding import cosine, embed, expand_terms, raw_terms
from .index import ensure_index, fresh_chunk_count, published_docs

LAYER_SUPPLIER = "supplier"
LAYER_CATEGORY = "category"
LAYER_GENERAL = "general"

LAYER_LABELS = {
    LAYER_SUPPLIER: "供应商细则",
    LAYER_CATEGORY: "品类规则",
    LAYER_GENERAL: "平台通用",
}
LAYER_BONUS = {LAYER_SUPPLIER: 0.0, LAYER_CATEGORY: 0.0, LAYER_GENERAL: 0.0}
PRIORITY_LABELS = {
    LAYER_SUPPLIER: "供应商细则优先",
    LAYER_CATEGORY: "品类规则优先",
    LAYER_GENERAL: "平台通用规则",
}

CATEGORY_HINTS: dict[str, tuple[str, ...]] = {
    "scenic": ("景区", "乐园", "欢乐谷", "海洋馆", "温泉", "爬山", "观光", "园区"),
    "study": ("研学", "营地", "夏令营", "冬令营", "亲子营", "成团", "带队", "一日游"),
    "show": ("演出", "剧场", "话剧", "音乐会", "演唱会", "聚橙", "场次", "开演"),
    "hotel": ("酒店", "民宿", "客房", "入住", "房型", "自助餐"),
}

SEMANTIC_FLOOR = 0.10
RELATIVE_FLOOR = 0.65
PREFERRED_SLOTS = 2


@dataclass
class Candidate:
    chunk: RagChunk
    doc: KnowledgeDoc
    keyword_score: float = 0.0
    keyword_rank: int | None = None
    semantic_score: float = 0.0
    semantic_rank: int | None = None
    layer: str = LAYER_GENERAL
    fused: float = 0.0
    bonus: float = 0.0
    meta: dict = field(default_factory=dict)

    @property
    def score(self) -> float:
        return self.fused + self.bonus

    @property
    def strong(self) -> bool:
        return self.keyword_rank is not None or self.semantic_score >= 0.16


def _layer_of(doc: KnowledgeDoc) -> str:
    if doc.supplier:
        return LAYER_SUPPLIER
    if doc.category == "general":
        return LAYER_GENERAL
    return LAYER_CATEGORY


def _tokens(text: str) -> list[str]:
    return raw_terms(text)


def _supplier_in_query(name: str, text: str) -> bool:
    if not name:
        return False
    if name in text:
        return True
    for size in range(min(5, len(name)), 2, -1):
        if name[-size:] in text:
            return True
    return False


def _detect_supplier(query: str, docs: list[KnowledgeDoc]) -> str:
    lowered = (query or "").lower()
    best = ""
    for name in {doc.supplier for doc in docs if doc.supplier}:
        if _supplier_in_query(name.lower(), lowered) and len(name) > len(best):
            best = name
    return best


def _detect_category(query: str) -> str:
    lowered = (query or "").lower()
    for key, hints in CATEGORY_HINTS.items():
        if any(hint in lowered for hint in hints):
            return key
    return ""


def _bm25(
    chunks: list[tuple[RagChunk, KnowledgeDoc]], terms: list[str], top_n: int
) -> list[tuple[float, RagChunk, KnowledgeDoc]]:
    if not chunks or not terms:
        return []
    tokenized: list[list[str]] = []
    doc_freq: Counter = Counter()
    for chunk, _doc in chunks:
        tokens = _tokens(f"{chunk.section_path}\n{chunk.text}")
        tokenized.append(tokens)
        for term in set(terms):
            if term in tokens:
                doc_freq[term] += 1
    total = len(chunks)
    avgdl = sum(len(tokens) for tokens in tokenized) / max(1, total)
    k1, b = 1.5, 0.75
    ranked: list[tuple[float, RagChunk, KnowledgeDoc]] = []
    for (chunk, doc), tokens in zip(chunks, tokenized):
        counts = Counter(tokens)
        length = len(tokens)
        score = 0.0
        for term in terms:
            freq = counts.get(term, 0)
            if not freq:
                continue
            df = doc_freq.get(term, 0)
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            score += idf * freq * (k1 + 1) / (
                freq + k1 * (1 - b + b * length / max(1e-6, avgdl))
            )
        if score > 0:
            ranked.append((score, chunk, doc))
    ranked.sort(key=lambda item: -item[0])
    return ranked[:top_n]


def _semantic(
    chunks: list[tuple[RagChunk, KnowledgeDoc]], query: str, top_n: int
) -> list[tuple[float, RagChunk, KnowledgeDoc]]:
    vector = embed(query)
    if not any(vector):
        return []
    ranked: list[tuple[float, RagChunk, KnowledgeDoc]] = []
    for chunk, doc in chunks:
        if chunk.embedding_kind != EMBEDDING_KIND:
            continue
        score = cosine(vector, list(chunk.embedding or []))
        if score > 0:
            ranked.append((score, chunk, doc))
    ranked.sort(key=lambda item: -item[0])
    return ranked[:top_n]


def _effective(doc: KnowledgeDoc, moment: datetime) -> bool:
    if doc.effective_from and moment < doc.effective_from:
        return False
    if doc.effective_to and moment > doc.effective_to:
        return False
    return True


def _load(db: Session, cfg: dict) -> tuple[list[tuple[RagChunk, KnowledgeDoc]], int, int]:
    version_id = rag_settings.active_index_id(db)
    # 跑候选索引时不在检索过程中补建，候选索引由发布回归提前建好。
    if rag_settings.get_index_override() is None:
        ensure_index(db, cfg)
    docs = published_docs(db)
    now = datetime.now()
    live = {doc.id: doc for doc in docs if _effective(doc, now)}
    rows = (
        db.query(RagChunk, KnowledgeDoc)
        .join(KnowledgeDoc, RagChunk.doc_id == KnowledgeDoc.id)
        .filter(
            KnowledgeDoc.status == "published",
            RagChunk.index_version_id == version_id,
        )
        .all()
    )
    chunks = [
        (chunk, doc)
        for chunk, doc in rows
        if chunk.doc_version == doc.version and doc.id in live
    ]
    stale = sum(
        1 for doc in live.values() if not fresh_chunk_count(db, doc, version_id)
    )
    return chunks, len(live), stale


def search(
    db: Session,
    query: str,
    *,
    keyword_top_n: int | None = None,
    semantic_top_n: int | None = None,
    final_top_k: int | None = None,
    semantic_engine: str | None = None,
    supplier: str = "",
    category: str = "",
    cfg: dict | None = None,
) -> dict:
    started = time.perf_counter()
    text = (query or "").strip()
    config = cfg or rag_settings.load(db)
    keyword_n = int(keyword_top_n or config["keyword_top_n"])
    semantic_n = int(semantic_top_n or config["semantic_top_n"])
    final_k = int(final_top_k or config["final_top_k"])
    keyword_n = max(1, min(100, keyword_n))
    semantic_n = max(1, min(100, semantic_n))
    final_k = max(1, min(20, final_k))

    chunks, doc_count, stale = _load(db, config)
    result: dict = {
        "query": text,
        "params": {
            "keyword_top_n": keyword_n,
            "semantic_top_n": semantic_n,
            "final_top_k": final_k,
            "semantic_engine": (semantic_engine or config["semantic_engine"]),
        },
        "semantic": {
            "engine": semantic_engine or config["semantic_engine"],
            "source": "",
            "keywords": [],
            "rewrites": [],
        },
        "stats": {
            "published_docs": doc_count,
            "indexed_chunks": len(chunks),
            "stale_docs": stale,
            "keyword_candidates": 0,
            "semantic_candidates": 0,
            "merged_candidates": 0,
        },
        "priority": {
            "rule": LAYER_GENERAL,
            "label": PRIORITY_LABELS[LAYER_GENERAL],
            "supplier": "",
            "category": "",
            "note": "未识别到供应商或品类线索，按融合得分排序。",
        },
        "results": [],
        "took_ms": 0,
    }
    if not text:
        result["took_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return result

    terms = expand_terms(text)
    keyword_hits = _bm25(chunks, terms, keyword_n)
    engine = str(semantic_engine or config["semantic_engine"])
    if engine == "llm":
        expansion = llm_semantic.expand_query(db, text)
        semantic_terms = expand_terms(expansion["text"])
        semantic_hits = _bm25(chunks, semantic_terms, semantic_n)
        result["semantic"].update(
            {
                "source": expansion["source"],
                "keywords": expansion["keywords"],
                "rewrites": expansion["rewrites"],
            }
        )
    else:
        semantic_hits = _semantic(chunks, text, semantic_n)
        result["semantic"].update({"source": "local-vector"})
    result["stats"]["keyword_candidates"] = len(keyword_hits)
    result["stats"]["semantic_candidates"] = len(semantic_hits)

    pool: dict[int, Candidate] = {}
    for rank, (score, chunk, doc) in enumerate(keyword_hits, start=1):
        item = pool.setdefault(chunk.id, Candidate(chunk=chunk, doc=doc))
        item.keyword_score = round(score, 4)
        item.keyword_rank = rank
    for rank, (score, chunk, doc) in enumerate(semantic_hits, start=1):
        item = pool.setdefault(chunk.id, Candidate(chunk=chunk, doc=doc))
        item.semantic_score = round(score, 4)
        item.semantic_rank = rank

    kw_max = max((item[0] for item in keyword_hits), default=0.0)
    sem_max = max((item[0] for item in semantic_hits), default=0.0)
    supplier_hint = (supplier or _detect_supplier(text, [doc for _chunk, doc in chunks])).strip()
    category_hint = (category or _detect_category(text)).strip()
    # 供应商细则只在问题点到这家供应商时参与；没点到就不拿别家细则来凑数。
    pool = {
        chunk_id: item
        for chunk_id, item in pool.items()
        if not item.doc.supplier or item.doc.supplier == supplier_hint
    }
    for item in pool.values():
        item.layer = _layer_of(item.doc)
        keyword_part = item.keyword_score / kw_max if kw_max else 0.0
        semantic_part = item.semantic_score / sem_max if sem_max else 0.0
        fused = 0.55 * keyword_part + 0.45 * semantic_part
        if item.semantic_score < SEMANTIC_FLOOR and item.keyword_rank is None:
            fused = 0.0
        item.fused = round(fused, 4)
        item.bonus = 0.0

    priority_rule = LAYER_GENERAL
    note = "未识别到供应商或品类线索，按融合得分排序。"
    preferred: list[Candidate] = []
    if supplier_hint:
        preferred = [
            item
            for item in pool.values()
            if item.doc.supplier == supplier_hint and item.strong
        ]
        if preferred:
            priority_rule = LAYER_SUPPLIER
            note = (
                f"命中供应商「{supplier_hint}」的细则：先取该细则最相关的 "
                f"{PREFERRED_SLOTS} 段，剩余按融合得分补齐。"
            )
    if priority_rule == LAYER_GENERAL and category_hint:
        preferred = [
            item
            for item in pool.values()
            if item.doc.category == category_hint and item.strong
        ]
        if preferred:
            priority_rule = LAYER_CATEGORY
            note = (
                "没有命中供应商细则，先取对应品类规则最相关的 "
                f"{PREFERRED_SLOTS} 段，剩余按融合得分补齐。"
            )
    result["priority"].update(
        {
            "rule": priority_rule,
            "label": PRIORITY_LABELS[priority_rule],
            "supplier": supplier_hint,
            "category": category_hint if category_hint else "",
            "note": note,
        }
    )

    ranked = [item for item in pool.values() if item.score > 0]
    ranked.sort(key=lambda item: (-item.score, item.chunk.doc_id, item.chunk.chunk_no))
    result["stats"]["merged_candidates"] = len(ranked)
    if not ranked:
        result["took_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return result
    floor = ranked[0].score * RELATIVE_FLOOR
    ranked = [item for item in ranked if item.score >= floor]
    picked: list[Candidate] = []
    if preferred:
        preferred.sort(key=lambda item: (-item.score, item.chunk.chunk_no))
        picked = preferred[: min(PREFERRED_SLOTS, final_k)]
    rest = [item for item in ranked if item not in picked]
    final = (picked + rest[: max(0, final_k - len(picked))])[:final_k]
    result["results"] = [_serialize(item, index) for index, item in enumerate(final, start=1)]
    result["took_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return result


def _serialize(item: Candidate, rank: int) -> dict:
    chunk = item.chunk
    doc = item.doc
    return {
        "rank": rank,
        "chunk_id": chunk.id,
        "doc_id": doc.id,
        "doc_no": doc.doc_no or f"kb-{doc.id}",
        "doc_title": doc.title,
        "doc_version": doc.version,
        "category": doc.category,
        "supplier": doc.supplier or "",
        "section_path": chunk.section_path,
        "chunk_no": chunk.chunk_no,
        "text": chunk.text,
        "char_len": chunk.char_len,
        "kind": chunk.kind,
        "keyword_score": item.keyword_score,
        "keyword_rank": item.keyword_rank,
        "semantic_score": item.semantic_score,
        "semantic_rank": item.semantic_rank,
        "fused_score": item.fused,
        "priority_bonus": item.bonus,
        "score": round(item.score, 4),
        "layer": item.layer,
        "layer_label": LAYER_LABELS[item.layer],
    }


def citations(result: dict) -> list[dict]:
    """把检索结果收敛成可写入 trace 的引用快照。"""
    return [
        {
            "doc_id": row["doc_id"],
            "doc_no": row["doc_no"],
            "title": row["doc_title"],
            "version": row["doc_version"],
            "chunk_id": row["chunk_id"],
            "section_path": row["section_path"],
            "layer": row["layer"],
            "score": row["score"],
        }
        for row in result.get("results") or []
    ]


def search_citations(db: Session, query: str, limit: int = 5) -> tuple[list[dict], dict]:
    result = search(db, query, final_top_k=limit)
    return result.get("results") or [], result
