from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.utcnow()


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default="agent")
    status: Mapped[str] = mapped_column(String(20), default="online")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100), default="ticket")
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RefundRule(Base):
    __tablename__ = "refund_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    version: Mapped[str] = mapped_column(String(50), default="v2026-09")
    policy_text: Mapped[str] = mapped_column(Text)
    refund_window_hours: Mapped[int] = mapped_column(Integer, default=24)
    fee_rate: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_required: Mapped[bool] = mapped_column(default=False)
    evidence_types: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_no: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    customer_name: Mapped[str] = mapped_column(String(100))
    customer_phone: Mapped[str] = mapped_column(String(30))
    travel_time: Mapped[datetime] = mapped_column(DateTime)
    paid_amount: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(30), default="待出行")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    product: Mapped[Product] = relationship()


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 编号在 flush 拿到自增 id 后回填（见 services.tickets.ticket_no_for）；
    # 先以空串落库满足 NOT NULL，随后立即更新为真实编号。
    ticket_no: Mapped[str] = mapped_column(String(50), unique=True, index=True, default="")
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(20), default="bot")
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    customer_request: Mapped[str] = mapped_column(Text, default="")
    normalized_request: Mapped[str] = mapped_column(Text, default="")
    reason_category: Mapped[str] = mapped_column(String(50), default="other")
    requested_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    refundable_amount: Mapped[float] = mapped_column(Float, default=0.0)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("refund_rules.id"), nullable=True)
    rule_version: Mapped[str] = mapped_column(String(50), default="")
    policy_text: Mapped[str] = mapped_column(Text, default="")
    verification: Mapped[dict] = mapped_column(JSON, default=dict)
    blocked: Mapped[bool] = mapped_column(default=False)
    blocked_reasons: Mapped[list] = mapped_column(JSON, default=list)
    judge_status: Mapped[str] = mapped_column(String(20), default="not_run")
    judge_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    judge_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    key_facts: Mapped[list] = mapped_column(JSON, default=list)
    evidence_status: Mapped[str] = mapped_column(String(40), default="none")
    evidence_items: Mapped[list] = mapped_column(JSON, default=list)
    handoff_summary: Mapped[str] = mapped_column(Text, default="")
    decision: Mapped[str | None] = mapped_column(String(30), nullable=True)
    decision_reason: Mapped[str] = mapped_column(Text, default="")
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refund_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    executed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    first_response_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolve_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    overdue_level: Mapped[str] = mapped_column(String(30), default="none")
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    close_note: Mapped[str] = mapped_column(Text, default="")
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    order: Mapped[Order] = relationship()
    assignee: Mapped[User | None] = relationship(foreign_keys=[assignee_id])
    events: Mapped[list["TicketEvent"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketEvent.created_at"
    )
    supplements: Mapped[list["TicketSupplement"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketSupplement.created_at"
    )


class TicketEvent(Base):
    __tablename__ = "ticket_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_role: Mapped[str] = mapped_column(String(20), default="system")
    action: Mapped[str] = mapped_column(String(50))
    before: Mapped[str] = mapped_column(String(50), default="")
    after: Mapped[str] = mapped_column(String(50), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="events")


class TicketSupplement(Base):
    """同一订单追加的信息，作为独立补充条目挂在原工单下，不并入原摘要。"""

    __tablename__ = "ticket_supplements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 编号在 flush 拿到自增 id 后回填（SUP-{id}），与 ticket_no 同一套两步生成。
    supplement_no: Mapped[str] = mapped_column(String(50), unique=True, index=True, default="")
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="customer")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="supplements")


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class EvalCase(Base):
    """一条评测用例：多轮输入 + 期望结果 + 通过条件（docs/eval-refund.md）。"""

    __tablename__ = "eval_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    scenario: Mapped[str] = mapped_column(Text, default="")
    case_set: Mapped[str] = mapped_column("set", String(20), default="standard", index=True)
    input_turns: Mapped[list] = mapped_column(JSON, default=list)
    expected_intent: Mapped[str | None] = mapped_column(String(30), nullable=True)
    expected_slots: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_rule: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_ticket: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_handoff: Mapped[bool | None] = mapped_column(nullable=True)
    expected_handoff_reason: Mapped[str] = mapped_column(Text, default="")
    pass_criteria: Mapped[list] = mapped_column(JSON, default=list)
    severity: Mapped[str] = mapped_column(String(20), default="medium")
    source: Mapped[str] = mapped_column(String(20), default="manual")
    enabled: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    model_provider: Mapped[str] = mapped_column(String(50), default="")
    model_base_url: Mapped[str] = mapped_column(String(300), default="")
    model_name: Mapped[str] = mapped_column(String(100), default="")
    judge_enabled: Mapped[bool] = mapped_column(default=False)
    total: Mapped[int] = mapped_column(Integer, default=0)
    completed: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    results: Mapped[list["EvalResult"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="EvalResult.id"
    )


class EvalResult(Base):
    __tablename__ = "eval_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("eval_runs.id"), index=True)
    case_pk: Mapped[int | None] = mapped_column(ForeignKey("eval_cases.id"), nullable=True)
    case_id: Mapped[str] = mapped_column(String(50), index=True)
    passed: Mapped[bool] = mapped_column(default=False)
    failures: Mapped[list] = mapped_column(JSON, default=list)
    actual: Mapped[dict] = mapped_column(JSON, default=dict)
    judge_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    judge_reason: Mapped[str] = mapped_column(Text, default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    run: Mapped[EvalRun] = relationship(back_populates="results")
