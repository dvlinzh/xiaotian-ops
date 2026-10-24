"""迁移脚本测试（任务 1.1）：备份→加列→旧数据可读→幂等。"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from migrate_ticket_columns import (  # noqa: E402
    CONVERSATION_COLUMNS,
    MESSAGE_COLUMNS,
    TICKET_COLUMNS,
    migrate,
)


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
    message_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(conversation_messages)").fetchall()
    }
    assert set(MESSAGE_COLUMNS) <= message_columns
    indexes = {
        row[1]
        for row in conn.execute("PRAGMA index_list(conversation_messages)").fetchall()
    }
    assert "ix_conversation_messages_client_message_id" in indexes
    conn.close()


def _make_ticket_rule_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE tickets (
            id INTEGER PRIMARY KEY,
            ticket_no VARCHAR(50) NOT NULL,
            status VARCHAR(30),
            priority VARCHAR(20),
            rule_version VARCHAR(50),
            rule_id INTEGER,
            rule_source VARCHAR(100) DEFAULT '',
            rule_evidence_required INTEGER DEFAULT 0,
            rule_evidence_types JSON DEFAULT '[]',
            rule_refund_window_hours INTEGER,
            rule_fee_rate REAL
        )
        """
    )
    conn.execute(
        "INSERT INTO tickets (ticket_no, status, priority, rule_version, rule_id) "
        "VALUES ('T-1045', 'evidence_needed', 'normal', 'v2026-09', 3)"
    )
    conn.execute(
        """
        CREATE TABLE refund_rules (
            id INTEGER PRIMARY KEY,
            version VARCHAR(50),
            policy_text TEXT,
            source VARCHAR(100) DEFAULT '后台配置',
            evidence_required INTEGER DEFAULT 0,
            evidence_types JSON DEFAULT '[]',
            refund_window_hours INTEGER,
            fee_rate REAL
        )
        """
    )
    conn.execute(
        "INSERT INTO refund_rules "
        "(id, version, policy_text, source, evidence_required, evidence_types, refund_window_hours, fee_rate) "
        "VALUES (3, 'v2026-09', '病假例外需材料', '后台配置', 1, "
        "'[\"就诊记录\", \"就医付款凭证\"]', 48, 1.0)"
    )
    conn.commit()
    conn.close()


def test_migration_backfills_ticket_rule_snapshot(tmp_path):
    db = tmp_path / "app.db"
    _make_ticket_rule_db(db)

    result = migrate(db)
    assert result["backfilled"]["rule_snapshot"] >= 1

    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT rule_source, rule_evidence_required, rule_evidence_types, "
        "rule_refund_window_hours, rule_fee_rate FROM tickets WHERE ticket_no='T-1045'"
    ).fetchone()
    assert row[0] == "后台配置"
    assert row[1] == 1
    assert "就诊记录" in row[2]
    assert row[3] == 48
    assert row[4] == 1.0
    conn.close()


def _make_open_ticket_db(path: Path, duplicate: bool = False) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE tickets (
            id INTEGER PRIMARY KEY,
            ticket_no VARCHAR(50) NOT NULL,
            status VARCHAR(30),
            priority VARCHAR(20),
            rule_version VARCHAR(50),
            order_id INTEGER
        )
        """
    )
    conn.execute(
        "INSERT INTO tickets (id, ticket_no, status, order_id) "
        "VALUES (1, 'T-1', 'new', 42)"
    )
    if duplicate:
        conn.execute(
            "INSERT INTO tickets (id, ticket_no, status, order_id) "
            "VALUES (2, 'T-2', 'in_review', 42)"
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


def test_migration_backfills_unique_open_ticket_slot(tmp_path):
    db = tmp_path / "app.db"
    _make_open_ticket_db(db)
    result = migrate(db)
    assert result["backfilled"]["open_ticket_slots"] >= 1
    conn = sqlite3.connect(db)
    assert conn.execute(
        "SELECT open_order_id FROM tickets WHERE id=1"
    ).fetchone()[0] == 42
    indexes = {
        row[1] for row in conn.execute("PRAGMA index_list(tickets)").fetchall()
    }
    assert "ix_tickets_open_order_id" in indexes
    conn.close()


def test_migration_rejects_duplicate_open_tickets(tmp_path):
    db = tmp_path / "app.db"
    _make_open_ticket_db(db, duplicate=True)
    with pytest.raises(RuntimeError, match="多张未结工单"):
        migrate(db)
