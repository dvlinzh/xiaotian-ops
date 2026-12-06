"""知识库：制度分类、版本状态、与上一版比对的差异。

页面只展示「当前已发布版本」；上一版正文只用于 Diff，不做历史列表。
"""

from __future__ import annotations

import difflib
from datetime import datetime

from ..models import KnowledgeDoc

# 分类顺序即页面书架顺序：先统一规则，再按品类。
CATEGORIES = [
    {"key": "general", "label": "统一规则", "desc": "所有品类共用的下单、退款、开票与例外口径。"},
    {"key": "scenic", "label": "景区乐园", "desc": "门票、乐园、温泉与海洋馆等按次入园的产品。"},
    {"key": "study", "label": "研学旅行", "desc": "一日游、周边游与研学营等含行程、集合的产品。"},
    {"key": "show", "label": "演出", "desc": "展览、剧场、夜游与灯光秀等按时开演的产品。"},
    {"key": "hotel", "label": "酒店餐饮", "desc": "民宿、住宿与含餐产品。"},
]

CATEGORY_LABELS = {item["key"]: item["label"] for item in CATEGORIES}


def _inline_diff(old: str, new: str) -> list[dict]:
    """行内逐字对比：equal 原样，del 旧字，ins 新字。"""
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    parts: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            parts.append({"type": "equal", "text": new[j1:j2]})
            continue
        if i2 > i1:
            parts.append({"type": "del", "text": old[i1:i2]})
        if j2 > j1:
            parts.append({"type": "ins", "text": new[j1:j2]})
    return [part for part in parts if part["text"]]


def diff_content(old: str, new: str) -> dict:
    """按行比对；行数对得上时逐行配对，否则整块算一处改动。"""
    old_lines = old.splitlines()
    new_lines = new.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    segments: list[dict] = []
    changes: list[dict] = []

    def push_change(old_text: str, new_text: str) -> None:
        change = {
            "no": len(changes) + 1,
            "old": old_text,
            "new": new_text,
            "inline": _inline_diff(old_text, new_text),
        }
        changes.append(change)
        segments.append({"type": "change", **change})

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            segments.append({"type": "equal", "text": "\n".join(old_lines[i1:i2])})
            continue
        if tag == "replace" and (i2 - i1) == (j2 - j1):
            for old_line, new_line in zip(old_lines[i1:i2], new_lines[j1:j2]):
                push_change(old_line, new_line)
            continue
        push_change("\n".join(old_lines[i1:i2]), "\n".join(new_lines[j1:j2]))

    return {"segments": segments, "changes": changes}


def effective_state(doc: KnowledgeDoc, now: datetime | None = None) -> str:
    """pending 未生效 / active 生效中 / expired 已失效。"""
    moment = now or datetime.now()
    if doc.effective_from and moment < doc.effective_from:
        return "pending"
    if doc.effective_to and moment > doc.effective_to:
        return "expired"
    return "active"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def serialize_doc(
    doc: KnowledgeDoc,
    *,
    read_version: str | None = None,
    with_content: bool = False,
) -> dict:
    payload = {
        "id": doc.id,
        "doc_no": doc.doc_no,
        "title": doc.title,
        "category": doc.category,
        "category_label": CATEGORY_LABELS.get(doc.category, doc.category),
        "supplier": doc.supplier or "",
        "version": doc.version,
        "status": doc.status,
        "effective_state": effective_state(doc),
        "summary": doc.summary,
        "change_note": doc.change_note,
        "published_at": _iso(doc.published_at),
        "updated_at": _iso(doc.updated_at),
        "effective_from": _iso(doc.effective_from),
        "effective_to": _iso(doc.effective_to),
        # 版本号变了（或从没读过）= 有更新未查看，书封上出红点。
        "has_update": bool(doc.version) and (read_version or "") != doc.version,
    }
    if with_content:
        payload["content"] = doc.content
        payload["prev_version"] = doc.prev_version
        payload["diff"] = (
            diff_content(doc.prev_content, doc.content) if doc.prev_content.strip() else None
        )
    return payload
