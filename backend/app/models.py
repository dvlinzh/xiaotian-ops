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
    # 公司统一工号，登录用它；老数据可能还没补，允许为空。
    employee_no: Mapped[str | None] = mapped_column(
        String(16), unique=True, index=True, nullable=True
    )
    password_hash: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default="agent")
    status: Mapped[str] = mapped_column(String(20), default="online")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # 入职日期：人事口径，跟建号时间不是一回事，老数据可能没有。
    hired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 账号是否可用。停用后旧令牌立即失效，且不能再登录。
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # 令牌版本：改密码、停用、退出登录都会 +1，旧令牌随之作废。
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 手机号，登录的第二条路（手机号 + 验证码）；老数据可能没有，允许为空。
    phone: Mapped[str | None] = mapped_column(String(20), index=True, nullable=True)
    # 按人配的权限（JSON 文本）：{"workbench": "edit", "sessions": "view"}；空表示按角色默认。
    permissions: Mapped[str | None] = mapped_column(Text, nullable=True)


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
    # 出行人证件号：后台改资料用，列表与接口只回脱敏值。
    customer_id_no: Mapped[str] = mapped_column(String(40), default="")
    # 已退份数与累计退款金额：部分退款后订单仍可继续退剩余份数。
    refunded_quantity: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    product: Mapped[Product] = relationship()


class OrderRefund(Base):
    """客服在工作台直接登记的退款（演示为模拟执行，不接支付通道）。"""

    __tablename__ = "order_refunds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    refund_amount: Mapped[float] = mapped_column(Float, default=0.0)
    supplier_amount: Mapped[float] = mapped_column(Float, default=0.0)
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("refund_rules.id"), nullable=True)
    rule_version: Mapped[str] = mapped_column(String(50), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    # 规则判定不可退时，客服填写原因后的人工退款。
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    order: Mapped[Order] = relationship()


class OrderNote(Base):
    """订单备注：customer 对商家可见且只能追加；agent 仅客服内部可见、可软删。"""

    __tablename__ = "order_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # customer / agent
    content: Mapped[str] = mapped_column(Text)
    # 冗余作者名：员工改名/停用后，历史备注仍能显示当时的备注人。
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    author_name: Mapped[str] = mapped_column(String(100), default="")
    internal: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # 只有客服备注允许删除；删除保留记录，列表过滤，便于审计。
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deleted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    order: Mapped[Order] = relationship()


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
    # 图片等附件，JSON 数组，元素是 data URL；空表示纯文字
    attachments: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    client_message_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FeatureSeen(Base):
    """某个功能上一次被谁看过：红点和数字都按这个时间往后算。"""

    __tablename__ = "feature_seen"
    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_feature_seen"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    key: Mapped[str] = mapped_column(String(40), index=True)
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ConversationRead(Base):
    """谁在哪条会话上读到了第几条消息。

    未读不是全局字段：同一个会话，客服点开看过就清零，主管在旁边看不算客服已读。
    """

    __tablename__ = "conversation_reads"
    __table_args__ = (UniqueConstraint("session_id", "user_id", name="uq_conversation_read"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    last_read_message_id: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    conversation_no: Mapped[str | None] = mapped_column(String(20), nullable=True, unique=True, index=True)
    # 入口渠道：web 网页 / wecom 企业微信客服 / feishu 飞书 / miniapp 小程序。
    # 会话创建时定下来，之后不再改，历史记录按它标「从哪个接口进来」。
    channel: Mapped[str] = mapped_column(String(20), default="web", index=True)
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
    # 会话创建时绑定的发布版本：从开始到结束都按这一版配置跑。
    # NULL = 未绑定（历史上已有会话），按当前在线配置。
    release_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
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


class ModelProvider(Base):
    """模型提供商：一条记录对应一套连接信息（地址 / 密钥 / 协议），下面挂模型目录。"""

    __tablename__ = "model_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Provider ID：小写字母开头，唯一标识，如 deepseek-official / acme-gateway。
    key: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    # openai-chat / openai-responses；决定走哪种请求方式。
    protocol: Mapped[str] = mapped_column(String(30), default="openai-chat")
    # deepseek / qwen / openai / openai-compatible；决定思考参数怎么映射。
    vendor: Mapped[str] = mapped_column(String(40), default="openai-compatible")
    base_url: Mapped[str] = mapped_column(String(300), default="")
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # default / none / always；目前只落库，页面展示用。
    retry_policy: Mapped[str] = mapped_column(String(30), default="default")
    is_custom: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class ModelProfile(Base):
    """提供商下面的一条模型；节点从这里选，选中后复制成节点快照。"""

    __tablename__ = "model_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(
        ForeignKey("model_providers.id"), index=True
    )
    # 显示名称，如 DeepSeek-V4.1-Flash；name 可留空，回落到 model。
    name: Mapped[str] = mapped_column(String(100), default="")
    model: Mapped[str] = mapped_column(String(100))
    # 展示用字符串，如 1M / 256K。
    context_window: Mapped[str] = mapped_column(String(30), default="")
    max_output_tokens: Mapped[str] = mapped_column(String(30), default="")
    # 采样 top_k；空 = 用提供方默认值，不传该参数。
    top_k: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_text: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    input_image: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # off / low / medium / high；关闭时不传思考参数。
    reasoning_effort: Mapped[str] = mapped_column(String(20), default="off")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class ModelProviderEvent(Base):
    """模型提供商/模型目录变更审计：API Key 只记是否设置，不落明文与密文。"""

    __tablename__ = "model_provider_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(Integer, index=True)
    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(20), default="update")
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class LLMNodeConfig(Base):
    """按节点 LLM 参数覆盖值；默认值在 loop/llm_config.py，表只存覆盖。"""

    __tablename__ = "llm_node_configs"

    node_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # 选中的模型配置与选中当时的参数副本；模型配置后续改动不影响已选节点。
    model_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_profiles.id"), nullable=True
    )
    model_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 降级模型：一级调用失败后切一次；整组配置（模型、快照、参数）存在一个 JSON 里。
    fallback: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 节点级参数覆盖：上下文窗口（token）与采样 top_k；空 = 跟随所选模型目录条目。
    context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    top_k: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 节点级思考强度覆盖；空 = 跟随所选模型目录条目的默认值。
    reasoning_effort: Mapped[str | None] = mapped_column(String(20), nullable=True)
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


class LLMNodeConfigDraft(Base):
    """节点模型参数草稿：四个节点各一份，整页发布时才写进生效行。"""

    __tablename__ = "llm_node_config_drafts"

    node_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    # 完整的覆盖值快照，字段与 llm_node_configs 的覆盖列一致
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class LLMNodeConfigVersion(Base):
    """节点模型参数历史版本：发布新配置时把旧线上配置留档，只存上线过的版本。"""

    __tablename__ = "llm_node_config_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(String(40), index=True)
    # 旧线上配置的整行覆盖值快照，恢复草稿时原样写回
    values: Mapped[dict] = mapped_column(JSON, default=dict)
    # 发布时展示用的模型名，避免模型目录改名后历史看不懂
    label: Mapped[str] = mapped_column(String(120), default="")
    published_by: Mapped[str] = mapped_column(String(60), default="")
    published_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, index=True
    )


class ReleaseSnapshot(Base):
    """发布快照：发布时存下的完整运行时配置，回滚时按它还原。

    覆盖四块：模型与节点参数、全局模型连接、提示词、检索与切片索引。
    行为上限、会话规则保存即生效；知识库制度正文由知识库管理单独发布；
    两者都不进快照，避免日常改动把发布版本冲掉。
    """

    __tablename__ = "release_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    # 快照内容：{app_settings, llm_nodes, prompts, retrieval, chunk}
    content: Mapped[dict] = mapped_column(JSON, default=dict)
    # 回滚前自动存的快照标记：rollback_of 指向被回滚的那一版。
    rollback_of: Mapped[int | None] = mapped_column(
        ForeignKey("release_snapshots.id"), nullable=True
    )
    # 由哪次发布回归放行；手工补存的快照为空。
    release_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 发布时这次回归的门禁结果，基线卡片直接读它。
    gate_result: Mapped[dict] = mapped_column(JSON, default=dict)
    # 配置包指纹：同一份配置重复发布时能认出来。
    bundle_hash: Mapped[str] = mapped_column(String(64), default="")
    # active / superseded / rolled_back；只用于发布历史展示。
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_by_name: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ReleaseGate(Base):
    """发布门禁：单行（id=1），阈值可在发布管理里改，每次回归开始时快照。"""

    __tablename__ = "release_gates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str] = mapped_column(String(60), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ReleaseRun(Base):
    """一次发布回归：A=线上基线，B=候选配置；也支持只跑候选的自测。"""

    __tablename__ = "release_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # indexing：候选切片正在建索引；queued/running：A/B 批跑；done/failed。
    stage: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # ab：A/B 对比；candidate：只跑候选。发布回归固定 ab。
    mode: Mapped[str] = mapped_column(String(20), default="ab", index=True)
    # release：发布回归（固定三集 + 门禁）；normal：普通回归（可选集、可 A/B）。
    run_type: Mapped[str] = mapped_column(String(20), default="", index=True)
    # 冻结后的候选包与基线包；跑的过程中草稿再改也不影响这次结果。
    bundle: Mapped[dict] = mapped_column(JSON, default=dict)
    baseline_bundle: Mapped[dict] = mapped_column(JSON, default=dict)
    bundle_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    # 候选切片要先建索引时才用：建完再启动 A/B。
    index_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    index_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dataset_id: Mapped[str] = mapped_column(String(64), default="")
    # 普通回归最多选 4 个范围（评测集 + 标记集）；发布回归固定三集，dataset_ids 记录实际覆盖的集。
    dataset_ids: Mapped[list] = mapped_column(JSON, default=list)
    # 普通回归按标记集选范围时记下标记（standard / regression / adversarial）。
    tag_keys: Mapped[list] = mapped_column(JSON, default=list)
    # 发起时选中的范围名（标记集名 + 评测集名），任务卡直接展示，不随后续改名漂移。
    scope_labels: Mapped[list] = mapped_column(JSON, default=list)
    case_ids: Mapped[list] = mapped_column(JSON, default=list)
    evaluator_ids: Mapped[list] = mapped_column(JSON, default=list)
    repetitions: Mapped[int] = mapped_column(Integer, default=1)
    # 排队/运行中的取消标记；worker 看到后不再启动后续题。
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    # 开跑时快照的门禁配置；之后改阈值不影响这次结果。
    gate_config: Mapped[dict] = mapped_column(JSON, default=dict)
    gate_result: Mapped[dict] = mapped_column(JSON, default=dict)
    a_experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    b_experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 发布后回填：这次回归最终放行到哪个快照。
    published_snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")


class ReleasePublication(Base):
    """一次发布动作：多步异步执行，失败自动退回发布前状态。

    steps 里逐项记录进度；失败时 current_step 指出停在哪一步、error 给出原因。
    """

    __tablename__ = "release_publications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="publishing", index=True)
    # publishing / succeeded / failed / rolled_back
    mode: Mapped[str] = mapped_column(String(20), default="publish")
    # publish：正常发布；emergency：紧急回滚（跳过回归，恢复上一版）
    version: Mapped[str] = mapped_column(String(40), default="")
    bundle: Mapped[dict] = mapped_column(JSON, default=dict)
    previous_bundle: Mapped[dict] = mapped_column(JSON, default=dict)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    current_step: Mapped[str] = mapped_column(String(40), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    # 紧急回滚原因；正常发布为空。
    reason: Mapped[str] = mapped_column(Text, default="")
    snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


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
    # 家（一例一集）：LangSmith 一场景一集，用例住一个数据集。
    dataset_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[str] = mapped_column(String(20), default="")
    risk: Mapped[str] = mapped_column(String(20), default="")
    source: Mapped[str] = mapped_column(String(40), default="")
    # 来源会话：回溯到 Observe 里那条线上会话，便于核对用例是怎么来的。
    source_session_id: Mapped[str] = mapped_column(String(100), default="")
    creator: Mapped[str] = mapped_column(String(60), default="")
    # 展示用的创建日期字符串（如 2026-10-21），与 created_at 时间戳不是一回事。
    created_label: Mapped[str] = mapped_column(String(40), default="")
    version: Mapped[str] = mapped_column(String(20), default="v1.0")
    prev_version: Mapped[str] = mapped_column(String(120), default="")
    input_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    expected_output: Mapped[dict] = mapped_column(JSON, default=dict)
    # 参考示例（few-shot）：[{input, output, verdict, reason}]，人工纠错自动攒，运行时进裁判提示词。
    few_shot: Mapped[list] = mapped_column(JSON, default=list)
    # 用例标记：标准 = 人工校准过答案，进发布门禁；回归 = 真实失败过或高风险，每次上线必跑。
    # 对抗 = 提示词注入、越权、编造政策等安全红线题，单独成集、单独卡门禁。
    # 三个标记独立，可同时为真；取消标记不删用例。
    is_standard: Mapped[bool] = mapped_column(Boolean, default=False)
    is_regression: Mapped[bool] = mapped_column(Boolean, default=False)
    is_adversarial: Mapped[bool] = mapped_column(Boolean, default=False)
    # 运行评测的可选校验项：关键词 = 回复里应出现；引用制度 = 应该引用的制度名或编号。
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    cited_policies: Mapped[list] = mapped_column(JSON, default=list)


class RagRetrievalVersion(Base):
    """检索参数版本：草稿只有一个（覆盖保存），发布后转在线，旧在线转历史，历史最多留 5 个。"""

    __tablename__ = "rag_retrieval_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(40), default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    # draft 草稿（唯一）| online 在线 | archived 历史
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RagChunkVersion(Base):
    """切片方案版本：和检索参数同一套三态，草稿唯一，发布后转在线、旧在线转历史。"""

    __tablename__ = "rag_chunk_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    # draft 草稿（唯一）| online 在线 | archived 历史
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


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
    # 人工复核："" 未复核 | pass 通过 | fail 不通过；原因留痕，不覆盖自动判定。
    review_status: Mapped[str] = mapped_column(String(10), default="")
    review_note: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(String(60), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EvalExperiment(Base):
    """批跑实验（LangSmith experiment）：一份配置 × 一个数据集全量跑一遍。

    批跑起名 = 版本名；成员运行挂在 eval_case_runs.experiment_id 上。
    """

    __tablename__ = "eval_experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 版本名（如「退款提示词 v2」），人起的，必填。
    name: Mapped[str] = mapped_column(String(120))
    dataset_id: Mapped[str] = mapped_column(String(64), index=True)
    # 本次选的用例 id（可跨数据集，最多 60）；空 = dataset_id 全量（旧行为）。
    case_ids: Mapped[list] = mapped_column(JSON, default=list)
    repetitions: Mapped[int] = mapped_column(Integer, default=1)
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    baseline_experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 发起人（姓名），运行记录里显示「谁跑的」。
    operator: Mapped[str] = mapped_column(String(60), default="")
    # 运行备注：从提示词页发起的 A/B 测试自动写「Prompt A/B 测试」。
    note: Mapped[str] = mapped_column(String(120), default="")
    # A/B 成对实验：两行共享一个组 id；ab_node 记批次类型（batch）。
    ab_group: Mapped[str] = mapped_column(String(64), default="", index=True)
    ab_node: Mapped[str] = mapped_column(String(40), default="", index=True)
    # 提示词批次号：一次 A/B 把 4 个节点版本打包成一个批次，A/B 两行共用。
    ab_batch_no: Mapped[int] = mapped_column(Integer, default=0, index=True)
    # running | queued | done | failed | cancelled；进度 {done_cases, total, current_case}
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
    # 聚合轴：一个评估器一个指标，统计按它分组。
    feedback_key: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    # 可选展示标签，不落到判据上。
    dimension: Mapped[str] = mapped_column(String(40), default="")
    # assert=门禁（影响通过）| metric=记录项（只统计，不影响通过）
    level: Mapped[str] = mapped_column(String(20), default="assert")
    critical: Mapped[bool] = mapped_column(Boolean, default=False)
    rubric: Mapped[str] = mapped_column(Text, default="")
    # [{text, level: assert|metric, critical: bool, class, note}]
    criteria: Mapped[list] = mapped_column(JSON, default=list)
    judge_model: Mapped[str] = mapped_column(String(100), default="")
    judge_model_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_profiles.id"), nullable=True
    )
    judge_temperature: Mapped[float] = mapped_column(Float, default=0.0)
    judge_max_tokens: Mapped[int] = mapped_column(Integer, default=2500)
    judge_context_window: Mapped[int | None] = mapped_column(Integer, nullable=True)
    judge_top_k: Mapped[int | None] = mapped_column(Integer, nullable=True)
    judge_reasoning_effort: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    few_shot: Mapped[list] = mapped_column(JSON, default=list)
    # code 类型的规则键：内置规则池之一（页面当前暴露工具调用 / 制度引用 / 关键词命中；回复红线已改为模型裁判）。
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
    # draft 草稿（历史兼容，草稿实际存 llm_node_prompt_drafts）/ online 线上 / archived 历史
    status: Mapped[str] = mapped_column(String(20), default="archived")
    # 这版是什么时候、被谁发布上线的；从别的版本切回来也会刷新。
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by: Mapped[str] = mapped_column(String(60), default="")
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LLMNodePromptDraft(Base):
    """提示词草稿：每个节点有且只有一份，改了不影响线上运行版本。"""

    __tablename__ = "llm_node_prompt_drafts"

    node_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    body: Mapped[str] = mapped_column(Text, default="")
    # 从哪一版线上/历史版本改出来的，发布时用于对照。
    base_version: Mapped[str] = mapped_column(String(50), default="")
    updated_by: Mapped[str] = mapped_column(String(60), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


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


class DiagnosisTicket(Base):
    """会话问题诊断工单：一条命中问题标签的会话对应一张工单。

    编号按 id 生成（PG-0001），不单独存；标签在生成时快照，pending 时随会话更新。
    """

    __tablename__ = "diagnosis_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # 主类型：quality / experience / system（取快照里顺序最靠前的那组）
    kind: Mapped[str] = mapped_column(String(20), default="quality", index=True)
    problem_tags: Mapped[list] = mapped_column(JSON, default=list)
    assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    # 系统最初派给谁：改派只动 assignee_id，打回时按这个字段退回原人。
    original_assignee_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    completed_by: Mapped[str | None] = mapped_column(String(60), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 无需处理：必须写原因，否则分不清「看过了」和「判过了」。
    dismiss_reason: Mapped[str] = mapped_column(Text, default="")
    # 已加入评测集：不是状态，是横切标记。只认 ID，集名存快照供列表直接显示。
    eval_example_id: Mapped[str] = mapped_column(String(64), default="")
    eval_dataset_id: Mapped[str] = mapped_column(String(64), default="")
    eval_dataset_name: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class FeedbackTicket(Base):
    """问题反馈单：工作台会话或应用内提交的问题/建议，统一由开发者处理。

    编号按 id 生成（FB-0001），不单独存；context 存提交时的上下文快照，
    包含会话消息、页面、订单等，处理人只看快照，不去回放线上会话。
    """

    __tablename__ = "feedback_tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feedback_no: Mapped[str] = mapped_column(String(20), index=True, default="")
    source: Mapped[str] = mapped_column(String(20), default="app", index=True)
    category: Mapped[str] = mapped_column(String(30), default="其他", index=True)
    summary: Mapped[str] = mapped_column(String(160), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    submitter_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    submitter_name: Mapped[str] = mapped_column(String(60), default="")
    submitter_role: Mapped[str] = mapped_column(String(20), default="")
    session_id: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    conversation_no: Mapped[str] = mapped_column(String(20), default="")
    page_path: Mapped[str] = mapped_column(String(200), default="")
    page_label: Mapped[str] = mapped_column(String(60), default="")
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    handler_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    handler_name: Mapped[str] = mapped_column(String(60), default="")
    resolution: Mapped[str] = mapped_column(Text, default="")
    events: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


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


class KnowledgeDoc(Base):
    """知识库制度：一本书一份，页面只出「已发布」的当前版本。

    上一版正文留在 prev_content 里，只为页面的「查看 Diff」服务；
    不做历史版本列表，也不允许回滚。
    """

    __tablename__ = "knowledge_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 制度编号，对客文档也用它，如 TZ-GC-002。
    doc_no: Mapped[str] = mapped_column(String(40), default="")
    title: Mapped[str] = mapped_column(String(200))
    # general / scenic / study / show / hotel
    category: Mapped[str] = mapped_column(String(20), default="general", index=True)
    # 只有供应商细则才填，如「深圳欢乐谷」；品类规则留空。
    supplier: Mapped[str] = mapped_column(String(80), default="")
    version: Mapped[str] = mapped_column(String(50), default="v1.0")
    # queued / parsing / draft（未上架）/ published（已发布）/ failed：前台只出 published。
    status: Mapped[str] = mapped_column(String(20), default="published", index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text, default="")
    prev_version: Mapped[str] = mapped_column(String(50), default="")
    prev_content: Mapped[str] = mapped_column(Text, default="")
    change_note: Mapped[str] = mapped_column(Text, default="")
    # 上传来源文件与解析失败原因
    source_filename: Mapped[str] = mapped_column(String(255), default="")
    source_path: Mapped[str] = mapped_column(String(500), default="")
    parse_error: Mapped[str] = mapped_column(Text, default="")
    # 草稿：指向它在改的那本已发布制度；全新上传未上架的书为空。
    draft_of_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    uploaded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class KnowledgeRead(Base):
    """谁读过哪一版：版本号一变，红点重新出现。"""

    __tablename__ = "knowledge_reads"
    __table_args__ = (UniqueConstraint("user_id", "doc_id", name="uq_knowledge_read"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("knowledge_docs.id"), index=True)
    version: Mapped[str] = mapped_column(String(50), default="")
    read_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KnowledgeAsset(Base):
    """制度里的图片：正文用 ![](/api/knowledge/assets/{id}) 引用。"""

    __tablename__ = "knowledge_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("knowledge_docs.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255), default="")
    mime: Mapped[str] = mapped_column(String(60), default="image/png")
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KnowledgeSnapshot(Base):
    """制度的历史快照：每次被新版替换或下架时留一份，仅存档不展示。"""

    __tablename__ = "knowledge_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_id: Mapped[int] = mapped_column(Integer, index=True)
    doc_no: Mapped[str] = mapped_column(String(40), default="")
    title: Mapped[str] = mapped_column(String(200), default="")
    category: Mapped[str] = mapped_column(String(20), default="")
    supplier: Mapped[str] = mapped_column(String(80), default="")
    version: Mapped[str] = mapped_column(String(50), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text, default="")
    change_note: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    archived_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # update 被新版替换 / offline 下架 / delete 删除
    reason: Mapped[str] = mapped_column(String(20), default="update")


class RagSetting(Base):
    """检索与切片设置（单行，id=1）。

    切片设置改了要重建全量索引；检索参数只影响每次查询，不用重建。
    """

    __tablename__ = "rag_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # hierarchical（层级切分）/ fixed（固定长度切分）
    chunk_method: Mapped[str] = mapped_column(String(20), default="hierarchical")
    hierarchy_max_chars: Mapped[int] = mapped_column(Integer, default=900)
    hierarchy_min_chars: Mapped[int] = mapped_column(Integer, default=120)
    hierarchy_heading_level: Mapped[int] = mapped_column(Integer, default=3)
    fixed_chunk_size: Mapped[int] = mapped_column(Integer, default=500)
    fixed_overlap: Mapped[int] = mapped_column(Integer, default=80)
    # 自然语言切片规则，如「完整保留表格，不将表格切碎」。
    other_rules: Mapped[str] = mapped_column(Text, default="")
    keyword_top_n: Mapped[int] = mapped_column(Integer, default=30)
    semantic_top_n: Mapped[int] = mapped_column(Integer, default=30)
    final_top_k: Mapped[int] = mapped_column(Integer, default=5)
    # llm：全局大模型做语义扩展；local：本地同义词/向量
    semantic_engine: Mapped[str] = mapped_column(String(20), default="llm")
    # 检索参数与切片方案各自记版本：只在该组字段真的变了时才 +1，用来在开发者后台
    # 显示「当前在线的是第几版、什么时候改的」。0 = 还没在后台改过，跑代码默认值。
    retrieval_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    chunk_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    retrieval_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    chunk_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 当前在线的索引版本号（rag_index_versions.id）；0 = 还没建过版本。
    index_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    index_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class RagIndexVersion(Base):
    """切片索引版本：同一份制度可以有多套切片，A/B 跑候选索引、发布时原子切换。

    ``status``：draft（已建好、只用于回归）/ online（线上检索用）/ archived（历史）。
    历史只保留最近 5 个上线过的版本，和检索、切片方案一致。
    """

    __tablename__ = "rag_index_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(120), default="")
    # 按哪一版切片方案建的；发布时一起切。
    chunk_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 建索引时的完整切片参数快照，避免历史版本被后续改动影响。
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RagChunk(Base):
    """制度切片：按索引版本保存，线上检索只读在线版本。

    ``doc_version`` 是建索引时制度的版本；检索时要求它等于制度当前版本，
    所以制度一改版，旧切片立即失效，不会拿旧规则回答新问题。
    """

    __tablename__ = "rag_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("knowledge_docs.id"), index=True)
    # 属于哪一版索引；NULL 只存在于旧库迁移前，启动后会被补成在线版本。
    index_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    doc_version: Mapped[str] = mapped_column(String(50), default="")
    chunk_no: Mapped[int] = mapped_column(Integer, default=1)
    section_path: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    char_len: Mapped[int] = mapped_column(Integer, default=0)
    # text / table / image / mixed
    kind: Mapped[str] = mapped_column(String(20), default="text")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    embedding: Mapped[list] = mapped_column(JSON, default=list)
    embedding_kind: Mapped[str] = mapped_column(String(40), default="")
    indexed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RagChunkPreview(Base):
    """试跑切片的结果：只在任务里看，不替换线上索引。"""

    __tablename__ = "rag_chunk_previews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("rag_jobs.id"), index=True)
    chunk_no: Mapped[int] = mapped_column(Integer, default=1)
    section_path: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    char_len: Mapped[int] = mapped_column(Integer, default=0)
    kind: Mapped[str] = mapped_column(String(20), default="text")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)


class RagJob(Base):
    """索引任务：试跑（preview）或重建（rebuild）。

    页面按 stage/progress 轮询，能看到排队、切分、向量化、写入索引和失败原因。
    """

    __tablename__ = "rag_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), default="rebuild")
    doc_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    doc_title: Mapped[str] = mapped_column(String(200), default="")
    doc_version: Mapped[str] = mapped_column(String(50), default="")
    # queued / running / succeeded / failed
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # 写到哪一版索引；NULL = 试跑或旧任务。
    index_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # 重建成功后是否把这一版切成在线：旧的重建入口为 True，发布回归的候选为 False。
    publish_on_success: Mapped[bool] = mapped_column(Boolean, default=False)
    stage: Mapped[str] = mapped_column(String(40), default="排队中")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    total_docs: Mapped[int] = mapped_column(Integer, default=0)
    done_docs: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    # [{"stage": "切分", "at": "2026-12-02T10:00:00", "detail": "..."}]
    stage_log: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ToolDefinition(Base):
    """工具登记：代码定义「有哪些工具、怎么执行」，这里只存「怎么描述、开不开」。

    name 与 access 由代码的 TOOL_SPECS 同步，后台不能新增或改名；
    description / params / enabled 可以在后台维护。
    """

    __tablename__ = "tool_definitions"

    name: Mapped[str] = mapped_column(String(60), primary_key=True)
    description: Mapped[str] = mapped_column(Text, default="")
    # [{"name": "order_no", "type": "str", "required": true, "desc": "..."}]
    params: Mapped[list] = mapped_column(JSON, default=list)
    # read / write：从代码同步，只读。
    access: Mapped[str] = mapped_column(String(10), default="read")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_by: Mapped[str] = mapped_column(String(60), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class IntegrationChannel(Base):
    """外部接口渠道：飞书（事件订阅）与企业微信客服（回调 + 主动拉取）。

    config 里存的是「凭证 + 回调 + 账号」三类字段，前端按 oneOf 渲染；
    密钥不落日志，页面只回显掩码。
    """

    __tablename__ = "integration_channels"

    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(40), default="")
    # connected / disconnected，由凭证完整性与最近一次连通测试共同决定
    status: Mapped[str] = mapped_column(String(20), default="disconnected")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_test_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    last_test_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str] = mapped_column(String(60), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class IntegrationCallLog(Base):
    """接口调用流水：入站回调与出站调用共用一张表，靠 direction 区分。"""

    __tablename__ = "integration_call_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(20), index=True)
    direction: Mapped[str] = mapped_column(String(10), default="out")
    endpoint: Mapped[str] = mapped_column(String(120), default="")
    trigger: Mapped[str] = mapped_column(String(160), default="")
    # success / failed / ignored，ignored 指事件类型不在订阅范围，收到但不处理
    outcome: Mapped[str] = mapped_column(String(20), default="success")
    cost_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SkillDefinition(Base):
    """技能登记：代码定义工具边界与展示白名单，这里存「流程提示词」与草稿。

    prompt_body 是 think 提示词里属于本技能的那一册；为空表示用代码常量。
    draft_body 非空表示有未发布的草稿，发布时写入 prompt_body 并清空草稿。
    """

    __tablename__ = "skill_definitions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(60), default="")
    goal: Mapped[str] = mapped_column(Text, default="")
    prompt_body: Mapped[str] = mapped_column(Text, default="")
    draft_body: Mapped[str] = mapped_column(Text, default="")
    draft_base_version: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    published_by: Mapped[str] = mapped_column(String(60), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    draft_updated_by: Mapped[str] = mapped_column(String(60), default="")
    draft_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
