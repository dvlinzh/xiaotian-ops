"""制度切块：层级切分与固定长度切分。

两种方式都尽量不把表格、图片切碎；「其他切片规则」里的自然语言会转成开关。
切块只依赖正文，不读写数据库，方便单测与试跑。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .settings import parse_other_rules

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
TABLE_RE = re.compile(r"^\s*\|.*\|\s*$")
SENTENCE_RE = re.compile(r"(?<=[。！？；])")


@dataclass
class ChunkDraft:
    chunk_no: int
    section_path: str
    text: str
    kind: str = "text"
    meta: dict = field(default_factory=dict)

    @property
    def char_len(self) -> int:
        return len(self.text)


def _heading(line: str) -> tuple[int, str] | None:
    match = HEADING_RE.match(line.strip())
    if not match:
        return None
    return len(match.group(1)), match.group(2).strip()


def _is_image(line: str) -> bool:
    return bool(IMAGE_RE.search(line))


def _kind_of(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return "text"
    table = [line for line in lines if TABLE_RE.match(line)]
    images = [line for line in lines if _is_image(line)]
    if len(table) == len(lines):
        return "table"
    if len(images) == len(lines):
        return "image"
    if table:
        return "mixed"
    return "text"


def _join_path(parts: list[str]) -> str:
    return " > ".join(part for part in parts if part)


def _split_sentences(text: str) -> list[str]:
    parts = [part for part in SENTENCE_RE.split(text) if part]
    return parts or [text]


def _hard_split(text: str, size: int) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)]


def _split_oversized(text: str, size: int) -> list[str]:
    pieces: list[str] = []
    current = ""
    for sentence in _split_sentences(text):
        if len(sentence) > size:
            if current:
                pieces.append(current)
                current = ""
            pieces.extend(_hard_split(sentence, size))
            continue
        if current and len(current) + len(sentence) > size:
            pieces.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        pieces.append(current)
    return pieces


def _blocks(text: str) -> list[tuple[str, str]]:
    """把正文拆成段落 / 表格 / 图片块，供拆分与固定长度打包。"""
    blocks: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        chunk = "\n".join(buffer).strip()
        if chunk:
            blocks.append(("text", chunk))
        buffer = []

    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if TABLE_RE.match(line):
            flush()
            table: list[str] = []
            while index < len(lines) and TABLE_RE.match(lines[index]):
                table.append(lines[index])
                index += 1
            blocks.append(("table", "\n".join(table).strip()))
            continue
        if _is_image(line):
            flush()
            blocks.append(("image", line.strip()))
            index += 1
            continue
        if not line.strip():
            flush()
            index += 1
            continue
        buffer.append(line)
        index += 1
    flush()
    return blocks


def _pack_blocks(
    blocks: list[tuple[str, str]],
    *,
    size: int,
    overlap: int,
    protect_tables: bool,
    protect_images: bool,
) -> list[tuple[str, str, list[str]]]:
    """把块打包成不超过 size 的片段，返回 (text, kind, merged_block_kinds)。"""
    pieces: list[tuple[str, str, list[str]]] = []
    current = ""
    kinds: list[str] = []
    previous_tail = ""

    def flush() -> None:
        nonlocal current, kinds, previous_tail
        text = current.strip()
        if text:
            kind = _kind_of(text)
            pieces.append((text, kind, list(kinds)))
            previous_tail = _overlap_tail(text, overlap)
        current = ""
        kinds = []

    for kind, block in blocks:
        protected = (kind == "table" and protect_tables) or (
            kind == "image" and protect_images
        )
        if len(block) > size and not protected:
            flush()
            for piece in _split_oversized(block, max(50, size - overlap)):
                text = f"{previous_tail}{piece}" if previous_tail and pieces else piece
                text = text.strip()
                if text:
                    pieces.append((text, _kind_of(text), [kind]))
                    previous_tail = _overlap_tail(text, overlap)
            continue
        if current and len(current) + len(block) + 1 > size:
            flush()
        if not current and previous_tail and overlap:
            current = previous_tail
        current = f"{current}\n{block}".strip() if current else block
        kinds.append(kind)
    flush()
    return pieces


def _overlap_tail(text: str, limit: int) -> str:
    tail = text.strip()
    if not tail or limit <= 0:
        return ""
    lines = [line for line in tail.splitlines() if line.strip()]
    if lines and TABLE_RE.match(lines[-1]):
        text_lines = [line for line in lines if not TABLE_RE.match(line)]
        tail = "\n".join(text_lines).strip()
    if not tail:
        return ""
    if len(tail) <= limit:
        return tail
    cut = tail[-limit:]
    # 从标点后开始，避免半句话；找不到就原样截取。
    match = re.search(r"[。！？；，,.!?;]", cut)
    return cut[match.end() :].strip() if match else cut.strip()


def _meta(
    doc,
    *,
    chunk_no: int,
    section_path: str,
    kind: str,
    rules: dict,
    extra: dict | None = None,
) -> dict:
    payload = {
        "doc_id": doc.id,
        "doc_no": doc.doc_no or f"kb-{doc.id}",
        "title": doc.title,
        "version": doc.version,
        "category": doc.category,
        "supplier": doc.supplier or "",
        "chunk_no": chunk_no,
        "section_path": section_path,
        "kind": kind,
        "rules": rules,
    }
    if extra:
        payload.update(extra)
    return payload


def _hierarchical(doc, cfg: dict, rules: dict) -> list[ChunkDraft]:
    max_chars = int(cfg["hierarchy_max_chars"])
    min_chars = int(cfg["hierarchy_min_chars"])
    heading_level = int(cfg["hierarchy_heading_level"])
    protect_tables = bool(rules["protect_tables"])
    protect_images = bool(rules["protect_images"])

    sections: list[dict] = []
    stack: list[tuple[int, str]] = []
    current: dict | None = None
    for line in (doc.content or "").splitlines():
        heading = _heading(line)
        if heading and heading[0] <= heading_level:
            if current is not None:
                sections.append(current)
            while stack and stack[-1][0] >= heading[0]:
                stack.pop()
            stack.append(heading)
            current = {"path": [title for _level, title in stack], "lines": []}
            continue
        if current is None:
            current = {"path": [doc.title], "lines": []}
        current["lines"].append(line)
    if current is not None:
        sections.append(current)

    if not sections:
        sections = [{"path": [doc.title], "lines": (doc.content or "").splitlines()}]

    prepared: list[dict] = []
    for section in sections:
        text = "\n".join(section["lines"]).strip()
        if not text:
            continue
        path = _join_path(section["path"]) or doc.title
        prepared.append({"path": path, "text": text, "parts": []})

    # 小段合并：只合并父子关系的相邻段，避免把两本不相关的章节拼在一起。
    merged: list[dict] = []
    for section in prepared:
        if not merged:
            merged.append(section)
            continue
        last = merged[-1]
        related = section["path"].startswith(last["path"]) or last["path"].startswith(
            section["path"]
        )
        if (
            len(last["text"]) < min_chars
            and related
            and len(last["text"]) + len(section["text"]) <= max_chars
        ):
            last["text"] = f"{last['text']}\n\n{section['text']}".strip()
            continue
        merged.append(section)

    drafts: list[ChunkDraft] = []
    for section in merged:
        path = section["path"]
        text = section["text"]
        if len(text) <= max_chars:
            drafts.append(
                ChunkDraft(
                    chunk_no=0,
                    section_path=path,
                    text=text,
                    kind=_kind_of(text),
                    meta={},
                )
            )
            continue
        blocks = _blocks(text)
        pieces = _pack_blocks(
            blocks,
            size=max_chars,
            overlap=0,
            protect_tables=protect_tables,
            protect_images=protect_images,
        )
        total = len(pieces)
        for index, (piece, kind, _kinds) in enumerate(pieces, start=1):
            drafts.append(
                ChunkDraft(
                    chunk_no=0,
                    section_path=f"{path}（{index}/{total}）" if total > 1 else path,
                    text=piece,
                    kind=kind,
                    meta={"part": index, "parts": total},
                )
            )

    for number, draft in enumerate(drafts, start=1):
        draft.chunk_no = number
        draft.meta = _meta(
            doc,
            chunk_no=number,
            section_path=draft.section_path,
            kind=draft.kind,
            rules=rules,
            extra={"method": "hierarchical", **draft.meta},
        )
    return drafts


def _fixed(doc, cfg: dict, rules: dict) -> list[ChunkDraft]:
    size = int(cfg["fixed_chunk_size"])
    overlap = int(cfg["fixed_overlap"])
    protect_tables = bool(rules["protect_tables"])
    protect_images = bool(rules["protect_images"])

    blocks: list[tuple[str, str, str]] = []
    stack: list[tuple[int, str]] = []
    buffer: list[str] = []
    current_path = doc.title

    def flush() -> None:
        nonlocal buffer
        text = "\n".join(buffer).strip()
        if text:
            blocks.append((text, _kind_of(text), current_path))
        buffer = []

    lines = (doc.content or "").splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        heading = _heading(line)
        if heading:
            flush()
            while stack and stack[-1][0] >= heading[0]:
                stack.pop()
            stack.append(heading)
            current_path = _join_path([title for _level, title in stack]) or doc.title
            blocks.append((line.strip(), "text", current_path))
            index += 1
            continue
        if TABLE_RE.match(line):
            flush()
            table: list[str] = []
            while index < len(lines) and TABLE_RE.match(lines[index]):
                table.append(lines[index])
                index += 1
            blocks.append(("\n".join(table).strip(), "table", current_path))
            continue
        if _is_image(line):
            flush()
            blocks.append((line.strip(), "image", current_path))
            index += 1
            continue
        if not line.strip():
            flush()
            index += 1
            continue
        buffer.append(line)
        index += 1
    flush()

    packed = _pack_blocks(
        [(kind, text) for text, kind, _path in blocks],
        size=size,
        overlap=overlap,
        protect_tables=protect_tables,
        protect_images=protect_images,
    )

    # 路径：按块出现顺序取第一个路径；跨段时给「首段 → 末段」。
    paths: list[str] = []
    cursor = 0
    for text, _kind, _kinds in packed:
        matched = ""
        while cursor < len(blocks):
            block_text, _block_kind, path = blocks[cursor]
            if block_text[:20] and block_text[:20] in text:
                matched = path
                cursor += 1
                break
            cursor += 1
        paths.append(matched or current_path)

    drafts: list[ChunkDraft] = []
    offset = 0
    for number, (text, kind, kinds) in enumerate(packed, start=1):
        start = (doc.content or "").find(text[:30], offset)
        if start < 0:
            start = offset
        end = start + len(text)
        offset = max(offset, end)
        section_path = paths[number - 1]
        meta = {
            "method": "fixed",
            "offset_start": start,
            "offset_end": end,
            "overlap": overlap,
            "block_kinds": kinds,
        }
        drafts.append(
            ChunkDraft(
                chunk_no=number,
                section_path=section_path,
                text=text,
                kind=kind,
                meta=_meta(
                    doc,
                    chunk_no=number,
                    section_path=section_path,
                    kind=kind,
                    rules=rules,
                    extra=meta,
                ),
            )
        )
    return drafts


def chunk_document(doc, cfg: dict) -> list[ChunkDraft]:
    rules = parse_other_rules(str(cfg.get("other_rules") or ""))
    if cfg.get("chunk_method") == "fixed":
        return _fixed(doc, cfg, rules)
    return _hierarchical(doc, cfg, rules)
