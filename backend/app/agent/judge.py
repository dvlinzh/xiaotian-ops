from __future__ import annotations

import json
import re
from datetime import datetime

from sqlalchemy.orm import Session

from ..config import settings
from ..models import Ticket
from .llm import ModelNotConfigured, chat_completion

JUDGE_PROMPT = (
    "你是退款工单的复核员。给你工单摘要与逐条关键事实（每条带来源与 quote），"
    "只判断摘要是否忠实于这些事实、是否有夸大或编造，以及对话是否自然。"
    '只输出 JSON：{"faithful":true|false,"score":0到1的小数,'
    '"naturalness":0到1的小数,"reason":"一句话原因"}。'
    "score 评摘要忠实度，naturalness 评对话自然度。"
    "不要评价退款是否该批，不要补充新事实。"
)


def judge_enabled() -> bool:
    """DEV 判断模型默认关闭（ADR-003）；只有显式打开配置才运行。"""
    return settings.judge_enabled


def _parse(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def judge_summary(db: Session, ticket: Ticket) -> str:
    """DEV 判断模型：只复核摘要忠实度，不覆盖程序校验，不参与批准门禁。

    返回写入 ticket.judge_status 的状态：not_run / passed / failed / judge_unavailable。
    """
    if not judge_enabled():
        ticket.judge_status = "not_run"
        return ticket.judge_status

    facts = [
        {
            "text": fact.get("text", ""),
            "source_type": fact.get("source_type", ""),
            "source_ref": fact.get("source_ref", ""),
            "quote": fact.get("quote", ""),
        }
        for fact in (ticket.key_facts or [])
    ]
    payload = {
        "summary": ticket.summary,
        "key_facts": facts,
        "customer_request": ticket.customer_request,
    }
    ticket.judge_model = settings.judge_model or settings.llm_model
    ticket.judge_checked_at = datetime.utcnow()
    try:
        raw = chat_completion(
            db,
            [
                {"role": "system", "content": JUDGE_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )
    except ModelNotConfigured:
        ticket.judge_status = "judge_unavailable"
        return ticket.judge_status
    except Exception:  # noqa: BLE001 - judge 不可用只标记，不阻断人工
        ticket.judge_status = "judge_unavailable"
        return ticket.judge_status

    parsed = _parse(raw)
    if parsed is None:
        ticket.judge_status = "judge_unavailable"
        return ticket.judge_status
    ticket.judge_status = "passed" if parsed.get("faithful") else "failed"
    return ticket.judge_status
