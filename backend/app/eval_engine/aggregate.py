"""多轮汇总（交接 §7.5）：一次运行（用例 × 配置 × N 轮）的测试层指标。

对外接口（运行引擎直接调用）：

- ``summarize(repetitions: list[dict]) -> dict``
  ``repetitions`` 是**一次运行**的 N 条轮次，每条含::

      {
        "verdict": "通过|不通过|不确定|错误|跳过",
        "critical_hit": bool,
        "checks": [check, ...],            # 已带 feedback_key/evaluator_id（compose 产物）
        "feedbacks": [feedback, ...],      # 可选；有就按评估器分的 checks 聚合
      }

  返回::

      {
        "scored_rounds": int,   # verdict ∈ {通过, 不通过} 的轮次
        "passed": int, "failed": int, "unsure": int, "errors": int, "skipped": int,
        "pass_rate": float | None,   # passed / scored_rounds，分母 0 → None
        "pass_at_k": float | None,   # 至少 1 轮通过 → 1.0，否则 0.0；全跳过 → None
        "pass_pow_k": float | None,  # 全部有效轮次通过 → 1.0，否则 0.0；全跳过 → None
        "stability": "稳定" | "不稳定" | None,  # 有效轮次 k<2 → None
        "critical_hits": int,        # critical_hit=True 的轮次数
        "failure_top": [             # 按 (feedback_key, criterion) 统计 fail 轮次 Top N
          {"feedback_key": str, "criterion": str, "class": str, "count": int},
        ],
      }

口径：不确定 / 错误 / 跳过不进通过率分母；错误轮次不算通过，但也不把整次运行判死
（pass@k 只看是否有任意一轮通过）。稳定性的 k = 有效轮次数（剔除跳过）。
"""

from __future__ import annotations

from .contracts import (
    CHECK_FAIL,
    SCORED_VERDICTS,
    VERDICT_ERROR,
    VERDICT_PASS,
    VERDICT_SKIP,
    VERDICT_UNSURE,
)

FAILURE_TOP_N = 10


def _checks_of(repetition: dict) -> list[tuple[str, dict]]:
    """取一轮里全部 (feedback_key, check)；优先用 feedbacks，没有再从 checks 聚合。"""
    feedbacks = [
        item
        for item in repetition.get("feedbacks") or []
        if isinstance(item, dict)
    ]
    if feedbacks:
        rows: list[tuple[str, dict]] = []
        for feedback in feedbacks:
            feedback_key = str(feedback.get("feedback_key") or "")
            for check in feedback.get("checks") or []:
                if isinstance(check, dict):
                    rows.append((feedback_key, check))
        return rows
    rows = []
    for check in repetition.get("checks") or []:
        if isinstance(check, dict):
            rows.append((str(check.get("feedback_key") or ""), check))
    return rows


def _failure_top(repetitions: list[dict]) -> list[dict]:
    counts: dict[tuple[str, str], dict] = {}
    for repetition in repetitions:
        seen: set[tuple[str, str]] = set()
        for feedback_key, check in _checks_of(repetition):
            if check.get("result") != CHECK_FAIL:
                continue
            criterion = str(check.get("criterion") or "")
            pair = (feedback_key, criterion)
            # 同一轮里同一条判据只算一次（重判批次可能给出重复行）。
            if pair in seen:
                continue
            seen.add(pair)
            entry = counts.setdefault(
                pair,
                {
                    "feedback_key": feedback_key,
                    "criterion": criterion,
                    "class": str(check.get("class") or ""),
                    "count": 0,
                },
            )
            entry["count"] += 1
    ordered = sorted(
        counts.values(),
        key=lambda item: (-item["count"], item["feedback_key"], item["criterion"]),
    )
    return ordered[:FAILURE_TOP_N]


def _latency_stats(values: list[object]) -> tuple[int | None, int | None]:
    clean = sorted(
        int(value)
        for value in values
        if isinstance(value, (int, float)) and int(value) > 0
    )
    if not clean:
        return None, None
    average = round(sum(clean) / len(clean))
    index = min(len(clean) - 1, max(0, (len(clean) * 95 + 99) // 100 - 1))
    return average, clean[index]


def summarize(repetitions: list[dict]) -> dict:
    """按 §7.5 计算一次运行的多轮指标；与手工统计一致。"""
    rounds = [item for item in repetitions or [] if isinstance(item, dict)]
    verdicts = [str(item.get("verdict") or "") for item in rounds]
    # 跳过不是有效轮次；全跳过时 pass@k / pass^k 没有意义，返回 None。
    effective_verdicts = [verdict for verdict in verdicts if verdict != VERDICT_SKIP]
    passed = sum(1 for verdict in verdicts if verdict == VERDICT_PASS)
    failed = sum(1 for verdict in verdicts if verdict in SCORED_VERDICTS and verdict != VERDICT_PASS)
    unsure = sum(1 for verdict in verdicts if verdict == VERDICT_UNSURE)
    errors = sum(1 for verdict in verdicts if verdict == VERDICT_ERROR)
    skipped = sum(1 for verdict in verdicts if verdict == VERDICT_SKIP)
    scored_rounds = passed + failed
    effective_rounds = len(effective_verdicts)
    agent_avg, agent_p95 = _latency_stats([item.get("agent_ms") for item in rounds])
    judge_avg, _judge_p95 = _latency_stats([item.get("judge_ms") for item in rounds])
    return {
        "scored_rounds": scored_rounds,
        "passed": passed,
        "failed": failed,
        "unsure": unsure,
        "errors": errors,
        "skipped": skipped,
        "pass_rate": passed / scored_rounds if scored_rounds else None,
        "pass_at_k": 1.0 if passed > 0 else 0.0 if effective_rounds else None,
        "pass_pow_k": (
            1.0
            if effective_rounds and passed == effective_rounds
            else 0.0
            if effective_rounds
            else None
        ),
        "stability": (
            None
            if len(effective_verdicts) < 2
            else "稳定"
            if len(set(effective_verdicts)) == 1
            else "不稳定"
        ),
        "agent_ms_avg": agent_avg,
        "agent_ms_p95": agent_p95,
        "judge_ms_avg": judge_avg,
        "critical_hits": sum(1 for item in rounds if item.get("critical_hit")),
        "failure_top": _failure_top(rounds),
    }
