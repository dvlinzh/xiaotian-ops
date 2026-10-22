export type Role = "customer" | "agent" | "supervisor";

export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
  status: string;
}

export interface Message {
  role: string;
  content: string;
  created_at: string;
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
  order_no: string;
  product_name: string;
  customer_name: string;
  customer_phone: string;
  travel_time: string;
  paid_amount: number;
  refundable_amount: number;
  rule_version: string;
  policy_text: string;
  verification: Record<string, unknown>;
  blocked: boolean;
  blocked_reasons: BlockedReason[];
  judge_status: string;
  customer_request: string;
  normalized_request: string;
  reason_category: string;
  summary: string;
  key_facts: KeyFact[];
  evidence_status: string;
  evidence_items: EvidenceItem[];
  handoff_summary: string;
  decision: string | null;
  decision_reason: string;
  refund_amount: number | null;
  execution_ref: string | null;
  assignee_name: string | null;
  assigned_at: string | null;
  first_response_due_at: string | null;
  resolve_due_at: string | null;
  closed_at: string | null;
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
}

export interface EvidenceUploadResult {
  ok: boolean;
  ticket_id: number;
  file_id: string;
  evidence_status: string;
  reply: string;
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

export interface EvalCase {
  id: number;
  case_id: string;
  scenario: string;
  case_set: string;
  input_turns: string[];
  expected_intent: string | null;
  expected_slots: Record<string, unknown>;
  expected_rule: Record<string, unknown>;
  expected_ticket: Record<string, unknown>;
  expected_handoff: boolean | null;
  expected_handoff_reason: string;
  pass_criteria: string[];
  severity: string;
  source: string;
  enabled: boolean;
  created_at: string;
  updated_at: string;
  latest_result: {
    run_id: number;
    passed: boolean;
    failures: string[];
    judge_score: number | null;
    created_at: string;
  } | null;
}

export interface EvalCaseIn {
  case_id: string | null;
  scenario: string;
  case_set: string;
  input_turns: string[];
  expected_intent: string | null;
  expected_slots: Record<string, unknown>;
  expected_rule: Record<string, unknown>;
  expected_ticket: Record<string, unknown>;
  expected_handoff: boolean | null;
  expected_handoff_reason: string;
  pass_criteria: string[];
  severity: string;
  source: string;
  enabled: boolean;
}

export interface EvalResult {
  id: number;
  case_id: string;
  passed: boolean;
  failures: string[];
  actual: {
    replies?: string[];
    intent?: string;
    slots?: Record<string, unknown>;
    ticket_no?: string | null;
    status?: string | null;
    refundable_amount?: number | null;
    rule_version?: string | null;
    evidence_status?: string | null;
    blocked?: boolean | null;
    handoff?: boolean;
    handoff_summary?: string;
    summary?: string;
    key_facts?: KeyFact[];
    [key: string]: unknown;
  };
  judge_score: number | null;
  judge_reason: string;
  duration_ms: number;
  created_at: string;
}

export interface EvalRun {
  id: number;
  status: string;
  model_provider: string;
  model_base_url: string;
  model_name: string;
  judge_enabled: boolean;
  total: number;
  completed: number;
  passed: number;
  failed: number;
  metrics: Record<string, number>;
  error: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  results: EvalResult[];
}
