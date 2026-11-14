import type {
  Agent,
  BehaviorSettings,
  BehaviorSettingsIn,
  ChatDebugResponse,
  ChatPoll,
  ChatResult,
  ConversationDetail,
  ConversationListItem,
  ConversationRulesResponse,
  ConversationRulesRunResult,
  ConversationSummary,
  DemoScenario,
  DemoState,
  DemoStepResult,
  EvalCaseRunHistoryResponse,
  EvalConfigNodeVars,
  EvalConfigSnapshot,
  EvalDataset,
  EvalDatasetListResponse,
  EvalExperiment,
  EvalExperimentCompare,
  EvalExperimentDetail,
  EvalEvaluator,
  EvalEvaluatorIn,
  EvalEvaluatorListResponse,
  EvalEvaluatorPreviewIn,
  EvalEvaluatorPreviewResponse,
  EvalExample,
  EvalExampleCreate,
  EvalExampleListResponse,
  EvalExamplePatch,
  EvalExampleVersionListResponse,
  EvalFeedbackCorrectIn,
  EvalFeedbackCorrectResponse,
  EvalFeedbackListResponse,
  EvalLatestRunsResponse,
  EvalRun,
  EvalRunConfig,
  EvalRunHistoryResponse,
  EvalRunRepetition,
  EvalRunRequest,
  EvalRunSubmitResponse,
  EvalRunTraceResponse,
  EvalRecycleBinResponse,
  EvalToolsResponse,
  LLMNodeConfig,
  LLMNodeConfigIn,
  LLMNodePrompt,
  LLMNodePromptListResponse,
  EvidenceUploadResult,
  Message,
  ModelSettings,
  ModelSettingsIn,
  ObserveAnnotation,
  ObserveQueueResponse,
  ObserveRubric,
  ObserveRubricOption,
  ObserveSessionDetail,
  ObserveSessionsResponse,
  SignalRule,
  SignalStat,
  ProductDetail,
  ReleaseRollbackResult,
  ReleaseSnapshot,
  ReleaseSnapshotContent,
  ReleaseSnapshotsResponse,
  Ticket,
  User,
} from "./types";

const TOKEN_KEY = "ttzm_token";
const USER_KEY = "ttzm_user";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function loadUser(): User | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export function saveAuth(token: string, user: User): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearAuth(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers ?? {});
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  Object.entries(authHeaders()).forEach(([key, value]) => headers.set(key, value));
  const response = await fetch(`/api${path}`, { ...init, headers });
  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!response.ok) {
    let detail = (data as { detail?: unknown } | null)?.detail;
    if (typeof detail !== "string") detail = response.statusText;
    if (response.status === 401) clearAuth();
    throw new ApiError(response.status, String(detail || "请求失败"));
  }
  return data as T;
}

async function downloadPath(path: string, filename: string): Promise<void> {
  const response = await fetch(`/api${path}`, { headers: authHeaders() });
  if (!response.ok) {
    throw new ApiError(response.status, `下载失败：${response.statusText}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export const api = {
  async login(email: string, password: string): Promise<{ access_token: string; user: User }> {
    return request("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  me(): Promise<User> {
    return request("/auth/me");
  },

  chat(sessionId: string | null, message: string): Promise<ChatResult> {
    return request("/chat", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, message }),
    });
  },

  history(sessionId: string, afterId?: number): Promise<ChatPoll> {
    const query = afterId != null ? `?after_id=${afterId}` : "";
    return request(`/chat/${encodeURIComponent(sessionId)}${query}`);
  },

  getChatDebug(sessionId: string, limit = 10): Promise<ChatDebugResponse> {
    return request(`/chat/${encodeURIComponent(sessionId)}/debug?limit=${limit}`);
  },

  /** 评测集：异步跑一条用例（用例 × 配置 × N 轮），立即返回 run_id，前端轮询 */
  submitEvalRun(payload: EvalRunRequest): Promise<EvalRunSubmitResponse> {
    return request("/eval/run-case", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 单次测试的配置默认值：当前生效模型/温度/提示词版本 + 该用例可选评估器 + 逐节点配置 */
  getEvalRunConfig(caseId?: string, datasetId?: string): Promise<EvalRunConfig> {
    const query = new URLSearchParams();
    if (caseId) query.set("case_id", caseId);
    if (datasetId) query.set("dataset_id", datasetId);
    const suffix = query.toString();
    return request(`/eval/run-config${suffix ? `?${suffix}` : ""}`);
  },

  /** 已有运行配置快照（4 个节点的全部变量存成一份） */
  getEvalRunConfigSnapshots(): Promise<{ snapshots: EvalConfigSnapshot[] }> {
    return request("/eval/run-config/snapshots");
  },

  /** 把 4 个节点的全部变量存成一份快照 */
  createEvalRunConfigSnapshot(payload: {
    name: string;
    nodes: Record<string, EvalConfigNodeVars>;
    repetitions?: number;
  }): Promise<{ snapshot: EvalConfigSnapshot }> {
    return request("/eval/run-config/snapshots", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 删一份运行配置快照 */
  deleteEvalRunConfigSnapshot(snapshotId: number): Promise<{ deleted: number }> {
    return request(`/eval/run-config/snapshots/${snapshotId}`, { method: "DELETE" });
  },

  /** 某次运行的当前状态、进度与多轮汇总（轮询用） */
  getEvalRun(runId: number): Promise<{ run: EvalRun }> {
    return request(`/eval/runs/${runId}`);
  },

  /** 某次运行的逐轮明细（含每轮各评估器反馈） */
  getEvalRunRepetitions(runId: number): Promise<{ repetitions: EvalRunRepetition[] }> {
    return request(`/eval/runs/${runId}/repetitions`);
  },

  /** 某轮的完整 trace（节点、工具、模型调用、token、事件） */
  getEvalRunTrace(runId: number, repetition: number): Promise<EvalRunTraceResponse> {
    return request(`/eval/runs/${runId}/trace/${repetition}`);
  },

  /** 删一次运行：连同轮次与判定记录一起删 */
  deleteEvalRun(runId: number): Promise<{ deleted: number }> {
    return request(`/eval/runs/${runId}`, { method: "DELETE" });
  },

  /** 按轮重判：只换判据，不重跑 agent；新增一批反馈，不覆盖历史 */
  rescoreRepetition(
    repetitionId: number,
    evaluatorIds: string[],
  ): Promise<{ repetition: EvalRunRepetition }> {
    return request(`/eval/repetitions/${repetitionId}/rescore`, {
      method: "POST",
      body: JSON.stringify({ evaluator_ids: evaluatorIds }),
    });
  },

  /** 人工纠错：落一条 human 反馈（新批次），并把判例攒进用例参考示例 */
  correctEvalFeedback(
    feedbackId: number,
    payload: EvalFeedbackCorrectIn,
  ): Promise<EvalFeedbackCorrectResponse> {
    return request(`/eval/feedbacks/${feedbackId}/correct`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 某道用例的运行历史（v1 多轮模型） */
  getEvalCaseRunHistory(caseId: string, limit = 20): Promise<EvalCaseRunHistoryResponse> {
    return request(
      `/eval/cases/${encodeURIComponent(caseId)}/runs?limit=${limit}`,
    );
  },

  /** 跨用例的最近运行记录（v1 多轮模型） */
  getEvalRunHistory(limit = 50): Promise<EvalRunHistoryResponse> {
    return request(`/eval/runs?limit=${limit}`);
  },

  /** 每道用例最近一次运行（v1 多轮模型，用于总览） */
  getEvalLatestRuns(): Promise<EvalLatestRunsResponse> {
    return request("/eval/cases/latest");
  },

  /** 实验 · 批跑：一份配置 × 一个数据集全量跑一遍（批跑起名 = 版本名） */
  createEvalExperiment(payload: {
    name: string;
    dataset_id: string;
    repetitions?: number;
    baseline_experiment_id?: number | null;
    /** 本次用的评估器；不传 = 数据集挂载的默认判定组 */
    evaluator_ids?: string[];
    /** 本次用的配置：逐节点变量 */
    node_configs?: Record<string, EvalConfigNodeVars>;
    snapshot_id?: number | null;
    prompt_versions?: Record<string, string>;
    model?: string;
    temperature?: number | null;
  }): Promise<{ experiment_id: number; status: string }> {
    return request("/eval/experiments", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 实验 · 列表（新在前） */
  getEvalExperiments(datasetId?: string): Promise<{ experiments: EvalExperiment[] }> {
    const query = datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : "";
    return request(`/eval/experiments${query}`);
  },

  /** 实验 · 详情（状态、进度、汇总、成员单条运行与「用例 × 反馈键」结论矩阵） */
  getEvalExperiment(experimentId: number): Promise<EvalExperimentDetail> {
    return request(`/eval/experiments/${experimentId}`);
  },

  /** 实验 · 基线对比（逐条 diff + 逐反馈键 diff） */
  compareEvalExperiments(
    experimentId: number,
    baselineId: number,
  ): Promise<EvalExperimentCompare> {
    return request(`/eval/experiments/${experimentId}/compare?baseline=${baselineId}`);
  },

  /** 实验 · 记住对比对象（基线）；传 null 取消 */
  setEvalExperimentBaseline(
    experimentId: number,
    baselineExperimentId: number | null,
  ): Promise<{ experiment_id: number; baseline_experiment_id: number | null }> {
    return request(`/eval/experiments/${experimentId}/baseline`, {
      method: "POST",
      body: JSON.stringify({ baseline_experiment_id: baselineExperimentId }),
    });
  },

  /** 实验 · 改版本名 */
  renameEvalExperiment(
    experimentId: number,
    name: string,
  ): Promise<{ experiment_id: number; name: string }> {
    return request(`/eval/experiments/${experimentId}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    });
  },

  /** 实验 · 删除（连同成员运行一起删） */
  deleteEvalExperiment(experimentId: number): Promise<{ deleted: number }> {
    return request(`/eval/experiments/${experimentId}`, { method: "DELETE" });
  },

  /** 数据集 · 列表（一场景一集） */
  getEvalDatasets(): Promise<EvalDatasetListResponse> {
    return request("/eval/datasets");
  },

  /** 数据集 · 新建 */
  createEvalDataset(payload: { name: string; description?: string }): Promise<{ dataset: EvalDataset }> {
    return request("/eval/datasets", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 数据集 · 改名 / 改说明 */
  updateEvalDataset(
    datasetId: string,
    patch: { name: string; description?: string },
  ): Promise<{ dataset: EvalDataset }> {
    return request(`/eval/datasets/${encodeURIComponent(datasetId)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  /** 数据集 · 删除（进回收站，保留 7 天，到期自动彻底删除） */
  deleteEvalDataset(datasetId: string): Promise<{ deleted: string; purge_at?: string | null }> {
    return request(`/eval/datasets/${encodeURIComponent(datasetId)}`, { method: "DELETE" });
  },

  /** 数据集 · 回收站列表 */
  getEvalRecycleBin(): Promise<EvalRecycleBinResponse> {
    return request("/eval/datasets/recycle-bin");
  },

  /** 数据集 · 从回收站恢复 */
  restoreEvalDataset(datasetId: string): Promise<{ restored: string }> {
    return request(`/eval/datasets/${encodeURIComponent(datasetId)}/restore`, { method: "POST" });
  },

  /** 数据集 · 彻底删除（回收站里二次确认后调用） */
  purgeEvalDataset(datasetId: string): Promise<{ purged: string }> {
    return request(`/eval/datasets/${encodeURIComponent(datasetId)}/purge`, { method: "DELETE" });
  },

  /** 评测集 · 用例；传 datasetId 只看某个数据集的（=家） */
  getEvalExamples(datasetId?: string): Promise<EvalExampleListResponse> {
    const query = datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : "";
    return request(`/eval/examples${query}`);
  },

  /** 评测集 · 改一条用例：后端自动递增 version，返回改后的用例 */
  updateEvalExample(exampleId: string, patch: EvalExamplePatch): Promise<{ example: EvalExample }> {
    return request(`/eval/examples/${encodeURIComponent(exampleId)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  /** 评测集 · 新建用例（可带期望条目与来源会话） */
  createEvalExample(payload: EvalExampleCreate): Promise<{ example: EvalExample }> {
    return request("/eval/examples", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 评测集 · 删一条用例 */
  deleteEvalExample(exampleId: string): Promise<{ deleted: string }> {
    return request(`/eval/examples/${encodeURIComponent(exampleId)}`, { method: "DELETE" });
  },

  /** 评测集 · 某条用例的历史版本 */
  getEvalExampleVersions(exampleId: string): Promise<EvalExampleVersionListResponse> {
    return request(`/eval/examples/${encodeURIComponent(exampleId)}/versions`);
  },

  /** 评测集 · 回滚到某个历史版本（历史不丢，写成新的一版） */
  rollbackEvalExample(exampleId: string, version: string): Promise<{ example: EvalExample }> {
    return request(
      `/eval/examples/${encodeURIComponent(exampleId)}/rollback?version=${encodeURIComponent(version)}`,
      { method: "POST" },
    );
  },

  /** 评测集 · 能力约束可选的工具、级别 */
  getEvalTools(): Promise<EvalToolsResponse> {
    return request("/eval/tools");
  },

  /** 评估器列表（含 11 条内置规则清单与维度清单，供编辑页选择） */
  getEvalEvaluators(): Promise<EvalEvaluatorListResponse> {
    return request("/eval/evaluators");
  },

  getEvalEvaluator(evaluatorId: string): Promise<{ evaluator: EvalEvaluator }> {
    return request(`/eval/evaluators/${encodeURIComponent(evaluatorId)}`);
  },

  createEvalEvaluator(payload: EvalEvaluatorIn): Promise<{ evaluator: EvalEvaluator }> {
    return request("/eval/evaluators", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateEvalEvaluator(
    evaluatorId: string,
    patch: Partial<EvalEvaluatorIn>,
  ): Promise<{ evaluator: EvalEvaluator }> {
    return request(`/eval/evaluators/${encodeURIComponent(evaluatorId)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  deleteEvalEvaluator(evaluatorId: string): Promise<{ deleted: string }> {
    return request(`/eval/evaluators/${encodeURIComponent(evaluatorId)}`, {
      method: "DELETE",
    });
  },

  /** 预览：用一条示例试跑该评估器，返回逐条结论，不落库 */
  previewEvaluator(
    evaluatorId: string,
    payload: EvalEvaluatorPreviewIn,
  ): Promise<EvalEvaluatorPreviewResponse> {
    return request(`/eval/evaluators/${encodeURIComponent(evaluatorId)}/preview`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 该评估器最近判过的轮次与结论 */
  getEvaluatorFeedbacks(
    evaluatorId: string,
    limit = 20,
  ): Promise<EvalFeedbackListResponse> {
    return request(
      `/eval/evaluators/${encodeURIComponent(evaluatorId)}/feedbacks?limit=${limit}`,
    );
  },

  conversations(scope: "mine" | "all" = "mine", status?: string): Promise<ConversationListItem[]> {
    const params = new URLSearchParams({ scope });
    if (status) params.set("status", status);
    return request(`/conversations?${params.toString()}`);
  },

  conversation(sessionId: string): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}`);
  },

  takeover(sessionId: string): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/takeover`, {
      method: "POST",
    });
  },

  handback(
    sessionId: string,
    reason = "",
    commitments: string[] = [],
  ): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/handback`, {
      method: "POST",
      body: JSON.stringify({ reason, commitments }),
    });
  },

  reassign(sessionId: string, ownerId: number): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/reassign`, {
      method: "POST",
      body: JSON.stringify({ owner_id: ownerId }),
    });
  },

  sendConversationMessage(
    sessionId: string,
    content: string,
    clientMessageId: string,
  ): Promise<Message> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/messages`, {
      method: "POST",
      body: JSON.stringify({ content, client_message_id: clientMessageId }),
    });
  },

  closeConversation(
    sessionId: string,
    reason: string,
    conclusion = "",
  ): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/close`, {
      method: "POST",
      body: JSON.stringify({ reason, conclusion }),
    });
  },

  product(productId: number): Promise<ProductDetail> {
    return request(`/products/${productId}`);
  },

  conversationSummary(): Promise<ConversationSummary> {
    return request("/conversations/summary");
  },

  agents(): Promise<Agent[]> {
    return request("/agents");
  },

  async uploadEvidence(sessionId: string, file: File): Promise<EvidenceUploadResult> {
    const form = new FormData();
    form.append("file", file);
    return request(`/chat/${encodeURIComponent(sessionId)}/evidence`, {
      method: "POST",
      body: form,
    });
  },

  tickets(status?: string): Promise<Ticket[]> {
    const query = status ? `?status=${encodeURIComponent(status)}` : "";
    return request(`/tickets${query}`);
  },

  ticket(id: number, conversationId?: string): Promise<Ticket> {
    const query = conversationId
      ? `?session_id=${encodeURIComponent(conversationId)}`
      : "";
    return request(`/tickets/${id}${query}`);
  },

  act(
    id: number,
    payload: {
      action: string;
      note?: string;
      close_reason?: string;
      refund_amount?: number;
      rule_confirmed?: boolean;
    },
    conversationId?: string,
  ): Promise<Ticket> {
    const query = conversationId
      ? `?session_id=${encodeURIComponent(conversationId)}`
      : "";
    return request(`/tickets/${id}/actions${query}`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateStatus(status: "online" | "busy" | "away" | "offline"): Promise<User> {
    return request("/auth/status", {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },

  manualTicket(payload: {
    order_no: string;
    phone: string;
    request: string;
    reason_category?: string;
  }): Promise<Ticket> {
    return request("/tickets/manual", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  downloadEvidence(ticketId: number, fileId: string, filename: string): Promise<void> {
    return downloadPath(`/tickets/${ticketId}/evidence/${fileId}`, filename);
  },

  getModelSettings(): Promise<ModelSettings> {
    return request("/settings/model");
  },

  saveModelSettings(payload: ModelSettingsIn): Promise<ModelSettings> {
    return request("/settings/model", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  testModel(): Promise<{ ok: boolean; message: string }> {
    return request("/settings/model/test", { method: "POST" });
  },

  getBehaviorSettings(): Promise<BehaviorSettings> {
    return request("/settings/behavior");
  },

  saveBehaviorSettings(payload: BehaviorSettingsIn): Promise<BehaviorSettings> {
    return request("/settings/behavior", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /** 按节点 LLM 参数：生效值 + 出厂默认（仅主管） */
  getLlmNodeConfigs(): Promise<LLMNodeConfig[]> {
    return request("/settings/llm-nodes");
  },

  /** 保存单个节点的参数覆盖（仅主管） */
  saveLlmNodeConfig(
    nodeId: string,
    payload: LLMNodeConfigIn,
  ): Promise<LLMNodeConfig> {
    return request(`/settings/llm-nodes/${encodeURIComponent(nodeId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /** 某节点的提示词版本列表 */
  getLlmNodePrompts(nodeId: string): Promise<LLMNodePromptListResponse> {
    return request(`/settings/llm-nodes/${encodeURIComponent(nodeId)}/prompts`);
  },

  /** 新建提示词版本（仅主管） */
  createLlmNodePrompt(
    nodeId: string,
    payload: { version: string; body: string },
  ): Promise<{ prompt: LLMNodePrompt }> {
    return request(`/settings/llm-nodes/${encodeURIComponent(nodeId)}/prompts`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 把某个版本设为该节点当前生效版本（仅主管） */
  activateLlmNodePrompt(
    nodeId: string,
    version: string,
  ): Promise<{ prompt: LLMNodePrompt }> {
    return request(
      `/settings/llm-nodes/${encodeURIComponent(nodeId)}/prompts/${encodeURIComponent(version)}/activate`,
      { method: "POST" },
    );
  },

  demoScenarios(): Promise<{ scenarios: DemoScenario[] }> {
    return request("/demo/scenarios");
  },

  resetDemoScenario(
    scenarioId: string,
  ): Promise<{ session_id: string; scenario: DemoScenario }> {
    return request(`/demo/scenarios/${encodeURIComponent(scenarioId)}/reset`, {
      method: "POST",
    });
  },

  runDemoStep(
    scenarioId: string,
    sessionId: string,
    index: number,
  ): Promise<DemoStepResult> {
    return request(`/demo/scenarios/${encodeURIComponent(scenarioId)}/step`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, index }),
    });
  },

  demoState(scenarioId: string, sessionId: string): Promise<DemoState> {
    return request(
      `/demo/scenarios/${encodeURIComponent(scenarioId)}/state?session_id=${encodeURIComponent(sessionId)}`,
    );
  },

  /** Observe：线上会话队列（含待标注 / 已标注 / 有问题统计；signal 可按信号筛选，none = 无信号） */
  getObserveSessions(status = "", limit = 50, signal = ""): Promise<ObserveSessionsResponse> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (status) params.set("status", status);
    if (signal) params.set("signal", signal);
    return request(`/observe/sessions?${params.toString()}`);
  },

  /** Observe：单条会话的原文 + 每轮 trace + 历史标注 */
  getObserveSession(sessionId: string): Promise<ObserveSessionDetail> {
    return request(`/observe/sessions/${encodeURIComponent(sessionId)}`);
  },

  /** Observe：保存一次人工标注（评分 + 批注 + 应该怎么答） */
  postObserveAnnotation(
    sessionId: string,
    payload: { scores: Record<string, string>; note?: string; reference?: string },
  ): Promise<{ annotation: ObserveAnnotation }> {
    return request(`/observe/sessions/${encodeURIComponent(sessionId)}/annotations`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** Observe：评分项列表 */
  getObserveRubrics(): Promise<{ rubrics: ObserveRubric[] }> {
    return request("/observe/rubrics");
  },

  /** Observe：新建评分项 */
  createObserveRubric(payload: {
    key: string;
    name_zh: string;
    description?: string;
    options: ObserveRubricOption[];
    required?: boolean;
    order?: number;
  }): Promise<{ rubric: ObserveRubric }> {
    return request("/observe/rubrics", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** Observe：改评分项（options 全量覆盖） */
  updateObserveRubric(
    key: string,
    payload: {
      name_zh?: string;
      description?: string;
      options?: ObserveRubricOption[];
      required?: boolean;
      order?: number;
      enabled?: boolean;
    },
  ): Promise<{ rubric: ObserveRubric }> {
    return request(`/observe/rubrics/${encodeURIComponent(key)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  /** 评审队列：按状态 / 来源 / 信号筛选；counts 是全量计数 */
  getObserveQueue(status = "", source = "", signal = ""): Promise<ObserveQueueResponse> {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (source) params.set("source", source);
    if (signal) params.set("signal", signal);
    return request(`/observe/queue?${params.toString()}`);
  },

  /** 评审队列：手动入队；已在队列时不重复创建 */
  enqueueObserveReview(sessionId: string): Promise<{ review: unknown; created: boolean }> {
    return request(`/observe/queue/${encodeURIComponent(sessionId)}`, { method: "POST" });
  },

  /** 评审队列：状态流转（complete / dismiss / restore） */
  patchObserveQueueItem(
    sessionId: string,
    payload: { action: "complete" | "dismiss" | "restore"; dismiss_reason?: string; dismiss_note?: string },
  ): Promise<{ review: unknown }> {
    return request(`/observe/queue/${encodeURIComponent(sessionId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  /** 信号统计：各信号命中 / 入队 / 误报 */
  getSignalStats(): Promise<{ signals: SignalStat[] }> {
    return request("/observe/signals/stats");
  },

  /** 信号规则列表（表为空时后端自动补默认六条） */
  getSignalRules(): Promise<{ rules: SignalRule[] }> {
    return request("/observe/signals/rules");
  },

  /** 改信号规则（启停 / 参数 / 词表），仅主管 */
  updateSignalRule(
    key: string,
    payload: { name_zh?: string; description?: string; enabled?: boolean; params?: Record<string, unknown> },
  ): Promise<{ rule: SignalRule }> {
    return request(`/observe/signals/rules/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /** 存量会话一次性补算信号（仅主管） */
  backfillSignals(): Promise<{ processed: number }> {
    return request("/observe/signals/backfill", { method: "POST" });
  },

  /** 会话生命周期规则：阈值清单（仅主管） */
  getConversationRules(): Promise<ConversationRulesResponse> {
    return request("/admin/conversation-rules");
  },

  /** 改会话规则阈值 / 开关（局部更新，只传要改的键） */
  updateConversationRules(payload: {
    minutes?: Record<string, number>;
    enabled?: Record<string, boolean>;
  }): Promise<ConversationRulesResponse> {
    return request("/admin/conversation-rules", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /** 手动触发一次会话规则扫描，返回本次处理明细 */
  runConversationRules(): Promise<ConversationRulesRunResult> {
    return request("/admin/conversation-rules/run", { method: "POST" });
  },

  /** 版本与发布：配置快照列表（仅主管） */
  getReleaseSnapshots(): Promise<ReleaseSnapshotsResponse> {
    return request("/admin/releases");
  },

  /** 版本与发布：当前生效的运行时配置（存快照时会存下来的那份） */
  getReleaseCurrent(): Promise<{ content: ReleaseSnapshotContent }> {
    return request("/admin/releases/current");
  },

  /** 版本与发布：发布——把当前配置存一份快照 */
  createReleaseSnapshot(payload: {
    name?: string;
    note?: string;
  }): Promise<{ snapshot: ReleaseSnapshot }> {
    return request("/admin/releases", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 版本与发布：快照详情（含存下来的配置内容） */
  getReleaseSnapshot(id: number): Promise<{ snapshot: ReleaseSnapshot }> {
    return request(`/admin/releases/${id}`);
  },

  /** 版本与发布：回滚——按快照还原配置（回滚前自动存一份，可再回滚） */
  rollbackReleaseSnapshot(id: number): Promise<{ rollback: ReleaseRollbackResult }> {
    return request(`/admin/releases/${id}/rollback`, { method: "POST" });
  },

  /** 版本与发布：删一份快照（删了就不能回滚到它） */
  deleteReleaseSnapshot(id: number): Promise<{ deleted: number }> {
    return request(`/admin/releases/${id}`, { method: "DELETE" });
  },

  /** 健康检查：顺带带回 Agent 版本号 */
  health(): Promise<{ ok: boolean; app: string; version: string }> {
    return request("/health");
  },
};
