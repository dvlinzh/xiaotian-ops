from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: str
    status: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=4000)


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    ticket_id: int | None = None
    ticket_ids: list[int] = Field(default_factory=list)
    ticket_status: str | None = None
    intent: str | None = None
    mode: str | None = None
    blocked: bool = False
    route: str | None = None
    reply_mode: str | None = None
    handoff: bool = False
    handling_mode: str | None = None
    message_id: int | None = None
    reply_message_id: int | None = None
    task_id: int | None = None
    active_task_id: int | None = None
    primary_task_id: int | None = None
    priority_hint: list[dict] | None = None
    scenario: str | None = None
    confidence: float | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    actor_id: int | None = None
    created_at: datetime


class ChatPollOut(BaseModel):
    messages: list[MessageOut]
    handling_mode: str
    reply: str | None = None


class ConversationOwnerOut(BaseModel):
    id: int
    name: str


class ConversationCustomerOut(BaseModel):
    name: str
    phone_masked: str
    history_count: int = 0


class ConversationOrderOut(BaseModel):
    no: str
    product_name: str
    product_url: str = ""
    travel_date: datetime
    quantity: int = 1
    paid_amount: float
    payment_method: str = ""
    ordered_at: datetime
    status: str = ""


class ConversationKeyFactOut(BaseModel):
    label: str
    value: str
    kind: str = "text"


class ConversationHistoryOut(BaseModel):
    date: str
    topic: str
    outcome: str


class ConversationTicketBriefOut(BaseModel):
    id: int
    ticket_no: str
    status: str
    intent: str
    refundable_amount: float


class ConversationEventOut(BaseModel):
    id: int
    actor_id: int | None = None
    actor_name: str | None = None
    action: str
    before: str | None = None
    after: str | None = None
    note: str | None = None
    created_at: datetime


class ConversationMessageOut(BaseModel):
    id: int
    role: str
    content: str
    actor_id: int | None = None
    actor_name: str | None = None
    client_message_id: str | None = None
    created_at: datetime


class ConversationListItem(BaseModel):
    session_id: str
    conversation_no: str = ""
    handling_mode: str
    bucket: str = "mine"
    owner: ConversationOwnerOut | None = None
    customer_name: str | None = None
    product_name: str | None = None
    order_no: str | None = None
    last_message: str = ""
    last_message_at: datetime | None = None
    waiting_seconds: int = 0
    wait_timeout_seconds: int = 600
    overdue: bool = False
    intent: str = "other"
    unread: int = 0
    closed_at: datetime | None = None
    close_reason: str | None = None
    silent_at: str | None = None
    reopened: bool = False
    reassure_sent: bool = False


class ConversationStepOut(BaseModel):
    key: str
    label: str
    state: str = "done"
    detail: str = ""


class AgentEventOut(BaseModel):
    id: int
    type: str
    task_id: int | None = None
    ticket_id: int | None = None
    before: str = ""
    after: str = ""
    summary: str = ""
    payload: dict = {}
    created_at: datetime


class ConversationDetail(ConversationListItem):
    request_summary: str = ""
    progress_summary: str = ""
    customer: ConversationCustomerOut | None = None
    order: ConversationOrderOut | None = None
    key_facts: list[ConversationKeyFactOut] = []
    tickets: list[ConversationTicketBriefOut] = []
    history: list[ConversationHistoryOut] = []
    events: list[ConversationEventOut] = []
    messages: list[ConversationMessageOut] = []
    steps: list[ConversationStepOut] = []
    agent_events: list[AgentEventOut] = []


class ConversationSummaryOut(BaseModel):
    ai: int
    waiting_human: int
    human: int
    silent: int = 0
    closed: int
    overdue: int
    today_closed: int


class ConversationMessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    client_message_id: str = Field(min_length=1, max_length=100)


class ConversationCloseIn(BaseModel):
    reason: str
    conclusion: str = ""


class ConversationHandbackIn(BaseModel):
    reason: str = ""
    commitments: list[str] = []


class ConversationReassignIn(BaseModel):
    owner_id: int


class AgentOut(BaseModel):
    id: int
    name: str
    status: str
    open_conversations: int = 0



class EvidenceUploadResponse(BaseModel):
    """材料上传结果：建单前 staged=True（按会话暂存），识别结果供顾客确认。"""

    ok: bool = True
    staged: bool = False
    ticket_id: int | None = None
    file_id: str
    file_name: str = ""
    mime: str = ""
    size: int = 0
    evidence_text: str = ""
    material_status: str = "none"
    needs_confirm: bool = False
    retry_required: bool = False
    message: str = ""
    evidence_status: str = "none"
    reply: str = ""


class TicketActionRequest(BaseModel):
    action: str
    note: str = ""
    refund_amount: float | None = None
    close_reason: str | None = None
    rule_confirmed: bool = False


class UserStatusRequest(BaseModel):
    status: str = Field(pattern="^(online|busy|away|offline)$")


class ManualTicketRequest(BaseModel):
    order_no: str = Field(min_length=1, max_length=50)
    phone: str = Field(min_length=1, max_length=30)
    request: str = Field(min_length=1, max_length=2000)
    reason_category: str = "other"


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_role: str
    action: str
    before: str
    after: str
    note: str
    created_at: datetime


class SupplementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    supplement_no: str
    session_id: str | None
    content: str
    source: str
    created_at: datetime


class TicketOut(BaseModel):
    id: int
    ticket_no: str
    status: str
    priority: str
    session_id: str | None = None
    intent: str = "other"
    source: str = "other"
    order_no: str
    product_name: str
    customer_name: str
    customer_phone: str
    travel_time: datetime
    paid_amount: float
    refundable_amount: float
    rule_id: int | None = None
    rule_version: str
    rule_source: str = ""
    rule_evidence_required: bool = False
    rule_evidence_types: list = []
    rule_refund_window_hours: int | None = None
    rule_fee_rate: float | None = None
    policy_text: str
    verification: dict
    verified_at: datetime | None = None
    snapshot_ref: str = ""
    blocked: bool
    blocked_reasons: list
    judge_status: str
    uncertainty_flags: list = []
    confidence: float | None = None
    model_version: str | None = None
    customer_request: str
    normalized_request: str
    reason_category: str
    summary: str
    key_facts: list
    evidence_status: str
    evidence_items: list
    evidence_notes: str = ""
    handoff_summary: str
    decision: str | None
    decision_reason: str
    refund_amount: float | None
    execution_status: str = "pending"
    execution_ref: str | None
    assignee_name: str | None
    assigned_at: datetime | None = None
    first_response_due_at: datetime | None = None
    resolve_due_at: datetime | None = None
    first_responded_at: datetime | None = None
    overdue: bool = False
    conversation_id: str | None = None
    full_context_link: str | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    events: list[EventOut] = []
    supplements: list[SupplementOut] = []


class ModelSettingsIn(BaseModel):
    provider: str = "openai-compatible"
    base_url: str
    model: str
    api_key: str | None = None
    temperature: float = 0.2


class BehaviorSettingsIn(BaseModel):
    max_tasks_per_turn: int = Field(default=2, ge=1, le=3)
    max_reply_chars: int = Field(default=300, ge=40, le=1000)


class LLMNodeConfigIn(BaseModel):
    """按节点覆盖值；未提供的字段保持原值。"""

    model: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=64, le=8192)
    timeout_s: int | None = Field(default=None, ge=5, le=300)
    enabled: bool | None = None


class LLMNodeConfigOut(BaseModel):
    node_id: str
    model: str | None = None
    temperature: float
    max_tokens: int
    timeout_s: int
    enabled: bool
    defaults: dict
    global_model: str = ""


class BehaviorSettingsOut(BaseModel):
    max_tasks_per_turn: int
    max_reply_chars: int


class ModelSettingsOut(BaseModel):
    provider: str
    base_url: str
    model: str
    temperature: float
    api_key_set: bool
    api_key_last4: str
    source: str


class ModelTestResponse(BaseModel):
    ok: bool
    message: str


