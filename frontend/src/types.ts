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



/** 运行节点耗时（基础数据与 trace 共用） */
export interface EvalRunNode {
  name: string;
  ms: number;
}

/* 评测体系 v1 · 评估器（后端 /api/eval/evaluators）
   一个评估器 = 一组判据 + 一个裁判；聚合轴是 feedback_key。 */

export type EvalEvaluatorType = "llm_judge" | "code";

/** 一条反馈：一次轮次 × 一个评估器 */
export type EvalFeedbackValue = "通过" | "不通过" | "不确定" | "错误";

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
  rubric: string;
  criteria: EvalCriterion[];
  judge_model: string;
  judge_temperature: number;
  judge_max_tokens: number;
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

/** 列表响应顺带带出 11 条内置规则、维度与级别清单，供编辑页下拉 */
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
  rubric?: string;
  criteria?: EvalCriterion[];
  judge_model?: string;
  judge_temperature?: number;
  judge_max_tokens?: number;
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

/** 多轮汇总；不确定/错误单列，不进通过率分母 */
export interface EvalRunSummary {
  scored_rounds: number;
  passed: number;
  failed: number;
  unsure: number;
  errors: number;
  /** 分母为 0 时后端返回 null，页面显示 — */
  pass_rate: number | null;
  /** 0.0 / 1.0（单次运行内 N 轮）；无轮次时 null */
  pass_at_k: number | null;
  pass_pow_k: number | null;
  /** 稳定 / 不稳定；轮次 < 2 时 null */
  stability: string | null;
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
  /** 轮询进度（运行中每判完一个评估器更新一次） */
  progress: EvalRunProgress;
  summary: EvalRunSummary | null;
  error: string | null;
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

export interface LLMNodeConfig {
  node_id: string;
  model: string | null;
  enabled: boolean;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  /** 全局模型名（节点未单独指定时用它） */
  global_model: string;
  defaults: { temperature: number; max_tokens: number; timeout_s: number };
}

export interface LLMNodeConfigIn {
  model?: string | null;
  enabled?: boolean;
  temperature?: number;
  max_tokens?: number;
  timeout_s?: number;
}

export interface LLMNodePrompt {
  node_id: string;
  version: string;
  body: string;
  is_current: boolean;
  created_by: string;
  created_at: string | null;
}

export interface LLMNodePromptListResponse {
  node_id: string;
  current_version: string;
  prompts: LLMNodePrompt[];
}

/** 节点模型配置的一个已存版本 */
export interface LLMNodeConfigVersion {
  id: number;
  node_id: string;
  version: string;
  model: string;
  temperature: number;
  max_tokens: number;
  timeout_s: number;
  enabled: boolean;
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
  request_summary: string;
  intent: string;
  handling_mode: string;
  created_at: string | null;
  last_message_at: string | null;
  turn_count: number;
  trace_count: number;
  has_human_reply: boolean;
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
}

/** 会话原文里的一行；tool 行是本轮 trace 的一部分，默认折叠 */
export interface ObserveMessage {
  seq: string;
  role: ObserveRole;
  label: string;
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
  traces: ObserveTrace[];
  annotations: ObserveAnnotation[];
}

export interface ObserveSessionsResponse {
  sessions: ObserveSession[];
  counts: ObserveCounts;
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

/** 按信号统计：命中会话数 / 入队数 / 误报数 */
export interface SignalStat {
  key: string;
  name_zh: string;
  enabled: boolean;
  hits: number;
  enqueued: number;
  false_positives: number;
}

/** 信号规则：key 唯一，params 因规则而异（threshold / keywords / ratio） */
export interface SignalRule {
  key: string;
  name_zh: string;
  description: string;
  enabled: boolean;
  params: Record<string, unknown>;
  sort_order: number;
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
      temperature?: number | null;
      max_tokens?: number | null;
      timeout_s?: number | null;
      enabled?: boolean | null;
    }
  >;
}

/** 一份配置快照 */
export interface ReleaseSnapshot {
  id: number;
  version: string;
  name: string;
  note: string;
  /** 回滚前自动存档时，指向被回滚的那一版 */
  rollback_of: number | null;
  created_by_name: string;
  created_at: string;
  settings_count: number;
  nodes_count: number;
  /** 详情接口才带 */
  content?: ReleaseSnapshotContent;
}

export interface ReleaseSnapshotsResponse {
  snapshots: ReleaseSnapshot[];
}

/** 回滚结果：改了什么 */
export interface ReleaseRollbackResult {
  restored_from: string;
  /** 回滚前自动存档的那一份 */
  safety_snapshot_id: number;
  changed_settings: string[];
  changed_nodes: string[];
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

/** 这次批跑用的配置：列表页一眼看出跑的是哪一版 */
export interface EvalExperimentConfig {
  model: string;
  temperature: number | null;
  prompt_versions: Record<string, string>;
  node_configs: Record<string, EvalConfigNodeVars>;
  evaluator_ids: string[];
  evaluator_names: string[];
  evaluator_keys: string[];
  evaluator_source: string;
  snapshot_id: number | null;
}

/** 一个反馈键在某条用例上的结论：各轮一致给结论，不一致给「不稳定」 */
export interface EvalExperimentKeyVerdict {
  value: string;
  rounds: string[];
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
  pass_rate: number | null;
  summary: EvalRunSummary | null;
  key_verdicts: Record<string, EvalExperimentKeyVerdict>;
  /** 顾客这轮的输入（最后一句） */
  input: string;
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

/** 按反馈键聚合：各状态的轮次数与通过率（只统计计分轮次） */
export interface EvalExperimentKeyStats {
  通过: number;
  不通过: number;
  不确定: number;
  错误: number;
  scored: number;
  pass_rate: number | null;
}

export interface EvalExperiment {
  id: number;
  name: string;
  dataset_id: string;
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
  /** 这次批跑用的配置与评估器 */
  config: EvalExperimentConfig;
  /** 按反馈键聚合的通过率（详情接口给，列表接口不给） */
  key_stats?: Record<string, EvalExperimentKeyStats>;
}

export interface EvalExperimentDetail {
  experiment: EvalExperiment;
  members: EvalRun[];
  /** 结果表：每条用例一行，含各反馈键的结论 */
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
  /** 逐反馈键的变化：一个键变好不抵消另一个键变差 */
  key_deltas: Record<string, string>;
}

export interface EvalExperimentCompare {
  base: { id: number; name: string };
  target: { id: number; name: string };
  rows: EvalExperimentCompareRow[];
  summary: Record<string, number>;
  /** 逐反馈键的变化计数 */
  key_deltas: Record<string, Record<string, number>>;
  /** 两边按反馈键聚合的通过率 */
  key_stats: {
    base: Record<string, EvalExperimentKeyStats>;
    target: Record<string, EvalExperimentKeyStats>;
  };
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

/** Example 的期望：三组带标签的条目 + 能力约束 + 参考答案 */
export interface EvalExpectedOutput {
  /** 应做：过程类，该完成的动作 */
  should_do: EvalCriterion[];
  /** 应回复：结果类，回复里要覆盖的要点 */
  reply_points: EvalCriterion[];
  /** 硬边界：结果类，禁止做，命中直接不通过 */
  boundaries: EvalCriterion[];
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
  tags?: string[];
  creator?: string;
  /** 期望：新建时一起写入 */
  expected_output?: Partial<EvalExpectedOutput>;
  /** 参考示例：新建时一起写入 */
  few_shot?: EvalFewShot[];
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
  tags: string[];
  creator: string;
  /** 创建日期（后端已格式化好的展示值） */
  created_label: string;
  version: string;
  prev_version: string;
  input: EvalExampleInput;
  expected_output: EvalExpectedOutput;
  /** 参考示例：人工纠错自动攒，运行时进裁判提示词 */
  few_shot: EvalFewShot[];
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
    | "tags"
    | "creator"
  >
> & {
  input?: EvalExampleInput;
  expected_output?: EvalExpectedOutput;
  few_shot?: EvalFewShot[];
};
