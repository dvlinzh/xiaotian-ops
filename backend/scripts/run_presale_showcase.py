"""真模型跑通 presale-flow 演示场景（一次性验收脚本，不入库）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from app.db import SessionLocal
from app.showcase.runner import reset_run, run_step

SCENARIO = "presale-flow"
OUT = Path(__file__).with_name("run_presale_showcase.out.json")


def main() -> int:
    db = SessionLocal()
    records = []
    try:
        run = reset_run(db, SCENARIO)
        session_id = run["session_id"]
        print(f"session: {session_id}", flush=True)
        index = 0
        while True:
            snap = run_step(db, SCENARIO, session_id, index)
            records.append(
                {
                    "index": index,
                    "message": snap["message"],
                    "reply": snap["reply"],
                    "checks": snap["checks"],
                    "done": snap["done"],
                    "ok": snap["ok"],
                }
            )
            print(f"turn {index}: {'PASS' if snap['ok'] else 'FAIL'}", flush=True)
            if snap["done"]:
                OUT.write_text(
                    json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                final_ok = all(record["ok"] for record in records)
                print(f"FINAL OK (all turns): {final_ok} -> {OUT}", flush=True)
                return 0 if final_ok else 1
            index += 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
