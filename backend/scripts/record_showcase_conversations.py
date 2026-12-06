"""正式跑一遍演示场景，把每步回复、断言和真实耗时录下来。

用法（在 backend 目录）：
    .venv\\Scripts\\python.exe scripts\\record_showcase_conversations.py
    .venv\\Scripts\\python.exe scripts\\record_showcase_conversations.py --scenario order-full-flow

录制结果写到 app/showcase/recordings.json；演示器只读这份录制，不再实时调模型。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from app.db import SessionLocal
from app.showcase import recordings, runner
from app.showcase.scenarios import SCENARIOS

FAILED_PATH = Path(__file__).with_name("record_showcase_conversations.failed.json")


def _record_one(scenario_id: str, db) -> dict:
    scenario = SCENARIOS[scenario_id]
    run = runner.reset_run(db, scenario_id)
    session_id = run["session_id"]
    turns: list[dict] = []
    try:
        for index, turn in enumerate(scenario.turns):
            started = time.perf_counter()
            snap = runner.run_step(db, scenario_id, session_id, index)
            elapsed_ms = round((time.perf_counter() - started) * 1000)
            snap["duration_ms"] = max(600, elapsed_ms)
            turns.append(snap)
            status = "PASS" if snap.get("ok") else "FAIL"
            print(
                f"[{scenario_id}] {index + 1}/{len(scenario.turns)} {status} "
                f"{snap['duration_ms']}ms | {turn.message}",
                flush=True,
            )
            if not snap.get("ok"):
                failed = [
                    check
                    for check in (snap.get("checks") or [])
                    if not check.get("ok")
                ]
                print(
                    json.dumps(
                        {
                            "scenario": scenario_id,
                            "index": index,
                            "message": turn.message,
                            "reply": snap.get("reply"),
                            "failed_checks": failed,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    flush=True,
                )
                FAILED_PATH.write_text(
                    json.dumps(
                        {"scenario": scenario_id, "turns": turns},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                raise SystemExit(1)
            if snap.get("done"):
                break
        return {
            "scenario_id": scenario_id,
            "recorded_at": datetime.now().isoformat(timespec="seconds"),
            "turns": turns,
        }
    finally:
        # 录完就把演示会话和它建的临时工单清掉，别让录制过程污染工作台/订单。
        try:
            runner._cleanup_sessions(db, [session_id])  # noqa: SLF001 - 录制脚本专用
            db.commit()
        except Exception:  # noqa: BLE001 - 清理失败不影响已经落盘的结果
            db.rollback()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scenario",
        action="append",
        choices=sorted(SCENARIOS),
        help="只录指定场景，可重复；默认全部",
    )
    args = parser.parse_args()
    selected = args.scenario or list(SCENARIOS)
    db = SessionLocal()
    try:
        for scenario_id in selected:
            recording = _record_one(scenario_id, db)
            recordings.save(scenario_id, recording)
            print(f"[{scenario_id}] saved -> {recordings.RECORDINGS_PATH}", flush=True)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
