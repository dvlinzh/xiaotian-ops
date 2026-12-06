import type {
  AdminOrder,
  Agent,
  BehaviorSettings,
  BehaviorSettingsIn,
  ChatDebugResponse,
  ChatPoll,
  ChatResult,
  ConversationAttention,
  ConversationDetail,
  ConversationListItem,
  ConversationRulesResponse,
  ConversationRulesRunResult,
  ConversationOrder,
  ConversationSummary,
  ShowcaseRecording,
  ShowcaseScenario,
  ShowcaseState,
  ShowcaseStepResult,
  DiagnosisAgent,
  DiagnosisTicketDetail,
  DiagnosisTicketList,
  DutyStageInfo,
  EvalCaseRunHistoryResponse,
  InboxSummary,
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
  JudgeModelSettings,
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
  FeedbackPatchPayload,
  FeedbackSubmitPayload,
  FeedbackTicket,
  FeedbackTicketList,
  LLMNodeConfig,
  LLMNodeConfigDraft,
  LLMNodeConfigIn,
  LLMNodeConfigVersionListResponse,
  LLMNodePrompt,
  LLMNodePromptDraft,
  LLMNodePromptListResponse,
  PromptAbLatest,
  PromptAbStartPayload,
  KnowledgeDocDetail,
  KnowledgeListResponse,
  KnowledgeAdminDetail,
  KnowledgeAdminDoc,
  KnowledgeAdminOverview,
  KnowledgeDraftPayload,
  EvidenceUploadResult,
  Message,
  ModelProvider,
  ModelProviderIn,
  ModelProviderPreset,
  ModelSettings,
  ModelSettingsIn,
  ObserveAnnotation,
  ObserveQueueResponse,
  ObserveRubric,
  ObserveRubricOption,
  ObserveSessionDetail,
  ObserveSessionsResponse,
  OrderNote,
  SignalRule,
  SignalStat,
  ProductDetail,
  ReleaseRollbackResult,
  ReleaseBundle,
  ReleaseDiffItem,
  ReleaseGateConfig,
  ReleaseGateResult,
  ReleaseOverview,
  ReleasePublication,
  ReleaseRunDetail,
  ReleaseRunSummary,
  ReleaseSnapshotContent,
  RagChunk,
  ResourceBundle,
  ResourceTool,
  SkillPromptState,
  RagJob,
  RagJobDetail,
  RagPreviewLatest,
  RagChunkVersion,
  RagOverview,
  RagRetrievalVersion,
  RagSearchResponse,
  RagSettings,
  Ticket,
  User,
} from "./types";
import type {
  IntegrationChannel,
  IntegrationConfig,
  IntegrationLog,
  IntegrationSummary,
} from "./integration-types";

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
  /** 资源与工具：技能分册、工具说明、提示词拼装状态 */
  getAdminResources(): Promise<ResourceBundle> {
    return request("/admin/resources");
  },

  /** 技能分册 · 存草稿（不生效） */
  saveAdminSkillDraft(skillId: string, body: string): Promise<SkillPromptState> {
    return request(`/admin/resources/skills/${encodeURIComponent(skillId)}/draft`, {
      method: "PUT",
      body: JSON.stringify({ body }),
    });
  },

  /** 技能分册 · 发布草稿 */
  publishAdminSkill(skillId: string): Promise<SkillPromptState> {
    return request(`/admin/resources/skills/${encodeURIComponent(skillId)}/publish`, {
      method: "POST",
    });
  },

  /** 技能分册 · 丢弃草稿 */
  discardAdminSkillDraft(skillId: string): Promise<SkillPromptState> {
    return request(`/admin/resources/skills/${encodeURIComponent(skillId)}/draft`, {
      method: "DELETE",
    });
  },

  /** 工具 · 改说明或启停 */
  updateAdminTool(
    name: string,
    patch: { description?: string; enabled?: boolean },
  ): Promise<ResourceTool> {
    return request(`/admin/resources/tools/${encodeURIComponent(name)}`, {
      method: "PUT",
      body: JSON.stringify(patch),
    });
  },

  async login(employeeNo: string, password: string): Promise<{ access_token: string; user: User }> {
    return request("/auth/login", {
      method: "POST",
      body: JSON.stringify({ employee_no: employeeNo, password }),
    });
  },

  /** 登录页的快捷登录名单：预置账号，不含密码 */
  showcaseAccounts(): Promise<{
    enabled: boolean;
    accounts: { employee_no: string; name: string; role: string; phone?: string | null }[];
  }> {
    return request("/auth/showcase-accounts");
  },

  /** 看板：客服本人 */
  statsMe(range: string): Promise<any> {
    return request(`/stats/me?range=${encodeURIComponent(range)}`);
  },

  /** 看板：主管团队 */
  statsTeam(range: string): Promise<any> {
    return request(`/stats/team?range=${encodeURIComponent(range)}`);
  },

  /** 看板：开发者系统 */
  statsSystem(range: string): Promise<any> {
    return request(`/stats/system?range=${encodeURIComponent(range)}`);
  },

  /** 看板：今天的会话地图 */
  statsMap(): Promise<any> {
    return request("/stats/map");
  },

  /** 外部接口：概览（渠道 + 今日调用） */
  integrationsSummary(): Promise<IntegrationSummary> {
    return request("/integrations/summary");
  },

  integrationDetail(channel: string): Promise<IntegrationChannel> {
    return request(`/integrations/${channel}`);
  },

  integrationLogs(channel?: string, limit = 40): Promise<{ items: IntegrationLog[] }> {
    const query = channel
      ? `?channel=${encodeURIComponent(channel)}&limit=${limit}`
      : `?limit=${limit}`;
    return request(`/integrations/logs${query}`);
  },

  saveIntegration(channel: string, config: IntegrationConfig): Promise<IntegrationChannel> {
    return request(`/integrations/${channel}`, {
      method: "PUT",
      body: JSON.stringify({ config }),
    });
  },

  testIntegration(
    channel: string,
  ): Promise<{ ok: boolean; problems: string[]; note: string; at: string }> {
    return request(`/integrations/${channel}/test`, { method: "POST" });
  },

  /** 手机号 + 验证码：第一步发码。演示环境后端会把码回传（dev_code） */
  sendCode(phone: string): Promise<{ ok: boolean; expires_in: number; dev_code?: string }> {
    return request("/auth/send-code", {
      method: "POST",
      body: JSON.stringify({ phone }),
    });
  },

  /** 手机号 + 验证码：第二步登录 */
  loginPhone(phone: string, code: string): Promise<{ access_token: string; user: User }> {
    return request("/auth/login-phone", {
      method: "POST",
      body: JSON.stringify({ phone, code }),
    });
  },

  /** 快捷登录：演示用，点一下直接进 */
  quickLogin(employeeNo: string): Promise<{ access_token: string; user: User }> {
    return request("/auth/quick-login", {
      method: "POST",
      body: JSON.stringify({ employee_no: employeeNo }),
    });
  },

  me(): Promise<User> {
    return request("/auth/me");
  },

  /** 退出登录：后端作废令牌，不只是前端清缓存 */
  logout(): Promise<{ ok: boolean }> {
    return request("/auth/logout", { method: "POST" });
  },

  /** 改自己的密码：成功后会强制重新登录 */
  changePassword(oldPassword: string, newPassword: string): Promise<{ ok: boolean }> {
    return request("/auth/password", {
      method: "POST",
      body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
    });
  },

  /** 账号管理：列表（仅开发者） */
  listUsers(): Promise<User[]> {
    return request("/users");
  },

  /** 账号管理：新建（仅开发者） */
  createUser(payload: {
    employee_no: string;
    name: string;
    role: "developer" | "supervisor" | "agent";
    password: string;
    phone?: string;
  }): Promise<User> {
    return request("/users", { method: "POST", body: JSON.stringify(payload) });
  },

  /** 按人配权限：整份覆盖，没传的功能视为无权限 */
  setPermissions(userId: number, permissions: Record<string, string>): Promise<User> {
    return request(`/users/${userId}/permissions`, {
      method: "PATCH",
      body: JSON.stringify({ permissions }),
    });
  },

  /** 三个角色当前的默认权限 */
  getRolePermissions(): Promise<Record<string, Record<string, string>>> {
    return request("/users/role-permissions");
  },

  /** 按角色配权限：同步到这个角色下的每个人 */
  setRolePermissions(
    role: "agent" | "supervisor" | "developer",
    permissions: Record<string, string>,
  ): Promise<{ role: string; updated: number; permissions: Record<string, string> }> {
    return request(`/users/role-permissions/${role}`, {
      method: "PUT",
      body: JSON.stringify({ permissions }),
    });
  },

  /** 账号管理：改姓名 / 角色 / 启停 / 重置密码（仅开发者） */
  patchUser(
    userId: number,
    patch: {
      name?: string;
      role?: "developer" | "supervisor" | "agent";
      enabled?: boolean;
      password?: string;
    },
  ): Promise<User> {
    return request(`/users/${userId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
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

  /** 单次运行也按实验详情的形状取：运行记录统一用一套报告模板 */
  getEvalRunReport(runId: number): Promise<EvalExperimentDetail> {
    return request(`/eval/case-runs/${runId}/report`);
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
    /** 工作台选题：可跨多个集，case_ids 优先 */
    dataset_ids?: string[];
    case_ids?: string[];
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
    /** 检索参数版本（草稿或历史）；不传 = 当前在线 */
    retrieval_version_id?: number | null;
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

  /** 实验 · 详情（状态、进度、汇总、成员单条运行与「用例 × 指标」结论矩阵） */
  getEvalExperiment(experimentId: number): Promise<EvalExperimentDetail> {
    return request(`/eval/experiments/${experimentId}`);
  },

  /** 实验 · 基线对比（逐条 diff + 逐指标 diff） */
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

  /** 实验 · 取消（排队中 / 运行中）；已结束的不能取消 */
  cancelEvalExperiment(
    experimentId: number,
  ): Promise<{ experiment_id: number; status: string; cancelled_cases: number }> {
    return request(`/eval/experiments/${experimentId}/cancel`, { method: "POST" });
  },

  /** 实验 · 重试（失败 / 已取消）：保留跑完的题，只补跑剩下的 */
  retryEvalExperiment(
    experimentId: number,
  ): Promise<{
    experiment_id: number;
    status: string;
    kept_cases: number;
    retry_cases: number;
  }> {
    return request(`/eval/experiments/${experimentId}/retry`, { method: "POST" });
  },

  /** 逐题人工复核：通过 / 不通过 / 撤销（空串）；不通过必须写原因 */
  reviewEvalCaseRun(
    runId: number,
    status: "pass" | "fail" | "",
    note = "",
  ): Promise<{ run_id: number; review: { status: string; note: string; reviewer: string; reviewed_at: string | null } }> {
    return request(`/eval/case-runs/${runId}/review`, {
      method: "PATCH",
      body: JSON.stringify({ status, note }),
    });
  },

  /** 检索参数版本：草稿（唯一）/ 在线 / 历史 */
  getRetrievalVersions(): Promise<{
    versions: RagRetrievalVersion[];
    draft_id: number | null;
    online_id: number | null;
  }> {
    return request("/knowledge/admin/rag/settings/versions");
  },

  /** 保存检索参数草稿：覆盖唯一草稿，不改变线上效果 */
  saveRetrievalDraft(payload: {
    keyword_top_n?: number;
    semantic_top_n?: number;
    final_top_k?: number;
    semantic_engine?: string;
    note?: string;
  }): Promise<{ draft: RagRetrievalVersion }> {
    return request("/knowledge/admin/rag/settings/draft", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 切片方案版本：草稿（唯一）/ 在线 / 历史 */
  getChunkVersions(): Promise<{
    versions: RagChunkVersion[];
    draft_id: number | null;
    online_id: number | null;
  }> {
    return request("/knowledge/admin/rag/chunk-versions");
  },

  /** 保存切片草稿：只写草稿，不动线上参数，也不重建索引 */
  saveChunkDraft(payload: {
    chunk_method?: string;
    hierarchy_max_chars?: number;
    hierarchy_min_chars?: number;
    hierarchy_heading_level?: number;
    fixed_chunk_size?: number;
    fixed_overlap?: number;
    other_rules?: string;
    note?: string;
  }): Promise<{ draft: RagChunkVersion }> {
    return request("/knowledge/admin/rag/chunk-versions/draft", {
      method: "POST",
      body: JSON.stringify(payload),
    });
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

  /** 用例标记道数：标准集 / 回归集各多少条 */
  getEvalExampleStats(): Promise<{ total: number; standard: number; regression: number; adversarial: number }> {
    return request("/eval/examples/stats");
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

  /** 评估器列表（含内置规则清单与维度清单，供编辑页选择） */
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

  attention(scope: "mine" | "all" = "mine"): Promise<ConversationAttention> {
    return request(`/conversations/attention?scope=${scope}`);
  },

  /** 统一提醒：红点与数字一次取全 */
  inboxSummary(): Promise<InboxSummary> {
    return request("/inbox/summary");
  },

  inboxSeen(key: string): Promise<{ ok: boolean }> {
    return request("/inbox/seen", {
      method: "POST",
      body: JSON.stringify({ key }),
    });
  },

  dutyStages(): Promise<{ stages: Record<string, DutyStageInfo> }> {
    return request("/inbox/duty/stages");
  },

  setDutyStage(
    month: string,
    stage: "draft" | "confirmed" | "published",
  ): Promise<{ stages: Record<string, DutyStageInfo> }> {
    return request("/inbox/duty/stage", {
      method: "POST",
      body: JSON.stringify({ month, stage }),
    });
  },

  conversation(sessionId: string): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}`);
  },

  takeover(sessionId: string): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/takeover`, {
      method: "POST",
    });
  },

  handback(sessionId: string): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/handback`, {
      method: "POST",
    });
  },

  /** 重试这一轮：用最后一条顾客消息把 AI 重跑一次，不新增顾客消息 */
  retryAgentTurn(sessionId: string): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/agent-retry`, {
      method: "POST",
    });
  },

  reassign(sessionId: string, ownerId: number): Promise<ConversationDetail> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/reassign`, {
      method: "POST",
      body: JSON.stringify({ owner_id: ownerId }),
    });
  },

  refundOrder(
    sessionId: string,
    orderNo: string,
    payload: {
      quantity: number;
      refund_amount: number;
      supplier_amount: number;
      note?: string;
      override?: boolean;
    },
  ): Promise<ConversationDetail> {
    return request(
      `/conversations/${encodeURIComponent(sessionId)}/orders/${encodeURIComponent(orderNo)}/refund`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  updateOrderCustomer(
    sessionId: string,
    orderNo: string,
    payload: { customer_name?: string; customer_phone?: string; customer_id_no?: string },
  ): Promise<ConversationDetail> {
    return request(
      `/conversations/${encodeURIComponent(sessionId)}/orders/${encodeURIComponent(orderNo)}/customer`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },

  listOrders(): Promise<AdminOrder[]> {
    return request("/orders");
  },

  getOrder(orderNo: string): Promise<AdminOrder> {
    return request(`/orders/${encodeURIComponent(orderNo)}`);
  },

  refundAdminOrder(
    orderNo: string,
    payload: {
      quantity: number;
      refund_amount: number;
      supplier_amount: number;
      note?: string;
      override?: boolean;
    },
  ): Promise<AdminOrder> {
    return request(`/orders/${encodeURIComponent(orderNo)}/refund`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  batchRefundOrders(payload: {
    order_nos: string[];
    note?: string;
  }): Promise<{ refunded: string[]; total_refund: number; total_supplier: number }> {
    return request("/orders/batch-refund", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateAdminOrderCustomer(
    orderNo: string,
    payload: { customer_name?: string; customer_phone?: string; customer_id_no?: string },
  ): Promise<AdminOrder> {
    return request(`/orders/${encodeURIComponent(orderNo)}/customer`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  listOrderNotes(orderNo: string): Promise<OrderNote[]> {
    return request(`/orders/${encodeURIComponent(orderNo)}/notes`);
  },

  addOrderNote(
    orderNo: string,
    payload: { kind: "customer" | "agent"; content: string },
  ): Promise<OrderNote> {
    return request(`/orders/${encodeURIComponent(orderNo)}/notes`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteOrderNote(orderNo: string, noteId: number): Promise<OrderNote[]> {
    return request(`/orders/${encodeURIComponent(orderNo)}/notes/${noteId}`, {
      method: "DELETE",
    });
  },

  sendConversationMessage(
    sessionId: string,
    content: string,
    clientMessageId: string,
    attachments: string[] = [],
  ): Promise<Message> {
    return request(`/conversations/${encodeURIComponent(sessionId)}/messages`, {
      method: "POST",
      body: JSON.stringify({
        content,
        client_message_id: clientMessageId,
        attachments,
      }),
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

  /** 运营侧模型提供商：一套连接信息 + 模型目录（节点只能从这里选） */
  getModelProviderPresets(): Promise<ModelProviderPreset[]> {
    return request("/settings/model-provider-presets");
  },

  getModelProviders(): Promise<ModelProvider[]> {
    return request("/settings/model-providers");
  },

  createModelProvider(payload: ModelProviderIn): Promise<ModelProvider> {
    return request("/settings/model-providers", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateModelProvider(id: number, payload: ModelProviderIn): Promise<ModelProvider> {
    return request(`/settings/model-providers/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  deleteModelProvider(id: number): Promise<{ ok: boolean }> {
    return request(`/settings/model-providers/${id}`, { method: "DELETE" });
  },

  testModelProvider(
    id: number,
    profileId?: number | null,
  ): Promise<{ ok: boolean; message: string }> {
    return request(`/settings/model-providers/${id}/test`, {
      method: "POST",
      body: JSON.stringify({ profile_id: profileId ?? null }),
    });
  },

  getJudgeModelSettings(): Promise<JudgeModelSettings> {
    return request("/settings/judge-model");
  },

  saveJudgeModelSettings(model: string, modelProfileId?: number | null): Promise<JudgeModelSettings> {
    return request("/settings/judge-model", {
      method: "PUT",
      body: JSON.stringify({ model, model_profile_id: modelProfileId ?? null }),
    });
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

  /** 四个节点的参数草稿（只读草稿表，不影响线上） */
  getLlmNodeConfigDrafts(): Promise<LLMNodeConfigDraft[]> {
    return request("/settings/llm-node-config-drafts");
  },

  /** 保存单个节点的参数草稿（仅主管） */
  saveLlmNodeConfigDraft(
    nodeId: string,
    payload: LLMNodeConfigIn,
  ): Promise<LLMNodeConfigDraft> {
    return request(
      `/settings/llm-node-config-drafts/${encodeURIComponent(nodeId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  /** 某节点上线过的模型参数版本（最近 5 个） */
  getLlmNodeConfigVersions(
    nodeId: string,
  ): Promise<LLMNodeConfigVersionListResponse> {
    return request(
      `/settings/llm-nodes/${encodeURIComponent(nodeId)}/config-versions`,
    );
  },

  /** 把某条模型参数历史版本原样存成草稿（仅主管） */
  saveLlmNodeConfigVersionAsDraft(
    nodeId: string,
    versionId: number,
  ): Promise<LLMNodeConfigDraft> {
    return request(
      `/settings/llm-nodes/${encodeURIComponent(nodeId)}/config-versions/${versionId}/draft`,
      { method: "POST" },
    );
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

  /** 保存该节点唯一草稿（只写草稿表，不影响线上） */
  saveLlmNodePromptDraft(
    nodeId: string,
    payload: { body: string; base_version?: string },
  ): Promise<{ draft: LLMNodePromptDraft | null }> {
    return request(`/settings/llm-nodes/${encodeURIComponent(nodeId)}/prompt-draft`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /** 丢弃草稿 */
  discardLlmNodePromptDraft(
    nodeId: string,
  ): Promise<{ draft: LLMNodePromptDraft | null }> {
    return request(`/settings/llm-nodes/${encodeURIComponent(nodeId)}/prompt-draft`, {
      method: "DELETE",
    });
  },

  /** 最近一次提示词批次 A/B（含批次快照、排队位置、进度与对比） */
  getPromptAbLatest(): Promise<PromptAbLatest> {
    return request("/eval/prompt-ab/latest");
  },

  /** 发起 Prompt A/B：4 个节点版本打包成批次，A 线上 / B 草稿 */
  startPromptAb(payload: PromptAbStartPayload): Promise<{
    group: string;
    batch_no: number;
    node_count: number;
    changed_nodes: string[];
    a_experiment_id: number;
    b_experiment_id: number;
    status: string;
  }> {
    return request("/eval/prompt-ab", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  showcaseScenarios(): Promise<{ scenarios: ShowcaseScenario[] }> {
    return request("/showcase/scenarios");
  },

  showcaseRecording(
    scenarioId: string,
  ): Promise<{ scenario: ShowcaseScenario; recording: ShowcaseRecording }> {
    return request(`/showcase/scenarios/${encodeURIComponent(scenarioId)}/recording`);
  },

  resetShowcaseScenario(
    scenarioId: string,
  ): Promise<{ session_id: string; scenario: ShowcaseScenario }> {
    return request(`/showcase/scenarios/${encodeURIComponent(scenarioId)}/reset`, {
      method: "POST",
    });
  },

  runShowcaseStep(
    scenarioId: string,
    sessionId: string,
    index: number,
  ): Promise<ShowcaseStepResult> {
    return request(`/showcase/scenarios/${encodeURIComponent(scenarioId)}/step`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, index }),
    });
  },

  showcaseState(scenarioId: string, sessionId: string): Promise<ShowcaseState> {
    return request(
      `/showcase/scenarios/${encodeURIComponent(scenarioId)}/state?session_id=${encodeURIComponent(sessionId)}`,
    );
  },

  /** Observe：线上会话队列；q 一次覆盖会话号 / 原文 / 客服姓名工号 */
  getObserveSessions(
    params: {
      status?: string;
      signal?: string;
      q?: string;
      replyMode?: string;
      agentId?: string;
      dateFrom?: string;
      dateTo?: string;
      dateField?: string;
      limit?: number;
    } = {},
  ): Promise<ObserveSessionsResponse> {
    const query = new URLSearchParams({ limit: String(params.limit ?? 50) });
    if (params.status) query.set("status", params.status);
    if (params.signal) query.set("signal", params.signal);
    if (params.q) query.set("q", params.q);
    if (params.replyMode) query.set("reply_mode", params.replyMode);
    if (params.agentId) query.set("agent_id", params.agentId);
    if (params.dateFrom) query.set("date_from", params.dateFrom);
    if (params.dateTo) query.set("date_to", params.dateTo);
    if (params.dateField) query.set("date_field", params.dateField);
    return request(`/observe/sessions?${query.toString()}`);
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

  /** 信号统计：各信号命中 / 已进诊断 / 诊断忽略 */
  getSignalStats(): Promise<{ signals: SignalStat[] }> {
    return request("/observe/signals/stats");
  },

  /** 信号规则列表（表为空时后端自动补默认目录） */
  getSignalRules(): Promise<{ rules: SignalRule[] }> {
    return request("/observe/signals/rules");
  },

  /** 改信号规则（启停 / 参数 / 词表），按「信号管理」编辑权限 */
  updateSignalRule(
    key: string,
    payload: { name_zh?: string; description?: string; enabled?: boolean; params?: Record<string, unknown> },
  ): Promise<{ rule: SignalRule }> {
    return request(`/observe/signals/rules/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  /** 存量会话一次性补算信号（按「信号管理」编辑权限） */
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

  /* 发布管理：配置上线的唯一入口 */

  getReleaseOverview(): Promise<ReleaseOverview> {
    return request("/release/overview");
  },

  validateReleaseBundle(bundle: ReleaseBundle): Promise<{
    bundle: ReleaseBundle;
    diff: ReleaseDiffItem[];
  }> {
    return request("/release/validate", {
      method: "POST",
      body: JSON.stringify({ bundle }),
    });
  },

  getReleaseGate(): Promise<ReleaseGateConfig> {
    return request("/release/gate");
  },

  saveReleaseGate(payload: ReleaseGateConfig): Promise<ReleaseGateConfig> {
    return request("/release/gate", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  listReleaseRuns(): Promise<{ runs: ReleaseRunSummary[] }> {
    return request("/release/runs");
  },

  createReleaseRun(payload: {
    run_type: "release" | "normal";
    mode: "ab" | "candidate";
    bundle: ReleaseBundle;
    dataset_id?: string;
    dataset_ids?: string[];
    /** 普通回归按标记集选范围：standard / regression / adversarial */
    tag_keys?: string[];
    case_ids: string[];
    evaluator_ids: string[];
    repetitions: number;
  }): Promise<ReleaseRunDetail> {
    return request("/release/runs", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getReleaseRun(id: number): Promise<ReleaseRunDetail> {
    return request(`/release/runs/${id}`);
  },

  cancelReleaseRun(id: number): Promise<ReleaseRunDetail> {
    return request(`/release/runs/${id}/cancel`, { method: "POST" });
  },

  /** 失败 / 已取消的回归从断点继续：保留跑完的题，只补剩下的 */
  retryReleaseRun(id: number): Promise<ReleaseRunDetail> {
    return request(`/release/runs/${id}/retry`, { method: "POST" });
  },

  publishReleaseRun(id: number): Promise<ReleasePublication> {
    return request(`/release/runs/${id}/publish`, { method: "POST" });
  },

  getReleasePublication(id: number): Promise<ReleasePublication> {
    return request(`/release/publications/${id}`);
  },

  listReleaseSnapshots(): Promise<{
    snapshots: Array<{
      id: number;
      version: string;
      name: string;
      status: string;
      bundle_hash: string;
      gate_result: ReleaseGateResult;
      release_run_id: number | null;
      created_by: string;
      created_at: string | null;
    }>;
  }> {
    return request("/release/snapshots");
  },

  getReleaseSnapshot(id: number): Promise<{
    id: number;
    version: string;
    name: string;
    status: string;
    content: ReleaseBundle;
    gate_result: ReleaseGateResult;
    bundle_hash: string;
    created_by: string;
    created_at: string | null;
  }> {
    return request(`/release/snapshots/${id}`);
  },

  emergencyReleaseRollback(payload: {
    snapshot_id: number;
    reason: string;
  }): Promise<ReleasePublication> {
    return request("/release/emergency-rollback", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 知识库：书架列表（只含已发布制度，自带分类） */
  getKnowledgeDocs(): Promise<KnowledgeListResponse> {
    return request("/knowledge/docs");
  },

  /** 知识库：单本正文 + 与上一版的差异 */
  getKnowledgeDoc(docId: number): Promise<{ doc: KnowledgeDocDetail }> {
    return request(`/knowledge/docs/${docId}`);
  },

  /** 知识库：把这一版标记为已读，红点消失 */
  markKnowledgeRead(docId: number): Promise<{ ok: boolean; doc_id: number; version: string }> {
    return request(`/knowledge/docs/${docId}/read`, { method: "POST" });
  },

  /** 知识库管理：全部状态的书 + 分类 + 供应商 + 计数 */
  getKnowledgeAdminOverview(): Promise<KnowledgeAdminOverview> {
    return request("/knowledge/admin/overview");
  },

  /** 知识库管理：一本书的正文、草稿与解析结果 */
  getKnowledgeAdminDoc(docId: number): Promise<{ doc: KnowledgeAdminDetail }> {
    return request(`/knowledge/admin/docs/${docId}`);
  },

  /** 知识库管理：上传文件并写基础信息，解析在后台跑 */
  uploadKnowledgeDoc(form: FormData): Promise<{ doc: KnowledgeAdminDoc }> {
    return request("/knowledge/admin/upload", { method: "POST", body: form });
  },

  /** 知识库管理：重新解析（失败或未上架的书） */
  reparseKnowledgeDoc(docId: number): Promise<{ doc: KnowledgeAdminDoc }> {
    return request(`/knowledge/admin/docs/${docId}/reparse`, { method: "POST" });
  },

  /** 知识库管理：保存未上架版本（一本书只保留一份） */
  saveKnowledgeDraft(docId: number, payload: KnowledgeDraftPayload): Promise<{ doc: KnowledgeAdminDetail }> {
    return request(`/knowledge/admin/docs/${docId}/draft`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  publishKnowledgeDoc(docId: number): Promise<{ doc: KnowledgeAdminDoc }> {
    return request(`/knowledge/admin/docs/${docId}/publish`, { method: "POST" });
  },

  offlineKnowledgeDoc(docId: number): Promise<{ doc: KnowledgeAdminDoc }> {
    return request(`/knowledge/admin/docs/${docId}/offline`, { method: "POST" });
  },

  deleteKnowledgeDoc(docId: number): Promise<{ ok: boolean }> {
    return request(`/knowledge/admin/docs/${docId}`, { method: "DELETE" });
  },

  /** 诊断工单：客服只看自己的；主管 / 运营可传 scope=all */
  getDiagnosisTickets(params: {
    scope?: "mine" | "all";
    status?: "pending" | "done" | "dismissed" | "";
    /** 问题标签 key（细则项），空串 = 全部 */
    tag?: string;
    /** true 只看已入集；false 只看未入集；不传 = 全部 */
    promoted?: boolean | null;
    /** 主管复查队列：已处理、有诊断、未入集 */
    ready?: boolean;
    q?: string;
  } = {}): Promise<DiagnosisTicketList> {
    const query = new URLSearchParams();
    query.set("scope", params.scope || "all");
    query.set("status", params.status ?? "pending");
    if (params.tag) query.set("tag", params.tag);
    if (params.promoted === true) query.set("promoted", "true");
    if (params.promoted === false) query.set("promoted", "false");
    if (params.ready) query.set("ready", "true");
    if (params.q) query.set("q", params.q);
    return request(`/diagnosis/tickets?${query.toString()}`);
  },

  /** 历史会话 → 问题诊断：已有工单会原样返回（created=false） */
  createDiagnosisTicket(sessionId: string): Promise<{
    ticket: { id: number; ticket_no: string; status: string };
    created: boolean;
  }> {
    return request("/diagnosis/tickets", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId }),
    });
  },

  /** 历史会话 → 评测用例（同一会话在同一评测集只能转一次） */
  addObserveEvalExample(
    sessionId: string,
    payload: EvalExampleCreate,
  ): Promise<{
    example: { id: string; name: string; dataset_id: string; dataset_name: string };
  }> {
    return request(`/observe/sessions/${encodeURIComponent(sessionId)}/eval-example`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 诊断工单详情：工单 + 会话完整回放 */
  getDiagnosisTicket(ticketId: number): Promise<DiagnosisTicketDetail> {
    return request(`/diagnosis/tickets/${ticketId}`);
  },

  /** 诊断工单：完成 / 无需处理 / 重新打开 / 打回原处理人 / 改派给其他客服 */
  patchDiagnosisTicket(
    ticketId: number,
    payload:
      | { action: "complete"; note: string }
      | { action: "dismiss"; note: string }
      | { action: "reopen" }
      | { action: "return" }
      | { action: "reassign"; assignee_id: number },
  ): Promise<{ ticket: DiagnosisTicketDetail["ticket"] }> {
    return request(`/diagnosis/tickets/${ticketId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  /** 人工标注：每保存一次留一条快照（内容 + 时间 + 人） */
  postDiagnosisAnnotation(
    ticketId: number,
    payload: { note: string; reference: string },
  ): Promise<{
    annotation: {
      id: number;
      note: string;
      reference: string;
      annotator_name: string;
      created_at: string | null;
    };
    ticket: DiagnosisTicketDetail["ticket"];
    unchanged: boolean;
  }> {
    return request(`/diagnosis/tickets/${ticketId}/annotation`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 转评测集：需要「加入评测集」权限；一张工单只能转一次 */
  promoteDiagnosisTicket(
    ticketId: number,
    payload: EvalExampleCreate,
  ): Promise<{
    ticket: DiagnosisTicketDetail["ticket"];
    example: { id: string; name: string; dataset_id: string; dataset_name: string };
  }> {
    return request(`/diagnosis/tickets/${ticketId}/promote`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 改派下拉：客服列表 + 各自待处理量 */
  getDiagnosisAgents(): Promise<{ agents: DiagnosisAgent[] }> {
    return request("/diagnosis/agents");
  },

  /** 问题反馈：所有员工提交；管理端只给开发者 */
  submitFeedback(payload: FeedbackSubmitPayload): Promise<{ ticket: FeedbackTicket }> {
    return request("/feedback", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getFeedbackTickets(params: {
    status?: string;
    source?: string;
    q?: string;
    limit?: number;
  } = {}): Promise<FeedbackTicketList> {
    const query = new URLSearchParams();
    query.set("status", params.status ?? "pending");
    if (params.source) query.set("source", params.source);
    if (params.q) query.set("q", params.q);
    if (params.limit) query.set("limit", String(params.limit));
    return request(`/feedback/admin/tickets?${query.toString()}`);
  },

  getFeedbackTicket(ticketId: number): Promise<{ ticket: FeedbackTicket }> {
    return request(`/feedback/admin/tickets/${ticketId}`);
  },

  patchFeedbackTicket(
    ticketId: number,
    payload: FeedbackPatchPayload,
  ): Promise<{ ticket: FeedbackTicket }> {
    return request(`/feedback/admin/tickets/${ticketId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  /** 检索调试 / 切片管理：参数、已发布制度、最近任务 */
  getRagOverview(): Promise<RagOverview> {
    return request("/knowledge/admin/rag/overview");
  },

  /** 试跑切片：不改线上索引，只生成预览 */
  previewRagChunks(docId: number, chunk: Partial<RagSettings>): Promise<{ job: RagJob }> {
    return request("/knowledge/admin/rag/preview", {
      method: "POST",
      body: JSON.stringify({ doc_id: docId, chunk }),
    });
  },

  /** 这份制度最近一次试运行的结果，刷新和重启后都还在 */
  getLatestRagPreview(docId: number): Promise<RagPreviewLatest> {
    return request(`/knowledge/admin/rag/preview/latest?doc_id=${docId}`);
  },

  getRagJob(jobId: number): Promise<RagJobDetail> {
    return request(`/knowledge/admin/rag/jobs/${jobId}`);
  },

  getRagDocChunks(docId: number): Promise<{
    doc: {
      id: number;
      title: string;
      doc_no: string;
      version: string;
      status: string;
      content: string;
    };
    chunks: RagChunk[];
    fresh: boolean;
  }> {
    return request(`/knowledge/admin/rag/docs/${docId}/chunks`);
  },

  /** 检索测试：返回关键词/语义候选、融合得分与制度层级 */
  searchRag(payload: {
    query: string;
    keyword_top_n?: number;
    semantic_top_n?: number;
    final_top_k?: number;
    semantic_engine?: "llm" | "local";
  }): Promise<RagSearchResponse> {
    return request("/knowledge/admin/rag/search", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  /** 健康检查：顺带带回 Agent 版本号 */
  health(): Promise<{ ok: boolean; app: string; version: string }> {
    return request("/health");
  },
};
