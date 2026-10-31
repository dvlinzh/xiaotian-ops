import type {
  Agent,
  BehaviorSettings,
  BehaviorSettingsIn,
  ChatDebugResponse,
  ChatPoll,
  ChatResult,
  ConversationDetail,
  ConversationListItem,
  ConversationSummary,
  DemoScenario,
  DemoState,
  DemoStepResult,
  EvidenceUploadResult,
  Message,
  ModelSettings,
  ModelSettingsIn,
  ProductDetail,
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
};
