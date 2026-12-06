"""服务启动时收敛上一次进程中断遗留的评测任务。

评测跑在后台线程里：进程一重启（``--reload``、崩溃、关机），线程直接消失，
实验和成员运行会永远停在 queued / running，前端一直转圈，也没法判断到底跑没跑完。
启动时把「本进程启动之前就已存在」的在跑记录翻成失败，状态才可信、能直接重跑。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import EvalCaseRun, EvalExperiment, utcnow

logger = logging.getLogger(__name__)

# 启动瞬间可能刚好有新任务在建，给它一个宽限，避免误伤。
STALE_GRACE = timedelta(seconds=30)
INTERRUPT_REASON = "服务重启，任务中断（可继续运行）"


def recover_interrupted_evals(
    db: Session,
    started_at: datetime | None = None,
) -> dict[str, int]:
    """把启动前遗留的 queued / running 评测记录标成失败，返回收敛条数。"""
    cutoff = (started_at or utcnow()) - STALE_GRACE

    experiments = (
        db.query(EvalExperiment)
        .filter(
            EvalExperiment.status.in_(("queued", "running")),
            EvalExperiment.created_at < cutoff,
        )
        .all()
    )
    for experiment in experiments:
        experiment.status = "failed"
        experiment.finished_at = utcnow()
        experiment.progress = {
            **(experiment.progress or {}),
            "error": INTERRUPT_REASON,
        }

    runs = (
        db.query(EvalCaseRun)
        .filter(
            EvalCaseRun.status.in_(("queued", "running")),
            EvalCaseRun.ran_at < cutoff,
        )
        .all()
    )
    for run in runs:
        run.status = "failed"
        run.stage = "done"
        run.reason = INTERRUPT_REASON

    if experiments or runs:
        db.commit()
        logger.warning(
            "recovered interrupted evals: experiments=%s case_runs=%s",
            len(experiments),
            len(runs),
        )
    return {"experiments": len(experiments), "runs": len(runs)}
