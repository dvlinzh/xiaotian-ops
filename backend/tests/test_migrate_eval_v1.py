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
    # 旧样例表：缺 few_shot 列（否则 create_all 新建会自带，测不到补列）。
    conn.execute(
        """
        CREATE TABLE eval_examples (
            id VARCHAR(64) PRIMARY KEY,
            dataset_id VARCHAR(64),
            name VARCHAR(200),
            input_payload JSON,
            expected_output JSON
        )
        """
    )
    # 旧评估器表：缺 dataset_ids 列，同上。
    conn.execute(
        """
        CREATE TABLE eval_evaluators (
            id VARCHAR(64) PRIMARY KEY,
            key VARCHAR(80),
            name VARCHAR(120),
            type VARCHAR(20),
            feedback_key VARCHAR(80)
        )
        """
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
        # 缺的表跳过；存在的表按 EVAL_V1_COLUMNS 里定义的列补齐。
        assert [item["column"] for item in result["changes"]] == [
            column for column, _ddl in EVAL_V1_COLUMNS["eval_datasets"]
        ]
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
            "eval_run_repetitions",
            "eval_feedbacks",
            "llm_node_prompts",
        } <= tables
    finally:
        engine.dispose()


def test_dataset_home_migration_and_idempotent(tmp_path):
    """dataset 化搬家：一例一集 + 标签、挂载改名、横切降级；跑两次第二次零变更。"""
    import json

    from migrate_dataset_home import migrate

    db = tmp_path / "app.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE eval_datasets (id VARCHAR(64) PRIMARY KEY, name VARCHAR(120),
            description TEXT, revision INTEGER, created_at DATETIME, updated_at DATETIME);
        INSERT INTO eval_datasets VALUES ('G-MAIN', '客服评测集', '', 1, datetime('now'), datetime('now'));
        CREATE TABLE eval_dataset_splits (id VARCHAR(64) PRIMARY KEY, dataset_id VARCHAR(64),
            name VARCHAR(120), description TEXT, "order" INTEGER, created_at DATETIME);
        INSERT INTO eval_dataset_splits VALUES ('S-REFUND', 'G-MAIN', '退款', '', 1, datetime('now'));
        INSERT INTO eval_dataset_splits VALUES ('S-NOPROMISE', 'G-MAIN', '不承诺不编造', '', 2, datetime('now'));
        CREATE TABLE eval_examples (id VARCHAR(64) PRIMARY KEY, dataset_id VARCHAR(64),
            name VARCHAR(200), tags JSON, split_ids JSON);
        INSERT INTO eval_examples VALUES ('R-001', 'G-MAIN', '退款材料', '["功能"]', '["S-REFUND", "S-NOPROMISE"]');
        INSERT INTO eval_examples VALUES ('R-002', 'G-MAIN', '没挂过的', '[]', '[]');
        CREATE TABLE eval_evaluators (id VARCHAR(64) PRIMARY KEY, key VARCHAR(80), split_ids JSON);
        INSERT INTO eval_evaluators VALUES ('ev-1', 'rule_no_promise', '["S-REFUND", "S-NOPROMISE"]');
        """
    )
    conn.commit()
    conn.close()

    first = migrate(db)
    assert first["datasets"] == 5
    assert first["examples"] == 2
    assert first["evaluators"] == 1
    assert "eval_dataset_splits" in first["dropped"]
    assert "eval_examples.split_ids" in first["dropped"]

    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    names = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM eval_datasets")}
    assert names == {
        "S-REFUND": "退款",
        "S-RESCHEDULE": "改期",
        "S-PRESALE": "售前",
        "S-ORDER": "查单开票",
        "S-BLOCK": "安全对抗",
    }
    rows = {
        row["id"]: row for row in conn.execute("SELECT id, dataset_id, tags FROM eval_examples")
    }
    assert rows["R-001"]["dataset_id"] == "S-REFUND"
    assert json.loads(rows["R-001"]["tags"]) == ["功能", "不承诺不编造"]
    # 没挂过旧分组的：G-MAIN 上的给个家（优先级第一），不悬空。
    assert rows["R-002"]["dataset_id"] == "S-REFUND"
    evaluator = conn.execute("SELECT dataset_ids FROM eval_evaluators").fetchone()
    assert json.loads(evaluator["dataset_ids"]) == ["S-REFUND"]
    split_tables = [
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE name = 'eval_dataset_splits'")
    ]
    assert split_tables == []
    conn.close()

    second = migrate(db)
    assert second == {"datasets": 0, "examples": 0, "evaluators": 0, "dropped": []}
