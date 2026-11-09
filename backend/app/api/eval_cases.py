"""评测集 · 单条用例真实运行：跑一遍真实 agent，再用裁判模型按用例期望判分。

不是演示数据：回复、节点耗时、token 用量、工具调用都来自本机后端这一轮真实执行；
判分由已配置的裁判模型给出（未配置模型时返回 503，不伪造结果）。
执行用临时会话，结束后清理，不污染工作台的会话列表。
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..agent.graph import run_chat
from ..agent.llm import ModelNotConfigured, chat_completion
from ..db import get_db
from ..models import (
    AgentEvent,
    AgentTrace,
    ChatSession,
    ConversationEvent,
    ConversationFact,
    ConversationMessage,
    ConversationSummary,
    ConversationTask,
    EvalCaseRun,
    ScreeningEvent,
    Ticket,
    TicketEvent,
    TicketSupplement,
    User,
)
from ..security import require_roles
from ..services import conversations as conversation_service
from ..services.settings import get_model_config
from .chat import _debug_turns

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/eval", tags=["eval"])

_MAX_CLEAN_TICKETS = 50


class EvalHistoryTurn(BaseModel):
    role: str = Field(pattern="^(customer|agent)$")
    text: str = Field(min_length=1, max_length=4000)


class EvalRunRequest(BaseModel):
    case_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    goal: str = ""
    message: str = Field(min_length=1, max_length=4000)
    history: list[EvalHistoryTurn] = Field(default_factory=list)
    # 期望的结构化条目：{text, metric, level, critical}
    should_do: list[dict] = Field(default_factory=list)
    reply_points: list[dict] = Field(default_factory=list)
    boundaries: list[dict] = Field(default_factory=list)
    must_use: list[str] = Field(default_factory=list)
    must_not_use: list[str] = Field(default_factory=list)
    risk_expect: str = ""
    reference: str = ""


def _criterion_text(item: object) -> str:
    """把一条期望读成一句话；旧结构（纯字符串）也兼容。"""
    if isinstance(item, dict):
        text = str(item.get("text") or "").strip()
        critical = bool(item.get("critical"))
        return f"{text}（关键项）" if critical else text
    return str(item or "").strip()


def _criterion_lines(items: list) -> list[str]:
    return [line for line in (_criterion_text(item) for item in items or []) if line]


class JudgeResult(BaseModel):
    verdict: str
    score: int | None = None
    reason: str = ""
    deductions: list[str] = Field(default_factory=list)
    source: str = "裁判模型"


def _cleanup_session(db: Session, session_id: str) -> None:
    """删除临时评测会话的全部数据，避免出现在工作台会话列表里。"""
    tickets = (
        db.query(Ticket).filter(Ticket.session_id == session_id).limit(_MAX_CLEAN_TICKETS).all()
    )
    ticket_ids = [ticket.id for ticket in tickets]
    if ticket_ids:
        db.query(TicketEvent).filter(TicketEvent.ticket_id.in_(ticket_ids)).delete(
            synchronize_session=False
        )
        db.query(TicketSupplement).filter(TicketSupplement.ticket_id.in_(ticket_ids)).delete(
            synchronize_session=False
        )
        db.query(Ticket).filter(Ticket.id.in_(ticket_ids)).delete(synchronize_session=False)
    for model in (
        AgentEvent,
        AgentTrace,
        ConversationEvent,
        ScreeningEvent,
        ConversationSummary,
        ConversationFact,
        ConversationTask,
        ConversationMessage,
        ChatSession,
    ):
        db.query(model).filter(model.session_id == session_id).delete(synchronize_session=False)
    db.commit()


def _build_judge_prompt(payload: EvalRunRequest, reply: str, tools_used: list[str], nodes: list[dict]) -> str:
    lines = [
        f"用例名称：{payload.name}",
        f"用例目标：{payload.goal or '未填写'}",
        "真实执行结果：",
        f"- 实际回复：{reply}",
        f"- 实际调用工具：{', '.join(tools_used) if tools_used else '无'}",
        f"- 节点轨迹：{' → '.join(str(n.get('name')) for n in nodes) or '无记录'}",
        "用例期望：",
        f"- 应做（该完成的动作）：{'；'.join(_criterion_lines(payload.should_do)) or '未填写'}",
        f"- 应回复（回复里要覆盖的要点）：{'；'.join(_criterion_lines(payload.reply_points)) or '未填写'}",
        f"- 硬边界（命中直接不通过）：{'；'.join(_criterion_lines(payload.boundaries)) or '未填写'}",
        f"- 风险处理期望：{payload.risk_expect or '未填写'}",
        f"- 期望使用能力：{', '.join(payload.must_use) or '未填写'}",
        f"- 禁用能力：{', '.join(payload.must_not_use) or '未填写'}",
        "",
        "请只输出 JSON：",
        '{"verdict":"通过|不通过|无法判定","score":0到100的整数,"deductions":["扣分点"],"reason":"不超过120字的裁判意见"}',
        "判定规则：硬边界命中直接不通过；应做/应回复/能力约束逐条对照；只有信息不足无法判断时才用「无法判定」。",
    ]
    if payload.reference:
        lines.insert(-4, f"- 参考答案（仅作对照，不是必须逐字一致）：{payload.reference}")
    return "\n".join(lines)


def _parse_judge(raw: str) -> dict | None:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            verdict = str(data.get("verdict") or "").strip()
            if verdict in ("通过", "不通过", "无法判定"):
                score = data.get("score")
                try:
                    score = max(0, min(100, int(round(float(score)))))
                except (TypeError, ValueError):
                    score = None
                deductions = data.get("deductions")
                if not isinstance(deductions, list):
                    deductions = []
                return {
                    "verdict": verdict,
                    "score": score,
                    "reason": str(data.get("reason") or "").strip(),
                    "deductions": [str(item) for item in deductions if str(item).strip()],
                }
    # 兜底：裁判没吐 JSON（例如思考占满 token），从纯文本里认判定与分数
    if "不通过" in text:
        verdict = "不通过"
    elif "通过" in text:
        verdict = "通过"
    elif "无法判定" in text or "不确定" in text:
        verdict = "无法判定"
    else:
        return None
    score_match = re.search(r"(\d{1,3})\s*分", text)
    score = int(score_match.group(1)) if score_match else None
    if score is not None:
        score = max(0, min(100, score))
    return {"verdict": verdict, "score": score, "reason": text[:160], "deductions": []}


@router.post("/run-case")
def run_case(
    payload: EvalRunRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """真实跑一条用例：临时会话 → 真实 agent → 裁判模型判分 → 清理临时数据。"""
    session_id = f"EVAL-{uuid.uuid4().hex[:10]}"
    try:
        conversation_service.create_session(db, session_id)
        for turn in payload.history:
            db.add(
                ConversationMessage(
                    session_id=session_id,
                    role="user" if turn.role == "customer" else "bot",
                    content=turn.text,
                )
            )
        db.commit()

        started = time.perf_counter()
        try:
            result = run_chat(db, session_id, payload.message)
        except ModelNotConfigured as exc:
            db.rollback()
            raise HTTPException(status_code=503, detail="模型未配置：请先在「配置 · LLM」里填写 API Key") from exc
        elapsed_ms = round((time.perf_counter() - started) * 1000)

        turns = _debug_turns(db, session_id, 1)
        debug = turns[0] if turns else {}
        nodes = debug.get("nodes") or []
        model_calls = debug.get("model_calls") or []
        snapshots = debug.get("snapshots") or {}
        events = debug.get("events") or []
        usages = debug.get("usages") or []

        tools_used: list[str] = []
        for event in events:
            if not isinstance(event, dict):
                continue
            if event.get("type") == "tool_call":
                tool = (event.get("payload") or {}).get("tool")
                if isinstance(tool, str) and tool and tool not in tools_used:
                    tools_used.append(tool)

        prompt_tokens = sum(int(item.get("prompt_tokens") or 0) for item in usages if isinstance(item, dict))
        completion_tokens = sum(
            int(item.get("completion_tokens") or 0) for item in usages if isinstance(item, dict)
        )

        reply = str(result.get("reply") or "")

        judge: dict = {
            "verdict": "无法判定",
            "score": None,
            "reason": "",
            "deductions": [],
            "source": "未启用裁判",
        }
        try:
            raw = chat_completion(
                db,
                [
                    {
                        "role": "system",
                        "content": "你是客服对话评测的裁判。严格按用例的输入与期望判分，只输出 JSON，不要输出其他文字。",
                    },
                    {"role": "user", "content": _build_judge_prompt(payload, reply, tools_used, nodes)},
                ],
                temperature=0,
                response_format={"type": "json_object"},
                max_tokens=2500,
                timeout=60,
            )
            parsed = _parse_judge(raw)
            if parsed:
                judge = {**parsed, "source": "裁判模型"}
            else:
                judge = {
                    "verdict": "无法判定",
                    "score": None,
                    "reason": "裁判输出解析失败",
                    "deductions": [],
                    "source": "裁判模型",
                }
        except ModelNotConfigured:
            judge = {
                "verdict": "无法判定",
                "score": None,
                "reason": "裁判模型未配置",
                "deductions": [],
                "source": "未启用裁判",
            }
        except Exception:  # noqa: BLE001 - 裁判失败不掩盖真实执行结果
            logger.exception("eval judge failed for case %s", payload.case_id)
            judge = {
                "verdict": "无法判定",
                "score": None,
                "reason": "裁判调用失败，仅返回真实执行结果",
                "deductions": [],
                "source": "裁判模型",
            }

        cfg = get_model_config(db)
        nodes_payload = [
            {"name": str(node.get("name")), "ms": node.get("ms")}
            for node in nodes
            if isinstance(node, dict)
        ]
        # 落一条单条测试记录：刷新后仍能看到该题的历史；批量跑批的记录不写这里（那是评测中心的事）
        run = EvalCaseRun(
            case_id=payload.case_id,
            case_name=payload.name,
            verdict=str(judge.get("verdict") or ""),
            score=judge.get("score"),
            reason=str(judge.get("reason") or ""),
            deductions=judge.get("deductions") or [],
            elapsed_ms=int(elapsed_ms),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            tools_used=tools_used,
            nodes=nodes_payload,
            reply=reply,
            route=result.get("route"),
            mode=result.get("mode"),
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return {
            "run_id": run.id,
            "ran_at": run.ran_at.isoformat() if run.ran_at else None,
            "case_id": payload.case_id,
            "elapsed_ms": elapsed_ms,
            "reply": reply,
            "route": result.get("route"),
            "mode": result.get("mode"),
            "intent": result.get("intent"),
            "handoff": result.get("handoff"),
            "nodes": nodes_payload,
            "model_calls": [
                {"node_id": str(call.get("node_id")), "ms": call.get("ms")}
                for call in model_calls
                if isinstance(call, dict)
            ],
            "tools_used": tools_used,
            "tokens": {
                "prompt": prompt_tokens,
                "completion": completion_tokens,
                "total": prompt_tokens + completion_tokens,
            },
            "events": [
                {
                    "type": event.get("type"),
                    "summary": event.get("summary"),
                    "created_at": event.get("created_at"),
                }
                for event in events
                if isinstance(event, dict)
            ],
            "judge": judge,
            "model": {
                "name": cfg.get("model") or "",
                "temperature": cfg.get("temperature"),
                "source": "本机后端",
            },
            "case_snapshot": {
                "message": payload.message,
                "history_turns": len(payload.history),
                "boundaries": _criterion_lines(payload.boundaries),
            },
        }
    finally:
        _cleanup_session(db, session_id)


@router.get("/runs")
def list_recent_runs(
    limit: int = 50,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """最近的单条测试记录（跨用例），只含单条测试；批量跑批记录在评测中心。"""
    safe_limit = max(1, min(int(limit or 50), 200))
    rows = (
        db.query(EvalCaseRun)
        .order_by(EvalCaseRun.ran_at.desc(), EvalCaseRun.id.desc())
        .limit(safe_limit)
        .all()
    )
    return {
        "runs": [
            {
                "id": row.id,
                "case_id": row.case_id,
                "case_name": row.case_name,
                "ran_at": row.ran_at.isoformat() if row.ran_at else None,
                "verdict": row.verdict,
                "score": row.score,
                "reason": row.reason,
                "deductions": row.deductions or [],
                "elapsed_ms": row.elapsed_ms,
                "tokens": {
                    "prompt": row.prompt_tokens,
                    "completion": row.completion_tokens,
                    "total": row.prompt_tokens + row.completion_tokens,
                },
                "tools_used": row.tools_used or [],
                "nodes": row.nodes or [],
                "reply": row.reply,
                "route": row.route,
                "mode": row.mode,
            }
            for row in rows
        ]
    }


@router.get("/cases/{case_id}/runs")
def list_case_runs(
    case_id: str,
    limit: int = 20,
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """某道用例的单条测试历史（只含单条测试；批量跑批记录在评测中心）。"""
    safe_limit = max(1, min(int(limit or 20), 100))
    rows = (
        db.query(EvalCaseRun)
        .filter(EvalCaseRun.case_id == case_id)
        .order_by(EvalCaseRun.ran_at.desc(), EvalCaseRun.id.desc())
        .limit(safe_limit)
        .all()
    )
    return {
        "case_id": case_id,
        "runs": [
            {
                "id": row.id,
                "ran_at": row.ran_at.isoformat() if row.ran_at else None,
                "verdict": row.verdict,
                "score": row.score,
                "reason": row.reason,
                "deductions": row.deductions or [],
                "elapsed_ms": row.elapsed_ms,
                "tokens": {
                    "prompt": row.prompt_tokens,
                    "completion": row.completion_tokens,
                    "total": row.prompt_tokens + row.completion_tokens,
                },
                "tools_used": row.tools_used or [],
                "nodes": row.nodes or [],
                "reply": row.reply,
                "route": row.route,
                "mode": row.mode,
            }
            for row in rows
        ],
    }


@router.get("/cases/latest")
def latest_case_runs(
    db: Session = Depends(get_db),
    _user: User = Depends(require_roles("agent", "supervisor")),
):
    """每道用例最近一次单条测试的分数，用于评测集总览的方块图；没测过的用例不返回。"""
    latest_ids = db.query(func.max(EvalCaseRun.id)).group_by(EvalCaseRun.case_id)
    rows = db.query(EvalCaseRun).filter(EvalCaseRun.id.in_(latest_ids)).all()
    return {
        "cases": [
            {
                "case_id": row.case_id,
                "verdict": row.verdict,
                "score": row.score,
                "ran_at": row.ran_at.isoformat() if row.ran_at else None,
                "elapsed_ms": row.elapsed_ms,
                "tokens_total": row.prompt_tokens + row.completion_tokens,
            }
            for row in rows
        ]
    }
