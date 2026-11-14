"""给旧库补 eval_examples.few_shot 列（运维入口）：幂等，列已存在就跳过。

用法：
    cd backend && ../.venv/Scripts/python.exe scripts/migrate_example_few_shot.py

列类型与同表其他 JSON 列（input_payload / expected_output）一致；
``app/eval_engine/migrate.py`` 的 EVAL_V1_COLUMNS 里也有同一列，服务启动自愈。
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from sqlalchemy import inspect, text  # noqa: E402

from app.db import engine  # noqa: E402

TABLE = "eval_examples"
COLUMN = "few_shot"
DDL = "ALTER TABLE eval_examples ADD COLUMN few_shot JSON DEFAULT '[]'"


def run_migration(target_engine=None) -> dict:
    """补 few_shot 列；返回 {"database", "changes"}，changes 为本次新增列名列表。"""
    target = target_engine or engine
    inspector = inspect(target)
    if TABLE not in set(inspector.get_table_names()):
        return {"database": str(target.url.database or ""), "changes": []}
    existing = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN in existing:
        return {"database": str(target.url.database or ""), "changes": []}
    with target.begin() as conn:
        conn.execute(text(DDL))
    return {"database": str(target.url.database or ""), "changes": [COLUMN]}


def main() -> int:
    try:
        result = run_migration()
    except Exception as exc:  # noqa: BLE001 - 迁移失败必须显式报错退出
        print(f"迁移失败：{exc.__class__.__name__}: {exc}")
        return 1
    print(f"数据库：{result['database'] or '（内存/非文件库）'}")
    if result["changes"]:
        for column in result["changes"]:
            print(f"新增列 {TABLE}.{column}")
    else:
        print("新增列：（无，已是最新）")
    print("迁移完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
