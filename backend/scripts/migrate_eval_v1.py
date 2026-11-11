"""评测 v1 列迁移（运维入口）：备份 → 调 eval_engine.migrate.migrate → 打印变更。

用法：
    cd backend && ../.venv/Scripts/python.exe scripts/migrate_eval_v1.py

真正的 ALTER 清单在 ``app/eval_engine/migrate.py``（服务启动时由
``db.ensure_schema`` 调用同一函数），这里只是给运维一个可手动跑、能看变更的
薄包装；幂等，重复执行第二次返回空变更。
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.db import Base, engine  # noqa: E402
from app.eval_engine.migrate import backup_database, migrate  # noqa: E402


def run_migration(target_engine=None) -> dict:
    """备份并补评测 v1 列；返回 {"database", "backup", "changes"}。

    ``changes`` 是本次实际新增的列（重复执行第二次为空，证明幂等）。
    """
    target = target_engine or engine
    # 全新库先建表（create_all 幂等）；旧库不会因此丢数据或改列。
    Base.metadata.create_all(bind=target)
    backup_path = backup_database(target)
    changes = migrate(target)
    return {
        "database": str(target.url.database or ""),
        "backup": str(backup_path) if backup_path else None,
        "changes": changes,
    }


def main() -> int:
    try:
        result = run_migration()
    except Exception as exc:  # noqa: BLE001 - 迁移失败必须显式报错退出
        print(f"迁移失败：{exc.__class__.__name__}: {exc}")
        return 1
    print(f"数据库：{result['database'] or '（内存/非文件库）'}")
    print(f"备份：{result['backup'] or '跳过（非 SQLite 文件库）'}")
    if result["changes"]:
        for change in result["changes"]:
            print(f"新增列 {change['table']}.{change['column']}")
    else:
        print("新增列：（无，已是最新）")
    print("迁移完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
