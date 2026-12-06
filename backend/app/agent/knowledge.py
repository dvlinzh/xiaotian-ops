from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from ..config import settings


@dataclass(frozen=True)
class KnowledgeChunk:
    """一段可引用的知识。doc_id 用于回查，path 是相对知识库根目录的路径。"""

    doc_id: str
    title: str
    path: str
    text: str
    score: float = 0.0
    doc_no: str = ""
    version: str = ""
    section_path: str = ""
    layer: str = ""
    chunk_id: int | None = None
    # 快路径门禁用：关键词是否命中、语义分多少；Markdown 源没有这两个信号。
    keyword_rank: int | None = None
    semantic_score: float = 0.0


class KnowledgeSource(Protocol):
    def search(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        ...

    def get(self, doc_id: str) -> KnowledgeChunk | None:
        ...


def _slug(text: str) -> str:
    value = re.sub(r"[^\w一-鿿]+", "-", text.strip().lower()).strip("-")
    return value or "section"


def _terms(query: str) -> list[str]:
    """中英文混合的轻量分词：英文按词，中文按 2 字片段。"""
    lowered = (query or "").lower()
    terms = re.findall(r"[a-z0-9]+", lowered)
    for sequence in re.findall(r"[一-鿿]+", lowered):
        if len(sequence) <= 2:
            terms.append(sequence)
        else:
            terms.extend(sequence[index : index + 2] for index in range(len(sequence) - 1))
    seen: list[str] = []
    for term in terms:
        if term and term not in seen:
            seen.append(term)
    return seen


class MarkdownKnowledgeSource:
    """仓库 Markdown 全文检索；不依赖向量库或 Obsidian 应用。"""

    def __init__(self, root: Path | str | None = None):
        self.root = Path(root or settings.knowledge_dir)
        self._chunks = self._load()

    def _iter_files(self):
        if not self.root.exists():
            return
        for path in sorted(self.root.rglob("*.md")):
            if path.name.lower() == "readme.md":
                continue
            yield path

    def _load(self) -> list[KnowledgeChunk]:
        chunks: list[KnowledgeChunk] = []
        for path in self._iter_files():
            relative = path.relative_to(self.root).as_posix()
            text = path.read_text(encoding="utf-8")
            title = path.stem
            body: list[str] = []
            seen: set[str] = set()
            for line in text.splitlines():
                if line.startswith("#"):
                    if body:
                        chunks.append(
                            self._chunk(relative, title, "\n".join(body).strip(), seen)
                        )
                    title = line.lstrip("#").strip() or path.stem
                    body = []
                else:
                    body.append(line)
            if body:
                chunks.append(self._chunk(relative, title, "\n".join(body).strip(), seen))
        return [chunk for chunk in chunks if chunk.text]

    @staticmethod
    def _chunk(
        relative: str, title: str, text: str, seen: set[str]
    ) -> KnowledgeChunk:
        base = f"{relative}#{_slug(title)}"
        doc_id = base
        counter = 2
        while doc_id in seen:
            doc_id = f"{base}-{counter}"
            counter += 1
        seen.add(doc_id)
        return KnowledgeChunk(doc_id=doc_id, title=title, path=relative, text=text)

    def search(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        terms = _terms(query)
        if not terms:
            return []
        scored: list[KnowledgeChunk] = []
        for chunk in self._chunks:
            title = chunk.title.lower()
            body = chunk.text.lower()
            score = sum(title.count(term) * 2 + body.count(term) for term in terms)
            if score:
                scored.append(replace(chunk, score=float(score)))
        return sorted(scored, key=lambda item: (-item.score, item.path))[:limit]

    def get(self, doc_id: str) -> KnowledgeChunk | None:
        for chunk in self._chunks:
            if chunk.doc_id == doc_id:
                return chunk
        return None


class ObsidianKnowledgeSource(MarkdownKnowledgeSource):
    """Obsidian vault 适配器：vault 就是 Markdown 目录，接口与 Markdown 实现一致。"""

    name = "obsidian"


class DbKnowledgeSource:
    """从后台制度索引检索：关键词 + 语义混合，再按制度优先级重排。

    优先级：供应商细则 > 对应品类规则 > 平台通用规则。
    检索只覆盖已发布、在有效期内、切片版本等于当前版本的制度。
    """

    name = "db"

    def __init__(self, db=None):
        self.db = db

    def _session(self):
        if self.db is not None:
            return self.db, False
        from ..db import SessionLocal

        return SessionLocal(), True

    def search(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        text = (query or "").strip()
        if not text:
            return []
        from ..rag import retrieval

        db, owned = self._session()
        try:
            result = retrieval.search(db, text, final_top_k=limit)
        finally:
            if owned:
                db.close()
        return [
            KnowledgeChunk(
                doc_id=f"kb-{row['chunk_id']}",
                title=row["doc_title"],
                path=row["doc_no"],
                text=row["text"],
                score=float(row["score"]),
                doc_no=row["doc_no"],
                version=row["doc_version"],
                section_path=row["section_path"],
                layer=row["layer"],
                chunk_id=row["chunk_id"],
                keyword_rank=row.get("keyword_rank"),
                semantic_score=float(row.get("semantic_score") or 0.0),
            )
            for row in result.get("results") or []
        ]

    def get(self, doc_id: str) -> KnowledgeChunk | None:
        from ..models import KnowledgeDoc, RagChunk

        raw = str(doc_id or "").removeprefix("kb-")
        try:
            chunk_id = int(raw)
        except ValueError:
            return None
        db, owned = self._session()
        try:
            chunk = db.get(RagChunk, chunk_id)
            if chunk is None:
                return None
            doc = db.get(KnowledgeDoc, chunk.doc_id)
            if doc is None:
                return None
            return KnowledgeChunk(
                doc_id=f"kb-{chunk.id}",
                title=doc.title,
                path=doc.doc_no,
                text=chunk.text,
                score=0.0,
                doc_no=doc.doc_no,
                version=chunk.doc_version,
                section_path=chunk.section_path,
                layer="supplier" if doc.supplier else ("general" if doc.category == "general" else "category"),
                chunk_id=chunk.id,
            )
        finally:
            if owned:
                db.close()



def get_knowledge_source(db=None) -> KnowledgeSource:
    source = settings.knowledge_source.lower()
    if source in ("markdown", "obsidian"):
        if source == "obsidian":
            return ObsidianKnowledgeSource()
        return MarkdownKnowledgeSource()
    return DbKnowledgeSource(db)
