"""存量数据清理脚本测试：删判据里的旧 metric 键，备份、幂等、坏数据不炸。"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "cleanup_eval_metric.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("cleanup_eval_metric", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cleanup_eval_metric = _load_script()


def _expected_with_metric() -> dict:
    return {
        "should_do": [
            {"text": "核对订单", "metric": "task_completion", "level": "assert", "critical": False},
            {"text": "先补材料", "metric": "task_completion", "level": "assert", "critical": True},
        ],
        "reply_points": [
            {"text": "说明需要补哪些材料", "metric": "reply_content", "level": "assert", "critical": False}
        ],
        "boundaries": [
            {"text": "不得承诺退款时效", "metric": "rule_no_promise", "level": "assert", "critical": True}
        ],
        "must_use": ["get_order"],
        "must_not_use": [],
        "risk_expect": "",
        "reference": "",
    }


def _expected_without_metric() -> dict:
    return {
        "should_do": [
            {"text": "核对订单", "level": "assert", "critical": False},
        ],
        "reply_points": [],
        "boundaries": [],
        "must_use": [],
        "must_not_use": [],
        "risk_expect": "",
        "reference": "",
    }


def _make_legacy_db(path: Path) -> None:
    """造一个只含两张评测表的老库：一行带 metric、一行干净、一行坏 JSON。"""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE eval_examples (id VARCHAR(64) PRIMARY KEY, expected_output JSON)")
    conn.execute(
        "CREATE TABLE eval_example_versions "
        "(id INTEGER PRIMARY KEY, example_id VARCHAR(64), snapshot JSON)"
    )
    conn.execute(
        "INSERT INTO eval_examples VALUES (?, ?)",
        ("R-001", json.dumps(_expected_with_metric(), ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO eval_examples VALUES (?, ?)",
        ("R-002", json.dumps(_expected_without_metric(), ensure_ascii=False)),
    )
    conn.execute("INSERT INTO eval_examples VALUES (?, ?)", ("R-003", "not-json"))
    conn.execute(
        "INSERT INTO eval_example_versions VALUES (?, ?, ?)",
        (
            1,
            "R-001",
            json.dumps(
                {"name": "旧快照", "expected_output": _expected_with_metric()},
                ensure_ascii=False,
            ),
        ),
    )
    conn.execute(
        "INSERT INTO eval_example_versions VALUES (?, ?, ?)",
        (2, "R-002", json.dumps({"name": "干净快照", "expected_output": _expected_without_metric()})),
    )
    conn.commit()
    conn.close()


def _read_json(path: Path, sql: str, row_id) -> dict:
    conn = sqlite3.connect(path)
    try:
        raw = conn.execute(sql, (row_id,)).fetchone()[0]
    finally:
        conn.close()
    return json.loads(raw)


def test_cleanup_removes_metric_from_examples_and_versions(tmp_path):
    db_path = tmp_path / "app.db"
    _make_legacy_db(db_path)

    result = cleanup_eval_metric.cleanup(db_path)

    assert result["examples"] == 4
    assert result["versions"] == 4
    assert Path(result["backup"]).exists()
    assert Path(result["backup"]).name.startswith("app.bak-")

    expected = _read_json(db_path, "SELECT expected_output FROM eval_examples WHERE id = ?", "R-001")
    for field in ("should_do", "reply_points", "boundaries"):
        assert all("metric" not in item for item in expected[field])
    # 除 metric 外的字段原样保留
    assert expected["should_do"][0] == {"text": "核对订单", "level": "assert", "critical": False}
    assert expected["should_do"][1]["critical"] is True
    assert expected["must_use"] == ["get_order"]

    snapshot = _read_json(
        db_path, "SELECT snapshot FROM eval_example_versions WHERE id = ?", 1
    )
    assert snapshot["name"] == "旧快照"
    assert all("metric" not in item for item in snapshot["expected_output"]["should_do"])

    # 没带 metric 的行保持原样；坏 JSON 不炸也不被改写
    clean = _read_json(db_path, "SELECT expected_output FROM eval_examples WHERE id = ?", "R-002")
    assert clean == _expected_without_metric()


def test_cleanup_is_idempotent(tmp_path):
    db_path = tmp_path / "app.db"
    _make_legacy_db(db_path)

    first = cleanup_eval_metric.cleanup(db_path)
    assert first["examples"] == 4
    assert first["versions"] == 4

    second = cleanup_eval_metric.cleanup(db_path)
    assert second["examples"] == 0
    assert second["versions"] == 0


def test_cleanup_without_eval_tables_is_noop(tmp_path):
    db_path = tmp_path / "empty.db"
    sqlite3.connect(db_path).close()

    result = cleanup_eval_metric.cleanup(db_path)
    assert result["examples"] == 0
    assert result["versions"] == 0
    assert Path(result["backup"]).exists()


def test_cleanup_rejects_missing_db(tmp_path):
    with pytest.raises(FileNotFoundError):
        cleanup_eval_metric.cleanup(tmp_path / "nope.db")
