"""评测 v1 数据迁移：给旧 SQLite 库补 eval_* 列。

``Base.metadata.create_all`` 只建新表，不会给已存在的表加列；评测 v1 新增的
列由这里补。幂等：已存在的列跳过，可以随服务启动重复执行。
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy import Engine, inspect, text

EVAL_V1_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "eval_datasets": [
        ("revision", "ALTER TABLE eval_datasets ADD COLUMN revision INTEGER DEFAULT 1"),
    ],
    "eval_case_runs": [
        ("repetitions", "ALTER TABLE eval_case_runs ADD COLUMN repetitions INTEGER DEFAULT 1"),
        (
            "evaluator_snapshots",
            "ALTER TABLE eval_case_runs ADD COLUMN evaluator_snapshots JSON DEFAULT '[]'",
        ),
        (
            "config_snapshot",
            "ALTER TABLE eval_case_runs ADD COLUMN config_snapshot JSON DEFAULT '{}'",
        ),
        (
            "dataset_revision",
            "ALTER TABLE eval_case_runs ADD COLUMN dataset_revision INTEGER DEFAULT 0",
        ),
        (
            "status",
            "ALTER TABLE eval_case_runs ADD COLUMN status VARCHAR(20) DEFAULT 'done'",
        ),
        (
            "stage",
            "ALTER TABLE eval_case_runs ADD COLUMN stage VARCHAR(20) DEFAULT 'done'",
        ),
        ("baseline_of", "ALTER TABLE eval_case_runs ADD COLUMN baseline_of INTEGER"),
        (
            "compared_to_run_id",
            "ALTER TABLE eval_case_runs ADD COLUMN compared_to_run_id INTEGER",
        ),
        (
            "criteria_version",
            "ALTER TABLE eval_case_runs ADD COLUMN criteria_version VARCHAR(20) DEFAULT ''",
        ),
        ("experiment_id", "ALTER TABLE eval_case_runs ADD COLUMN experiment_id INTEGER"),
        ("progress", "ALTER TABLE eval_case_runs ADD COLUMN progress JSON DEFAULT '{}'"),
    ],
    "eval_run_repetitions": [
        ("rules_ms", "ALTER TABLE eval_run_repetitions ADD COLUMN rules_ms INTEGER DEFAULT 0"),
        ("judges_ms", "ALTER TABLE eval_run_repetitions ADD COLUMN judges_ms INTEGER DEFAULT 0"),
    ],
    "eval_examples": [
        ("few_shot", "ALTER TABLE eval_examples ADD COLUMN few_shot JSON DEFAULT '[]'"),
    ],
    "eval_evaluators": [
        ("dataset_ids", "ALTER TABLE eval_evaluators ADD COLUMN dataset_ids JSON DEFAULT '[]'"),
    ],
}


def backup_database(engine: Engine) -> Path | None:
    """SQLite 库先备份一份再迁移；非文件库返回 None。"""
    database = engine.url.database
    if not database or engine.url.get_backend_name() != "sqlite":
        return None
    source = Path(database)
    if not source.is_file():
        return None
    target = source.with_name(
        f"{source.stem}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}{source.suffix}"
    )
    shutil.copy2(source, target)
    return target


def migrate(engine: Engine) -> list[dict]:
    """补评测 v1 需要的列；返回本次实际新增的列，重复执行返回空列表。"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    changes: list[dict] = []
    for table, columns in EVAL_V1_COLUMNS.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column_name, ddl in columns:
            if column_name in existing:
                continue
            with engine.begin() as conn:
                conn.execute(text(ddl))
            existing.add(column_name)
            changes.append({"table": table, "column": column_name})
    return changes
