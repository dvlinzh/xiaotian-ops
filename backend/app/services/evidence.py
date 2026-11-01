"""证明材料：落盘、视觉模型转文字、建单前按会话暂存。

证据链路（08 §5.5）：

- 顾客在建单前上传：文件按 ``session`` 暂存（``ChatSession.state["evidence"]``），
  建单时再绑定到 ``tickets.evidence_items`` / ``evidence_notes``；
- 工单已存在（客服要求补材料）时直接挂到工单；
- 图片/文件一律交给视觉模型转成文字（不做本地 OCR）。识别失败/模糊返回
  ``unclear`` 让顾客重传一次；模型不可用等基础设施失败返回 ``unavailable``，
  文件保留、转人工核对，不让顾客为系统故障反复重传；
- 口述文字不算关键证据，由 ``create_refund_ticket`` 校验材料状态。
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from ..agent import persona
from ..agent.llm import ModelNotConfigured, chat_completion
from ..config import settings
from ..models import ChatSession, Ticket

ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
# 08 §5.5：图片/文件；PDF 交给视觉模型的文件输入，不本地解析。
ALLOWED_FILE_TYPES = {**ALLOWED_IMAGE_TYPES, "application/pdf": ".pdf"}
STAGED_KEY = "evidence"
MIN_TEXT_CHARS = 2


class EvidenceError(ValueError):
    """材料不符合要求（类型、大小），由 API 转成 400。"""


@dataclass
class EvidenceExtraction:
    """一次转写的结果：ok 成功 / unclear 需重传 / unavailable 基础设施失败。"""

    status: str
    text: str = ""
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def retryable(self) -> bool:
        return self.status == "unclear"


def _safe_name(filename: str) -> str:
    name = Path(filename or "evidence").name
    return re.sub(r"[^\w.\-一-鿿]", "_", name)[:120] or "evidence"


def store_evidence(
    *,
    filename: str,
    content_type: str | None,
    data: bytes,
    ticket_no: str = "",
    session_id: str = "",
) -> dict:
    """校验并落盘，返回材料引用；建单前落在 ``drafts/<session>`` 下。"""
    mime = (content_type or "").lower()
    ext = ALLOWED_FILE_TYPES.get(mime)
    if ext is None:
        raise EvidenceError(persona.evidence_bad_type())
    if not data:
        raise EvidenceError(persona.evidence_empty())
    if len(data) > settings.evidence_max_bytes:
        raise EvidenceError(
            persona.evidence_too_large(settings.evidence_max_bytes // (1024 * 1024))
        )
    if ticket_no:
        relative_dir = ticket_no
    elif session_id:
        relative_dir = f"drafts/{session_id}"
    else:
        raise EvidenceError("材料缺少归属（工单或会话）")
    target_dir = Path(settings.evidence_dir) / relative_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    file_id = uuid.uuid4().hex
    path = target_dir / f"{file_id}{ext}"
    path.write_bytes(data)
    return {
        "file_id": file_id,
        "file_name": _safe_name(filename),
        "mime": mime,
        "size": len(data),
        "uploaded_at": datetime.utcnow().isoformat(),
        "storage_ref": f"{relative_dir}/{file_id}{ext}",
        "evidence_text": "",
        "extraction_status": "",
    }


def evidence_ref(item: dict) -> dict:
    """入工单的文件引用：只留文件元信息，文字统一进 evidence_notes。"""
    return {
        key: item.get(key)
        for key in (
            "file_id",
            "file_name",
            "mime",
            "size",
            "uploaded_at",
            "storage_ref",
        )
    }


def _vision_content(item: dict, data: bytes) -> dict:
    encoded = base64.b64encode(data).decode("ascii")
    mime = item.get("mime") or "application/octet-stream"
    if mime == "application/pdf":
        return {
            "type": "file",
            "file": {
                "filename": item.get("file_name") or "evidence.pdf",
                "file_data": f"data:{mime};base64,{encoded}",
            },
        }
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}


EXTRACTION_PROMPT = (
    "请提取这份证明材料里能看清的文字，只抄录原文，不推测、不补全；"
    "重点包括姓名、日期、机构、诊断或事项、金额。"
    '返回 JSON：{"clear": true/false, "text": "提取到的文字"}；'
    "看不清或不是证明材料时 clear=false、text 为空。"
)


def _call_vision_model(db: Session, messages: list[dict]) -> str:
    return chat_completion(
        db,
        messages,
        temperature=0.0,
        max_tokens=1200,
        timeout=60,
        response_format={"type": "json_object"},
    )


def _parse_extraction(raw: str) -> tuple[bool, str]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return bool(text), text
    if not isinstance(data, dict):
        return bool(text), text
    extracted = str(data.get("text") or "").strip()
    clear = data.get("clear")
    if clear is None:
        clear = bool(extracted)
    return bool(clear), extracted


def extract_evidence(db: Session, item: dict) -> EvidenceExtraction:
    """视觉模型把图片/文件转成文字；失败区分「需重传」与「基础设施不可用」。"""
    try:
        path = resolve_evidence_path(item.get("storage_ref") or "")
        data = path.read_bytes()
    except (EvidenceError, OSError):
        return EvidenceExtraction(status="unclear", message="材料文件读取失败，请重新上传")
    messages = [
        {
            "role": "system",
            "content": (
                "你是证明材料文字提取助手。只抄录材料里能看清的文字，"
                "不做推测、不补全，不回答材料以外的内容。"
            ),
        },
        {"role": "user", "content": [_vision_content(item, data)]},
    ]
    # 提取指令放在内容块第一位（文件/图片是第二块）。
    messages[1]["content"].insert(0, {"type": "text", "text": EXTRACTION_PROMPT})
    try:
        raw = _call_vision_model(db, messages)
    except ModelNotConfigured:
        return EvidenceExtraction(status="unavailable")
    except Exception:  # noqa: BLE001 - 模型/网络错误不打断上传，文件保留转人工
        return EvidenceExtraction(status="unavailable")
    clear, text = _parse_extraction(raw)
    if not clear or len(text) < MIN_TEXT_CHARS:
        return EvidenceExtraction(status="unclear")
    return EvidenceExtraction(status="ok", text=text)


# --- 建单前暂存 / 建单时绑定 ---


def staged_items(session: ChatSession | None) -> list[dict]:
    if session is None:
        return []
    state = session.state or {}
    items = state.get(STAGED_KEY)
    return [dict(item) for item in items] if isinstance(items, list) else []


def stage_evidence(session: ChatSession, item: dict) -> None:
    state = dict(session.state or {})
    state[STAGED_KEY] = staged_items(session) + [item]
    session.state = state


def clear_staged(session: ChatSession | None) -> None:
    if session is None:
        return
    state = dict(session.state or {})
    state.pop(STAGED_KEY, None)
    session.state = state


def find_evidence(ticket: Ticket, file_id: str) -> dict | None:
    for item in ticket.evidence_items or []:
        if item.get("file_id") == file_id:
            return item
    return None


def resolve_evidence_path(storage_ref: str) -> Path:
    """把存储引用解析成绝对路径，并确认仍在 evidence 目录内（防目录穿越）。"""
    root = Path(settings.evidence_dir).resolve()
    path = (root / storage_ref).resolve()
    if root not in path.parents and path != root:
        raise EvidenceError("非法的材料路径")
    return path
