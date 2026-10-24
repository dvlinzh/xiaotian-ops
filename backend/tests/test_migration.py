"""迁移脚本测试（任务 1.1）：备份→加列→旧数据可读→幂等。"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from migrate_ticket_columns import CONVERSATION_COLUMNS, TICKET_COLUMNS, migrate  # noqa: E402


def _make_old_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE tickets (
            id INTEGER PRIMARY KEY,
            ticket_no VARCHAR(50) NOT NULL,
            status VARCHAR(30),
            priority VARCHAR(20),
            rule_version VARCHAR(50)
        )
        """
    )
    conn.execute(
        "INSERT INTO tickets (ticket_no, status, priority, rule_version) VALUES ('T-1043', 'new', 'normal', 'v2026-09')"
    )
    conn.execute(
        """
        CREATE TABLE refund_rules (
            id INTEGER PRIMARY KEY,
            version VARCHAR(50),
            policy_text TEXT
        )
        """
    )
    conn.commit()
    conn.close()


def test_migration_adds_columns_and_preserves_rows(tmp_path):
    db = tmp_path / "app.db"
    _make_old_db(db)
    result = migrate(db)
    assert result["added"]["tickets"], "应新增 tickets 列"
    assert set(result["added"]["tickets"]) == set(TICKET_COLUMNS)
    # 旧数据可读且新列取默认
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT ticket_no, status, intent, source, execution_status, rule_evidence_types FROM tickets"
    ).fetchone()
    assert row[0] == "T-1043" and row[1] == "new"
    assert row[2] == "other" and row[3] == "other" and row[4] == "pending"
    assert row[5] == "[]"
    # 备份存在
    assert Path(result["backup"]).exists()
    conn.close()


def test_migration_is_idempotent(tmp_path):
    db = tmp_path / "app.db"
    _make_old_db(db)
    first = migrate(db)
    second = migrate(db)
    assert first["added"]["tickets"]
    assert not second["added"].get("tickets")
    assert set(second["skipped"]["tickets"]) == set(TICKET_COLUMNS)


def _make_old_conversation_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE tickets (id INTEGER PRIMARY KEY, ticket_no VARCHAR(50) NOT NULL, status VARCHAR(30), priority VARCHAR(20), rule_version VARCHAR(50))"
    )
    conn.execute(
        "CREATE TABLE refund_rules (id INTEGER PRIMARY KEY, version VARCHAR(50), policy_text TEXT)"
    )
    conn.execute(
        """
        CREATE TABLE chat_sessions (
            session_id VARCHAR(100) PRIMARY KEY,
            state JSON,
            created_at DATETIME,
            updated_at DATETIME
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE conversation_messages (
            id INTEGER PRIMARY KEY,
            session_id VARCHAR(100),
            role VARCHAR(20),
            content TEXT,
            created_at DATETIME
        )
        """
    )
    conn.execute(
        "INSERT INTO chat_sessions (session_id, state, created_at, updated_at) VALUES ('S-old', '{}', '2026-10-01 09:00:00', '2026-10-01 09:10:00')"
    )
    conn.execute(
        "INSERT INTO conversation_messages (session_id, role, content, created_at) VALUES ('S-old', 'user', '旧消息', '2026-10-01 09:10:00')"
    )
    conn.commit()
    conn.close()


def test_migration_backfills_conversations(tmp_path):
    db = tmp_path / "app.db"
    _make_old_conversation_db(db)
    result = migrate(db)
    assert set(CONVERSATION_COLUMNS) <= set(result["added"]["chat_sessions"])
    assert result["backfilled"]["closed"] == 1
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT handling_mode, conversation_no, last_message_at, closed_at, close_reason FROM chat_sessions WHERE session_id='S-old'"
    ).fetchone()
    assert row[0] == "closed"
    assert row[1] == "C-1001"
    assert row[2] == "2026-10-01 09:10:00"
    assert row[3] == "2026-10-01 09:10:00"
    assert row[4] == "migrated"
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='conversation_events'"
        ).fetchall()
    }
    assert tables == {"conversation_events"}
    conn.close()
