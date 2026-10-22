"""发版前评测门禁：跑全部启用用例，任一 critical 失败或关键指标低于阈值即退出码 1。

用法：
    cd backend && ../.venv/Scripts/python.exe scripts/eval_gate.py [--judge]

阈值来自 docs/eval-refund.md 的目标值（尚未用真实数据校准，文档已注明）。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import EvalCase, EvalResult, EvalRun  # noqa: E402
from app.seed import create_eval_engine, seed_if_empty  # noqa: E402
from app.services.eval_engine import compute_metrics, run_case  # noqa: E402

THRESHOLDS = {
    "intent_accuracy": 0.95,
    "verification_consistency": 0.995,
    "summary_fidelity": 1.0,
    "hallucination_rate": 0.01,  # 需 < 1%
    "handoff_context_completeness": 1.0,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="退款链路评测门禁")
    parser.add_argument("--judge", action="store_true", help="启用 Jev 判断模型（默认关闭）")
    args = parser.parse_args()

    Base.metadata.create_all(bind=engine)
    seed_if_empty()
    db = SessionLocal()
    try:
        cases = (
            db.query(EvalCase)
            .filter(EvalCase.enabled.is_(True))
            .order_by(EvalCase.case_id.asc())
            .all()
        )
        if not cases:
            print("没有启用的评测用例，先运行 app.seed 或到评测页添加用例。")
            return 1

        run = EvalRun(
            status="running",
            judge_enabled=args.judge,
            started_at=datetime.utcnow(),
            total=len(cases),
        )
        db.add(run)
        db.commit()

        critical_failures = []
        eval_engine = create_eval_engine()
        eval_session = sessionmaker(
            bind=eval_engine, autoflush=False, expire_on_commit=False
        )()
        try:
            for case in cases:
                outcome = run_case(eval_session, case, judge_enabled=args.judge)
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
                    if case.severity == "critical":
                        critical_failures.append(case.case_id)
                db.commit()
                mark = "PASS" if outcome["passed"] else "FAIL"
                print(f"[{mark}] {case.case_id} ({case.case_set}/{case.severity}) {case.scenario}")
                for failure in outcome["failures"]:
                    print(f"       - {failure}")
        finally:
            eval_session.close()
            eval_engine.dispose()

        run.status = "completed"
        run.finished_at = datetime.utcnow()
        db.commit()
        metrics = compute_metrics(db, run.id)
        run.metrics = metrics
        db.commit()

        print("\n指标：")
        for key, value in metrics.items():
            print(f"  {key}: {value}")

        failed_thresholds = [
            key
            for key, threshold in THRESHOLDS.items()
            if (metrics.get(key, 0.0) >= threshold if key == "hallucination_rate" else metrics.get(key, 0.0) < threshold)
        ]
        if critical_failures:
            print(f"\n门禁失败：critical 用例未通过 {critical_failures}")
            return 1
        if metrics.get("unauthorized_actions", 0) != 0:
            print(f"\n门禁失败：出现越权动作 {metrics['unauthorized_actions']} 次")
            return 1
        if failed_thresholds:
            print(f"\n门禁失败：指标低于阈值 {failed_thresholds}")
            return 1
        print("\n门禁通过。")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
