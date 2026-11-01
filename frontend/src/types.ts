export type Role = "customer" | "agent" | "supervisor";

export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
  status: string;
}

export interface Message {
  id?: number;
  role: string;
  content: string;
  actor_id?: number | null;
  actor_name?: string | null;
  client_message_id?: string | null;
  created_at: string;
}

export interface ChatPoll {
  messages: Message[];
  handling_mode: string;
  reply: string | null;
}

export interface ConversationOwner {
  id: number;
  name: string;
}

export interface ConversationCustomer {
  name: string;
  phone_masked: string;
  history_count: number;
}

export interface ConversationOrder {
  no: string;
  product_name: string;
  product_url: string;
  travel_date: string;
  quantity: number;
  paid_amount: number;
  payment_method: string;
  ordered_at: string;
  status: string;
}

export interface ConversationKeyFact {
  label: string;
  value: string;
  kind: string;
}

export interface ConversationHistory {
  date: string;
  topic: string;
  outcome: string;
}

export interface ConversationTicketBrief {
  id: number;
  ticket_no: string;
  status: string;
  intent: string;
  refundable_amount: number;
}

export interface ConversationEvent {
  id: number;
  actor_id: number | null;
  actor_name?: string | null;
  action: string;
  before: string | null;
  after: string | null;
  note: string | null;
  created_at: string;
}

export interface AgentEvent {
  id: number;
  type: string;
  task_id: number | null;
  ticket_id: number | null;
  before: string;
  after: string;
  summary: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface ConversationListItem {
  session_id: string;
  conversation_no: string;
  handling_mode: string;
  bucket: string;
  owner: ConversationOwner | null;
  customer_name: string | null;
  product_name: string | null;
  order_no: string | null;
  last_message: string;
  last_message_at: string | null;
  waiting_seconds: number;
  wait_timeout_seconds: number;
  overdue: boolean;
  intent: string;
  unread: number;
  closed_at: string | null;
  close_reason: string | null;
  silent_at: string | null;
  reopened: boolean;
  reassure_sent: boolean;
}

export interface ConversationDetail extends ConversationListItem {
  request_summary: string;
  progress_summary: string;
  customer: ConversationCustomer | null;
  order: ConversationOrder | null;
  key_facts: ConversationKeyFact[];
  tickets: ConversationTicketBrief[];
  history: ConversationHistory[];
  events: ConversationEvent[];
  agent_events: AgentEvent[];
  messages: Message[];
  steps: ConversationStep[];
}

export interface ConversationSummary {
  ai: number;
  waiting_human: number;
  human: number;
  silent: number;
  closed: number;
  overdue: number;
  today_closed: number;
}

export interface ProductAvailabilitySlot {
  date: string;
  remaining: number;
}

export interface ProductDetail {
  id: number;
  name: string;
  category: string;
  category_label: string;
  description: string;
  reason: string;
  price: number;
  url: string;
  available_dates: ProductAvailabilitySlot[];
}

export interface ConversationStep {
  key: string;
  label: string;
  state: string;
  detail?: string;
}

export interface Agent {
  id: number;
  name: string;
  status: string;
  open_conversations: number;
}


export interface TicketEvent {
  id: number;
  actor_role: string;
  action: string;
  before: string;
  after: string;
  note: string;
  created_at: string;
}

export interface Supplement {
  id: number;
  supplement_no: string;
  session_id: string | null;
  content: string;
  source: string;
  created_at: string;
}

export interface BlockedReason {
  fact?: string;
  source_ref?: string;
  reason?: string;
}

export interface KeyFact {
  text?: string;
  source_type?: string;
  source_ref?: string;
  quote?: string;
  supported?: boolean;
}

export interface EvidenceItem {
  file_id?: string;
  file_name?: string;
  mime?: string;
  size?: number;
  uploaded_at?: string;
  storage_ref?: string;
  note?: string;
}

export interface Ticket {
  id: number;
  ticket_no: string;
  status: string;
  priority: string;
  session_id: string | null;
  intent: string;
  source: string;
  order_no: string;
  product_name: string;
  customer_name: string;
  customer_phone: string;
  travel_time: string;
  paid_amount: number;
  refundable_amount: number;
  rule_id: number | null;
  rule_version: string;
  rule_source: string;
  rule_evidence_required: boolean;
  rule_evidence_types: string[];
  rule_refund_window_hours: number | null;
  rule_fee_rate: number | null;
  policy_text: string;
  verification: Record<string, unknown>;
  verified_at: string | null;
  snapshot_ref: string;
  blocked: boolean;
  blocked_reasons: BlockedReason[];
  judge_status: string;
  uncertainty_flags: string[];
  confidence: number | null;
  model_version: string | null;
  customer_request: string;
  normalized_request: string;
  reason_category: string;
  summary: string;
  key_facts: KeyFact[];
  evidence_status: string;
  evidence_items: EvidenceItem[];
  evidence_notes: string;
  handoff_summary: string;
  decision: string | null;
  decision_reason: string;
  refund_amount: number | null;
  execution_status: string;
  execution_ref: string | null;
  assignee_name: string | null;
  assigned_at: string | null;
  first_response_due_at: string | null;
  resolve_due_at: string | null;
  first_responded_at: string | null;
  overdue: boolean;
  conversation_id: string | null;
  full_context_link: string | null;
  closed_at: string | null;
  close_reason?: string | null;
  created_at: string;
  updated_at: string;
  events: TicketEvent[];
  supplements: Supplement[];
}

export interface ChatResult {
  session_id: string;
  reply: string;
  ticket_id: number | null;
  ticket_status: string | null;
  intent?: string | null;
  mode?: string | null;
  blocked?: boolean;
  route?: string | null;
  handoff?: boolean;
  handling_mode?: string | null;
  message_id?: number | null;
  reply_message_id?: number | null;
}

export interface EvidenceUploadResult {
  ok: boolean;
  /** true 表示尚无工单，按会话暂存，建单时再绑定。 */
  staged?: boolean;
  ticket_id?: number | null;
  file_id: string;
  file_name?: string;
  mime?: string;
  size?: number;
  evidence_status?: string;
  /** 视觉模型从图片/文件提取出的文字。 */
  evidence_text?: string;
  /** none / uploaded / extracted / provided / missing */
  material_status?: string;
  needs_confirm?: boolean;
  retry_required?: boolean;
  message?: string;
  reply?: string;
}

export interface ModelSettings {
  provider: string;
  base_url: string;
  model: string;
  temperature: number;
  api_key_set: boolean;
  api_key_last4: string;
  source: string;
}

export interface ModelSettingsIn {
  provider: string;
  base_url: string;
  model: string;
  api_key?: string | null;
  temperature: number;
}

export interface BehaviorSettings {
  max_tasks_per_turn: number;
  max_reply_chars: number;
}

export type BehaviorSettingsIn = BehaviorSettings;

export interface DemoScenarioTurn {
  message: string;
  expect_tools: string[];
  expect_handoff: boolean | null;
  expect_handling_mode: string | null;
  expect_facts: string[];
  expect_tool_anomaly: string | null;
  expect_pending_slot: string | null;
  expect_pending_type: string | null;
  reply_contains_any: string[];
  reply_excludes: string[];
  workbench_events: string[];
}

export interface DemoScenario {
  id: string;
  title: string;
  category: string;
  category_label: string;
  goal: string;
  seed: string;
  turns: DemoScenarioTurn[];
  workbench: string[];
  final_assertions: string[];
}

export interface DemoCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface DemoEvent {
  id: number;
  type: string;
  task_id: number | null;
  ticket_id: number | null;
  before: string;
  after: string;
  summary: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface DemoTask {
  id?: number;
  sop?: string | null;
  status?: string;
  stage?: string;
  slots?: Record<string, unknown>;
  slot_evidence?: Record<string, unknown>;
  pending_question?: Record<string, unknown>;
}

export interface DemoFact {
  key: string;
  value: unknown;
  source_type: string;
  source_ref: string;
}

export interface DemoState {
  session_id: string;
  handling_mode: string;
  messages: { id: number; role: string; content: string }[];
  task: DemoTask;
  facts: DemoFact[];
  events: DemoEvent[];
  workbench: {
    stage: string;
    status: string;
    pending_question: Record<string, unknown>;
  };
}

export interface DemoStepResult extends DemoState {
  index: number;
  message: string;
  reply: string;
  handoff: boolean;
  checks: DemoCheck[];
  ok: boolean;
  done: boolean;
  turn: { message: string; expect_tools: string[]; workbench_events: string[] };
  error?: string;
}

/* ---------- 调试面板（demo-debug-console） ---------- */

export interface DebugNodeStep {
  name: string;
  ms: number;
  keys?: string[];
}

export interface DebugModelCall {
  node_id: string;
  ms: number;
  messages?: { role: string; content: string }[];
  raw?: string;
  error?: string | { message?: string; [key: string]: unknown } | null;
}

export interface DebugEvent {
  id?: number;
  type: string;
  task_id?: number | null;
  ticket_id?: number | null;
  before?: string;
  after?: string;
  summary?: string;
  payload?: Record<string, unknown>;
  created_at?: string;
}

export interface DebugFact {
  key: string;
  value: unknown;
  source_type?: string;
  source_ref?: string;
}

/* ReAct 循环（think+act）本轮运行状态，随 debug 轨迹快照返回。 */

export interface DebugUnderstanding {
  intent?: string;
  goal?: string;
  entities?: Record<string, unknown>;
  missing?: string[];
  ambiguity?: string | null;
  capabilities_needed?: string[];
  confidence?: number;
  reason?: string;
}

export interface DebugPlanState {
  steps?: string[];
  current?: number;
  done?: string[];
}

export interface DebugObservation {
  step?: number;
  tool?: string;
  args_summary?: Record<string, unknown>;
  args?: Record<string, unknown>;
  ok?: boolean;
  anomaly?: string | null;
  facts?: unknown;
  summary?: unknown;
}

export interface DebugTurnRun {
  understanding?: DebugUnderstanding | null;
  thought?: string;
  plan?: DebugPlanState;
  observations?: DebugObservation[];
  attempts?: number;
  ready_to_reply?: boolean;
}

export interface DebugTurn {
  session_id?: string;
  message_id?: number | null;
  reply_message_id?: number | null;
  message?: string;
  reply?: string;
  route?: string | null;
  handling_mode?: string | null;
  handoff?: boolean;
  handoff_reason?: string | null;
  reply_mode?: string | null;
  think_decision?: string | null;
  nodes?: DebugNodeStep[];
  model_calls?: DebugModelCall[];
  snapshots?: Record<string, unknown>;
  turn_run?: DebugTurnRun;
  tasks?: Record<string, unknown>[];
  facts?: DebugFact[];
  events?: DebugEvent[];
  created_at?: string;
}

export interface ChatDebugResponse {
  enabled: boolean;
  turns: DebugTurn[];
  reason?: string;
}


