export type Role = "customer" | "agent" | "supervisor" | "developer";

export interface User {
  id: number;
  email: string;
  employee_no?: string | null;
  phone?: string | null;
  name: string;
  role: Role;
  status: string;
  enabled?: boolean;
  last_login_at?: string | null;
  /** 入职日期（人事口径） */
  hired_at?: string | null;
  /** 按人配的功能权限：{ workbench: "edit", sessions: "view" }，没有的键就是无权限 */
  permissions?: Record<string, string>;
}

export interface Message {
  id?: number;
  role: string;
  content: string;
  attachments?: string[];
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

export interface OrderRefundQuote {
  eligible: boolean;
  manual_allowed: boolean;
  remaining_quantity: number;
  unit_refundable: number;
  unit_paid: number;
  suggested_amount: number;
  supplier_suggested_amount: number;
  max_amount: number;
  rule_id?: number | null;
  rule_version: string;
  policy_text: string;
  reason: string;
  fee_rate: number;
  window_hours: number;
}

export interface OrderRefundRecord {
  id: number;
  quantity: number;
  refund_amount: number;
  supplier_amount: number;
  note: string;
  manual?: boolean;
  actor_name?: string | null;
  created_at: string;
}

export interface ConversationOrder {
  id?: number;
  no: string;
  product_id?: number;
  product_name: string;
  product_url: string;
  travel_date: string;
  quantity: number;
  paid_amount: number;
  payment_method: string;
  ordered_at: string;
  status: string;
  customer_name?: string;
  phone_masked?: string;
  id_no_masked?: string;
  refunded_quantity?: number;
  refunded_amount?: number;
  mentioned?: boolean;
  quote?: OrderRefundQuote | null;
  refunds?: OrderRefundRecord[];
}

export interface OrderNote {
  id: number;
  kind: "customer" | "agent";
  content: string;
  author_name: string;
  internal: boolean;
  created_at: string;
  deleted_at?: string | null;
  can_delete: boolean;
}

export interface AdminOrder extends ConversationOrder {
  supplier?: string;
  channel?: string;
  unit_price: number;
  notes: OrderNote[];
  /** 仅详情/编辑接口回填，列表不返回完整资料。 */
  customer_phone?: string;
  customer_id_no?: string;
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
  pending: boolean;
  pending_reason: string;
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
  orders?: ConversationOrder[];
  key_facts: ConversationKeyFact[];
  tickets: ConversationTicketBrief[];
  history: ConversationHistory[];
  events: ConversationEvent[];
  agent_events: AgentEvent[];
  messages: Message[];
  steps: ConversationStep[];
  agent_activity?: AgentActivity | null;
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

/** 导航角标：需要人工看顾的会话数（待处理 ∪ 顾客连发未回） */
export interface ConversationAttention {
  total: number;
  pending: number;
  unread: number;
}

/** 统一提醒的一项：只有红点（dot）和数字（num）两种形式 */
export interface InboxItem {
  count: number;
  kind: "dot" | "num";
}

export interface InboxSummary {
  items: Record<string, InboxItem>;
}

export interface DutyStageInfo {
  stage: "draft" | "confirmed" | "published";
  updated_at: string;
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

/** Agent 观察窗的一步：五步固定为 安全检查 / 理解诉求 / 查订单 / 核对规则 / 生成回复 */
export interface AgentWatchStep {
  key: string;
  label: string;
  ms: number;
  runs: number;
  state: "done" | "active" | "failed" | "todo";
}

export interface AgentWatchNote {
  kind: "info" | "warn" | "danger";
  title: string;
  text: string;
  hint: string;
}

/**
 * 观察窗数据：running 进行中 / queued 待 AI 回复 / waiting 待人工处理 /
 * failed 本轮没跑完 / done 已回复（待命）/ empty 还没跑过 / closed 已结束
 */
export interface AgentActivity {
  status: "running" | "queued" | "waiting" | "failed" | "done" | "empty" | "closed";
  mode: string;
  goal: string;
  goal_source: "task" | "request";
  scene: string;
  confidence: number | null;
  steps: AgentWatchStep[];
  total_steps: number;
  current_index: number;
  elapsed_ms: number;
  waited_seconds: number;
  current: { text: string; ms: number } | null;
  note: AgentWatchNote | null;
  turn_elapsed_text: string;
  can_retry: boolean;
  can_takeover: boolean;
  read_only: boolean;
}

export interface Agent {
  id: number;
  name: string;
  status: string;
  role?: string;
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
  /** 前端造的示范工单，不进数据库 */
  showcase?: boolean;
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
  model_profile_id: number | null;
  model_profile_name: string;
  context_window: number | null;
  top_k: number | null;
  reasoning_effort: ReasoningEffort | null;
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
  model_profile_id?: number | null;
  context_window?: number | null;
  top_k?: number | null;
  reasoning_effort?: ReasoningEffort | null;
}

/** 思考强度：关闭 / 低 / 中 / 高 */
export type ReasoningEffort = "off" | "low" | "medium" | "high";
/** 模型提供商的 API 协议 */
export type ModelProtocol = "openai-chat" | "openai-responses";

/** 模型目录里的一条模型（节点只能从这里选） */
export interface ModelEntry {
  id: number;
  model: string;
  name: string;
  context_window: string;
  max_output_tokens: string;
  top_k: number | null;
  input_text: boolean;
  input_image: boolean;
  reasoning_effort: ReasoningEffort;
  reasoning_label: string;
  enabled: boolean;
  sort_order: number;
  used_by_nodes: string[];
}

/** 运营侧保存过的一个模型提供商（一套连接信息 + 模型目录） */
export interface ModelProvider {
  id: number;
  key: string;
  name: string;
  protocol: ModelProtocol;
  protocol_label: string;
  vendor: string;
  vendor_label: string;
  base_url: string;
  retry_policy: string;
  retry_label: string;
  is_custom: boolean;
  enabled: boolean;
  sort_order: number;
  api_key_set: boolean;
  /** provider 用自己的 Key / global 跟随全局 / none 都没有 */
  api_key_source: "provider" | "global" | "none" | string;
  api_key_last4: string;
  models: ModelEntry[];
  used_by_nodes: string[];
  created_at: string | null;
  updated_at: string | null;
}

export interface ModelEntryIn {
  id?: number;
  model?: string;
  name?: string;
  context_window?: string;
  max_output_tokens?: string;
  top_k?: number | null;
  input_text?: boolean;
  input_image?: boolean;
  reasoning_effort?: ReasoningEffort;
  enabled?: boolean;
}

export interface ModelProviderIn {
  key?: string;
  name?: string;
  protocol?: ModelProtocol;
  vendor?: string;
  base_url?: string;
  retry_policy?: string;
  is_custom?: boolean;
  enabled?: boolean;
  /** 不传 = 不改；空串 = 清除并跟随全局 */
  api_key?: string | null;
  models?: ModelEntryIn[];
}

export interface ModelProviderPreset {
  key: string;
  name: string;
  protocol: ModelProtocol;
  vendor: string;
  base_url: string;
}

export interface JudgeModelSettings {
  model: string;
  model_profile_id?: number | null;
  model_profile_name?: string;
  global_model: string;
  effective_model: string;
  inherited: boolean;
}

export interface BehaviorSettings {
  max_tasks_per_turn: number;
  max_reply_chars: number;
}

export type BehaviorSettingsIn = BehaviorSettings;

export interface ShowcaseScenarioTurn {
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

export interface ShowcaseScenario {
  id: string;
  title: string;
  category: string;
  category_label: string;
  goal: string;
  seed: string;
  turns: ShowcaseScenarioTurn[];
  workbench: string[];
  final_assertions: string[];
}

export interface ShowcaseCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface ShowcaseEvent {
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

export interface ShowcaseTask {
  id?: number;
  sop?: string | null;
  status?: string;
  stage?: string;
  slots?: Record<string, unknown>;
  slot_evidence?: Record<string, unknown>;
  pending_question?: Record<string, unknown>;
}

export interface ShowcaseFact {
  key: string;
  value: unknown;
  source_type: string;
  source_ref: string;
}

export interface ShowcaseState {
  session_id: string;
  handling_mode: string;
  messages: { id: number; role: string; content: string }[];
  task: ShowcaseTask;
  facts: ShowcaseFact[];
  events: ShowcaseEvent[];
  workbench: {
    stage: string;
    status: string;
    pending_question: Record<string, unknown>;
  };
}

export interface ShowcaseStepResult extends ShowcaseState {
  index: number;
  message: string;
  reply: string;
  handoff: boolean;
  checks: ShowcaseCheck[];
  ok: boolean;
  done: boolean;
  turn: { message: string; expect_tools: string[]; workbench_events: string[] };
  error?: string;
}

/** 预录回放的一步：沿用演示结果，多一个真实耗时。 */
export interface ShowcaseRecordedTurn extends ShowcaseStepResult {
  duration_ms: number;
}

/** 正式跑一遍后录下来的完整场景。 */
export interface ShowcaseRecording {
  scenario_id: string;
  recorded_at: string;
  turns: ShowcaseRecordedTurn[];
}

/* ---------- 调试面板（showcase-debug-console） ---------- */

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

/** 一次模型调用回的 token 用量 */
export interface DebugUsage {
  node_id?: string;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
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
  /** 模型真实回报的 token 用量（模型/网关不回 usage 时为空） */
  usages?: DebugUsage[];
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



/** 运行节点耗时（基础数据与 trace 共用） */
export interface EvalRunNode {
  name: string;
  ms: number;
}

/* 评测体系 v1 · 评估器（后端 /api/eval/evaluators）
   一个评估器 = 一组判据 + 一个裁判；聚合轴是 feedback_key。 */

export type EvalEvaluatorType = "llm_judge" | "code";

/** 一条反馈：一次轮次 × 一个评估器；跳过 = 这一轮该评估器没有参与 */
export type EvalFeedbackValue = "通过" | "不通过" | "不确定" | "错误" | "跳过";

/** 逐条判据结果；level=assert 参与判定，level=metric 只记录 */
export interface EvalCheck {
  criterion: string;
  result: "pass" | "fail" | "unsure";
  level: string;
  critical: boolean;
  class: string;
  note: string;
  /** 规则评估器的证据：命中词、缺失工具等 */
  evidence?: unknown;
  feedback_key?: string;
  evaluator_id?: string;
}

export interface EvalFeedback {
  id: number;
  run_id: number;
  repetition_id: number;
  evaluator_id: string;
  feedback_key: string;
  dimension: string;
  value: EvalFeedbackValue;
  comment: string;
  checks: EvalCheck[];
  skipped: boolean;
  critical_hit: boolean;
  source: "evaluator" | "human";
  reviewer: string;
  criteria_version: string;
  /** 第几批判定；重判会新增批次，不覆盖历史 */
  batch: number;
  rescore_of: number | null;
  created_at: string | null;
}

export interface EvalFeedbackListResponse {
  feedbacks: EvalFeedback[];
}

/** 人工纠错入参：纠正结论（三态）+ 一句理由 */
export interface EvalFeedbackCorrectIn {
  value: "通过" | "不通过" | "不确定";
  explanation: string;
}

/** 人工纠错结果：新增的 human 反馈 + 用例参考示例总数 */
export interface EvalFeedbackCorrectResponse {
  feedback: EvalFeedback;
  few_shot_count: number;
}

export interface EvalRuleKey {
  key: string;
  name: string;
  dimension: string;
  level: string;
  critical: boolean;
}

export interface EvalEvaluator {
  id: string;
  key: string;
  name: string;
  description: string;
  type: EvalEvaluatorType;
  feedback_key: string;
  dimension: string;
  /** assert=门禁，影响通过；metric=记录项，只统计不影响通过 */
  level: "assert" | "metric";
  critical: boolean;
  rubric: string;
  criteria: EvalCriterion[];
  judge_model: string;
  judge_model_profile_id: number | null;
  judge_temperature: number;
  judge_max_tokens: number;
  judge_context_window: number | null;
  judge_top_k: number | null;
  judge_reasoning_effort: ReasoningEffort | null;
  few_shot: Record<string, unknown>[];
  code_key: string;
  /** 挂载数据集（多对多）：跑某数据集的用例时默认带上挂载的评估器 */
  dataset_ids: string[];
  version: number;
  enabled: boolean;
  creator: string;
  created_at: string | null;
  updated_at: string | null;
}

/** 列表响应顺带带出内置规则、维度与级别清单，供编辑页下拉 */
export interface EvalEvaluatorListResponse {
  evaluators: EvalEvaluator[];
  rule_keys: EvalRuleKey[];
  dimensions: string[];
  levels: string[];
}

export interface EvalEvaluatorIn {
  name: string;
  description?: string;
  type: EvalEvaluatorType;
  feedback_key: string;
  dimension?: string;
  level?: "assert" | "metric";
  critical?: boolean;
  rubric?: string;
  criteria?: EvalCriterion[];
  judge_model?: string;
  judge_model_profile_id?: number | null;
  judge_temperature?: number;
  judge_max_tokens?: number;
  judge_context_window?: number | null;
  judge_top_k?: number | null;
  judge_reasoning_effort?: ReasoningEffort | null;
  few_shot?: Record<string, unknown>[];
  code_key?: string;
  dataset_ids?: string[];
  enabled?: boolean;
  creator?: string;
}

/** 预览：用一条示例试跑，不落库；case_id 或 reply 二选一 */
export interface EvalEvaluatorPreviewIn {
  case_id?: string;
  reply?: string;
  tool_events?: { tool: string; args: Record<string, unknown> }[];
  history?: { role: string; text: string }[];
}

export interface EvalEvaluatorPreviewResponse {
  evaluator_id: string;
  value: EvalFeedbackValue;
  comment: string;
  checks: EvalCheck[];
  critical_hit: boolean;
}

/* 评测体系 v1 · 运行（后端 /api/eval/run-case，异步）
   Run = 用例 × 配置 × N 轮；判定粒度是轮次，测试层不给单一整体判定。 */

export interface EvalRunRequest {
  case_id: string;
  /** 空 = 默认评估器（库里全部启用的评估器；库空时用内置默认集） */
  evaluator_ids?: string[];
  repetitions?: number;
  /** 逐节点提示词版本，空 = 当前生效 */
  prompt_versions?: Record<string, string>;
  model?: string;
  temperature?: number;
  /** 逐节点的运行变量（模型与参数）；空 = 节点当前生效值 */
  node_configs?: Record<string, EvalConfigNodeVars>;
  /** 用一份已有的配置快照跑（4 个节点的全部变量） */
  snapshot_id?: number;
}

export interface EvalRunSubmitResponse {
  run_id: number;
  status: "running";
}

export type EvalRunStatus = "running" | "done" | "failed";
export type EvalRunStage = "agent" | "rules" | "judges" | "aggregate" | "done";

/** 失败判据 Top N：按 (feedback_key, criterion) 统计 fail 的轮次数 */
export interface EvalFailureTop {
  feedback_key: string;
  criterion: string;
  count: number;
}

/** 多轮汇总；不确定/错误不进通过率分母；跳过也不进分母，不在报告里单列数量 */
export interface EvalRunSummary {
  scored_rounds: number;
  passed: number;
  failed: number;
  unsure: number;
  errors: number;
  /** 整轮被跳过的轮次数（所有评估器都没参与，正常评测不出现） */
  skipped: number;
  /** 分母为 0 时后端返回 null，页面显示 — */
  pass_rate: number | null;
  /** 0.0 / 1.0（单次运行内 N 轮）；无轮次时 null */
  pass_at_k: number | null;
  pass_pow_k: number | null;
  /** 稳定 / 不稳定；轮次 < 2 时 null */
  stability: string | null;
  /** 客服响应耗时（毫秒），只统计有值的轮次 */
  agent_ms_avg: number | null;
  agent_ms_p95: number | null;
  judge_ms_avg: number | null;
  critical_hits: number;
  failure_top: EvalFailureTop[];
}

/** 运行时的评估器快照：id/version/rubric/criteria/judge_model/few_shot/code_key */
export interface EvalEvaluatorSnapshot {
  id: string;
  name: string;
  type: EvalEvaluatorType;
  feedback_key: string;
  dimension: string;
  version: number;
  [key: string]: unknown;
}

export interface EvalRunConfigSnapshot {
  prompt_versions: Record<string, string>;
  model: string;
  temperature: number | null;
  repetitions: number;
  /** explicit | split | default */
  evaluator_source: string;
  /** 本次运行解析后的裁判模型（空 = 旧快照没记） */
  judge_model?: string;
  judge_model_inherited?: boolean;
  /** 这次跑的是哪份配置：逐节点最终生效值 */
  node_configs?: Record<string, EvalConfigNodeVars>;
  /** 用了哪份运行配置快照；null = 没用快照 */
  snapshot_id?: number | null;
}

/** 轮询进度：第几轮、已判评估器数、当前阶段 */
export interface EvalRunProgress {
  round: number;
  evaluators_done: number;
  evaluators_total: number;
  phase: string;
}

export interface EvalRun {
  id: number;
  case_id: string;
  case_name: string;
  ran_at: string | null;
  status: EvalRunStatus;
  stage: EvalRunStage;
  done_rounds: number;
  repetitions: number;
  evaluators: EvalEvaluatorSnapshot[];
  config_snapshot: EvalRunConfigSnapshot;
  criteria_version: string;
  dataset_revision: number;
  latest_batch: number;
  /** 所属批量运行；空 = 单次运行 */
  experiment_id: number | null;
  /** 轮询进度（运行中每判完一个评估器更新一次） */
  progress: EvalRunProgress;
  summary: EvalRunSummary | null;
  error: string | null;
  /** 人工复核（逐题） */
  review?: {
    status: string;
    note: string;
    reviewer: string;
    reviewed_at: string | null;
  };
}

export interface EvalToolEvent {
  tool: string;
  args: Record<string, unknown>;
  act_count?: number;
}

export interface EvalRunRepetition {
  id: number;
  run_id: number;
  repetition: number;
  verdict: EvalFeedbackValue | "";
  critical_hit: boolean;
  reply: string;
  /** 运行时输入快照：上下文历史 + 本轮输入，页面按对话渲染 */
  input?: EvalExampleInput;
  route: string | null;
  mode: string | null;
  nodes: EvalRunNode[];
  tool_events: EvalToolEvent[];
  model_calls: { node_id: string; ms: number; prompt_tokens?: number; completion_tokens?: number }[];
  prompt_tokens: number;
  completion_tokens: number;
  agent_ms: number;
  judge_ms: number;
  /** 判分耗时拆开：规则 / 模型 */
  rules_ms: number;
  judges_ms: number;
  error: string;
  latest_batch: number;
  feedbacks: EvalFeedback[];
}

/** 某轮的完整 trace（数据来自该轮 EVAL- 会话） */
export interface EvalRunTraceResponse {
  run_id: number;
  repetition: number;
  session_id: string;
  nodes: EvalRunNode[];
  model_calls: { node_id: string; ms: number }[];
  events: { type: string; summary: string | null; created_at: string | null }[];
  usages: { node_id?: string; prompt_tokens?: number; completion_tokens?: number }[];
}

export interface EvalRunConfigEvaluatorOption {
  id: string;
  name: string;
  type: EvalEvaluatorType;
  feedback_key: string;
  dimension: string;
}

/** 一条已有的模型配置（只选，不填空） */
export interface EvalNodeModelOption {
  /** 选项值：global | node | snapshot:<id> */
  value: string;
  label: string;
  /** 来源：全局配置 / 节点配置 / 配置快照 */
  source: string;
  model: string;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  context_window?: number | null;
  top_k?: number | null;
  reasoning_effort?: ReasoningEffort | null;
  model_profile_id?: number | null;
  model_snapshot?: LLMModelSnapshot | null;
}

/** 节点的一个提示词版本（带正文，配置页完整展示） */
export interface EvalNodePromptVersion {
  version: string;
  body: string;
  is_current: boolean;
  /** 来源：代码基线 / 库里版本 */
  source: string;
  created_by: string;
  created_at: string | null;
}

/** 节点配置页的一份数据：模型设置 + 提示词设置 */
export interface EvalRunConfigNode {
  node_id: string;
  name: string;
  /** 可选的模型配置（不填空，只选） */
  model_options: EvalNodeModelOption[];
  /** 节点当前生效参数 */
  current: {
    model: string;
    temperature: number;
    max_tokens: number;
    timeout_s: number;
    context_window?: number | null;
    top_k?: number | null;
    reasoning_effort?: ReasoningEffort | null;
    enabled: boolean;
  };
  /** 提示词版本（含正文） */
  prompts: EvalNodePromptVersion[];
  /** 当前生效的提示词版本 */
  current_prompt_version: string;
}

/** 一个节点的运行变量 */
export interface EvalConfigNodeVars {
  model: string;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  context_window?: number | null;
  top_k?: number | null;
  reasoning_effort?: ReasoningEffort | null;
  model_profile_id?: number | null;
  model_snapshot?: LLMModelSnapshot | null;
  prompt_version: string;
  /** 提示词正文：改了提示词时随快照一起存，保证那次运行可复现 */
  prompt_body?: string;
}

/** 运行配置快照：4 个节点的全部变量存成一份 */
export interface EvalConfigSnapshot {
  id: number;
  name: string;
  /** node_id → 该节点的变量 */
  nodes: Record<string, EvalConfigNodeVars>;
  repetitions: number;
  created_by: string;
  created_at: string | null;
}

/** 单次测试配置层的默认值 */
export interface EvalRunConfig {
  model: string;
  temperature: number | null;
  prompt_versions: Record<string, string>;
  repetitions: number;
  evaluator_ids: string[];
  evaluator_options: EvalRunConfigEvaluatorOption[];
  evaluator_source: string;
  /** 逐节点配置：模型设置 + 提示词设置 */
  nodes: EvalRunConfigNode[];
  /** 已有配置快照（选择而不是填空） */
  snapshots: EvalConfigSnapshot[];
}

export interface EvalCaseRunHistoryResponse {
  case_id: string;
  runs: EvalRun[];
}

export interface EvalRunHistoryResponse {
  runs: EvalRun[];
}

/** 总览里每道用例最近一次运行 */
export interface EvalLatestRun {
  case_id: string;
  run_id: number;
  ran_at: string | null;
  status: EvalRunStatus;
  summary: EvalRunSummary | null;
}

export interface EvalLatestRunsResponse {
  cases: EvalLatestRun[];
}

/* 评测体系 v1 · 提示词版本与节点参数（后端 /api/settings/llm-nodes） */

/** 节点选中模型目录时复制下来的参数副本 */
export interface LLMModelSnapshot {
  profile_id: number | null;
  profile_name: string;
  model: string;
  context_window: string;
  max_output_tokens: string;
  top_k: number | null;
  input_text: boolean;
  input_image: boolean;
  reasoning_effort: ReasoningEffort;
  reasoning_label: string;
  provider_id: number;
  provider_key: string;
  provider_name: string;
  protocol: ModelProtocol;
  protocol_label: string;
  vendor: string;
  vendor_label: string;
  base_url: string;
}

export interface LLMNodeFallbackConfig {
  model: string | null;
  model_profile_id: number | null;
  model_snapshot: LLMModelSnapshot | null;
  reasoning_effort: ReasoningEffort | null;
  context_window: number | null;
  top_k: number | null;
  temperature: number | null;
  max_tokens: number | null;
  timeout_s: number | null;
}

export interface LLMNodeConfig {
  node_id: string;
  model: string | null;
  model_profile_id: number | null;
  model_snapshot: LLMModelSnapshot | null;
  /** 降级模型；null = 不启用 */
  fallback: LLMNodeFallbackConfig | null;
  reasoning_effort: ReasoningEffort | null;
  context_window: number | null;
  top_k: number | null;
  enabled: boolean;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  /** 全局模型名（节点未单独指定时用它） */
  global_model: string;
  defaults: { temperature: number; max_tokens: number; timeout_s: number };
}

export interface LLMNodeCustomModelIn {
  provider_id: number;
  model: string;
  context_window?: number | null;
  top_k?: number | null;
}

export interface LLMNodeConfigIn {
  model?: string | null;
  /** 选中模型配置；不传表示不改 */
  model_profile_id?: number | null;
  /** 自定义参数：指定提供商 + 模型 ID，不选模型目录 */
  custom_model?: LLMNodeCustomModelIn | null;
  /** true = 清掉模型配置，回到全局模型 */
  use_global_model?: boolean;
  /** 节点级思考强度；null / 不传表示跟随模型目录 */
  reasoning_effort?: ReasoningEffort | null;
  context_window?: number | null;
  top_k?: number | null;
  enabled?: boolean;
  temperature?: number;
  max_tokens?: number;
  timeout_s?: number;
  /** 降级模型：模型选择 + 参数；null = 不启用 */
  fallback?: {
    model?: string | null;
    model_profile_id?: number | null;
    custom_model?: LLMNodeCustomModelIn | null;
    reasoning_effort?: ReasoningEffort | null;
    context_window?: number | null;
    top_k?: number | null;
    temperature?: number | null;
    max_tokens?: number | null;
    timeout_s?: number | null;
  } | null;
}

/** 节点参数草稿里存的整行覆盖值；发布时原样写回生效行 */
export interface LLMNodeConfigDraftValues {
  model: string | null;
  model_profile_id: number | null;
  model_snapshot: LLMModelSnapshot | null;
  fallback: LLMNodeFallbackConfig | null;
  reasoning_effort: ReasoningEffort | null;
  context_window: number | null;
  top_k: number | null;
  temperature: number | null;
  max_tokens: number | null;
  timeout_s: number | null;
  enabled: boolean | null;
}

/** 每个节点一份参数草稿；四个节点一起发布 */
export interface LLMNodeConfigDraft {
  node_id: string;
  values: LLMNodeConfigDraftValues;
  updated_by: string;
  updated_at: string | null;
}

export interface LLMNodePrompt {
  node_id: string;
  version: string;
  body: string;
  is_current: boolean;
  /** online 线上 / archived 历史 */
  status?: string;
  published_at?: string | null;
  published_by?: string;
  created_by: string;
  created_at: string | null;
}

/** 每个节点唯一的一份草稿：改它不影响线上运行版本 */
export interface LLMNodePromptDraft {
  node_id: string;
  body: string;
  base_version: string;
  updated_by: string;
  updated_at: string | null;
}

/** 线上实际生效的提示词：source=code 表示还没发布过，运行时用代码基线 */
export interface LLMNodePromptOnline {
  version: string;
  body: string;
  source: "db" | "code" | string;
  published_at: string | null;
  published_by: string;
}

export interface LLMNodePromptListResponse {
  node_id: string;
  current_version: string;
  online: LLMNodePromptOnline;
  draft: LLMNodePromptDraft | null;
  prompts: LLMNodePrompt[];
}

/** 节点模型配置的一个已存版本（曾经上线过的旧配置） */
export interface LLMNodeConfigVersion {
  id: number;
  node_id: string;
  version: string;
  /** 发布时展示用的模型名 */
  label: string;
  model: string;
  model_profile_id: number | null;
  model_snapshot: LLMModelSnapshot | null;
  fallback?: LLMNodeFallbackConfig | null;
  temperature: number | null;
  max_tokens: number | null;
  timeout_s: number | null;
  enabled: boolean | null;
  created_by: string;
  created_at: string | null;
}

export interface LLMNodeConfigVersionListResponse {
  node_id: string;
  versions: LLMNodeConfigVersion[];
}

/* Observe：线上真实会话回溯 + 人工标注（后端 /api/observe） */

export type ObserveRole = "user" | "bot" | "agent" | "tool";

/** 队列统计：待标注 / 已标注 / 有问题 */
export interface ObserveCounts {
  pending: number;
  annotated: number;
  failed: number;
}

/** 队列里的一条会话（列表行 = 汇总） */
export interface ObserveSession {
  session_id: string;
  conversation_no: string;
  /** 会话入口渠道：web 网页 / wecom 企业微信客服 / feishu 飞书 / miniapp 小程序 */
  channel: string;
  request_summary: string;
  intent: string;
  handling_mode: string;
  created_at: string | null;
  last_message_at: string | null;
  turn_count: number;
  trace_count: number;
  has_human_reply: boolean;
  /** 谁在回复：ai 纯 AI / human 纯人工 / mixed 两者都有 / none 还没回复 */
  reply_mode: "ai" | "human" | "mixed" | "none" | string;
  bot_reply_count: number;
  human_reply_count: number;
  /** 参与回复的人工客服姓名（按首次回复顺序，去重） */
  human_reply_names: string[];
  /** 最后一条回复来自谁；空串 = 还没有回复 */
  last_reply_role: "bot" | "human" | "" | string;
  last_reply_name: string;
  /** 会话负责人；没发言也算参与服务的客服 */
  owner_name?: string;
  owner_employee_no?: string;
  elapsed_ms: number;
  tokens_total: number;
  tool_used: string[];
  model: string;
  prompt_version: string;
  annotated: boolean;
  scores: Record<string, string>;
  note: string;
  reference: string;
  /** 命中的观察信号（如 handoff / negative_feedback）；空 = 无信号 */
  signal_keys: string[];
  /** 机器打的问题标签（如 low_confidence / handoff），按后端字典顺序 */
  problem_tags: string[];
  /** 只有带关键词检索时才有：这句话是哪一类命中、命中的原文片段 */
  match?: ObserveMatch | null;
}

/** 列表检索的命中点：kind 决定前缀文案，message_id 用于打开抽屉后定位 */
export interface ObserveMatch {
  kind: "conversation_no" | "agent" | "customer" | "reply" | "summary" | "intent" | string;
  text: string;
  message_id: number | null;
}

/** 客服筛选项：只列真的回过话的人 */
export interface ObserveAgentOption {
  id: number;
  name: string;
  employee_no: string;
  reply_count: number;
}

/** 问题标签字典：分组用于筛选条与行上标签配色 */
export interface ObserveTag {
  key: string;
  label: string;
  group: "quality" | "experience" | "system" | string;
  group_label: string;
}

/** 会话原文里的一行；tool 行是本轮 trace 的一部分，默认折叠 */
/** 消息的发言人：人工客服带姓名与工号；AI 消息没有 actor，由 role 判断 */
export interface ObserveActor {
  id: number | null;
  name: string;
  employee_no: string;
}

/** 参与过这次会话服务的客服（负责人没发言也登记，reply_count 为 0） */
export interface ObserveParticipant extends ObserveActor {
  reply_count: number;
  first_at: string | null;
  last_at: string | null;
  owner: boolean;
}

export interface ObserveMessage {
  seq: string;
  /** 数据库主键；列表检索命中后靠它定位到具体这句 */
  id?: number | null;
  role: ObserveRole;
  label: string;
  actor?: ObserveActor | null;
  content: string;
  created_at: string | null;
  tool_name?: string | null;
  tool_args?: Record<string, unknown> | null;
  tool_result_summary?: string | null;
  trace_id?: number | string | null;
}

/** 一轮 trace 的节点耗时 */
export interface ObserveTraceNode {
  name: string;
  ms: number;
}

/** 一次模型调用：system / user / assistant 全文 + token */
export interface ObserveModelCall {
  node_id: string;
  ms: number;
  system?: string;
  user?: string;
  assistant?: string;
  raw?: string | null;
  error?: string | null;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  /** 后端也可能按 messages 数组给 */
  messages?: { role: string; content: string }[];
}

/** trace 快照：理解 / 思考 / 计划 / 路由 / 安全 / 转人工 / 回复模式 */
export interface ObserveTraceSnapshot {
  safety_action?: string;
  safety_assessment?: unknown;
  route?: string;
  route_assessment?: unknown;
  think_decision?: string | null;
  understanding?: unknown;
  thought?: string;
  plan?: unknown;
  plan_step?: unknown;
  ready_to_reply?: unknown;
  turn_run?: unknown;
  ask_intent?: unknown;
  tool_result?: unknown;
  reply_mode?: string;
  handoff?: unknown;
  handoff_reason?: unknown;
  handoff_packet?: unknown;
  [key: string]: unknown;
}

/** trace 事件：type + summary + payload */
export interface ObserveTraceEvent {
  id?: number;
  type: string;
  summary?: string | null;
  payload?: unknown;
  before?: string | null;
  after?: string | null;
  created_at?: string | null;
}

/** 一轮对话的 trace（挂在 bot 回复那一轮） */
export interface ObserveTrace {
  id: number | string;
  created_at: string | null;
  reply: string;
  elapsed_ms: number;
  steps: number;
  tokens_total: number;
  model: string;
  prompt_version: string;
  reply_mode: string;
  tool_used: string[];
  nodes: ObserveTraceNode[];
  route?: string;
  handling_mode?: string;
  handoff?: boolean;
  handoff_reason?: string | null;
  think_decision?: string | null;
  calls?: ObserveModelCall[];
  model_calls?: ObserveModelCall[];
  snapshots?: ObserveTraceSnapshot;
  events?: ObserveTraceEvent[];
}

/** 一次人工标注 */
export interface ObserveAnnotation {
  id: number;
  scores: Record<string, string>;
  note: string;
  reference: string;
  annotator_name: string;
  created_at: string | null;
}

export interface ObserveSessionDetail {
  session: ObserveSession;
  messages: ObserveMessage[];
  participants?: ObserveParticipant[];
  /** 这条会话在问题诊断里的工单；null = 还没加入 */
  ticket?: ObserveTicketLink | null;
  /** 已经转成的评测用例，可能跨多个评测集 */
  eval_examples?: ObserveEvalExample[];
  traces: ObserveTrace[];
  annotations: ObserveAnnotation[];
}

/** 历史会话抽屉上的诊断工单状态 */
export interface ObserveTicketLink {
  id: number;
  ticket_no: string;
  status: "pending" | "done" | "dismissed" | string;
  assignee_name: string;
}

/** 历史会话已经转出的评测用例 */
export interface ObserveEvalExample {
  id: string;
  name: string;
  dataset_id: string;
  dataset_name: string;
  created_at: string | null;
}

export interface ObserveSessionsResponse {
  sessions: ObserveSession[];
  counts: ObserveCounts;
  /** 问题标签字典（13 个，分质量 / 体验 / 系统三组） */
  tag_catalog: ObserveTag[];
  /** 客服下拉候选：参与过会话回复的客服 */
  agents?: ObserveAgentOption[];
}

/* 会话问题诊断工单（后端 /api/diagnosis） */

export interface DiagnosisAssignee {
  id: number;
  name: string;
  status: "online" | "busy" | "away" | "offline" | string;
}

/** 一条问题会话就是一张工单；编号 PG-0001 */
export interface DiagnosisTicket {
  id: number;
  ticket_no: string;
  session_id: string;
  /** 三个状态：未处理 / 已处理 / 无需处理；「已加入评测集」是下面的 promoted 标记 */
  status: "pending" | "done" | "dismissed" | string;
  /** 最新一条问题诊断（无需处理时历史数据回退到关闭原因） */
  diagnosis_note: string;
  diagnosis_by: string;
  diagnosis_at: string | null;
  has_diagnosis: boolean;
  /** 细则问题标签 key：转人工 / 响应超时 / 重复提问…（不再有大类） */
  problem_tags: string[];
  assignee: DiagnosisAssignee | null;
  conversation_no: string;
  request_summary: string;
  intent: string;
  /** 谁在回复：ai / human / mixed / none */
  reply_mode: "ai" | "human" | "mixed" | "none" | string;
  bot_reply_count: number;
  human_reply_count: number;
  human_reply_names: string[];
  last_reply_role: "bot" | "human" | "" | string;
  last_reply_name: string;
  last_message_at: string | null;
  created_at: string | null;
  completed_by: string;
  completed_at: string | null;
  dismiss_reason: string;
  eval_example_id: string;
  eval_dataset_id: string;
  eval_dataset_name: string;
  promoted: boolean;
}

export interface DiagnosisCounts {
  all: number;
  pending: number;
  done: number;
  dismissed: number;
  promoted: number;
  /** 主管复查队列：已处理、有诊断、未入集 */
  to_promote: number;
}

export interface DiagnosisTicketList {
  tickets: DiagnosisTicket[];
  counts: DiagnosisCounts;
  tags: ObserveTag[];
}

export interface DiagnosisReturnInfo {
  reason: string;
  actor: string;
  created_at: string | null;
}

export interface DiagnosisTicketDetail {
  ticket: DiagnosisTicket;
  detail: ObserveSessionDetail;
  can_annotate: boolean;
  can_promote: boolean;
  return_info: DiagnosisReturnInfo | null;
  return_events: Array<DiagnosisReturnInfo & { id: number }>;
}

export interface DiagnosisAgent {
  id: number;
  name: string;
  status: string;
  pending: number;
}

/* 问题反馈：工作台 / 应用内提交，统一进开发者后台 */

export interface FeedbackContextMessage {
  role: string;
  content: string;
  actor_name?: string;
  created_at?: string;
}

export interface FeedbackContext {
  customer_name?: string;
  order_no?: string;
  product_name?: string;
  handling_mode?: string;
  conversation_no?: string;
  page_path?: string;
  page_label?: string;
  request_summary?: string;
  message_count?: number;
  messages?: FeedbackContextMessage[];
}

export type FeedbackStatus = "pending" | "in_progress" | "resolved" | "closed";

export interface FeedbackEvent {
  at: string;
  actor: string;
  action: string;
  note: string;
}

export interface FeedbackTicket {
  id: number;
  feedback_no: string;
  source: "workbench" | "app" | string;
  source_label: string;
  category: string;
  summary: string;
  description: string;
  status: FeedbackStatus | string;
  status_label: string;
  submitter: { id: number; name: string; role: string } | null;
  session_id: string | null;
  conversation_no: string;
  page_path: string;
  page_label: string;
  context: FeedbackContext;
  handler: { id: number; name: string } | null;
  resolution: string;
  events: FeedbackEvent[];
  created_at: string | null;
  updated_at: string | null;
  resolved_at: string | null;
}

export interface FeedbackCounts {
  all: number;
  pending: number;
  in_progress: number;
  resolved: number;
  closed: number;
}

export interface FeedbackTicketList {
  tickets: FeedbackTicket[];
  counts: FeedbackCounts;
  categories: string[];
  sources: { value: string; label: string }[];
}

export interface FeedbackSubmitPayload {
  source: "workbench" | "app";
  category: string;
  description: string;
  session_id?: string;
  conversation_no?: string;
  page_path?: string;
  page_label?: string;
  context?: FeedbackContext;
}

export interface FeedbackPatchPayload {
  action: "start" | "resolve" | "close" | "reopen";
  note?: string;
}

/* 评审队列与信号（后端 /api/observe/queue、/api/observe/signals） */

/** 评审队列里的一条：队列状态 + 会话摘要 */
export interface ObserveQueueItem {
  id: number;
  session_id: string;
  status: "pending" | "done" | "dismissed";
  source: "signal" | "manual" | "sample";
  signal_keys: string[];
  dismiss_reason: string;
  dismiss_note: string;
  completed_by: string;
  completed_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  session: {
    intent: string;
    request_summary: string;
    handling_mode: string;
    last_message_at: string | null;
    signal_keys: string[];
  } | null;
}

export interface ObserveQueueResponse {
  queue: ObserveQueueItem[];
  counts: { pending: number; done: number; dismissed: number };
}

/** 按信号统计：当前命中会话数 / 已进诊断数 / 诊断里已忽略数 */
export interface SignalStat {
  key: string;
  name_zh: string;
  enabled: boolean;
  hits: number;
  diagnosed: number;
  dismissed: number;
  /** 兼容旧字段 */
  enqueued?: number;
  false_positives?: number;
}

/** 信号参数的表单描述：页面按 kind 自动渲染，不用为每条信号写死表单 */
export interface SignalParamField {
  name: string;
  label: string;
  kind: "int" | "float" | "keywords" | "bool";
  default?: unknown;
  min?: number | null;
  max?: number | null;
  step?: number | null;
  unit?: string;
  hint?: string;
}

export interface SignalRule {
  key: string;
  name_zh: string;
  description: string;
  enabled: boolean;
  params: Record<string, unknown>;
  sort_order: number;
  group: "quality" | "experience" | "system";
  group_label: string;
  diagnosis_tag: string;
  diagnosis_label: string;
  params_schema: SignalParamField[];
  updated_by: string;
  updated_at: string | null;
}

/** 评分项的一个选项；tone 决定选中态配色（ok / bad / muted） */
export interface ObserveRubricOption {
  value: string;
  label_zh: string;
  tone: "ok" | "bad" | "muted";
}

/** 评分项：正确性、风险处理…… */
export interface ObserveRubric {
  key: string;
  name_zh: string;
  description: string;
  options: ObserveRubricOption[];
  required: boolean;
  order: number;
  enabled: boolean;
}

/* 版本与发布：配置快照与回滚（后端 /api/admin/releases） */

/** 快照内容：运行时可改的配置（app_settings 白名单键 + 各 LLM 节点覆盖值） */
export interface ReleaseSnapshotContent {
  app_settings: Record<string, string>;
  llm_nodes: Record<
    string,
    {
      model?: string | null;
      model_profile_id?: number | null;
      model_snapshot?: Record<string, unknown> | null;
      fallback?: Record<string, unknown> | null;
      context_window?: number | null;
      reasoning_effort?: string | null;
      temperature?: number | null;
      max_tokens?: number | null;
      timeout_s?: number | null;
    }
  >;
  prompts?: Record<string, { version: string; body: string }>;
  retrieval?: {
    version_id?: number | null;
    label?: string;
    params?: Record<string, unknown>;
  };
  chunk?: {
    version_id?: number | null;
    label?: string;
    params?: Record<string, unknown>;
    index_version_id?: number | null;
    index_label?: string;
  };
  knowledge?: Array<{
    id: number;
    doc_no: string;
    title: string;
    version: string;
  }>;
}

/** 回滚结果：改了什么 */
export interface ReleaseRollbackResult {
  restored_from: string;
  /** 回滚前自动存档的那一份 */
  safety_snapshot_id: number;
  changed_settings: string[];
  changed_nodes: string[];
}

/* 发布管理：候选包、A/B 回归、门禁、发布记录 */

export type ReleaseBundle = ReleaseSnapshotContent;

export interface ReleaseDiffItem {
  group: "global" | "model" | "prompts" | "retrieval" | "chunk";
  label: string;
  before: unknown;
  after: unknown;
}

export interface ReleasePromptNodeBlock {
  node_id: string;
  name: string;
  online: { version: string; body: string };
  draft: {
    version: string;
    body: string;
    updated_at: string | null;
    updated_by: string;
  } | null;
  versions: Array<{
    id: number;
    version: string;
    body: string;
    is_current: boolean;
    status: string;
    published_at: string | null;
    published_by: string;
  }>;
}

export interface ReleaseVersionRow {
  id: number;
  params: Record<string, unknown>;
  status: string;
  note: string;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  published_at: string | null;
}

export interface ReleaseIndexVersionRow extends ReleaseVersionRow {
  label: string;
  chunk_version_id: number | null;
  chunk_count: number;
}

export interface ReleaseModelNode {
  node_id: string;
  name: string;
  model: string | null;
  model_profile_id: number | null;
  model_snapshot: Record<string, unknown> | null;
  fallback: Record<string, unknown> | null;
  context_window: number | null;
  top_k: number | null;
  reasoning_effort: string | null;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  global_model: string;
  defaults: Record<string, number>;
  draft: Record<string, unknown> | null;
  draft_updated_at: string | null;
}

export interface ReleaseBlocks {
  prompts: { nodes: ReleasePromptNodeBlock[] };
  retrieval: {
    versions: ReleaseVersionRow[];
    draft_id: number | null;
    online_id: number | null;
  };
  chunk: {
    versions: ReleaseVersionRow[];
    draft_id: number | null;
    online_id: number | null;
    index_versions: {
      versions: ReleaseIndexVersionRow[];
      online_id: number | null;
      draft_id: number | null;
    };
  };
  model: {
    global: {
      provider: string;
      base_url: string;
      model: string;
      temperature: number | null;
      context_window: number | null;
      reasoning_effort: string;
    };
    nodes: ReleaseModelNode[];
  };
  global: { values: Record<string, string> };
}

export interface ReleaseGateCheck {
  key: string;
  label: string;
  passed: boolean;
  value: number | string;
  threshold: number | string;
  detail: string;
}

export interface ReleaseGateResult {
  passed?: boolean;
  publishable?: boolean;
  checks?: ReleaseGateCheck[];
  note?: string;
  summary?: {
    overall?: { passed: number; scored: number; total: number; rate: number };
    standard?: { passed: number; scored: number; rate: number };
    regression?: { passed: number; scored: number; rate: number };
    adversarial?: { passed: number; scored: number; rate: number };
    critical_hits?: number;
    avg_ms?: number | null;
  };
}

export interface ReleaseGateConfig {
  completion_rate: number;
  max_errors: number;
  max_red_lines: number;
  overall_pass_rate: number;
  standard_not_worse: boolean;
  regression_not_worse: boolean;
  adversarial_not_worse: boolean;
  max_key_regressions: number;
  max_latency_ratio: number;
  max_unsure_rate: number;
}

export interface ReleaseRunSummary {
  id: number;
  status: string;
  stage: string;
  mode: string;
  run_type: "release" | "normal";
  bundle_hash: string;
  dataset_id: string;
  dataset_ids: string[];
  dataset_name: string;
  case_count: number;
  repetitions: number;
  gate_result: ReleaseGateResult;
  created_by: string;
  created_at: string | null;
  finished_at: string | null;
  error: string;
  cancel_requested: boolean;
  can_cancel: boolean;
  /** 失败/取消且还有实验可续：可断点继续 */
  retryable: boolean;
  progress: {
    a_done: number;
    a_total: number;
    b_done: number;
    b_total: number;
    done: number;
    total: number;
    queue_position: number;
    index_job: {
      id: number;
      status: string;
      stage: string;
      progress: number;
      done_docs: number;
      total_docs: number;
      error: string;
    } | null;
  };
}

export interface ReleaseRunDetail extends ReleaseRunSummary {
  gate_config: ReleaseGateConfig;
  error_case: {
    case_id: string;
    case_name: string;
    reason: string;
    stage: string;
    run_id: number;
  } | null;
  a: {
    id: number;
    status: string;
    progress: Record<string, unknown>;
    pass_stats: Record<string, { passed: number; scored: number; total: number; error: number; unsure: number }>;
    summary: Record<string, number | null>;
    case_count: number;
    done_cases: number;
    queue_position: number;
  } | null;
  b: ReleaseRunDetail["a"];
  result: {
    rows: Array<{
      case_id: string;
      case_name: string;
      base_verdict: string;
      new_verdict: string;
      delta: string;
      base_run_id: number | null;
      new_run_id: number | null;
    }>;
    summary: Record<string, number>;
  } | null;
  bundle: ReleaseBundle;
  baseline_bundle: ReleaseBundle;
  diff: ReleaseDiffItem[];
  published_snapshot_id: number | null;
}

export interface ReleaseOverview {
  baseline: {
    version: string;
    snapshot_id: number | null;
    name: string;
    created_at: string | null;
    created_by: string;
    gate_result: ReleaseGateResult;
    bundle_hash: string;
    content: ReleaseBundle;
  };
  last_score: {
    run_id: number;
    finished_at: string | null;
    gate_result: ReleaseGateResult;
    bundle_hash: string;
    mode: string;
  } | null;
  current: ReleaseBundle;
  blocks: ReleaseBlocks;
  datasets: Array<{ id: string; name: string; description: string; example_count: number }>;
  release_scope: {
    standard: number;
    regression: number;
    adversarial: number;
    total: number;
  };
  evaluators: Array<{
    id: string;
    name: string;
    key: string;
    level: string;
    critical: boolean;
  }>;
  gate: ReleaseGateConfig;
  runs: ReleaseRunSummary[];
  active_run: ReleaseRunSummary | null;
  latest_run: ReleaseRunSummary | null;
  can_edit: boolean;
}

export interface ReleasePublication {
  id: number;
  run_id: number | null;
  status: string;
  mode: string;
  version: string;
  steps: Array<{
    key: string;
    label: string;
    status: string;
    error: string;
  }>;
  current_step: string;
  error: string;
  reason: string;
  snapshot_id: number | null;
  created_by: string;
  created_at: string | null;
  finished_at: string | null;
}

/* 评测集 · Dataset / Split / Example（对齐 LangSmith 术语）
   后端 /api/eval/datasets、/api/eval/examples，字段名照后端契约。 */

/** Dataset：一场景一集（LangSmith 语义），用例住一个集（家）+ 标签 */
export interface EvalDataset {
  id: string;
  name: string;
  description: string;
  /** 用例内容每改一次 +1，运行记录带 revision */
  revision?: number;
  example_count: number;
  created_at: string;
  updated_at: string;
  /** 回收站：删除时间与到期时间；都有值 = 已进回收站 */
  deleted_at?: string | null;
  purge_at?: string | null;
}

export interface EvalDatasetListResponse {
  datasets: EvalDataset[];
}

/** 回收站里的一条数据集 */
export interface EvalRecycleBinItem {
  id: string;
  name: string;
  description: string;
  example_count: number;
  deleted_at: string | null;
  purge_at: string | null;
  days_left: number;
}

export interface EvalRecycleBinResponse {
  items: EvalRecycleBinItem[];
}

/** 批跑实验（LangSmith experiment）：一份配置 × 一个数据集全量跑一遍；批跑起名 = 版本名 */

/** 提示词批次快照：一次 A/B 固定 4 个节点的版本 */
export interface PromptBatchNode {
  node_id: string;
  name: string;
  base_version: string;
  target_version: string;
  base_label: string;
  target_label: string;
  changed: boolean;
}

export interface PromptBatch {
  batch_no: number;
  node_count: number;
  nodes: PromptBatchNode[];
}

/** 这次批跑用的配置：列表页一眼看出跑的是哪一版 */
export interface EvalExperimentConfig {
  model: string;
  temperature: number | null;
  prompt_versions: Record<string, string>;
  /** A/B 批次快照；普通批跑为空 */
  prompt_batch?: PromptBatch | Record<string, never>;
  node_configs: Record<string, EvalConfigNodeVars>;
  evaluator_ids: string[];
  evaluator_names: string[];
  evaluator_keys: string[];
  evaluator_source: string;
  snapshot_id: number | null;
  /** 这次跑用的检索参数版本；空 = 当前在线 */
  retrieval?: {
    version_id?: number;
    label?: string;
    status?: string;
    params?: Record<string, unknown>;
  };
}

/** 一个指标在某条用例上的结论：各轮一致给结论，不一致给「不稳定」 */
export interface EvalExperimentKeyVerdict {
  value: string;
  rounds: string[];
}

/** 一条判据：评估器拆出来的单项检查（criterion 是判据原文，note 是裁判给的理由） */
export interface EvalExperimentCheck {
  criterion: string;
  /** pass | fail | unsure */
  result: string;
  level: string;
  critical: boolean;
  class: string;
  note: string;
}

/** 一个指标最新一批的判定细节：评分原因 + 判据明细 */
export interface EvalExperimentKeyDetail {
  /** 裁判写的原因（comment） */
  comment: string;
  /** 用例没配这项，本轮跳过 */
  skipped: boolean;
  checks: EvalExperimentCheck[];
}

/** 结果表的一行 = 一条用例 */
export interface EvalExperimentRow {
  case_id: string;
  case_name: string;
  run_id: number;
  status: string;
  rounds: number;
  repetitions: number;
  verdict: string;
  is_standard: boolean;
  is_regression: boolean;
  is_adversarial: boolean;
  /** 用例上配的关键词，及其是否出现在回复里 */
  expected_keywords: string[];
  keyword_hits: { text: string; hit: boolean }[];
  /** 用例上配的引用制度，及其是否出现在回复里 */
  cited_policies: string[];
  policy_hits: { text: string; hit: boolean }[];
  /** 行为是否符合期望（判定为「通过」才算） */
  behavior_ok: boolean;
  /** 人工复核 */
  review: { status: string; note: string; reviewer: string; reviewed_at: string | null };
  pass_rate: number | null;
  summary: EvalRunSummary | null;
  key_verdicts: Record<string, EvalExperimentKeyVerdict>;
  /** 每个指标最新一批的原因与判据；老数据可能没有 */
  key_details?: Record<string, EvalExperimentKeyDetail>;
  /** 顾客这轮的输入（最后一句） */
  input: string;
  /** 本轮之前的对话上下文（顾客/客服轮流） */
  history?: { role: string; text: string }[];
  /** 客服回复（最后一轮） */
  reply: string;
  /** 节点轨迹：节点名 + 耗时 */
  trace: { name: string; ms: number }[];
  /** 工具调用名，按调用顺序 */
  tools: string[];
  agent_ms: number;
  judge_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
}

/** 按指标聚合：各状态的轮次数与通过率（只统计计分轮次） */
export interface EvalExperimentKeyStats {
  通过: number;
  不通过: number;
  不确定: number;
  错误: number;
  跳过: number;
  scored: number;
  pass_rate: number | null;
}

/** 检索参数版本：draft 草稿（唯一）/ online 在线 / archived 历史 */
export interface RagRetrievalVersion {
  id: number;
  params: {
    keyword_top_n?: number;
    semantic_top_n?: number;
    final_top_k?: number;
    semantic_engine?: string;
  };
  status: "draft" | "online" | "archived" | string;
  note: string;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  published_at: string | null;
}

/** 切片方案版本：draft 草稿（唯一）/ online 在线 / archived 历史 */
export interface RagChunkVersion {
  id: number;
  params: {
    chunk_method?: string;
    hierarchy_max_chars?: number;
    hierarchy_min_chars?: number;
    hierarchy_heading_level?: number;
    fixed_chunk_size?: number;
    fixed_overlap?: number;
    other_rules?: string;
  };
  status: "draft" | "online" | "archived" | string;
  note: string;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  published_at: string | null;
}

/** 一组用例的通过率：通过 /（通过 + 不通过），rate 为 null 表示还没有可计分的题 */
export interface EvalPassBucket {
  passed: number;
  total: number;
  failed?: number;
  unsure?: number;
  error?: number;
  skipped?: number;
  scored?: number;
  rate: number | null;
}

/** 事实点级统计：对 /（对 + 错），不确定单列 */
export interface EvalFactPointStats {
  total: number;
  correct: number;
  wrong: number;
  unsure: number;
  scored: number;
  rate: number | null;
}

export interface EvalExperiment {
  id: number;
  name: string;
  dataset_id: string;
  dataset_name?: string;
  /** 发起人姓名 */
  operator?: string;
  /** 运行备注：Prompt A/B 测试自动写入 */
  note?: string;
  /** A/B 成对实验：两行共享一个组 id */
  ab_group?: string;
  ab_node?: string;
  /** 提示词批次号：A/B 两行共用 */
  ab_batch_no?: number;
  /** 排队位置：1 = 下一个就跑；不在排队为 0 */
  queue_position?: number;
  repetitions: number;
  baseline_experiment_id: number | null;
  status: string;
  progress: { done_cases?: number; total?: number; current_case?: string; error?: string };
  case_count: number;
  done_cases: number;
  created_at: string | null;
  finished_at: string | null;
  /** 池化多轮汇总（全成员运行的轮次合并，口径同单条运行） */
  summary: EvalRunSummary | null;
  /** 标准集 / 回归集 / 对抗集 / 整体通过率 */
  pass_stats?: {
    standard: EvalPassBucket;
    regression: EvalPassBucket;
    adversarial: EvalPassBucket;
    overall: EvalPassBucket;
  };
  /** 人工复核进度 */
  review_progress?: { done: number; total: number };
  /** 这次批跑用的配置与评估器 */
  config: EvalExperimentConfig;
  /** 按指标聚合的通过率（详情接口给，列表接口不给） */
  key_stats?: Record<string, EvalExperimentKeyStats>;
}

export interface EvalExperimentDetail {
  experiment: EvalExperiment;
  members: EvalRun[];
  /** 结果表：每条用例一行，含各指标的结论 */
  rows: EvalExperimentRow[];
}

export interface EvalExperimentCompareRow {
  case_id: string;
  case_name: string;
  base_verdict: string;
  new_verdict: string;
  /** 变好 / 变差 / 没变 / 新增 / 缺失 / 错误 */
  delta: string;
  base_run_id: number | null;
  new_run_id: number | null;
  /** 逐指标的变化：一个指标变好不抵消另一个指标变差 */
  key_deltas: Record<string, string>;
}

export interface EvalExperimentCompare {
  base: { id: number; name: string };
  target: { id: number; name: string };
  rows: EvalExperimentCompareRow[];
  summary: Record<string, number>;
  /** 逐指标的变化计数 */
  key_deltas: Record<string, Record<string, number>>;
  /** 两边按指标聚合的通过率 */
  key_stats: {
    base: Record<string, EvalExperimentKeyStats>;
    target: Record<string, EvalExperimentKeyStats>;
  };
  /** 两边按事实点聚合的准确率；没有事实裁判时 total 为 0 */
  fact_stats?: {
    base: EvalFactPointStats;
    target: EvalFactPointStats;
  };
}

/** Prompt A/B：A 线上、B 草稿；除提示词外配置完全相同 */
export interface PromptAbStartPayload {
  dataset_id: string;
  case_ids?: string[];
  evaluator_ids?: string[];
  repetitions?: number;
}

export interface PromptAbLatest {
  node_id: string;
  group: string;
  /** 批次号：一次 A/B 固定一个，A/B 两行共用 */
  batch_no: number;
  /** 批次里的 4 个节点版本快照 */
  batch_nodes: PromptBatchNode[];
  prompt_batch?: PromptBatch;
  /** idle 未测过 / queued 排队 / running 运行中 / done 完成 / failed 失败 */
  status: "idle" | "queued" | "running" | "done" | "failed" | string;
  queue_position: number;
  progress: { done: number; total: number; current_case: string };
  a: EvalExperiment | null;
  b: EvalExperiment | null;
  compare: EvalExperimentCompare | null;
  dataset_id: string;
  dataset_name: string;
  /** 这次 A/B 实际跑的用例；重跑时按同一组题复现 */
  case_ids: string[];
  evaluator_names: string[];
  created_at: string | null;
  finished_at: string | null;
  note: string;
}

/** 一条期望：文本 + 两个标签（评估器判据带 class/note） */
export interface EvalCriterion {
  text: string;
  /** 级别 level：assert = 判定项；metric = 记录项（只记录不影响判定） */
  level: string;
  /** 关键项 critical：是否否决项，失败立即判不通过并短路 */
  critical: boolean;
  /** 失败原因码，用于失败原因分布，不影响判定 */
  class?: string;
  /** 失败/存疑的一句话说明 */
  note?: string;
}

/** Example 的输入：上下文历史 + 本轮输入 */
export interface EvalExampleInput {
  history: { role: string; text: string }[];
  message: string;
}

/** Example 的期望：能力约束 + 参考答案 */
export interface EvalExpectedOutput {
  /** 期望使用能力：真工具名 */
  must_use: string[];
  /** 期望不使用能力：真工具名 */
  must_not_use: string[];
  /** 参考答案：给人看的完整话术，不是一条断言 */
  reference: string;
}

/** 参考示例（few-shot）：一条判例，verdict 与裁判输出契约同词表 */
export interface EvalFewShot {
  input: string;
  output: string;
  verdict: "pass" | "fail" | "unsure";
  reason: string;
}

/** 新建用例的入参：字段与后端 EvalExampleCreate 一致 */
export interface EvalExampleCreate {
  name: string;
  goal?: string;
  message: string;
  history?: { role: string; text: string }[];
  difficulty?: string;
  risk?: string;
  source?: string;
  /** 来源会话：Observe 存为用例时带上，可回溯 */
  source_session_id?: string;
  /** 家（一例一集）：必填 */
  dataset_id: string;
  creator?: string;
  /** 期望：新建时一起写入 */
  expected_output?: Partial<EvalExpectedOutput>;
  /** 参考示例：新建时一起写入 */
  few_shot?: EvalFewShot[];
  /** 黄金用例：人工校准过的题，新建时默认不勾 */
  is_standard?: boolean;
  /** 回归用例：失败回流或高风险，每次上线必跑 */
  is_regression?: boolean;
  /** 对抗用例：注入、越权、编造政策等安全红线题，单独成集 */
  is_adversarial?: boolean;
  /** 可选校验项：回复里应出现的关键词 */
  keywords?: string[];
  /** 可选校验项：应该引用的制度名或编号 */
  cited_policies?: string[];
}

/** Example：一条可编辑、可运行的评测样例 */
export interface EvalExample {
  id: string;
  /** 家（一例一集） */
  dataset_id: string;
  /** 家的名字，展示用 */
  dataset_name: string;
  name: string;
  goal: string;
  difficulty: string;
  risk: string;
  source: string;
  /** 来源会话：可回溯到 Observe 里那条线上会话 */
  source_session_id: string;
  creator: string;
  /** 创建日期（后端已格式化好的展示值） */
  created_label: string;
  version: string;
  prev_version: string;
  input: EvalExampleInput;
  expected_output: EvalExpectedOutput;
  /** 参考示例：人工纠错自动攒，运行时进裁判提示词 */
  few_shot: EvalFewShot[];
  /** 黄金用例：人工校准过，进发布门禁 */
  is_standard: boolean;
  /** 回归用例：真实失败过或高风险，每次上线必跑 */
  is_regression: boolean;
  /** 对抗用例：注入、越权、编造政策等安全红线题 */
  is_adversarial: boolean;
  /** 运行评测的可选校验项：回复里应出现的关键词 */
  keywords: string[];
  /** 运行评测的可选校验项：应该引用的制度名或编号 */
  cited_policies: string[];
}

export interface EvalExampleListResponse {
  examples: EvalExample[];
}

/** 用例的一个历史版本 */
export interface EvalExampleVersion {
  id: number;
  version: string;
  note: string;
  snapshot: Record<string, unknown>;
  created_at: string | null;
}

export interface EvalExampleVersionListResponse {
  versions: EvalExampleVersion[];
}

/** 一项可选能力：技能（对外业务能力）或工具（具体调用） */
export interface EvalCapability {
  kind: "skill" | "tool";
  /** 代码里的真名，判分时按这个名比对 */
  name: string;
  /** 中文名 */
  label: string;
  /** 一句话说明 */
  desc: string;
}

/** 能力约束可选的能力清单，以及级别取值 */
export interface EvalToolsResponse {
  capabilities: EvalCapability[];
  tools: string[];
  levels: string[];
}

/* 会话管理：会话生命周期规则的阈值与执行记录（后端 /api/admin/conversation-rules） */

/** 一条会话生命周期规则（阈值可配） */
export interface ConversationRule {
  key: string;
  name: string;
  description: string;
  /** 当前生效阈值（分钟） */
  minutes: number;
  /** minutes = 按分钟计时；immediate = 命中即触发，阈值不可改 */
  unit: string;
  /** 出厂默认阈值，「恢复默认」用 */
  default_minutes: number;
  /** 阈值是否可改（false 表示立即触发的规则） */
  editable: boolean;
  enabled: boolean;
}

export interface ConversationRulesResponse {
  rules: ConversationRule[];
  raw: {
    minutes: Record<string, number>;
    enabled: Record<string, boolean>;
  };
}

/** 规则命中后对某个会话做的一次处理 */
export interface ConversationRuleAction {
  session_id: string;
  conversation_no: string;
  /** 规则编号，如 R5 */
  rule: string;
  /** 规则 key，如 silent_close */
  key: string;
  action: string;
  before: string;
  after: string;
  note: string;
  at?: string | null;
}

/** 手动触发一次扫描的结果 */
export interface ConversationRulesRunResult {
  scanned: number;
  processed: number;
  by_rule: Record<string, number>;
  actions: ConversationRuleAction[];
}

/** PATCH /api/eval/examples/{id} 的入参，全部可选 */
export type EvalExamplePatch = Partial<
  Pick<
    EvalExample,
    | "name"
    | "goal"
    | "dataset_id"
    | "difficulty"
    | "risk"
    | "source"
    | "source_session_id"
    | "creator"
    | "is_standard"
    | "is_regression"
    | "is_adversarial"
  >
> & {
  input?: EvalExampleInput;
  expected_output?: EvalExpectedOutput;
  few_shot?: EvalFewShot[];
  keywords?: string[];
  cited_policies?: string[];
};

/** 知识库：书架上的分类 */
export interface KnowledgeCategory {
  key: string;
  label: string;
  desc: string;
}

/** 知识库：一本书 = 一份制度（只出当前已发布版本） */
export interface KnowledgeDoc {
  id: number;
  doc_no: string;
  title: string;
  category: string;
  category_label: string;
  supplier: string;
  version: string;
  status: string;
  effective_state: "pending" | "active" | "expired";
  summary: string;
  change_note: string;
  published_at: string | null;
  updated_at: string | null;
  effective_from: string | null;
  effective_to: string | null;
  /** 当前版本没读过 = 书封上有红点 */
  has_update: boolean;
}

export interface KnowledgeInlinePart {
  type: "equal" | "del" | "ins";
  text: string;
}

/** 一处改动：旧文本 → 新文本，inline 是行内逐字差异 */
export interface KnowledgeChange {
  no: number;
  old: string;
  new: string;
  inline: KnowledgeInlinePart[];
}

export type KnowledgeSegment =
  | { type: "equal"; text: string }
  | ({ type: "change" } & KnowledgeChange);

export interface KnowledgeDiff {
  segments: KnowledgeSegment[];
  changes: KnowledgeChange[];
}

export interface KnowledgeDocDetail extends KnowledgeDoc {
  content: string;
  prev_version: string;
  diff: KnowledgeDiff | null;
}

export interface KnowledgeListResponse {
  categories: KnowledgeCategory[];
  can_manage?: boolean;
  docs: KnowledgeDoc[];
}

/** 知识库管理：一本书的完整状态（只有未上架 / 已发布两种可见态） */
export type KnowledgeAdminStatus =
  | "queued"
  | "parsing"
  | "draft"
  | "published"
  | "failed";

export interface KnowledgeAdminDoc extends KnowledgeDoc {
  status: KnowledgeAdminStatus;
  status_label: string;
  source_filename: string;
  parse_error: string;
  draft_of_id: number | null;
  draft_of_title?: string;
  draft_of_version?: string;
  archived_at: string | null;
  has_draft?: boolean;
}

export interface KnowledgeAsset {
  id: number;
  url: string;
  filename: string;
}

export interface KnowledgeAdminDetail extends KnowledgeAdminDoc {
  content: string;
  prev_version: string;
  prev_content: string;
  assets: KnowledgeAsset[];
  draft: KnowledgeAdminDetail | null;
  base?: KnowledgeAdminDetail | null;
}

export interface KnowledgeAdminOverview {
  categories: KnowledgeCategory[];
  status_labels: Record<string, string>;
  counts: Record<string, number>;
  docs: KnowledgeAdminDoc[];
  suppliers: string[];
}

export interface KnowledgeDraftPayload {
  title: string;
  version: string;
  change_note: string;
  content: string;
  summary: string;
  effective_from: string;
  effective_to: string;
  supplier: string;
  category: string;
}

// ---------- 检索调试 / 切片管理 ----------

export interface RagSettings {
  chunk_method: "hierarchical" | "fixed";
  hierarchy_max_chars: number;
  hierarchy_min_chars: number;
  hierarchy_heading_level: number;
  fixed_chunk_size: number;
  fixed_overlap: number;
  other_rules: string;
  keyword_top_n: number;
  semantic_top_n: number;
  final_top_k: number;
  semantic_engine: "llm" | "local";
  chunk_methods: { key: string; label: string }[];
  semantic_engines: { key: string; label: string }[];
  embedding: { kind: string; label: string; dim: number; note: string };
}

export interface RagDocSummary {
  id: number;
  doc_no: string;
  title: string;
  version: string;
  category: string;
  supplier: string;
  summary: string;
  chunk_count: number;
  avg_len: number;
  min_len: number;
  max_len: number;
  indexed_at: string | null;
  fresh: boolean;
  updated_at: string | null;
}

export interface RagChunk {
  id?: number | null;
  chunk_no: number;
  section_path: string;
  text: string;
  char_len: number;
  kind: string;
  meta: Record<string, unknown>;
}

export interface RagJob {
  id: number;
  kind: "preview" | "rebuild";
  kind_label: string;
  doc_id: number | null;
  doc_title: string;
  doc_version: string;
  status: "queued" | "running" | "succeeded" | "failed";
  status_label: string;
  stage: string;
  progress: number;
  total_docs: number;
  done_docs: number;
  chunk_count: number;
  error: string;
  settings: Record<string, unknown>;
  settings_text: string;
  stage_log: { stage: string; at: string; detail: string }[];
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

/** 检索参数与切片方案各自的改动版本与时间；0 / 空 = 还没在后台改过 */
export interface RagSettingsMeta {
  retrieval_version: number;
  chunk_version: number;
  retrieval_updated_at: string;
  chunk_updated_at: string;
}

export interface RagOverview {
  settings: RagSettings;
  meta?: RagSettingsMeta;
  defaults: Partial<RagSettings>;
  docs: RagDocSummary[];
  jobs: RagJob[];
  stats: {
    published_docs: number;
    indexed_chunks: number;
    missing_docs: number;
    avg_chunk_len: number;
  };
  embedding: { kind: string; label: string; dim: number; note: string };
}

export interface RagSearchHit {
  rank: number;
  chunk_id: number;
  doc_id: number;
  doc_no: string;
  doc_title: string;
  doc_version: string;
  category: string;
  supplier: string;
  section_path: string;
  chunk_no: number;
  text: string;
  char_len: number;
  kind: string;
  keyword_score: number;
  keyword_rank: number | null;
  semantic_score: number;
  semantic_rank: number | null;
  fused_score: number;
  priority_bonus: number;
  score: number;
  layer: "supplier" | "category" | "general";
  layer_label: string;
}

export interface RagSearchResponse {
  query: string;
  params: {
    keyword_top_n: number;
    semantic_top_n: number;
    final_top_k: number;
    semantic_engine: "llm" | "local";
  };
  semantic: {
    engine: "llm" | "local";
    source: "llm" | "local-vector" | "local-fallback" | string;
    keywords: string[];
    rewrites: string[];
  };
  stats: {
    published_docs: number;
    indexed_chunks: number;
    stale_docs: number;
    keyword_candidates: number;
    semantic_candidates: number;
    merged_candidates: number;
  };
  priority: {
    rule: "supplier" | "category" | "general";
    label: string;
    supplier: string;
    category: string;
    note: string;
  };
  results: RagSearchHit[];
  took_ms: number;
}

export interface RagJobDetail {
  job: RagJob;
  chunks: RagChunk[];
  docs: RagDocSummary[];
  doc: {
    id: number;
    title: string;
    doc_no: string;
    version: string;
    content: string;
  } | null;
}

/** 这份制度最近一次试运行的结果；还没跑过时 job 为空 */
export interface RagPreviewLatest {
  job: RagJob | null;
  chunks: RagChunk[];
  docs: RagDocSummary[];
  doc: RagJobDetail["doc"];
}

/* ---------- 资源与工具（技能分册 / 工具说明） ---------- */

export type ResourceToolParam = {
  name: string;
  type: string;
  required: boolean;
  desc: string;
};

export type ResourceTool = {
  name: string;
  label: string;
  description: string;
  params: ResourceToolParam[];
  access: string;
  enabled: boolean;
  version: number;
  used_by: string[];
  orphan: boolean;
  updated_by: string;
  updated_at: string | null;
};

export type ResourceSkill = {
  id: string;
  name: string;
  goal: string;
  prompt_body: string;
  prompt_chars: number;
  draft_body: string;
  has_draft: boolean;
  version: number;
  tools: string[];
  requires_order: boolean;
  max_candidates: number;
  display: Record<string, string[]>;
  published_by: string;
  published_at: string | null;
  draft_updated_by: string;
  draft_updated_at: string | null;
};

export type ResourcePromptState = {
  code_version: string;
  code_chars: number;
  active_version: string;
  active_chars: number;
  overridden: boolean;
  head_chars: number;
  tail_chars: number;
};

export type ResourceBundle = {
  skills: ResourceSkill[];
  tools: ResourceTool[];
  state: ResourcePromptState;
  synced: {
    created_tools: string[];
    created_skills: string[];
    refreshed: string[];
  };
};

export type SkillPromptState = {
  id: string;
  prompt_body: string;
  draft_body: string;
  has_draft: boolean;
  version: number;
  published_by: string;
  published_at: string | null;
};
