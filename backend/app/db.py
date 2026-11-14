from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
if settings.database_url.startswith("sqlite"):
    # 并行跑批会有多个线程同时短写：WAL + busy_timeout 让写排队等待而不是报锁冲突。
    connect_args["timeout"] = 30
engine = create_engine(settings.database_url, connect_args=connect_args)

if settings.database_url.startswith("sqlite"):
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def ensure_schema() -> None:
    """建新表，并给旧 SQLite 库补列；不做破坏性迁移。"""
    Base.metadata.create_all(bind=engine)
    # 评测 v1 的列（eval_datasets / eval_case_runs）由独立迁移模块补，幂等。
    from .eval_engine.migrate import migrate as migrate_eval_v1

    migrate_eval_v1(engine)
    inspector = inspect(engine)
    if "products" in inspector.get_table_names():
        product_columns = {
            column["name"] for column in inspector.get_columns("products")
        }
        for column_name, ddl in (
            (
                "scenic_area_id",
                "ALTER TABLE products ADD COLUMN scenic_area_id VARCHAR(100) DEFAULT ''",
            ),
            (
                "customer_page_url",
                "ALTER TABLE products ADD COLUMN customer_page_url VARCHAR(500) DEFAULT ''",
            ),
            (
                "entry_method",
                "ALTER TABLE products ADD COLUMN entry_method VARCHAR(100) DEFAULT ''",
            ),
            (
                "needs_reservation",
                "ALTER TABLE products ADD COLUMN needs_reservation BOOLEAN DEFAULT 0",
            ),
            (
                "city",
                "ALTER TABLE products ADD COLUMN city VARCHAR(50) DEFAULT ''",
            ),
            (
                "area",
                "ALTER TABLE products ADD COLUMN area VARCHAR(100) DEFAULT ''",
            ),
            (
                "indoor",
                "ALTER TABLE products ADD COLUMN indoor BOOLEAN",
            ),
            (
                "suitable_for",
                "ALTER TABLE products ADD COLUMN suitable_for JSON",
            ),
            (
                "tags",
                "ALTER TABLE products ADD COLUMN tags JSON",
            ),
        ):
            if column_name in product_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    if "tickets" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("tickets")}
    if "task_id" not in columns:
        try:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE tickets ADD COLUMN task_id INTEGER"))
        except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
            pass
    if "conversation_tasks" in inspector.get_table_names():
        task_columns = {
            column["name"] for column in inspector.get_columns("conversation_tasks")
        }
        for column_name, ddl in (
            (
                "pending_question",
                "ALTER TABLE conversation_tasks ADD COLUMN pending_question JSON",
            ),
            (
                "sop",
                "ALTER TABLE conversation_tasks ADD COLUMN sop VARCHAR(40) DEFAULT ''",
            ),
            (
                "goal",
                "ALTER TABLE conversation_tasks ADD COLUMN goal TEXT DEFAULT ''",
            ),
            (
                "plan",
                "ALTER TABLE conversation_tasks ADD COLUMN plan JSON",
            ),
            (
                "next_step",
                "ALTER TABLE conversation_tasks ADD COLUMN next_step VARCHAR(200) DEFAULT ''",
            ),
            (
                "ticket_ids",
                "ALTER TABLE conversation_tasks ADD COLUMN ticket_ids JSON",
            ),
            (
                "eta",
                "ALTER TABLE conversation_tasks ADD COLUMN eta VARCHAR(100) DEFAULT ''",
            ),
            (
                "status_reason",
                "ALTER TABLE conversation_tasks ADD COLUMN status_reason TEXT DEFAULT ''",
            ),
            (
                "last_touched_at",
                "ALTER TABLE conversation_tasks ADD COLUMN last_touched_at DATETIME",
            ),
            (
                "slot_evidence",
                "ALTER TABLE conversation_tasks ADD COLUMN slot_evidence JSON",
            ),
            (
                "kind",
                "ALTER TABLE conversation_tasks ADD COLUMN kind VARCHAR(30) DEFAULT ''",
            ),
            (
                "confirmation",
                "ALTER TABLE conversation_tasks ADD COLUMN confirmation JSON",
            ),
            (
                "cancel_confirmation",
                "ALTER TABLE conversation_tasks ADD COLUMN cancel_confirmation JSON",
            ),
            (
                "material_status",
                "ALTER TABLE conversation_tasks ADD COLUMN material_status VARCHAR(20) DEFAULT 'none'",
            ),
            (
                "customer_statement",
                "ALTER TABLE conversation_tasks ADD COLUMN customer_statement TEXT DEFAULT ''",
            ),
        ):
            if column_name in task_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    if "conversation_facts" in inspector.get_table_names():
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_conversation_facts_session_key "
                        "ON conversation_facts (session_id, key)"
                    )
                )
        except Exception:  # noqa: BLE001 - 旧库有重复事实时先跳过，重建库后自动生效
            pass
    for table_name, ddl_items in (
        (
            "orders",
            (
                ("ticket_count", "ALTER TABLE orders ADD COLUMN ticket_count INTEGER DEFAULT 1"),
            ),
        ),
        (
            "refund_rules",
            (
                ("effective_from", "ALTER TABLE refund_rules ADD COLUMN effective_from DATETIME"),
                ("effective_to", "ALTER TABLE refund_rules ADD COLUMN effective_to DATETIME"),
            ),
        ),
        (
            "reschedule_rules",
            (
                ("source", "ALTER TABLE reschedule_rules ADD COLUMN source VARCHAR(100) DEFAULT ''"),
                ("effective_from", "ALTER TABLE reschedule_rules ADD COLUMN effective_from DATETIME"),
                ("effective_to", "ALTER TABLE reschedule_rules ADD COLUMN effective_to DATETIME"),
            ),
        ),
    ):
        if table_name not in inspector.get_table_names():
            continue
        existing_columns = {
            column["name"] for column in inspector.get_columns(table_name)
        }
        for column_name, ddl in ddl_items:
            if column_name in existing_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    if "agent_traces" in inspector.get_table_names():
        trace_columns = {
            column["name"] for column in inspector.get_columns("agent_traces")
        }
        for column_name, ddl in (
            ("reply_mode", "ALTER TABLE agent_traces ADD COLUMN reply_mode VARCHAR(30) DEFAULT ''"),
            ("reply_meta", "ALTER TABLE agent_traces ADD COLUMN reply_meta JSON"),
        ):
            if column_name in trace_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    # 评测：一条用例住一个数据集（家）+ 标签，能回溯到来源线上会话。
    # 新表由 create_all 建；旧库补一列。
    if "eval_examples" in inspector.get_table_names():
        example_columns = {
            column["name"] for column in inspector.get_columns("eval_examples")
        }
        for column_name, ddl in (
            (
                "source_session_id",
                "ALTER TABLE eval_examples ADD COLUMN source_session_id VARCHAR(100) DEFAULT ''",
            ),
        ):
            if column_name in example_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    # 评审队列：chat_sessions 补 signal_keys 列（session_reviews / signal_rules 两张新表由 create_all 建）。
    if "chat_sessions" in inspector.get_table_names():
        session_columns = {
            column["name"] for column in inspector.get_columns("chat_sessions")
        }
        if "signal_keys" not in session_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE chat_sessions ADD COLUMN signal_keys JSON"))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
