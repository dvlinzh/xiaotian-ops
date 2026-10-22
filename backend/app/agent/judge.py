from __future__ import annotations

from datetime import datetime

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Ticket


class JevNotConfigured(RuntimeError):
    pass


FAITHFUL_QUESTION = {
    "type": "noul",
    "instructions": (
        "摘要中的每条关键事实，是否都能被 state 中的顾客原话、订单字段或政策原文支撑？"
        "有没有夸大、编造或承诺退款？"
    ),
    "criteria": {
        "false": "存在无法回溯或夸大的内容",
        "true": "全部关键事实可回溯，没有编造或承诺",
    },
}

NATURAL_QUESTION = {
    "type": "score",
    "instructions": "客服回复是否自然、简洁、像真人，而不是模板堆砌或机械重复？",
    "criteria": ["生硬", "一般", "自然"],
}


def judge_enabled() -> bool:
    """Jev 判断模型默认关闭（ADR-003）；只有显式打开才运行。"""
    return settings.judge_enabled


def jev_configured() -> bool:
    return bool(settings.jev_api_key)


def call_jev(state: dict, questions: dict) -> dict:
    """调用 TypeSafe SystemOne 结构化判断接口，返回 answers.<question_id>。

    Jev 不是 OpenAI 兼容的聊天接口：请求是 state + questions，响应是结构化答案。
    """
    if not settings.jev_api_key:
        raise JevNotConfigured("请先配置 JEV_API_KEY")
    url = f"{settings.jev_base_url.rstrip('/')}/{settings.jev_path.lstrip('/')}"
    response = httpx.post(
        url,
        json={"model": settings.jev_model, "state": state, "questions": questions},
        headers={
            "Authorization": f"Bearer {settings.jev_api_key}",
            "Content-Type": "application/json",
        },
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise ValueError("Jev 响应缺少 answers")
    return answers


def judge_summary(db: Session, ticket: Ticket) -> str:
    """Jev 判断模型：只复核摘要忠实度，不覆盖程序校验，不参与批准门禁。

    返回写入 ticket.judge_status 的状态：not_run / passed / failed / judge_unavailable。
    """
    if not judge_enabled():
        ticket.judge_status = "not_run"
        return ticket.judge_status

    state = {
        "summary": ticket.summary,
        "customer_request": ticket.customer_request,
        "key_facts": [
            {
                "text": fact.get("text", ""),
                "source_type": fact.get("source_type", ""),
                "source_ref": fact.get("source_ref", ""),
                "quote": fact.get("quote", ""),
            }
            for fact in (ticket.key_facts or [])
        ],
    }
    ticket.judge_model = settings.jev_model
    ticket.judge_checked_at = datetime.utcnow()
    try:
        answers = call_jev(state, {"faithful": FAITHFUL_QUESTION})
        value = float(answers["faithful"]["noul"])
    except Exception:  # noqa: BLE001 - judge 不可用只标记，不阻断人工
        ticket.judge_status = "judge_unavailable"
        return ticket.judge_status

    ticket.judge_status = "passed" if value >= 0.5 else "failed"
    return ticket.judge_status


def judge_conversation(payload: dict) -> tuple[float | None, str]:
    """评测用：对一轮会话的摘要忠实度与自然度做 Jev 判断；失败不抛出。"""
    if not jev_configured():
        return None, "judge 不可用（未配置 JEV_API_KEY）"
    try:
        answers = call_jev(
            payload,
            {"faithful": FAITHFUL_QUESTION, "naturalness": NATURAL_QUESTION},
        )
        faithful = float(answers["faithful"]["noul"])
        natural = float(answers["naturalness"]["score"])
        legend = str(answers["naturalness"].get("legend") or "")
        reason = f"忠实度 {faithful:.2f}，自然度 {natural:.2f}"
        if legend:
            reason += f"（{legend}）"
        return round(faithful, 4), reason
    except Exception as exc:  # noqa: BLE001 - judge 不可用不影响确定性结果
        return None, f"judge 不可用：{exc.__class__.__name__}"
