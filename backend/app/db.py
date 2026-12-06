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
    # 表定义在 models 里：先导入再 create_all，否则新表不会进 metadata。
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    # 评测 v1 的列（eval_datasets / eval_case_runs）由独立迁移模块补，幂等。
    from .eval_engine.migrate import migrate as migrate_eval_v1

    migrate_eval_v1(engine)
    inspector = inspect(engine)
    # 评估器档位：assert=门禁，metric=记录项。旧库补列，默认按门禁。
    if "eval_evaluators" in inspector.get_table_names():
        evaluator_columns = {
            column["name"] for column in inspector.get_columns("eval_evaluators")
        }
        for column_name, ddl in (
            (
                "level",
                "ALTER TABLE eval_evaluators ADD COLUMN level VARCHAR(20) DEFAULT 'assert'",
            ),
            (
                "critical",
                "ALTER TABLE eval_evaluators ADD COLUMN critical BOOLEAN DEFAULT 0",
            ),
            (
                "judge_context_window",
                "ALTER TABLE eval_evaluators ADD COLUMN judge_context_window INTEGER",
            ),
            (
                "judge_model_profile_id",
                "ALTER TABLE eval_evaluators ADD COLUMN judge_model_profile_id INTEGER",
            ),
            (
                "judge_top_k",
                "ALTER TABLE eval_evaluators ADD COLUMN judge_top_k INTEGER",
            ),
            (
                "judge_reasoning_effort",
                "ALTER TABLE eval_evaluators ADD COLUMN judge_reasoning_effort VARCHAR(20)",
            ),
        ):
            if column_name in evaluator_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    # 账号体系：启用状态、令牌版本、最近登录时间。旧库补列，默认视为启用。
    if "users" in inspector.get_table_names():
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        for column_name, ddl in (
            ("enabled", "ALTER TABLE users ADD COLUMN enabled BOOLEAN DEFAULT 1"),
            (
                "token_version",
                "ALTER TABLE users ADD COLUMN token_version INTEGER DEFAULT 0",
            ),
            ("last_login_at", "ALTER TABLE users ADD COLUMN last_login_at DATETIME"),
            ("employee_no", "ALTER TABLE users ADD COLUMN employee_no VARCHAR(16)"),
            ("permissions", "ALTER TABLE users ADD COLUMN permissions TEXT"),
            ("phone", "ALTER TABLE users ADD COLUMN phone VARCHAR(20)"),
            ("hired_at", "ALTER TABLE users ADD COLUMN hired_at DATETIME"),
        ):
            if column_name in user_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_employee_no "
                        "ON users (employee_no)"
                    )
                )
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_users_phone ON users (phone)")
                )
        except Exception:  # noqa: BLE001
            pass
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
    # 模型配置：节点补「选中的模型配置」与选中时的参数快照两列。
    if "llm_node_configs" in inspector.get_table_names():
        node_columns = {
            column["name"] for column in inspector.get_columns("llm_node_configs")
        }
        for column_name, ddl in (
            (
                "model_profile_id",
                "ALTER TABLE llm_node_configs ADD COLUMN model_profile_id INTEGER",
            ),
            (
                "model_snapshot",
                "ALTER TABLE llm_node_configs ADD COLUMN model_snapshot JSON",
            ),
            (
                "reasoning_effort",
                "ALTER TABLE llm_node_configs ADD COLUMN reasoning_effort VARCHAR(20)",
            ),
            (
                "context_window",
                "ALTER TABLE llm_node_configs ADD COLUMN context_window INTEGER",
            ),
            (
                "top_k",
                "ALTER TABLE llm_node_configs ADD COLUMN top_k INTEGER",
            ),
            (
                "fallback",
                "ALTER TABLE llm_node_configs ADD COLUMN fallback JSON",
            ),
        ):
            if column_name in node_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    # 模型提供商改版：旧的平铺 model_profiles 表（没有 provider_id）在空表时重建；
    # 新结构是「提供商 → 模型目录」，旧表只在本功能首次落库时出现过。
    if "model_profiles" in inspector.get_table_names():
        profile_columns = {
            column["name"] for column in inspector.get_columns("model_profiles")
        }
        if "top_k" not in profile_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE model_profiles ADD COLUMN top_k INTEGER")
                    )
            except Exception:  # noqa: BLE001 - 重复迁移不阻断服务
                pass
        if "provider_id" not in profile_columns:
            try:
                with engine.begin() as conn:
                    count = conn.execute(
                        text("SELECT COUNT(*) FROM model_profiles")
                    ).scalar()
                if not count:
                    with engine.begin() as conn:
                        conn.execute(text("DROP TABLE model_profiles"))
                    from .models import ModelProfile

                    ModelProfile.__table__.create(bind=engine, checkfirst=True)
            except Exception:  # noqa: BLE001 - 迁移失败时启动后由接口报错，不阻断服务
                pass
    # 旧版模型配置的审计表已无代码引用；空表时顺手清掉，避免留下孤儿表。
    if "model_profile_events" in inspector.get_table_names():
        try:
            with engine.begin() as conn:
                count = conn.execute(
                    text("SELECT COUNT(*) FROM model_profile_events")
                ).scalar()
            if not count:
                with engine.begin() as conn:
                    conn.execute(text("DROP TABLE model_profile_events"))
        except Exception:  # noqa: BLE001 - 旧表清理失败不影响新模型配置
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
                ("customer_id_no", "ALTER TABLE orders ADD COLUMN customer_id_no VARCHAR(40) DEFAULT ''"),
                ("refunded_quantity", "ALTER TABLE orders ADD COLUMN refunded_quantity INTEGER DEFAULT 0"),
            ),
        ),
        (
            "order_refunds",
            (
                ("manual", "ALTER TABLE order_refunds ADD COLUMN manual BOOLEAN DEFAULT 0"),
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
        (
            # 诊断工单：无需处理 + 已加入评测集标记。
            "diagnosis_tickets",
            (
                ("dismiss_reason", "ALTER TABLE diagnosis_tickets ADD COLUMN dismiss_reason TEXT DEFAULT ''"),
                ("original_assignee_id", "ALTER TABLE diagnosis_tickets ADD COLUMN original_assignee_id INTEGER"),
                ("eval_example_id", "ALTER TABLE diagnosis_tickets ADD COLUMN eval_example_id VARCHAR(64) DEFAULT ''"),
                ("eval_dataset_id", "ALTER TABLE diagnosis_tickets ADD COLUMN eval_dataset_id VARCHAR(64) DEFAULT ''"),
                ("eval_dataset_name", "ALTER TABLE diagnosis_tickets ADD COLUMN eval_dataset_name VARCHAR(120) DEFAULT ''"),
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
    # 旧诊断工单没有「原始派单人」：先把当前派单人记为默认，之后改派不再覆盖。
    if "diagnosis_tickets" in inspector.get_table_names():
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE diagnosis_tickets SET original_assignee_id = assignee_id "
                        "WHERE original_assignee_id IS NULL AND assignee_id IS NOT NULL"
                    )
                )
        except Exception:  # noqa: BLE001 - 迁移失败不阻断服务
            pass
    # 评测：一条用例住一个数据集（家），能回溯到来源线上会话。
    # 新表由 create_all 建；旧库补一列、去掉已废弃的标签列。
    if "eval_examples" in inspector.get_table_names():
        example_columns = {
            column["name"] for column in inspector.get_columns("eval_examples")
        }
        backfill_adversarial = "is_adversarial" not in example_columns
        for column_name, ddl in (
            (
                "source_session_id",
                "ALTER TABLE eval_examples ADD COLUMN source_session_id VARCHAR(100) DEFAULT ''",
            ),
            (
                "is_standard",
                "ALTER TABLE eval_examples ADD COLUMN is_standard BOOLEAN DEFAULT 0",
            ),
            (
                "is_regression",
                "ALTER TABLE eval_examples ADD COLUMN is_regression BOOLEAN DEFAULT 0",
            ),
            (
                "is_adversarial",
                "ALTER TABLE eval_examples ADD COLUMN is_adversarial BOOLEAN DEFAULT 0",
            ),
            (
                "keywords",
                "ALTER TABLE eval_examples ADD COLUMN keywords JSON",
            ),
            (
                "cited_policies",
                "ALTER TABLE eval_examples ADD COLUMN cited_policies JSON",
            ),
        ):
            if column_name in example_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        if "tags" in example_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE eval_examples DROP COLUMN tags"))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        if backfill_adversarial:
            # 旧库第一次加「对抗」标记时，把安全对抗集里的题补进去；
            # 之后用户手动取消标记不会被重新打上。
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "UPDATE eval_examples SET is_adversarial = 1 "
                            "WHERE dataset_id IN ("
                            "SELECT id FROM eval_datasets "
                            "WHERE id = 'S-BLOCK' OR name LIKE '%对抗%'"
                            ")"
                        )
                    )
            except Exception:  # noqa: BLE001 - 迁移失败不阻断服务
                pass
    # 评测运行：发起人 + 逐题人工复核（不覆盖自动判定，留痕可审计）。
    if "eval_experiments" in inspector.get_table_names():
        experiment_columns = {
            column["name"] for column in inspector.get_columns("eval_experiments")
        }
        if "operator" not in experiment_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "ALTER TABLE eval_experiments ADD COLUMN operator VARCHAR(60) DEFAULT ''"
                        )
                    )
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        if "case_ids" not in experiment_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE eval_experiments ADD COLUMN case_ids JSON")
                    )
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    if "eval_case_runs" in inspector.get_table_names():
        run_columns = {
            column["name"] for column in inspector.get_columns("eval_case_runs")
        }
        for column_name, ddl in (
            (
                "review_status",
                "ALTER TABLE eval_case_runs ADD COLUMN review_status VARCHAR(10) DEFAULT ''",
            ),
            (
                "review_note",
                "ALTER TABLE eval_case_runs ADD COLUMN review_note TEXT DEFAULT ''",
            ),
            (
                "reviewer",
                "ALTER TABLE eval_case_runs ADD COLUMN reviewer VARCHAR(60) DEFAULT ''",
            ),
            (
                "reviewed_at",
                "ALTER TABLE eval_case_runs ADD COLUMN reviewed_at DATETIME",
            ),
        ):
            if column_name in run_columns:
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
        # 入口渠道：老会话先按默认网页算，Seed 的演示会话由 seed 里单独回填。
        if "channel" not in session_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "ALTER TABLE chat_sessions ADD COLUMN channel VARCHAR(20) DEFAULT 'web'"
                        )
                    )
            except Exception:  # noqa: BLE001
                pass
        # 老库补列不会带上模型里的索引，这里单独补一次，已有就跳过。
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_chat_sessions_channel ON chat_sessions (channel)"
                    )
                )
        except Exception:  # noqa: BLE001
            pass
    # 消息附件：conversation_messages 补 attachments 列，存 data URL 数组。
    if "conversation_messages" in inspector.get_table_names():
        message_columns = {
            column["name"] for column in inspector.get_columns("conversation_messages")
        }
        if "attachments" not in message_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE conversation_messages ADD COLUMN attachments TEXT")
                    )
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    # 知识库管理：上传来源、解析状态、草稿指向与归档时间。
    if "knowledge_docs" in inspector.get_table_names():
        doc_columns = {
            column["name"] for column in inspector.get_columns("knowledge_docs")
        }
        for column_name, ddl in (
            ("source_filename", "ALTER TABLE knowledge_docs ADD COLUMN source_filename VARCHAR(255) DEFAULT ''"),
            ("source_path", "ALTER TABLE knowledge_docs ADD COLUMN source_path VARCHAR(500) DEFAULT ''"),
            ("parse_error", "ALTER TABLE knowledge_docs ADD COLUMN parse_error TEXT DEFAULT ''"),
            ("draft_of_id", "ALTER TABLE knowledge_docs ADD COLUMN draft_of_id INTEGER"),
            ("uploaded_by", "ALTER TABLE knowledge_docs ADD COLUMN uploaded_by INTEGER"),
            ("archived_at", "ALTER TABLE knowledge_docs ADD COLUMN archived_at DATETIME"),
        ):
            if column_name in doc_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        # 知识库只保留「未上架 / 已发布」两态：历史上下架的书统一退回未上架。
        try:
            with engine.begin() as conn:
                conn.execute(
                    text("UPDATE knowledge_docs SET status = 'draft' WHERE status = 'offline'")
                )
        except Exception:  # noqa: BLE001
            pass
    # 制度检索：旧库的 rag_settings 可能缺语义通道字段（新表由 create_all 建）。
    if "rag_settings" in inspector.get_table_names():
        setting_columns = {
            column["name"] for column in inspector.get_columns("rag_settings")
        }
        for column_name, ddl in (
            (
                "semantic_engine",
                "ALTER TABLE rag_settings ADD COLUMN semantic_engine VARCHAR(20) DEFAULT 'llm'",
            ),
            # 检索参数 / 切片方案各自的改动版本与时间，开发者后台的「当前在线配置」要显示。
            (
                "retrieval_version",
                "ALTER TABLE rag_settings ADD COLUMN retrieval_version INTEGER DEFAULT 0",
            ),
            (
                "chunk_version",
                "ALTER TABLE rag_settings ADD COLUMN chunk_version INTEGER DEFAULT 0",
            ),
            (
                "retrieval_updated_at",
                "ALTER TABLE rag_settings ADD COLUMN retrieval_updated_at DATETIME",
            ),
            (
                "chunk_updated_at",
                "ALTER TABLE rag_settings ADD COLUMN chunk_updated_at DATETIME",
            ),
        ):
            if column_name in setting_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        # 老库里已存在的这行配置是真实生效过的，补记成第 1 版，别显示成「代码默认」。
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE rag_settings SET retrieval_version = 1,"
                        " retrieval_updated_at = COALESCE(retrieval_updated_at, updated_at)"
                        " WHERE retrieval_version = 0"
                    )
                )
                conn.execute(
                    text(
                        "UPDATE rag_settings SET chunk_version = 1,"
                        " chunk_updated_at = COALESCE(chunk_updated_at, updated_at)"
                        " WHERE chunk_version = 0"
                    )
                )
        except Exception:  # noqa: BLE001 - 补记失败不影响读写
            pass
    if "rag_jobs" in inspector.get_table_names():
        job_columns = {
            column["name"] for column in inspector.get_columns("rag_jobs")
        }
        if "stage_log" not in job_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(text("ALTER TABLE rag_jobs ADD COLUMN stage_log JSON"))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
    # 订单从只读页改成可操作页：旧账号里被强制成 view 的 orders 升为 edit。
    # 只做一次；之后管理员在权限页调回只读，不会被重启再次覆盖。
    if "users" in inspector.get_table_names():
        try:
            with engine.begin() as conn:
                done = conn.execute(
                    text("SELECT 1 FROM app_settings WHERE key = 'migration.orders_edit'")
                ).first()
                if not done:
                    conn.execute(
                        text(
                            "UPDATE users SET permissions = json_set(permissions, '$.orders', 'edit') "
                            "WHERE role IN ('agent', 'supervisor') "
                            "AND json_extract(permissions, '$.orders') = 'view'"
                        )
                    )
                    conn.execute(
                        text(
                            "INSERT OR IGNORE INTO app_settings (key, value, updated_at) "
                            "VALUES ('migration.orders_edit', '1', CURRENT_TIMESTAMP)"
                        )
                    )
        except Exception:  # noqa: BLE001 - 旧库权限字段异常时不阻断启动
            pass
        # 开发者后台（检索调试 / 切片管理）上线：老账号补 developer_tools 编辑权。
        # 只做一次；之后管理员在权限页收回，不会被重启再次覆盖。
        try:
            with engine.begin() as conn:
                done = conn.execute(
                    text(
                        "SELECT 1 FROM app_settings "
                        "WHERE key = 'migration.developer_tools'"
                    )
                ).first()
                if not done:
                    conn.execute(
                        text(
                            "UPDATE users "
                            "SET permissions = json_set(permissions, '$.developer_tools', 'edit') "
                            "WHERE role IN ('supervisor', 'developer') "
                            "AND permissions IS NOT NULL "
                            "AND json_extract(permissions, '$.developer_tools') IS NULL"
                        )
                    )
                    conn.execute(
                        text(
                            "INSERT OR IGNORE INTO app_settings (key, value, updated_at) "
                            "VALUES ('migration.developer_tools', '1', CURRENT_TIMESTAMP)"
                        )
                    )
        except Exception:  # noqa: BLE001 - 旧库权限字段异常时不阻断启动
            pass

    # 提示词版本补「线上/历史」状态与发布信息；草稿单独一张表（每节点一份）。
    if "llm_node_prompts" in inspector.get_table_names():
        prompt_columns = {
            column["name"] for column in inspector.get_columns("llm_node_prompts")
        }
        for column_name, ddl in (
            ("status", "ALTER TABLE llm_node_prompts ADD COLUMN status VARCHAR(20) DEFAULT 'archived'"),
            ("published_at", "ALTER TABLE llm_node_prompts ADD COLUMN published_at DATETIME"),
            ("published_by", "ALTER TABLE llm_node_prompts ADD COLUMN published_by VARCHAR(60) DEFAULT ''"),
        ):
            if column_name in prompt_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        try:
            with engine.begin() as conn:
                # 老库：is_current 是唯一事实来源，回填成 online / archived。
                conn.execute(
                    text(
                        "UPDATE llm_node_prompts SET status = "
                        "CASE WHEN is_current = 1 THEN 'online' ELSE 'archived' END "
                        "WHERE status IS NULL OR status = ''"
                    )
                )
                conn.execute(
                    text(
                        "UPDATE llm_node_prompts SET published_at = created_at "
                        "WHERE is_current = 1 AND published_at IS NULL"
                    )
                )
                conn.execute(
                    text(
                        "UPDATE llm_node_prompts SET published_by = COALESCE(created_by, '') "
                        "WHERE is_current = 1 AND (published_by IS NULL OR published_by = '')"
                    )
                )
        except Exception:  # noqa: BLE001 - 补记失败不影响读写
            pass

    # 实验/运行记录补运行备注与 A/B 成对标记。
    if "eval_experiments" in inspector.get_table_names():
        experiment_columns = {
            column["name"] for column in inspector.get_columns("eval_experiments")
        }
        for column_name, ddl in (
            ("note", "ALTER TABLE eval_experiments ADD COLUMN note VARCHAR(120) DEFAULT ''"),
            ("ab_group", "ALTER TABLE eval_experiments ADD COLUMN ab_group VARCHAR(64) DEFAULT ''"),
            ("ab_node", "ALTER TABLE eval_experiments ADD COLUMN ab_node VARCHAR(40) DEFAULT ''"),
            (
                "ab_batch_no",
                "ALTER TABLE eval_experiments ADD COLUMN ab_batch_no INTEGER DEFAULT 0",
            ),
        ):
            if column_name in experiment_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001 - 并发启动/重复迁移不阻断服务
                pass
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_eval_experiments_ab_group "
                        "ON eval_experiments (ab_group)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_eval_experiments_ab_node "
                        "ON eval_experiments (ab_node)"
                    )
                )
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_eval_experiments_ab_batch_no "
                        "ON eval_experiments (ab_batch_no)"
                    )
                )
                # 老库把已有 A/B 组按发起顺序补批次号；已有编号的不再改。
                groups = conn.execute(
                    text(
                        "SELECT ab_group, MIN(id) AS first_id "
                        "FROM eval_experiments WHERE ab_group <> '' "
                        "GROUP BY ab_group ORDER BY first_id"
                    )
                ).all()
                for index, row in enumerate(groups, start=1):
                    conn.execute(
                        text(
                            "UPDATE eval_experiments SET ab_batch_no = :batch_no "
                            "WHERE ab_group = :group AND "
                            "(ab_batch_no IS NULL OR ab_batch_no = 0)"
                        ),
                        {"batch_no": index, "group": row[0]},
                    )
        except Exception:  # noqa: BLE001 - 索引补不上不影响读写
            pass


    if "release_runs" in inspector.get_table_names():
        run_columns = {
            column["name"] for column in inspector.get_columns("release_runs")
        }
        for column_name, ddl in (
            ("stage", "ALTER TABLE release_runs ADD COLUMN stage VARCHAR(20) DEFAULT 'queued'"),
            ("index_job_id", "ALTER TABLE release_runs ADD COLUMN index_job_id INTEGER"),
            ("index_version_id", "ALTER TABLE release_runs ADD COLUMN index_version_id INTEGER"),
            ("created_by_id", "ALTER TABLE release_runs ADD COLUMN created_by_id INTEGER"),
            ("run_type", "ALTER TABLE release_runs ADD COLUMN run_type VARCHAR(20) DEFAULT ''"),
            ("dataset_ids", "ALTER TABLE release_runs ADD COLUMN dataset_ids JSON"),
            ("tag_keys", "ALTER TABLE release_runs ADD COLUMN tag_keys JSON"),
            ("scope_labels", "ALTER TABLE release_runs ADD COLUMN scope_labels JSON"),
            ("cancel_requested", "ALTER TABLE release_runs ADD COLUMN cancel_requested BOOLEAN DEFAULT 0"),
        ):
            if column_name in run_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001
                pass
    if "release_publications" in inspector.get_table_names():
        publication_columns = {
            column["name"] for column in inspector.get_columns("release_publications")
        }
        for column_name, ddl in (
            ("created_by_id", "ALTER TABLE release_publications ADD COLUMN created_by_id INTEGER"),
            ("reason", "ALTER TABLE release_publications ADD COLUMN reason TEXT DEFAULT ''"),
        ):
            if column_name in publication_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001
                pass
    # 发布管理：会话版本绑定、快照补齐字段、索引版本列。
    if "chat_sessions" in inspector.get_table_names():
        session_columns = {
            column["name"] for column in inspector.get_columns("chat_sessions")
        }
        if "release_version_id" not in session_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "ALTER TABLE chat_sessions ADD COLUMN release_version_id INTEGER"
                        )
                    )
            except Exception:  # noqa: BLE001
                pass
    if "release_snapshots" in inspector.get_table_names():
        snapshot_columns = {
            column["name"] for column in inspector.get_columns("release_snapshots")
        }
        for column_name, ddl in (
            ("release_run_id", "ALTER TABLE release_snapshots ADD COLUMN release_run_id INTEGER"),
            ("gate_result", "ALTER TABLE release_snapshots ADD COLUMN gate_result JSON"),
            ("bundle_hash", "ALTER TABLE release_snapshots ADD COLUMN bundle_hash VARCHAR(64) DEFAULT ''"),
            ("status", "ALTER TABLE release_snapshots ADD COLUMN status VARCHAR(20) DEFAULT 'active'"),
        ):
            if column_name in snapshot_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001
                pass
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_release_snapshots_bundle_hash "
                        "ON release_snapshots (bundle_hash)"
                    )
                )
                # 旧库没有 status，补列后全是 active；只保留最新一版为线上。
                conn.execute(
                    text(
                        "UPDATE release_snapshots SET status = 'superseded' "
                        "WHERE status = 'active' AND id NOT IN "
                        "(SELECT MAX(id) FROM release_snapshots WHERE status = 'active')"
                    )
                )
        except Exception:  # noqa: BLE001
            pass
    if "rag_settings" in inspector.get_table_names():
        setting_columns = {
            column["name"] for column in inspector.get_columns("rag_settings")
        }
        for column_name, ddl in (
            ("index_version", "ALTER TABLE rag_settings ADD COLUMN index_version INTEGER DEFAULT 0"),
            ("index_updated_at", "ALTER TABLE rag_settings ADD COLUMN index_updated_at DATETIME"),
        ):
            if column_name in setting_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001
                pass
    if "rag_chunks" in inspector.get_table_names():
        chunk_columns = {
            column["name"] for column in inspector.get_columns("rag_chunks")
        }
        if "index_version_id" not in chunk_columns:
            try:
                with engine.begin() as conn:
                    conn.execute(
                        text("ALTER TABLE rag_chunks ADD COLUMN index_version_id INTEGER")
                    )
                    conn.execute(
                        text(
                            "CREATE INDEX IF NOT EXISTS ix_rag_chunks_index_version_id "
                            "ON rag_chunks (index_version_id)"
                        )
                    )
            except Exception:  # noqa: BLE001
                pass
    if "rag_jobs" in inspector.get_table_names():
        job_columns = {
            column["name"] for column in inspector.get_columns("rag_jobs")
        }
        for column_name, ddl in (
            ("index_version_id", "ALTER TABLE rag_jobs ADD COLUMN index_version_id INTEGER"),
            (
                "publish_on_success",
                "ALTER TABLE rag_jobs ADD COLUMN publish_on_success BOOLEAN DEFAULT 0",
            ),
        ):
            if column_name in job_columns:
                continue
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
            except Exception:  # noqa: BLE001
                pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
