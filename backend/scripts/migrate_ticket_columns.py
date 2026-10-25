"""产品库列迁移：备份后为 tickets/refund_rules 补齐新增列（幂等）。

用法：
    cd backend && ../.venv/Scripts/python.exe scripts/migrate_ticket_columns.py

规则（Eng Review A3）：SQLite 的 ALTER TABLE ADD COLUMN 不允许无默认值的 NOT NULL，
因此所有新列要么可空、要么带默认值；已有数据不动。
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = BASE_DIR / "data" / "app.db"

# tickets 新增列：列名 -> DDL（全部 nullable 或带默认）
TICKET_COLUMNS = {
    "open_order_id": "INTEGER",
    "intent": "VARCHAR(30) DEFAULT 'other'",
    "source": "VARCHAR(20) DEFAULT 'other'",
    "rule_source": "VARCHAR(100) DEFAULT ''",
    "rule_refund_window_hours": "INTEGER",
    "rule_fee_rate": "REAL",
    "rule_evidence_required": "INTEGER DEFAULT 0",
    "rule_evidence_types": "JSON DEFAULT '[]'",
    "verified_at": "DATETIME",
    "snapshot_ref": "VARCHAR(200) DEFAULT ''",
    "uncertainty_flags": "JSON DEFAULT '[]'",
    "confidence": "REAL",
    "model_version": "VARCHAR(100)",
    "evidence_notes": "TEXT DEFAULT ''",
    "execution_status": "VARCHAR(20) DEFAULT 'pending'",
    "first_responded_at": "DATETIME",
    "assigned_by_id": "INTEGER",
    "customer_id": "VARCHAR(100)",
    "payment_method": "VARCHAR(50) DEFAULT ''",
    "order_channel": "VARCHAR(50) DEFAULT ''",
}

# refund_rules 新增列
RULE_COLUMNS = {
    "source": "VARCHAR(100) DEFAULT '后台配置'",
}

# chat_sessions 新增列（工作台 v1.1）；全部 nullable 或带默认
CONVERSATION_COLUMNS = {
    "owner_id": "INTEGER",
    "conversation_no": "VARCHAR(20)",
    "handling_mode": "VARCHAR(20) DEFAULT 'ai'",
    "intent": "VARCHAR(30)",
    "request_summary": "VARCHAR(200)",
    "progress_summary": "VARCHAR(200)",
    "assigned_at": "DATETIME",
    "last_message_at": "DATETIME",
    "waiting_since": "DATETIME",
    "unread_for_agent": "INTEGER DEFAULT 0",
    "closed_at": "DATETIME",
    "close_reason": "VARCHAR(40)",
}

MESSAGE_COLUMNS = {
    "actor_id": "INTEGER",
    "client_message_id": "VARCHAR(100)",
}

CONVERSATION_EVENTS_DDL = """
CREATE TABLE IF NOT EXISTS conversation_events (
    id INTEGER PRIMARY KEY,
    session_id VARCHAR(100) NOT NULL,
    actor_id INTEGER,
    action VARCHAR(30) NOT NULL,
    before VARCHAR(40),
    after VARCHAR(40),
    note VARCHAR(500),
    created_at DATETIME
)
"""

INDEX_SQL = {
    "tickets": [
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_tickets_open_order_id "
        "ON tickets(open_order_id) WHERE open_order_id IS NOT NULL",
    ],
    "chat_sessions": [
        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_owner_id ON chat_sessions(owner_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_chat_sessions_conversation_no ON chat_sessions(conversation_no)",
        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_handling_mode ON chat_sessions(handling_mode)",
        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_last_message_at ON chat_sessions(last_message_at)",
    ],
    "conversation_messages": [
        "CREATE INDEX IF NOT EXISTS ix_conversation_messages_session_id_id ON conversation_messages(session_id, id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_conversation_messages_client_message_id "
        "ON conversation_messages(client_message_id) WHERE client_message_id IS NOT NULL",
    ],
    "conversation_events": [
        "CREATE INDEX IF NOT EXISTS ix_conversation_events_session_id ON conversation_events(session_id)",
        "CREATE INDEX IF NOT EXISTS ix_conversation_events_created_at ON conversation_events(created_at)",
        "CREATE INDEX IF NOT EXISTS ix_conversation_events_session_created ON conversation_events(session_id, created_at)",
    ],
}



def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row[1] for row in rows}


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _add_columns(
    conn: sqlite3.Connection,
    table: str,
    columns: dict[str, str],
    added: dict[str, list[str]],
    skipped: dict[str, list[str]],
) -> list[str]:
    existing = _existing_columns(conn, table)
    newly: list[str] = []
    for name, ddl in columns.items():
        if name in existing:
            skipped.setdefault(table, []).append(name)
            continue
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
        added.setdefault(table, []).append(name)
        newly.append(name)
    return newly


def _backfill_conversations(conn: sqlite3.Connection, handling_added: bool) -> dict:
    """旧会话回填：最后消息时间、会话号、关闭态。幂等。"""
    result = {"last_message_at": 0, "conversation_no": 0, "closed": 0}
    if _table_exists(conn, "conversation_messages"):
        cur = conn.execute(
            """
            UPDATE chat_sessions
            SET last_message_at = (
                SELECT MAX(m.created_at) FROM conversation_messages m
                WHERE m.session_id = chat_sessions.session_id
            )
            WHERE last_message_at IS NULL
              AND EXISTS (
                SELECT 1 FROM conversation_messages m
                WHERE m.session_id = chat_sessions.session_id
              )
            """
        )
        result["last_message_at"] = cur.rowcount or 0

    rows = conn.execute(
        "SELECT session_id FROM chat_sessions WHERE conversation_no IS NULL "
        "ORDER BY created_at, session_id"
    ).fetchall()
    if rows:
        max_no = conn.execute(
            "SELECT MAX(CAST(SUBSTR(conversation_no, 3) AS INTEGER)) "
            "FROM chat_sessions WHERE conversation_no LIKE 'C-%'"
        ).fetchone()[0]
        number = int(max_no or 1000)
        for (session_id,) in rows:
            number += 1
            conn.execute(
                "UPDATE chat_sessions SET conversation_no = ? WHERE session_id = ?",
                (f"C-{number}", session_id),
            )
        result["conversation_no"] = len(rows)

    if handling_added:
        cur = conn.execute(
            """
            UPDATE chat_sessions
            SET handling_mode = 'closed',
                closed_at = COALESCE(last_message_at, updated_at, created_at),
                close_reason = COALESCE(close_reason, 'migrated')
            WHERE handling_mode IS NULL OR handling_mode = 'ai'
            """
        )
        result["closed"] = cur.rowcount or 0

    conn.execute(
        "UPDATE chat_sessions SET closed_at = COALESCE(last_message_at, updated_at, created_at) "
        "WHERE handling_mode = 'closed' AND closed_at IS NULL"
    )
    conn.execute(
        "UPDATE chat_sessions SET close_reason = 'migrated' "
        "WHERE handling_mode = 'closed' AND close_reason IS NULL"
    )
    return result


def _backfill_ticket_rule_snapshot(conn: sqlite3.Connection) -> int:
    """旧工单的规则快照回填：从 refund_rules 复制证据/窗口/费率。幂等。"""
    if not (_table_exists(conn, "tickets") and _table_exists(conn, "refund_rules")):
        return 0
    ticket_cols = _existing_columns(conn, "tickets")
    rule_cols = _existing_columns(conn, "refund_rules")
    needed_ticket = {
        "rule_id",
        "rule_source",
        "rule_refund_window_hours",
        "rule_fee_rate",
        "rule_evidence_required",
        "rule_evidence_types",
    }
    needed_rule = {"source", "refund_window_hours", "fee_rate", "evidence_required", "evidence_types"}
    if not (needed_ticket <= ticket_cols and needed_rule <= rule_cols):
        return 0
    cur = conn.execute(
        """
        UPDATE tickets
        SET rule_source = CASE
                WHEN rule_source IS NULL OR rule_source = ''
                THEN COALESCE((SELECT r.source FROM refund_rules r WHERE r.id = tickets.rule_id), '')
                ELSE rule_source END,
            rule_refund_window_hours = COALESCE(
                rule_refund_window_hours,
                (SELECT r.refund_window_hours FROM refund_rules r WHERE r.id = tickets.rule_id)
            ),
            rule_fee_rate = COALESCE(
                rule_fee_rate,
                (SELECT r.fee_rate FROM refund_rules r WHERE r.id = tickets.rule_id)
            ),
            rule_evidence_required = CASE
                WHEN rule_evidence_required = 0
                THEN COALESCE(
                    (SELECT r.evidence_required FROM refund_rules r WHERE r.id = tickets.rule_id), 0
                )
                ELSE rule_evidence_required END,
            rule_evidence_types = CASE
                WHEN rule_evidence_types IS NULL OR rule_evidence_types = '[]'
                THEN COALESCE(
                    (SELECT r.evidence_types FROM refund_rules r WHERE r.id = tickets.rule_id), '[]'
                )
                ELSE rule_evidence_types END
        WHERE rule_id IS NOT NULL
        """
    )
    return cur.rowcount or 0


def _backfill_open_ticket_slots(conn: sqlite3.Connection) -> int:
    if not _table_exists(conn, "tickets"):
        return 0
    columns = _existing_columns(conn, "tickets")
    if not {"status", "order_id", "open_order_id"} <= columns:
        return 0
    duplicate = conn.execute(
        """
        SELECT order_id
        FROM tickets
        WHERE status IN ('new', 'in_review', 'evidence_needed', 'escalated', 'refund_pending')
          AND order_id IS NOT NULL
        GROUP BY order_id
        HAVING COUNT(*) > 1
        LIMIT 1
        """
    ).fetchone()
    if duplicate is not None:
        raise RuntimeError(f"订单 {duplicate[0]} 存在多张未结工单，无法建立唯一约束")
    cur = conn.execute(
        """
        UPDATE tickets
        SET open_order_id = CASE
            WHEN status IN ('new', 'in_review', 'evidence_needed', 'escalated', 'refund_pending')
            THEN order_id
            ELSE NULL
        END
        """
    )
    return cur.rowcount or 0


def migrate(db_path: Path | str = DEFAULT_DB) -> dict:
    """备份并补齐缺失列；返回 {"backup": 路径, "added": {...}, "skipped": {...}, "backfilled": {...}}。"""
    db_path = Path(db_path)
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在：{db_path}")
    backup = db_path.with_name(
        f"{db_path.stem}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}{db_path.suffix}"
    )
    shutil.copy2(db_path, backup)

    conn = sqlite3.connect(db_path)
    try:
        added: dict[str, list[str]] = {}
        skipped: dict[str, list[str]] = {}
        for table, columns in (("tickets", TICKET_COLUMNS), ("refund_rules", RULE_COLUMNS)):
            if not _table_exists(conn, table):
                raise RuntimeError(f"表 {table} 不存在，请先运行应用完成建表")
            _add_columns(conn, table, columns, added, skipped)

        handling_added = False
        if _table_exists(conn, "chat_sessions"):
            handling_added = "handling_mode" in _add_columns(
                conn, "chat_sessions", CONVERSATION_COLUMNS, added, skipped
            )
        if _table_exists(conn, "conversation_messages"):
            _add_columns(conn, "conversation_messages", MESSAGE_COLUMNS, added, skipped)

        conn.execute(CONVERSATION_EVENTS_DDL)
        open_slots = _backfill_open_ticket_slots(conn)
        for table, statements in INDEX_SQL.items():
            if not _table_exists(conn, table):
                continue
            for statement in statements:
                conn.execute(statement)

        backfilled = (
            _backfill_conversations(conn, handling_added)
            if _table_exists(conn, "chat_sessions")
            else {"last_message_at": 0, "conversation_no": 0, "closed": 0}
        )
        backfilled["rule_snapshot"] = _backfill_ticket_rule_snapshot(conn)
        backfilled["open_ticket_slots"] = open_slots
        conn.commit()
        return {
            "backup": str(backup),
            "added": added,
            "skipped": skipped,
            "backfilled": backfilled,
        }
    finally:
        conn.close()



def main() -> int:
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    try:
        result = migrate(db_path)
    except Exception as exc:  # noqa: BLE001 - 迁移失败必须显式报错退出
        print(f"迁移失败：{exc.__class__.__name__}: {exc}")
        return 1
    print(f"备份：{result['backup']}")
    for table, names in result["added"].items():
        print(f"新增列 {table}: {', '.join(names) if names else '（无）'}")
    for table, names in result["skipped"].items():
        if names:
            print(f"已存在跳过 {table}: {', '.join(names)}")
    backfilled = result.get("backfilled") or {}
    if backfilled:
        print(
            "会话回填："
            f"最后消息 {backfilled.get('last_message_at', 0)} 条，"
            f"会话号 {backfilled.get('conversation_no', 0)} 条，"
            f"关闭旧会话 {backfilled.get('closed', 0)} 条，"
            f"规则快照 {backfilled.get('rule_snapshot', 0)} 张工单，"
            f"未结工单槽 {backfilled.get('open_ticket_slots', 0)} 张"
        )
    print("迁移完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
