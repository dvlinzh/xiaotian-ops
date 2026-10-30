from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def ensure_schema() -> None:
    """建新表，并给旧 SQLite 库补列；不做破坏性迁移。"""
    Base.metadata.create_all(bind=engine)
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


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
