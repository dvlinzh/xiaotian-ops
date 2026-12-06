from __future__ import annotations

import json
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from .permissions import clean_permissions


class LoginRequest(BaseModel):
    employee_no: str
    password: str


class QuickLoginRequest(BaseModel):
    employee_no: str


class SendCodeRequest(BaseModel):
    """手机号验证码：只要 11 位数字。"""

    phone: str = Field(min_length=11, max_length=11, pattern=r"^1\d{10}$")


class PhoneLoginRequest(BaseModel):
    phone: str = Field(min_length=11, max_length=11, pattern=r"^1\d{10}$")
    code: str = Field(min_length=4, max_length=8)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    employee_no: str | None = None
    phone: str | None = None
    name: str
    role: str
    status: str
    enabled: bool = True
    last_login_at: datetime | None = None
    hired_at: datetime | None = None
    permissions: dict[str, str] = Field(default_factory=dict)

    @field_validator("permissions", mode="before")
    @classmethod
    def _parse_permissions(cls, value, info: ValidationInfo):
        if isinstance(value, str):
            try:
                parsed = json.loads(value) or {}
            except ValueError:
                parsed = {}
        else:
            parsed = value or {}
        if not isinstance(parsed, dict):
            parsed = {}
        # 旧账号存下来的权限表可能缺后来新增的锁定功能。
        # 序列化时按角色补齐，菜单和权限页才不会漏项。
        return clean_permissions(parsed, info.data.get("role"))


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


class OrderRefundQuoteOut(BaseModel):
    eligible: bool = False
    manual_allowed: bool = False
    remaining_quantity: int = 0
    unit_refundable: float = 0.0
    unit_paid: float = 0.0
    suggested_amount: float = 0.0
    supplier_suggested_amount: float = 0.0
    max_amount: float = 0.0
    rule_id: int | None = None
    rule_version: str = ""
    policy_text: str = ""
    reason: str = ""
    fee_rate: float = 0.0
    window_hours: int = 0


class OrderRefundOut(BaseModel):
    id: int
    quantity: int
    refund_amount: float
    supplier_amount: float
    note: str = ""
    manual: bool = False
    actor_name: str | None = None
    created_at: datetime


class ConversationOrderOut(BaseModel):
    id: int = 0
    no: str
    product_id: int = 0
    product_name: str
    product_url: str = ""
    travel_date: datetime
    quantity: int = 1
    paid_amount: float
    payment_method: str = ""
    ordered_at: datetime
    status: str = ""
    customer_name: str = ""
    phone_masked: str = ""
    id_no_masked: str = ""
    refunded_quantity: int = 0
    refunded_amount: float = 0.0
    mentioned: bool = False
    quote: OrderRefundQuoteOut | None = None
    refunds: list[OrderRefundOut] = []


class OrderRefundIn(BaseModel):
    quantity: int = Field(ge=1, le=20)
    refund_amount: float = Field(ge=0)
    supplier_amount: float = Field(ge=0)
    note: str = Field(default="", max_length=500)
    # 规则判定不可退时，客服填原因后人工退款。
    override: bool = False


class OrderCustomerIn(BaseModel):
    customer_name: str | None = Field(default=None, max_length=50)
    customer_phone: str | None = Field(default=None, max_length=20)
    customer_id_no: str | None = Field(default=None, max_length=30)


class OrderNoteOut(BaseModel):
    id: int
    kind: str
    content: str
    author_name: str = "系统"
    internal: bool = True
    created_at: datetime
    deleted_at: datetime | None = None
    can_delete: bool = False


class OrderNoteIn(BaseModel):
    kind: str
    content: str = Field(min_length=1, max_length=500)


class AdminOrderOut(ConversationOrderOut):
    """后台订单页：在会话订单字段上补单价与两类备注。"""

    supplier: str = ""
    channel: str = ""
    unit_price: float = 0.0
    notes: list[OrderNoteOut] = []
    # 只有详情/编辑场景回填完整联系资料，列表仍然只给脱敏值。
    customer_phone: str = ""
    customer_id_no: str = ""


class OrderBatchRefundIn(BaseModel):
    order_nos: list[str] = Field(min_length=1, max_length=50)
    note: str = Field(default="", max_length=500)


class OrderBatchRefundOut(BaseModel):
    refunded: list[str]
    total_refund: float = 0.0
    total_supplier: float = 0.0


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
    attachments: list[str] = []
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
    pending: bool = False
    pending_reason: str = ""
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


class AgentWatchStepOut(BaseModel):
    key: str
    label: str
    ms: float = 0
    runs: int = 0
    state: str = "todo"


class AgentWatchCurrentOut(BaseModel):
    text: str = ""
    ms: float = 0


class AgentWatchNoteOut(BaseModel):
    kind: str = "info"
    title: str = ""
    text: str = ""
    hint: str = ""


class AgentActivityOut(BaseModel):
    """工作台观察窗：一轮对话的状态、步骤与可执行动作。"""

    status: str = "empty"
    mode: str = ""
    goal: str = ""
    goal_source: str = "task"
    scene: str = ""
    confidence: int | None = None
    steps: list[AgentWatchStepOut] = []
    total_steps: int = 0
    current_index: int = 0
    elapsed_ms: int = 0
    waited_seconds: int = 0
    current: AgentWatchCurrentOut | None = None
    note: AgentWatchNoteOut | None = None
    turn_elapsed_text: str = ""
    can_retry: bool = False
    can_takeover: bool = False
    read_only: bool = False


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
    orders: list[ConversationOrderOut] = []
    key_facts: list[ConversationKeyFactOut] = []
    tickets: list[ConversationTicketBriefOut] = []
    history: list[ConversationHistoryOut] = []
    events: list[ConversationEventOut] = []
    messages: list[ConversationMessageOut] = []
    steps: list[ConversationStepOut] = []
    agent_events: list[AgentEventOut] = []
    agent_activity: AgentActivityOut | None = None


class ConversationSummaryOut(BaseModel):
    ai: int
    waiting_human: int
    human: int
    silent: int = 0
    closed: int
    overdue: int
    today_closed: int


class ConversationAttentionOut(BaseModel):
    """导航角标：需要人工看顾的会话数（待处理 ∪ 有连发未回）。"""

    total: int = 0
    pending: int = 0
    unread: int = 0


class ConversationMessageIn(BaseModel):
    # 只发图时 content 可以是空串，但不能两者都空
    content: str = Field(default="", max_length=4000)
    attachments: list[str] = Field(default_factory=list, max_length=4)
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
    role: str = "agent"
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


class PasswordChangeRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=6, max_length=128)


class UserCreateRequest(BaseModel):
    employee_no: str = Field(min_length=4, max_length=16)
    name: str = Field(min_length=1, max_length=100)
    role: str = Field(pattern="^(developer|supervisor|agent)$")
    password: str = Field(min_length=6, max_length=128)
    # 手机号可后补；填了就是登录的第二条路（手机号 + 验证码）。
    phone: str | None = Field(default=None, max_length=20)


class PermissionsRequest(BaseModel):
    """按人配权限：{"workbench": "edit", "sessions": "view"}，不传的功能视为无权限。"""
    permissions: dict[str, str] = Field(default_factory=dict)


class UserPatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    role: str | None = Field(default=None, pattern="^(developer|supervisor|agent)$")
    enabled: bool | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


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
    model_profile_id: int | None = None
    context_window: int | None = Field(default=None, ge=0, le=10_000_000)
    top_k: int | None = Field(default=None, ge=0, le=1000)
    reasoning_effort: str | None = None


class BehaviorSettingsIn(BaseModel):
    max_tasks_per_turn: int = Field(default=2, ge=1, le=3)
    max_reply_chars: int = Field(default=300, ge=40, le=1000)


class LLMNodeCustomModelIn(BaseModel):
    """节点自定义参数模式：用指定提供商的连接 + 手填模型 ID。"""

    provider_id: int
    model: str = Field(min_length=1, max_length=100)
    context_window: int | None = Field(default=None, ge=0, le=10_000_000)
    top_k: int | None = Field(default=None, ge=0, le=1000)


class LLMNodeConfigIn(BaseModel):
    """按节点覆盖值；未提供的字段保持原值。"""

    model: str | None = None
    # 选中模型配置：后端把它的参数复制成节点快照；use_global_model 清掉快照回到全局。
    model_profile_id: int | None = None
    # 自定义参数模式：不选模型目录，直接指定提供商 + 模型 ID。
    custom_model: LLMNodeCustomModelIn | None = None
    use_global_model: bool = False
    reasoning_effort: str | None = None
    context_window: int | None = Field(default=None, ge=0, le=10_000_000)
    top_k: int | None = Field(default=None, ge=0, le=1000)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=64, le=8192)
    timeout_s: int | None = Field(default=None, ge=5, le=300)
    # 降级模型：{model_profile_id | custom_model, reasoning_effort, temperature, ...}；
    # null = 不启用降级。
    fallback: dict | None = None


class LLMNodeConfigOut(BaseModel):
    node_id: str
    model: str | None = None
    model_profile_id: int | None = None
    model_snapshot: dict | None = None
    fallback: dict | None = None
    reasoning_effort: str | None = None
    context_window: int | None = None
    top_k: int | None = None
    temperature: float
    max_tokens: int
    timeout_s: int
    defaults: dict
    global_model: str = ""


class LLMNodeConfigDraftOut(BaseModel):
    """节点参数草稿：values 是整行覆盖值快照，发布时原样写回生效行。"""

    node_id: str
    values: dict
    updated_by: str = ""
    updated_at: datetime | None = None


class ModelEntryIn(BaseModel):
    id: int | None = None
    model: str = ""
    name: str = ""
    context_window: str = ""
    max_output_tokens: str = ""
    top_k: int | None = None
    input_text: bool = True
    input_image: bool = False
    reasoning_effort: str = "off"
    enabled: bool | None = True


class ModelProviderIn(BaseModel):
    key: str = ""
    name: str = ""
    protocol: str = "openai-chat"
    vendor: str = "openai-compatible"
    base_url: str = ""
    retry_policy: str = "default"
    is_custom: bool = True
    enabled: bool | None = True
    # 不传 = 不改密钥；空串 = 清除并跟随全局；其他 = 重新保存。
    api_key: str | None = None
    models: list[ModelEntryIn] | None = None


class ModelEntryOut(BaseModel):
    id: int
    model: str
    name: str
    context_window: str = ""
    max_output_tokens: str = ""
    top_k: int | None = None
    input_text: bool = True
    input_image: bool = False
    reasoning_effort: str
    reasoning_label: str = ""
    enabled: bool
    sort_order: int = 0
    used_by_nodes: list[str] = []


class ModelProviderOut(BaseModel):
    id: int
    key: str
    name: str
    protocol: str
    protocol_label: str = ""
    vendor: str
    vendor_label: str = ""
    base_url: str = ""
    retry_policy: str = "default"
    retry_label: str = ""
    is_custom: bool = True
    enabled: bool
    sort_order: int = 0
    api_key_set: bool
    api_key_source: str = "none"
    api_key_last4: str = ""
    models: list[ModelEntryOut] = []
    used_by_nodes: list[str] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ModelTestIn(BaseModel):
    profile_id: int | None = None


class BehaviorSettingsOut(BaseModel):
    max_tasks_per_turn: int
    max_reply_chars: int


class ModelSettingsOut(BaseModel):
    provider: str
    base_url: str
    model: str
    temperature: float
    model_profile_id: int | None = None
    model_profile_name: str = ""
    context_window: int | None = None
    top_k: int | None = None
    reasoning_effort: str | None = None
    api_key_set: bool
    api_key_last4: str
    source: str


class ModelTestResponse(BaseModel):
    ok: bool
    message: str


