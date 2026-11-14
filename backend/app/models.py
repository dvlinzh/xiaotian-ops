from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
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
    price: Mapped[float] = mapped_column(Float, default=0.0)
    scenic_area_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    customer_page_url: Mapped[str] = mapped_column(String(500), default="")
    # 使用信息：入园方式（身份证/二维码/短信等）、是否需要预约。
    entry_method: Mapped[str] = mapped_column(String(100), default="")
    needs_reservation: Mapped[bool] = mapped_column(default=False)
    # 售前推荐：城市/区域、室内外、适合人群、主题标签；没有的字段不展示。
    city: Mapped[str] = mapped_column(String(50), default="", index=True)
    area: Mapped[str] = mapped_column(String(100), default="")
    indoor: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    suitable_for: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RefundRule(Base):
    __tablename__ = "refund_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    version: Mapped[str] = mapped_column(String(50), default="v2026-09")
    policy_text: Mapped[str] = mapped_column(Text)
    # 规则来源（工单快照 rule_source 的上游），如「后台配置」。
    source: Mapped[str] = mapped_column(String(100), default="后台配置")
    refund_window_hours: Mapped[int] = mapped_column(Integer, default=24)
    fee_rate: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_required: Mapped[bool] = mapped_column(default=False)
    evidence_types: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(default=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RescheduleRule(Base):
    """改期规则：与退款规则分开，避免把退款条款当改期条款。"""

    __tablename__ = "reschedule_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    version: Mapped[str] = mapped_column(String(50), default="v2026-09")
    policy_text: Mapped[str] = mapped_column(Text)
    window_hours: Mapped[int] = mapped_column(Integer, default=24)
    fee_rate: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(100), default="后台配置")
    active: Mapped[bool] = mapped_column(default=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PlatformRule(Base):
    """平台规则：跨产品共用的运营口径（退款到账时长、退回方式等）。"""

    __tablename__ = "platform_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    topic: Mapped[str] = mapped_column(String(40), index=True)
    key: Mapped[str] = mapped_column(String(80), index=True)
    value: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[str] = mapped_column(String(50), default="")
    effective_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProductAvailability(Base):
    """按产品与日期记录余位；没有记录的日期视为缺数据，不编造余位。"""

    __tablename__ = "product_availability"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    slot_date: Mapped[str] = mapped_column(String(10), index=True)
    remaining: Mapped[int] = mapped_column(Integer, default=0)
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
    ticket_count: Mapped[int] = mapped_column(Integer, default=1)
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
    open_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id"), nullable=True, unique=True, index=True
    )
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_tasks.id"), nullable=True, index=True
    )
    created_by: Mapped[str] = mapped_column(String(20), default="bot")
    # intent/source 为 docs/ticket-schema.md 必填字段（source 是入口渠道，创建者用 created_by）。
    intent: Mapped[str] = mapped_column(String(30), default="other")
    source: Mapped[str] = mapped_column(String(20), default="other")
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
    # 规则快照补全（docs/ticket-schema.md「规则」节）。
    rule_source: Mapped[str] = mapped_column(String(100), default="")
    rule_refund_window_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rule_fee_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    rule_evidence_required: Mapped[bool] = mapped_column(default=False)
    rule_evidence_types: Mapped[list] = mapped_column(JSON, default=list)
    verification: Mapped[dict] = mapped_column(JSON, default=dict)
    blocked: Mapped[bool] = mapped_column(default=False)
    blocked_reasons: Mapped[list] = mapped_column(JSON, default=list)
    judge_status: Mapped[str] = mapped_column(String(20), default="not_run")
    judge_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    judge_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    key_facts: Mapped[list] = mapped_column(JSON, default=list)
    # AI 摘要的可选元数据（docs/ticket-schema.md「AI 摘要」）。
    uncertainty_flags: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    evidence_status: Mapped[str] = mapped_column(String(40), default="none")
    evidence_items: Mapped[list] = mapped_column(JSON, default=list)
    evidence_notes: Mapped[str] = mapped_column(Text, default="")
    handoff_summary: Mapped[str] = mapped_column(Text, default="")
    decision: Mapped[str | None] = mapped_column(String(30), nullable=True)
    decision_reason: Mapped[str] = mapped_column(Text, default="")
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refund_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_status: Mapped[str] = mapped_column(String(20), default="pending")
    execution_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    executed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    snapshot_ref: Mapped[str] = mapped_column(String(200), default="")
    first_response_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolve_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    first_responded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    assigned_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payment_method: Mapped[str] = mapped_column(String(50), default="")
    order_channel: Mapped[str] = mapped_column(String(50), default="")
    overdue_level: Mapped[str] = mapped_column(String(30), default="none")
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    close_note: Mapped[str] = mapped_column(Text, default="")
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    order: Mapped[Order] = relationship(foreign_keys=[order_id])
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
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    client_message_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    conversation_no: Mapped[str | None] = mapped_column(String(20), nullable=True, unique=True, index=True)
    handling_mode: Mapped[str] = mapped_column(String(20), default="ai", index=True)
    intent: Mapped[str | None] = mapped_column(String(30), nullable=True)
    request_summary: Mapped[str | None] = mapped_column(String(200), nullable=True)
    progress_summary: Mapped[str | None] = mapped_column(String(200), nullable=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    waiting_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    unread_for_agent: Mapped[int] = mapped_column(Integer, default=0)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # 命中的观察信号（JSON 数组，如 ["handoff"]）；NULL = 尚未评估过，[] = 评估过且无信号。
    signal_keys: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    owner = relationship("User", foreign_keys=[owner_id])


class ConversationEvent(Base):
    __tablename__ = "conversation_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(30))
    before: Mapped[str | None] = mapped_column(String(40), nullable=True)
    after: Mapped[str | None] = mapped_column(String(40), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ScreeningEvent(Base):
    """筛查审计：词表/语义命中的动作留痕，不存原文（设计 §7）。"""

    __tablename__ = "screening_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    category: Mapped[str] = mapped_column(String(30))
    source: Mapped[str] = mapped_column(String(20))  # wordlist / model
    action: Mapped[str] = mapped_column(String(20))  # blocked / flagged / clarified / handoff / semantic_unavailable
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    pattern_id: Mapped[str] = mapped_column(String(100), default="")
    message_hash: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ConversationTask(Base):
    """会话任务账本（任务本）：一行一个任务，工单通过 Ticket.task_id 挂到任务。"""

    __tablename__ = "conversation_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    # scenario 是旧图场景卡 id（A4/P2…），sop 是新 loop 的 SOP id（refund_apply…）；
    # 迁移期两者并存，新 loop 只读写 sop。
    scenario: Mapped[str] = mapped_column(String(30), default="other")
    sop: Mapped[str] = mapped_column(String(40), default="", index=True)
    goal: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=60)
    slots: Mapped[dict] = mapped_column(JSON, default=dict)
    # 槽位来源：{slot: {quote, source}}，供 verify 判断顾客来源
    slot_evidence: Mapped[dict] = mapped_column(JSON, default=dict)
    pending_question: Mapped[dict] = mapped_column(JSON, default=dict)
    # 退款/改期办理：kind 区分类型；确认状态只进任务本，不写事实本。
    kind: Mapped[str] = mapped_column(String(30), default="")
    confirmation: Mapped[dict] = mapped_column(JSON, default=dict)
    cancel_confirmation: Mapped[dict] = mapped_column(JSON, default=dict)
    material_status: Mapped[str] = mapped_column(String(20), default="none")
    customer_statement: Mapped[str] = mapped_column(Text, default="")
    plan: Mapped[list] = mapped_column(JSON, default=list)
    next_step: Mapped[str] = mapped_column(String(200), default="")
    ticket_ids: Mapped[list] = mapped_column(JSON, default=list)
    eta: Mapped[str] = mapped_column(String(100), default="")
    # 状态原因：顾客拒绝、转人工等非正常结束的说明，供审计与工作台展示。
    status_reason: Mapped[str] = mapped_column(Text, default="")
    commitment_ledger: Mapped[dict] = mapped_column(JSON, default=dict)
    stage: Mapped[str] = mapped_column(String(30), default="collecting")
    last_touched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ConversationFact(Base):
    """事实本：一行一个事实；按 session + key 覆盖写，覆盖历史写 agent_events。"""

    __tablename__ = "conversation_facts"

    __table_args__ = (
        UniqueConstraint("session_id", "key", name="uq_conversation_facts_session_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_tasks.id"), nullable=True, index=True
    )
    key: Mapped[str] = mapped_column(String(100), index=True)
    value: Mapped[object] = mapped_column(JSON, nullable=True)
    # 来源：tool / customer / document / rule / ticket / system；无来源的事实不得写入。
    source_type: Mapped[str] = mapped_column(String(30))
    source_ref: Mapped[str] = mapped_column(String(300), default="")
    quote: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    supersedes_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_facts.id"), nullable=True
    )
    superseded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_facts.id"), nullable=True
    )
    correction_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AgentEvent(Base):
    """新 loop 的审计事件：与旧 conversation_events / ticket_events 并存。"""

    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_tasks.id"), nullable=True, index=True
    )
    ticket_id: Mapped[int | None] = mapped_column(
        ForeignKey("tickets.id"), nullable=True, index=True
    )
    type: Mapped[str] = mapped_column(String(50), index=True)
    before: Mapped[str] = mapped_column(String(200), default="")
    after: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AgentTrace(Base):
    """每轮 AI 回复的审计：规范句、改写级别、场景、查询/核验与回复。"""

    __tablename__ = "agent_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    message_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_messages.id"), nullable=True, index=True
    )
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_tasks.id"), nullable=True, index=True
    )
    normalized_query: Mapped[str] = mapped_column(Text, default="")
    rewrite_level: Mapped[str] = mapped_column(String(20), default="")
    scenario: Mapped[str] = mapped_column(String(30), default="")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    lookup_result: Mapped[dict] = mapped_column(JSON, default=dict)
    verify_result: Mapped[dict] = mapped_column(JSON, default=dict)
    reply: Mapped[str] = mapped_column(Text, default="")
    reply_mode: Mapped[str] = mapped_column(String(30), default="")
    reply_meta: Mapped[dict] = mapped_column(JSON, default=dict)
    model: Mapped[str] = mapped_column(String(100), default="")
    prompt_version: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ConversationSummary(Base):
    """长对话摘要：会话一份 + 当前任务一份，带消息 id 范围。"""

    __tablename__ = "conversation_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    scope: Mapped[str] = mapped_column(String(20), default="session")
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversation_tasks.id"), nullable=True, index=True
    )
    content: Mapped[str] = mapped_column(Text, default="")
    message_id_start: Mapped[int] = mapped_column(Integer, default=0)
    message_id_end: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class LLMNodeConfig(Base):
    """按节点 LLM 参数覆盖值；默认值在 loop/llm_config.py，表只存覆盖。"""

    __tablename__ = "llm_node_configs"

    node_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timeout_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool | None] = mapped_column(nullable=True)
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class LLMNodeConfigEvent(Base):
    """节点配置变更审计：before/after 存生效值（默认值合并后）。"""

    __tablename__ = "llm_node_config_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(String(40), index=True)
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ReleaseSnapshot(Base):
    """发布快照：发布时存下的运行时配置，回滚时按它还原。

    只覆盖存在库里、能在后台改的配置（app_settings 与各 LLM 节点的覆盖值）；
    提示词与工具开关在代码里，不进快照。
    """

    __tablename__ = "release_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    # 快照内容：{"app_settings": {...}, "llm_nodes": {...}}
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    # 回滚前自动存的快照标记：rollback_of 指向被回滚的那一版。
    rollback_of: Mapped[int | None] = mapped_column(
        ForeignKey("release_snapshots.id"), nullable=True
    )
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_by_name: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class EvalDataset(Base):
    """评测数据集：LangSmith 式容器，一场景一集，一组用例归在一个集下。"""

    __tablename__ = "eval_datasets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    # 用例内容每改一次 revision +1；运行记录带 revision，旧结果能对回当时的题。
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    # 回收站：删除先进站，purge_at 到点由清理逻辑彻底删除；两个都为空 = 正常在用。
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    purge_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class EvalExample(Base):
    """评测样例：一条用例的输入与期望；改一次就留一版版本号。"""

    __tablename__ = "eval_examples"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # 家（一例一集）：LangSmith 一场景一集，用例住一个数据集；横切考题用 tags。
    dataset_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[str] = mapped_column(String(20), default="")
    risk: Mapped[str] = mapped_column(String(20), default="")
    source: Mapped[str] = mapped_column(String(40), default="")
    # 来源会话：回溯到 Observe 里那条线上会话，便于核对用例是怎么来的。
    source_session_id: Mapped[str] = mapped_column(String(100), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    creator: Mapped[str] = mapped_column(String(60), default="")
    # 展示用的创建日期字符串（如 2026-10-21），与 created_at 时间戳不是一回事。
    created_label: Mapped[str] = mapped_column(String(40), default="")
    version: Mapped[str] = mapped_column(String(20), default="v1.0")
    prev_version: Mapped[str] = mapped_column(String(120), default="")
    input_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_output: Mapped[dict] = mapped_column(JSON, default=dict)
    # 参考示例（few-shot）：[{input, output, verdict, reason}]，人工纠错自动攒，运行时进裁判提示词。
    few_shot: Mapped[list] = mapped_column(JSON, default=list)


class EvalExampleVersion(Base):
    """用例的历史版本快照：每次保存留一版，能看差异也能回滚。"""

    __tablename__ = "eval_example_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    example_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(20), default="v1.0")
    note: Mapped[str] = mapped_column(String(200), default="")
    # 该版本的完整内容快照（与 eval_examples 同结构）。
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class EvalRubric(Base):
    """评分项（rubric）：每项一个 feedback key，可选若干选项；选项可随时增删。"""

    __tablename__ = "eval_rubrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name_zh: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    options: Mapped[list] = mapped_column(JSON, default=list)
    required: Mapped[bool] = mapped_column(Boolean, default=True)
    order: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SessionAnnotation(Base):
    """人工对一次线上会话的标注：各评分项的选择 + 批注 + 应该怎么答。"""

    __tablename__ = "session_annotations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    scores: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(Text, default="")
    reference: Mapped[str] = mapped_column(Text, default="")
    annotator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    annotator_name: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class EvalCaseRun(Base):
    """单条评测用例的真实运行记录：只存结果，不依赖执行用的临时会话。"""

    __tablename__ = "eval_case_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[str] = mapped_column(String(64), index=True)
    case_name: Mapped[str] = mapped_column(String(200), default="")
    ran_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    verdict: Mapped[str] = mapped_column(String(20), default="")
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    deductions: Mapped[list] = mapped_column(JSON, default=list)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tools_used: Mapped[list] = mapped_column(JSON, default=list)
    nodes: Mapped[list] = mapped_column(JSON, default=list)
    reply: Mapped[str] = mapped_column(Text, default="")
    route: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mode: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # --- v1 运行模型：一次测试 = 用例 × 配置 × N 轮；逐轮数据在 eval_run_repetitions ---
    repetitions: Mapped[int] = mapped_column(Integer, default=1)
    evaluator_snapshots: Mapped[list] = mapped_column(JSON, default=list)
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    dataset_revision: Mapped[int] = mapped_column(Integer, default=0)
    # running | done | failed；stage: agent | rules | judges | aggregate | done
    status: Mapped[str] = mapped_column(String(20), default="done")
    stage: Mapped[str] = mapped_column(String(20), default="done")
    criteria_version: Mapped[str] = mapped_column(String(20), default="")
    experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 轮询进度：{round, evaluators_done, evaluators_total, phase}
    progress: Mapped[dict] = mapped_column(JSON, default=dict)


class EvalExperiment(Base):
    """批跑实验（LangSmith experiment）：一份配置 × 一个数据集全量跑一遍。

    批跑起名 = 版本名；成员运行挂在 eval_case_runs.experiment_id 上。
    """

    __tablename__ = "eval_experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 版本名（如「退款提示词 v2」），人起的，必填。
    name: Mapped[str] = mapped_column(String(120))
    dataset_id: Mapped[str] = mapped_column(String(64), index=True)
    repetitions: Mapped[int] = mapped_column(Integer, default=1)
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    baseline_experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # running | done | failed；进度 {done_cases, total, current_case}
    status: Mapped[str] = mapped_column(String(20), default="running")
    progress: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LLMRunConfigSnapshot(Base):
    """运行配置快照：一次存 4 个节点的全部变量（模型参数 + 提示词版本）。

    快照是整份的——改了一个节点就整份重存，不按节点拆版本。
    """

    __tablename__ = "llm_run_config_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    # {node_id: {"model", "temperature", "max_tokens", "timeout_s", "prompt_version"}}
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EvalEvaluator(Base):
    """评估器：一组判据 + 一个裁判（模型裁判或内置规则），落库可复用。"""

    __tablename__ = "eval_evaluators"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # llm_judge | code
    type: Mapped[str] = mapped_column(String(20), default="llm_judge")
    # 聚合轴：一个评估器一个反馈键，统计按它分组。
    feedback_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    # 可选展示标签，不落到判据上。
    dimension: Mapped[str] = mapped_column(String(40), default="")
    rubric: Mapped[str] = mapped_column(Text, default="")
    # [{text, level: assert|metric, critical: bool, class, note}]
    criteria: Mapped[list] = mapped_column(JSON, default=list)
    judge_model: Mapped[str] = mapped_column(String(100), default="")
    judge_temperature: Mapped[float] = mapped_column(Float, default=0.0)
    judge_max_tokens: Mapped[int] = mapped_column(Integer, default=2500)
    few_shot: Mapped[list] = mapped_column(JSON, default=list)
    # code 类型的规则键：11 条内置规则之一。
    code_key: Mapped[str] = mapped_column(String(60), default="")
    # 挂载数据集多对多：跑某数据集的用例时默认带上挂载的评估器（LangSmith 绑定语义）。
    dataset_ids: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    creator: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class EvalRunRepetition(Base):
    """一轮真实执行：执行结果 + 判分输入快照 + 该轮合成结论。"""

    __tablename__ = "eval_run_repetitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    repetition: Mapped[int] = mapped_column(Integer, default=1)
    session_id: Mapped[str] = mapped_column(String(100), default="")
    reply: Mapped[str] = mapped_column(Text, default="")
    route: Mapped[str | None] = mapped_column(String(40), nullable=True)
    mode: Mapped[str | None] = mapped_column(String(40), nullable=True)
    nodes: Mapped[list] = mapped_column(JSON, default=list)
    # [{tool, args, act_count}]，顺序即调用顺序。
    tool_events: Mapped[list] = mapped_column(JSON, default=list)
    model_calls: Mapped[list] = mapped_column(JSON, default=list)
    # 重判依据：含用例期望快照 + 回复 + 工具事件 + 节点轨迹。
    judge_input: Mapped[dict] = mapped_column(JSON, default=dict)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    agent_ms: Mapped[int] = mapped_column(Integer, default=0)
    judge_ms: Mapped[int] = mapped_column(Integer, default=0)
    rules_ms: Mapped[int] = mapped_column(Integer, default=0)
    judges_ms: Mapped[int] = mapped_column(Integer, default=0)
    # 通过 | 不通过 | 不确定 | 错误
    verdict: Mapped[str] = mapped_column(String(20), default="")
    critical_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    # 该轮全部评估器的逐条判据（最新批次）。
    checks: Mapped[list] = mapped_column(JSON, default=list)
    criteria_version: Mapped[str] = mapped_column(String(20), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    latest_feedback_batch: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class EvalFeedback(Base):
    """一条反馈：一次轮次 × 一个评估器；重判新增批次，不覆盖历史。"""

    __tablename__ = "eval_feedbacks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repetition_id: Mapped[int] = mapped_column(Integer, index=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    feedback_key: Mapped[str] = mapped_column(String(80), index=True)
    evaluator_id: Mapped[str] = mapped_column(String(64), default="")
    dimension: Mapped[str] = mapped_column(String(40), default="")
    # 通过 | 不通过 | 不确定 | 错误
    value: Mapped[str] = mapped_column(String(20), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    checks: Mapped[list] = mapped_column(JSON, default=list)
    critical_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    # evaluator | human
    source: Mapped[str] = mapped_column(String(20), default="evaluator")
    reviewer: Mapped[str] = mapped_column(String(60), default="")
    criteria_version: Mapped[str] = mapped_column(String(20), default="")
    batch: Mapped[int] = mapped_column(Integer, default=1)
    rescore_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class LLMNodePrompt(Base):
    """按节点的提示词版本：agent 按当前版本读取，旧版本留档可切回。"""

    __tablename__ = "llm_node_prompts"
    __table_args__ = (UniqueConstraint("node_id", "version", name="uq_llm_node_prompt"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(String(40), index=True)
    version: Mapped[str] = mapped_column(String(50))
    body: Mapped[str] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SessionReview(Base):
    """评审队列：一条会话至多一条记录；状态 pending / done / dismissed。"""

    __tablename__ = "session_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # 入队来源：signal（信号命中）/ manual（手动）/ sample（抽样兜底）。
    source: Mapped[str] = mapped_column(String(20), default="signal")
    # 入队时命中的信号快照（JSON 数组），误报统计按它归因。
    signal_keys: Mapped[list] = mapped_column(JSON, default=list)
    # 忽略原因：false_positive / invalid_session / duplicate / other。
    dismiss_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    dismiss_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_by: Mapped[str | None] = mapped_column(String(60), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SignalRule(Base):
    """观察信号规则：key 唯一，参数 JSON（threshold / keywords / ratio）。"""

    __tablename__ = "signal_rules"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    name_zh: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    updated_by: Mapped[str] = mapped_column(String(60), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
