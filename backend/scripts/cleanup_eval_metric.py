"""清理存量判据里的旧 metric 字段：备份数据库后删除 expected_output 条目里的 metric 键（幂等）。

用法：
    cd backend && ../.venv/Scripts/python.exe scripts/cleanup_eval_metric.py [数据库路径]

做三件事：
1. 备份数据库文件（同目录 .bak-时间戳）；
2. 遍历 eval_examples.expected_output 与 eval_example_versions.snapshot，
   删掉 should_do / reply_points / boundaries 条目里的 metric 键；
3. 打印清理条数；再跑一次为 0 条（幂等）。

只删 metric 键，text / level / critical 等字段原样保留。
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = BASE_DIR / "data" / "app.db"

# 期望里放判据的三组字段（与 eval_datasets.py 的期望结构一致）。
CRITERIA_FIELDS = ("should_do", "reply_points", "boundaries")


def _loads(raw: object) -> dict:
    """SQLite 里的 JSON 文本读成 dict；坏数据与空值都当空 dict 跳过。"""
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _strip_metric(expected: object) -> tuple[object, int]:
    """删掉 criteria 条目里的 metric 键；返回（新结构, 删掉的键数）。"""
    if not isinstance(expected, dict):
        return expected, 0
    removed = 0
    result = dict(expected)
    for field in CRITERIA_FIELDS:
        items = result.get(field)
        if not isinstance(items, list):
            continue
        cleaned = []
        for item in items:
            if isinstance(item, dict) and "metric" in item:
                item = {key: value for key, value in item.items() if key != "metric"}
                removed += 1
            cleaned.append(item)
        result[field] = cleaned
    return result, removed


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def cleanup(db_path: Path | str = DEFAULT_DB) -> dict:
    """备份后清理 metric 键；返回 {"backup": 路径, "examples": n, "versions": n}。"""
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在：{db_path}")
    backup = db_path.with_name(
        f"{db_path.stem}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}{db_path.suffix}"
    )
    shutil.copy2(db_path, backup)

    counts = {"examples": 0, "versions": 0}
    conn = sqlite3.connect(db_path)
    try:
        if _table_exists(conn, "eval_examples"):
            for row_id, raw in conn.execute(
                "SELECT id, expected_output FROM eval_examples"
            ).fetchall():
                cleaned, removed = _strip_metric(_loads(raw))
                if removed:
                    conn.execute(
                        "UPDATE eval_examples SET expected_output = ? WHERE id = ?",
                        (json.dumps(cleaned, ensure_ascii=False), row_id),
                    )
                    counts["examples"] += removed
        if _table_exists(conn, "eval_example_versions"):
            for row_id, raw in conn.execute(
                "SELECT id, snapshot FROM eval_example_versions"
            ).fetchall():
                snapshot = _loads(raw)
                expected, removed = _strip_metric(snapshot.get("expected_output"))
                if removed:
                    snapshot["expected_output"] = expected
                    conn.execute(
                        "UPDATE eval_example_versions SET snapshot = ? WHERE id = ?",
                        (json.dumps(snapshot, ensure_ascii=False), row_id),
                    )
                    counts["versions"] += removed
        conn.commit()
        return {"backup": str(backup), **counts}
    finally:
        conn.close()


def main() -> int:
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    try:
        result = cleanup(db_path)
    except Exception as exc:  # noqa: BLE001 - 清理失败必须显式报错退出
        print(f"清理失败：{exc.__class__.__name__}: {exc}")
        return 1
    print(f"备份：{result['backup']}")
    print(
        f"清理 metric：eval_examples {result['examples']} 处，"
        f"eval_example_versions {result['versions']} 处"
    )
    print("清理完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
