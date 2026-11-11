"""评测 v1 迁移脚本测试：备份 → 补列 → 旧数据可读 → 幂等。"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

from app.eval_engine.migrate import EVAL_V1_COLUMNS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from migrate_eval_v1 import run_migration  # noqa: E402


def _make_old_db(path: Path) -> None:
    """老库：有评测表但缺 v1 新列，并且已有一条历史数据。"""
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE eval_datasets (
            id VARCHAR(64) PRIMARY KEY,
            name VARCHAR(120),
            description TEXT,
            created_at DATETIME,
            updated_at DATETIME
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE eval_case_runs (
            id INTEGER PRIMARY KEY,
            case_id VARCHAR(64),
            case_name VARCHAR(200),
            ran_at DATETIME,
            verdict VARCHAR(20),
            score INTEGER,
            reason TEXT,
            deductions JSON,
            elapsed_ms INTEGER,
            prompt_tokens INTEGER,
            completion_tokens INTEGER,
            tools_used JSON,
            nodes JSON,
            reply TEXT,
            route VARCHAR(20),
            mode VARCHAR(20)
        )
        """
    )
    conn.execute(
        "INSERT INTO eval_datasets (id, name) VALUES ('G-MAIN', '客服评测集')"
    )
    conn.execute(
        "INSERT INTO eval_case_runs (case_id, verdict) VALUES ('R-001', '通过')"
    )
    # 旧轮次表：有数据但缺 rules_ms / judges_ms 两列。
    conn.execute(
        """
        CREATE TABLE eval_run_repetitions (
            id INTEGER PRIMARY KEY,
            run_id INTEGER,
            repetition INTEGER,
            reply TEXT,
            verdict VARCHAR(20),
            checks JSON
        )
        """
    )
    conn.execute(
        "INSERT INTO eval_run_repetitions (run_id, repetition, verdict) "
        "VALUES (7, 1, '通过')"
    )
    conn.commit()
    conn.close()


def _engine(path: Path):
    return create_engine(f"sqlite:///{path.as_posix()}")


def test_migration_adds_columns_backs_up_and_keeps_rows(tmp_path):
    db = tmp_path / "app.db"
    _make_old_db(db)
    engine = _engine(db)
    try:
        result = run_migration(engine)
        added = {(item["table"], item["column"]) for item in result["changes"]}
        for table, columns in EVAL_V1_COLUMNS.items():
            for column, _ddl in columns:
                assert (table, column) in added, f"应新增 {table}.{column}"
        assert result["backup"], "SQLite 文件库应先备份"
        assert Path(result["backup"]).exists()
        assert Path(result["backup"]).stat().st_size > 0
        inspector = inspect(engine)
        run_columns = {column["name"] for column in inspector.get_columns("eval_case_runs")}
        assert {
            "repetitions",
            "evaluator_snapshots",
            "config_snapshot",
            "dataset_revision",
            "status",
            "stage",
            "baseline_of",
            "compared_to_run_id",
            "criteria_version",
            "experiment_id",
        } <= run_columns
        dataset_columns = {column["name"] for column in inspector.get_columns("eval_datasets")}
        assert "revision" in dataset_columns
        repetition_columns = {
            column["name"] for column in inspector.get_columns("eval_run_repetitions")
        }
        assert {"rules_ms", "judges_ms"} <= repetition_columns
    finally:
        engine.dispose()

    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT case_id, verdict, repetitions, status, stage FROM eval_case_runs"
    ).fetchone()
    assert row[0] == "R-001"
    assert row[1] == "通过"
    assert row[2] == 1
    assert row[3] == "done"
    assert row[4] == "done"
    assert conn.execute("SELECT revision FROM eval_datasets").fetchone()[0] == 1
    repetition = conn.execute(
        "SELECT run_id, verdict, rules_ms, judges_ms FROM eval_run_repetitions"
    ).fetchone()
    assert repetition == (7, "通过", 0, 0)
    conn.close()


def test_migration_is_idempotent(tmp_path):
    db = tmp_path / "app.db"
    _make_old_db(db)
    engine = _engine(db)
    try:
        first = run_migration(engine)
        second = run_migration(engine)
        assert first["changes"], "第一次应补列"
        assert second["changes"] == [], "第二次应为空变更"
    finally:
        engine.dispose()


def test_migration_skips_missing_tables(tmp_path):
    db = tmp_path / "app.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE eval_datasets (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120))"
    )
    conn.commit()
    conn.close()
    engine = _engine(db)
    try:
        result = run_migration(engine)
        tables = {item["table"] for item in result["changes"]}
        assert tables == {"eval_datasets"}
        assert [item["column"] for item in result["changes"]] == ["revision"]
    finally:
        engine.dispose()


def test_migration_creates_new_tables_on_old_db(tmp_path):
    """老库缺新表时先建表：create_all 幂等，不影响旧列迁移。"""
    db = tmp_path / "app.db"
    _make_old_db(db)
    engine = _engine(db)
    try:
        run_migration(engine)
        tables = set(inspect(engine).get_table_names())
        assert {
            "eval_evaluators",
            "eval_evaluator_bindings",
            "eval_run_repetitions",
            "eval_feedbacks",
            "llm_node_prompts",
        } <= tables
    finally:
        engine.dispose()
