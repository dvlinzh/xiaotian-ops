"""把上传的制度文件抽成 Markdown。

流程：按扩展名抽文本/表格/图片（保序）→ 规则清洗 → 交给模型整理成规范 Markdown。
模型不可用或超时就退回规则清洗的结果，不让上传卡死。
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_SUFFIXES = {".md", ".markdown", ".txt", ".docx", ".pdf"}
MAX_SOURCE_CHARS = 60_000
LLM_CHUNK_CHARS = 9_000


@dataclass
class ImageBlob:
    data: bytes
    mime: str = "image/png"
    suffix: str = ".png"


@dataclass
class ParseResult:
    markdown: str
    images: list[ImageBlob] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class ParseError(RuntimeError):
    pass


# ---------- 入口 ----------


def extract(path: Path, suffix: str) -> ParseResult:
    suffix = suffix.lower()
    if suffix in {".md", ".markdown", ".txt"}:
        return ParseResult(markdown=_read_text(path))
    if suffix == ".docx":
        return _extract_docx(path)
    if suffix == ".pdf":
        return _extract_pdf(path)
    raise ParseError(f"暂不支持 {suffix or '该'} 格式，请上传 PDF、Word、Markdown 或文本文件")


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# ---------- Word ----------


def _extract_docx(path: Path) -> ParseResult:
    try:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover
        raise ParseError("服务端缺少 python-docx，无法解析 Word") from exc

    document = Document(str(path))
    images: list[ImageBlob] = []
    lines: list[str] = []
    warnings: list[str] = []

    def image_mark(run) -> str | None:
        blips = run._element.findall(".//" + qn("a:blip"))
        for blip in blips:
            rid = blip.get(qn("r:embed"))
            part = document.part.related_parts.get(rid) if rid else None
            blob = getattr(part, "blob", None)
            if not blob:
                continue
            images.append(ImageBlob(data=blob, mime=getattr(part, "content_type", "image/png")))
            return f"\n\n![图片](asset://{len(images) - 1})\n\n"
        return None

    def walk(parent) -> None:
        body = parent.element.body if hasattr(parent.element, "body") else parent.element
        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                paragraph = Paragraph(child, parent)
                text = paragraph.text.strip()
                marks = [mark for mark in (image_mark(run) for run in paragraph.runs) if mark]
                style = (paragraph.style.name or "").lower() if paragraph.style else ""
                if text:
                    if style.startswith("heading") or style.startswith("标题"):
                        level = 2 if "1" in style or "一" in style else 3
                        lines.append(f"{'#' * level} {text}")
                    else:
                        lines.append(text)
                for mark in marks:
                    lines.append(mark.strip())
            elif child.tag == qn("w:tbl"):
                table = Table(child, parent)
                markdown = _docx_table_to_markdown(table)
                if markdown:
                    lines.append("")
                    lines.append(markdown)
                    lines.append("")

    walk(document)
    text = "\n".join(lines)
    if not text.strip():
        raise ParseError("Word 里没有抽到可用文字，可能是扫描件或全部为图片")
    if len(text) > MAX_SOURCE_CHARS:
        warnings.append(f"原文较长，超过 {MAX_SOURCE_CHARS} 字的部分未纳入")
        text = text[:MAX_SOURCE_CHARS]
    return ParseResult(markdown=text, images=images, warnings=warnings)


def _docx_table_to_markdown(table) -> str:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            value = re.sub(r"\s+", " ", cell.text).strip().replace("|", "\\|")
            cells.append(value)
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    head = "| " + " | ".join(rows[0]) + " |"
    sep = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join([head, sep, *body])


# ---------- PDF ----------


def _extract_pdf(path: Path) -> ParseResult:
    try:
        import pymupdf
    except ImportError as exc:  # pragma: no cover
        raise ParseError("服务端缺少 PyMuPDF，无法解析 PDF") from exc

    document = pymupdf.open(str(path))
    images: list[ImageBlob] = []
    pages: list[str] = []
    warnings: list[str] = []
    try:
        for page in document:
            blocks = page.get_text("dict").get("blocks", [])
            tables = []
            try:
                tables = [item for item in page.find_tables().tables]
            except Exception:  # noqa: BLE001 - 表格识别失败就当纯文本
                tables = []
            table_boxes = [pymupdf.Rect(item.bbox) for item in tables]

            def inside_table(rect) -> bool:
                point = pymupdf.Point((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
                return any(box.contains(point) for box in table_boxes)

            items: list[tuple[float, str]] = []
            for block in blocks:
                rect = block.get("bbox")
                if rect is None or inside_table(rect):
                    continue
                if block.get("type") == 1:
                    image_bytes = block.get("image")
                    if not image_bytes:
                        continue
                    suffix = ".png"
                    mime = "image/png"
                    if image_bytes[:3] == b"\xff\xd8\xff":
                        suffix, mime = ".jpg", "image/jpeg"
                    images.append(ImageBlob(data=image_bytes, mime=mime, suffix=suffix))
                    items.append((rect[1], f"![图片](asset://{len(images) - 1})"))
                    continue
                text = "\n".join(
                    "".join(span.get("text", "") for span in line.get("spans", []))
                    for line in block.get("lines", [])
                ).strip()
                if text:
                    items.append((rect[1], text))

            for table in tables:
                try:
                    markdown = table.to_markdown()
                except Exception:  # noqa: BLE001
                    markdown = ""
                if markdown and markdown.strip():
                    items.append((table.bbox[1], "\n" + markdown.strip() + "\n"))

            items.sort(key=lambda item: item[0])
            page_text = "\n\n".join(chunk for _, chunk in items).strip()
            if page_text:
                pages.append(page_text)
    finally:
        document.close()

    text = "\n\n".join(pages)
    if not text.strip():
        raise ParseError("PDF 里没有抽到文字，可能是扫描件，需要先 OCR")
    if len(text) > MAX_SOURCE_CHARS:
        warnings.append(f"原文较长，超过 {MAX_SOURCE_CHARS} 字的部分未纳入")
        text = text[:MAX_SOURCE_CHARS]
    return ParseResult(markdown=text, images=images, warnings=warnings)


# ---------- 规则清洗 ----------


_PAGE_NO = re.compile(r"^\s*(第\s*\d+\s*页|[-—]?\s*\d{1,3}\s*[-—]?|page\s*\d+(\s*/\s*\d+)?)\s*$", re.I)
_NOISE = re.compile(r"[\u200b\u200c\u200d\ufeff]")


def clean(text: str) -> str:
    """去页码行、重复页眉、零宽字符，合并多余空行。"""
    lines = [_NOISE.sub("", line).replace("\u00a0", " ").rstrip() for line in text.splitlines()]
    counts: dict[str, int] = {}
    for line in lines:
        key = line.strip()
        if 0 < len(key) <= 40:
            counts[key] = counts.get(key, 0) + 1
    cleaned: list[str] = []
    for line in lines:
        key = line.strip()
        if not key:
            cleaned.append("")
            continue
        if _PAGE_NO.match(key):
            continue
        # 同一句话在 5 处以上重复出现，基本是页眉页脚/水印
        if counts.get(key, 0) >= 5 and len(key) <= 40:
            continue
        cleaned.append(line)
    text = "\n".join(cleaned)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------- 模型整理 ----------

PROMPT = """你是制度文档整理助手。下面是从 PDF/Word 里抽出来的制度原文，请整理成规范的 Markdown：

1. 只保留正文：删掉页眉页脚、页码、水印、目录残留、重复标题、乱码行。
2. 不得改写、概括、增删任何条款；金额、时限、比例、例外必须逐字保留。
3. 用 # / ## / ### 标出原文章节层级；条款编号（一、二、1. 2.）保持原样。
4. 表格必须输出标准 Markdown 表格，行列和数据一个都不能少。
5. 图片占位符 ![](asset://数字) 原样保留在原来的位置，不要删除或改写。
6. 只输出整理后的 Markdown 正文，不要任何解释、前言或结尾。

原文如下：
---
{content}
---"""


def polish_with_llm(db, markdown: str, title: str) -> tuple[str, str]:
    """返回 (整理后的 Markdown, 提示)。模型不可用时返回原文和原因。"""
    from ..agent.llm import chat_completion

    chunks = _split_chunks(markdown)
    polished: list[str] = []
    for chunk in chunks:
        try:
            answer = chat_completion(
                db,
                [{"role": "user", "content": PROMPT.format(content=chunk)}],
                temperature=0.1,
                max_tokens=8000,
                timeout=180,
            )
        except Exception as exc:  # noqa: BLE001 - 模型不可用不阻断上传
            return markdown, f"模型整理未执行（{type(exc).__name__}），已保留规则清洗结果"
        cleaned = answer.strip()
        cleaned = re.sub(r"^```(?:markdown|md)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
        if cleaned:
            polished.append(cleaned)
    if not polished:
        return markdown, "模型没有返回内容，已保留规则清洗结果"
    result = "\n\n".join(polished)
    if len(result) < len(markdown) * 0.4:
        # 模型把内容删太多，宁可退回原文，避免制度条款丢失
        return markdown, "模型整理后篇幅明显变短，已改回原文"
    return result, ""


def _split_chunks(text: str) -> list[str]:
    if len(text) <= LLM_CHUNK_CHARS:
        return [text]
    chunks: list[str] = []
    buffer: list[str] = []
    size = 0
    for block in text.split("\n\n"):
        if size + len(block) > LLM_CHUNK_CHARS and buffer:
            chunks.append("\n\n".join(buffer))
            buffer, size = [], 0
        buffer.append(block)
        size += len(block) + 2
    if buffer:
        chunks.append("\n\n".join(buffer))
    return chunks


def extract_images_from_zip(path: Path) -> list[ImageBlob]:
    """兜底：docx 里 related_parts 拿不到图时，直接从压缩包读 media。"""
    blobs: list[ImageBlob] = []
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if not name.startswith("word/media/"):
                    continue
                data = archive.read(name)
                suffix = Path(name).suffix.lower() or ".png"
                mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}.get(suffix, "image/png")
                blobs.append(ImageBlob(data=data, mime=mime, suffix=suffix))
    except Exception:  # noqa: BLE001
        return []
    return blobs
