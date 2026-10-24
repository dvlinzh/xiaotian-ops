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
    ticket_status: str | None = None
    intent: str | None = None
    mode: str | None = None
    blocked: bool = False
    route: str | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    created_at: datetime


class EvidenceUploadResponse(BaseModel):
    ok: bool
    ticket_id: int
    file_id: str
    evidence_status: str
    reply: str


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


