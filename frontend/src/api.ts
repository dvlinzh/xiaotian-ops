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
  EvalAllRunsResponse,
  EvalCaseLatestResponse,
  EvalCaseRunsResponse,
  EvalDataset,
  EvalDatasetListResponse,
  EvalExample,
  EvalExampleListResponse,
  EvalExamplePatch,
  EvalExampleVersionListResponse,
  EvalRunPayload,
  EvalRunResult,
  EvalSplit,
  EvalSplitListResponse,
  EvalToolsResponse,
  EvidenceUploadResult,
  Message,
  ModelSettings,
  ModelSettingsIn,
  ObserveAnnotation,
  ObserveRubric,
  ObserveRubricOption,
  ObserveSessionDetail,
  ObserveSessionsResponse,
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

  /** 评测集：真实跑一条用例（临时会话跑 agent + 裁判模型判分，执行完自动清理会话） */
  runEvalCase(payload: EvalRunPayload): Promise<EvalRunResult> {
    return request("/eval/run-case", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 某道用例的单条测试历史（只含单条测试，不含批次跑批） */
  getEvalCaseRuns(caseId: string, limit = 20): Promise<EvalCaseRunsResponse> {
    return request(
      `/eval/cases/${encodeURIComponent(caseId)}/runs?limit=${limit}`,
    );
  },

  /** 评测集总览：每道题最近一次单条测试结果（没测过的不返回） */
  getEvalCaseLatest(): Promise<EvalCaseLatestResponse> {
    return request("/eval/cases/latest");
  },

  /** 最近的单条测试记录（跨用例，只含单条测试） */
  getEvalRecentRuns(limit = 50): Promise<EvalAllRunsResponse> {
    return request(`/eval/runs?limit=${limit}`);
  },

  /** 评测集 · Dataset 列表 */
  getEvalDatasets(): Promise<EvalDatasetListResponse> {
    return request("/eval/datasets");
  },

  /** 评测集 · 分组（Split）列表，带每个分下的用例数 */
  getEvalSplits(): Promise<EvalSplitListResponse> {
    return request("/eval/splits");
  },

  /** 评测集 · 某分组下的用例 */
  getEvalExamplesBySplit(splitId: string): Promise<EvalExampleListResponse> {
    return request(`/eval/examples?split_id=${encodeURIComponent(splitId)}`);
  },

  /** 评测集 · 全部用例 */
  getEvalExamples(): Promise<EvalExampleListResponse> {
    return request("/eval/examples");
  },

  /** 评测集 · 改一条用例：后端自动递增 version，返回改后的用例 */
  updateEvalExample(exampleId: string, patch: EvalExamplePatch): Promise<{ example: EvalExample }> {
    return request(`/eval/examples/${encodeURIComponent(exampleId)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  /** 评测集 · 新建用例 */
  createEvalExample(payload: {
    name: string;
    goal?: string;
    split_ids?: string[];
    message: string;
    history?: { role: string; text: string }[];
    difficulty?: string;
    risk?: string;
    source?: string;
    tags?: string[];
    creator?: string;
  }): Promise<{ example: EvalExample }> {
    return request("/eval/examples", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 评测集 · 删一条用例 */
  deleteEvalExample(exampleId: string): Promise<{ deleted: string }> {
    return request(`/eval/examples/${encodeURIComponent(exampleId)}`, { method: "DELETE" });
  },

  /** 评测集 · 新建分组 */
  createEvalSplit(payload: { name: string; description?: string }): Promise<{ split: EvalSplit }> {
    return request("/eval/splits", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 评测集 · 改分组（改名、改说明、改排序） */
  updateEvalSplit(
    splitId: string,
    patch: { name?: string; description?: string; order?: number },
  ): Promise<{ split: EvalSplit }> {
    return request(`/eval/splits/${encodeURIComponent(splitId)}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  /** 评测集 · 删分组（用例本身留着，只是摘掉这个归属） */
  deleteEvalSplit(splitId: string): Promise<{ deleted: string }> {
    return request(`/eval/splits/${encodeURIComponent(splitId)}`, { method: "DELETE" });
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

  /** 评测集 · 能力约束可选的工具、指标、级别 */
  getEvalTools(): Promise<EvalToolsResponse> {
    return request("/eval/tools");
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

  /** Observe：线上会话队列（含待标注 / 已标注 / 有问题统计） */
  getObserveSessions(status = "", limit = 50): Promise<ObserveSessionsResponse> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (status) params.set("status", status);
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

  /** 健康检查：顺带带回 Agent 版本号 */
  health(): Promise<{ ok: boolean; app: string; version: string }> {
    return request("/health");
  },
};
