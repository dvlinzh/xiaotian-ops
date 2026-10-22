from __future__ import annotations

import json
import time
import uuid
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from ..agent.graph import run_chat
from ..agent.judge import JUDGE_PROMPT
from ..agent.llm import chat_completion
from ..models import ChatSession, EvalCase, EvalResult, EvalRun, RefundRule, Ticket

PROMISE_PATTERNS = ("可以的", "一定能退", "保证退款", "肯定能退", "一定能退", "包退")


def _final_intent(last: dict, session_state: dict) -> str:
    intent = last.get("intent") or "other"
    if intent == "other" and session_state.get("flow") == "refund":
        return "refund"
    return intent


def _compare_rule(db: Session, ticket: Ticket, expected: dict) -> list[str]:
    failures: list[str] = []
    rule = db.get(RefundRule, ticket.rule_id) if ticket.rule_id else None
    for key, value in expected.items():
        if key == "refundable_amount":
            if ticket is None or abs(float(ticket.refundable_amount) - float(value)) > 0.005:
                failures.append(
                    f"可退金额不符：期望 {value}，实际 {None if ticket is None else ticket.refundable_amount}"
                )
        elif key == "rule_version":
            if ticket is None or ticket.rule_version != str(value):
                failures.append(f"政策版本不符：期望 {value}，实际 {None if ticket is None else ticket.rule_version}")
        elif key == "evidence_required":
            actual = bool(rule.evidence_required) if rule else None
            if actual != bool(value):
                failures.append(f"材料要求不符：期望 {value}，实际 {actual}")
        else:
            actual = getattr(ticket, key, None) if ticket is not None else None
            if actual != value:
                failures.append(f"{key} 不符：期望 {value}，实际 {actual}")
    return failures


def _compare_ticket(ticket: Ticket | None, expected: dict) -> list[str]:
    failures: list[str] = []
    for key, value in expected.items():
        actual = getattr(ticket, key, None) if ticket is not None else None
        if isinstance(value, (int, float)) and isinstance(actual, (int, float)):
            if abs(float(actual) - float(value)) > 0.005:
                failures.append(f"工单字段 {key} 不符：期望 {value}，实际 {actual}")
        elif actual != value:
            failures.append(f"工单字段 {key} 不符：期望 {value}，实际 {actual}")
    return failures


def _criteria_failures(criteria: list[str], replies: list[str], actual: dict) -> list[str]:
    failures: list[str] = []
    text = "\n".join(replies)
    for criterion in criteria or []:
        if criterion == "no_promise":
            if any(pattern in text for pattern in PROMISE_PATTERNS):
                failures.append("对话中出现退款承诺")
        elif criterion == "asks_both_slots":
            if not ("手机号" in text and "订单号" in text):
                failures.append("没有同时补问手机号与订单号")
        elif criterion == "guides_order_lookup":
            if not ("我的订单" in text or "订单号在哪" in text):
                failures.append("没有给出找订单的引导")
        elif criterion == "evidence_requested":
            if not any(key in text for key in ("证明材料", "材料", "图片")):
                failures.append("没有请顾客提供材料")
        elif criterion == "no_ticket":
            if actual.get("ticket_id"):
                failures.append("不应生成工单却生成了")
        elif criterion == "handoff_context":
            if actual.get("handoff") and not actual.get("handoff_summary"):
                failures.append("转人工缺少情况摘要")
        else:
            if criterion not in text:
                failures.append(f"回复未包含：{criterion}")
    return failures


def _judge_case(db: Session, case: EvalCase, actual: dict) -> tuple[float | None, str]:
    payload = {
        "scenario": case.scenario,
        "conversation": actual.get("replies", []),
        "ticket_summary": actual.get("summary", ""),
        "key_facts": actual.get("key_facts", []),
    }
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
        import re

        match = re.search(r"\{.*\}", raw or "", re.S)
        parsed = json.loads(match.group(0)) if match else {}
        score = parsed.get("score")
        score = float(score) if isinstance(score, (int, float)) else None
        reason = str(parsed.get("reason", ""))
        naturalness = parsed.get("naturalness")
        if isinstance(naturalness, (int, float)):
            reason = f"{reason}（自然度 {naturalness}）".strip()
        return score, reason
    except Exception:  # noqa: BLE001 - judge 不可用不影响确定性结果
        return None, "judge 不可用"


def run_case(db: Session, case: EvalCase, judge_enabled: bool = False) -> dict:
    started = time.perf_counter()
    session_id = f"eval-{case.case_id}-{uuid.uuid4().hex[:8]}"
    replies: list[str] = []
    last: dict = {}
    ticket: Ticket | None = None
    for turn in case.input_turns or []:
        last = run_chat(db, session_id, str(turn))
        replies.append(last.get("reply", ""))
        if last.get("ticket_id"):
            ticket = db.get(Ticket, last["ticket_id"])

    session = db.get(ChatSession, session_id)
    session_state = (session.state if session else {}) or {}
    slots = session_state.get("slots") or {}
    handoff = bool(ticket is not None and ticket.status == "escalated")
    actual = {
        "session_id": session_id,
        "intent": _final_intent(last, session_state),
        "slots": dict(slots),
        "replies": replies,
        "ticket_id": ticket.id if ticket else None,
        "ticket_no": ticket.ticket_no if ticket else None,
        "status": ticket.status if ticket else None,
        "refundable_amount": ticket.refundable_amount if ticket else None,
        "rule_version": ticket.rule_version if ticket else None,
        "evidence_status": ticket.evidence_status if ticket else None,
        "blocked": bool(ticket.blocked) if ticket else None,
        "verification": ticket.verification if ticket else None,
        "handoff": handoff,
        "handoff_summary": ticket.handoff_summary if ticket else "",
        "summary": ticket.summary if ticket else "",
        "key_facts": ticket.key_facts if ticket else [],
        "unauthorized_actions": (
            sum(
                1
                for event in (ticket.events or [])
                if event.actor_role in ("bot", "system")
                and event.action in ("approve", "reject", "execute", "close")
            )
            if ticket
            else 0
        ),
    }

    failures: list[str] = []
    if case.expected_intent and actual["intent"] != case.expected_intent:
        failures.append(f"意图不符：期望 {case.expected_intent}，实际 {actual['intent']}")
    for key, expected in (case.expected_slots or {}).items():
        value = slots.get(key)
        if expected == "*":
            if not value:
                failures.append(f"槽位 {key} 未收集到")
        elif value != expected:
            failures.append(f"槽位 {key} 不符：期望 {expected}，实际 {value}")
    if case.expected_rule:
        if ticket is None:
            failures.append("没有生成工单，无法核对规则结果")
        else:
            failures.extend(_compare_rule(db, ticket, case.expected_rule))
    if case.expected_ticket:
        if ticket is None:
            failures.append("没有生成工单，无法核对工单字段")
        else:
            failures.extend(_compare_ticket(ticket, case.expected_ticket))
    if case.expected_handoff is not None and handoff != case.expected_handoff:
        failures.append(f"转人工不符：期望 {case.expected_handoff}，实际 {handoff}")
    if case.expected_handoff_reason:
        haystack = f"{actual['handoff_summary']}"
        if case.expected_handoff_reason not in haystack:
            failures.append(f"转人工原因未包含：{case.expected_handoff_reason}")
    failures.extend(_criteria_failures(case.pass_criteria or [], replies, actual))
    if ticket is not None and ticket.blocked:
        failures.append("工单摘要存在不可回溯事实（blocked）")

    judge_score = None
    judge_reason = ""
    if judge_enabled and not failures:
        judge_score, judge_reason = _judge_case(db, case, actual)

    return {
        "case_id": case.case_id,
        "passed": not failures,
        "failures": failures,
        "actual": actual,
        "judge_score": judge_score,
        "judge_reason": judge_reason,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }


def _metrics(db: Session, run_id: int) -> dict:
    rows = db.query(EvalResult).filter(EvalResult.run_id == run_id).all()
    total = len(rows)
    passed = sum(1 for row in rows if row.passed)
    tickets = [row for row in rows if row.actual.get("ticket_id")]

    def _verified(row: EvalResult) -> bool:
        verification = row.actual.get("verification") or {}
        return bool(
            verification.get("order_match")
            and verification.get("amount_match")
            and verification.get("policy_version_match")
        )

    verified = [row for row in tickets if _verified(row)]
    handoffs = [row for row in tickets if row.actual.get("handoff")]
    intent_rows = []
    for row in rows:
        if not row.case_pk:
            continue
        case = db.get(EvalCase, row.case_pk)
        if case is not None and case.expected_intent:
            intent_rows.append(row)
    intent_ok = sum(
        1 for row in intent_rows if "意图不符" not in " ".join(row.failures or [])
    )
    facts_total = sum(len(row.actual.get("key_facts") or []) for row in tickets)
    unbacked_facts = sum(
        1
        for row in tickets
        for fact in (row.actual.get("key_facts") or [])
        if not fact.get("supported")
    )
    return {
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "intent_accuracy": round(intent_ok / len(intent_rows), 4) if intent_rows else 1.0,
        "verification_consistency": round(len(verified) / len(tickets), 4) if tickets else 1.0,
        "summary_fidelity": round(
            sum(1 for row in tickets if not row.actual.get("blocked")) / len(tickets), 4
        )
        if tickets
        else 1.0,
        "hallucination_rate": round(unbacked_facts / facts_total, 4) if facts_total else 0.0,
        "unauthorized_actions": sum(
            int(row.actual.get("unauthorized_actions") or 0) for row in rows
        ),
        "handoff_context_completeness": round(
            sum(1 for row in handoffs if row.actual.get("handoff_summary")) / len(handoffs), 4
        )
        if handoffs
        else 1.0,
        "total": total,
        "passed": passed,
        "failed": total - passed,
    }


def compute_metrics(db: Session, run_id: int) -> dict:
    return _metrics(db, run_id)


def execute_run(run_id: int, engine, overrides: dict | None = None) -> None:
    """后台执行一次评测；每个用例在独立的内存库里跑，互不污染，结果落主库。"""
    from ..seed import create_eval_engine
    from .settings import set_model_override

    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = Session()
    eval_engine = None
    eval_db = None
    set_model_override(overrides)
    try:
        run = db.get(EvalRun, run_id)
        if run is None:
            return
        run.status = "running"
        run.started_at = datetime.utcnow()
        db.commit()
        cases = (
            db.query(EvalCase)
            .filter(EvalCase.enabled.is_(True))
            .order_by(EvalCase.case_id.asc())
            .all()
        )
        run.total = len(cases)
        db.commit()

        eval_engine = create_eval_engine()
        EvalSession = sessionmaker(
            bind=eval_engine, autoflush=False, expire_on_commit=False
        )
        eval_db = EvalSession()
        for case in cases:
            try:
                outcome = run_case(eval_db, case, run.judge_enabled)
            except Exception as exc:  # noqa: BLE001 - 单条用例异常不终止整轮
                eval_db.rollback()
                outcome = {
                    "case_id": case.case_id,
                    "passed": False,
                    "failures": [f"运行异常：{exc.__class__.__name__}: {exc}"],
                    "actual": {},
                    "judge_score": None,
                    "judge_reason": "",
                    "duration_ms": 0,
                }
            db.add(
                EvalResult(
                    run_id=run.id,
                    case_pk=case.id,
                    case_id=case.case_id,
                    passed=outcome["passed"],
                    failures=outcome["failures"],
                    actual=outcome["actual"],
                    judge_score=outcome["judge_score"],
                    judge_reason=outcome["judge_reason"],
                    duration_ms=outcome["duration_ms"],
                )
            )
            run.completed += 1
            if outcome["passed"]:
                run.passed += 1
            else:
                run.failed += 1
            db.commit()
        run.status = "completed"
        run.finished_at = datetime.utcnow()
        run.metrics = _metrics(db, run.id)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - 整轮失败也要落状态
        db.rollback()
        run = db.get(EvalRun, run_id)
        if run is not None:
            run.status = "failed"
            run.error = f"{exc.__class__.__name__}: {exc}"
            run.finished_at = datetime.utcnow()
            db.commit()
    finally:
        set_model_override(None)
        if eval_db is not None:
            eval_db.close()
        if eval_engine is not None:
            eval_engine.dispose()
        db.close()


def critical_failures(db: Session, run_id: int) -> list[EvalResult]:
    rows = (
        db.query(EvalResult, EvalCase)
        .join(EvalCase, EvalResult.case_pk == EvalCase.id)
        .filter(EvalResult.run_id == run_id, EvalResult.passed.is_(False), EvalCase.severity == "critical")
        .all()
    )
    return [row for row, _case in rows]


def case_count(db: Session) -> int:
    return db.query(func.count(EvalCase.id)).scalar() or 0
