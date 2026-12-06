import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "../../api";
import { notifyAttention } from "../../attention";
import type {
  Agent,
  ConversationDetail,
  ConversationListItem,
  ConversationSummary,
} from "../../types";

const POLL_MS = 2000;
const FAIL_THRESHOLD = 3;

export interface FailedMessage {
  id: number;
  sessionId: string;
  content: string;
  attachments?: string[];
  clientMessageId: string;
  error: string;
}

const RAW_ERROR_MAP: Array<[RegExp, string]> = [
  [/internal server error|\b500\b/i, "服务暂时不可用，稍后重试"],
  [/bad gateway|\b502\b|service unavailable|\b503\b/i, "服务正在重启，稍后重试"],
  [/failed to fetch|networkerror|network error|load failed/i, "网络连接失败，检查网络后重试"],
  [/timeout|timed out/i, "请求超时，重试一下"],
];

/**
 * 后端的中文业务错误原样给人看；英文原文（Internal Server Error 这类）
 * 对坐席没有信息量，换成人话，别让工作台里冒出英文。
 */
function humanize(raw: string, fallback: string): string {
  const text = (raw || "").trim();
  if (!text) return fallback;
  for (const [pattern, human] of RAW_ERROR_MAP) {
    if (pattern.test(text)) return human;
  }
  if (/^[\x00-\x7F]+$/.test(text)) return fallback;
  return text;
}

function messageOf(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return humanize(error.message, fallback);
  return humanize(error instanceof Error ? error.message : "", fallback);
}

/**
 * 会话列表与详情的 2 秒轮询。页面隐藏时暂停；慢请求用序号丢弃，
 * 避免旧响应覆盖新选择。动作失败只写 error，不打断轮询。
 */
export function useConversations(scope: "mine" | "all", supervisor: boolean) {
  const [items, setItems] = useState<ConversationListItem[]>([]);
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [connectionLost, setConnectionLost] = useState(false);
  const [busy, setBusy] = useState(false);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [summary, setSummary] = useState<ConversationSummary | null>(null);
  const [failed, setFailed] = useState<FailedMessage[]>([]);

  const selectedRef = useRef<string | null>(null);
  const itemsRef = useRef<ConversationListItem[]>([]);
  const listSeq = useRef(0);
  const detailSeq = useRef(0);
  const pollFails = useRef(0);
  const failedRef = useRef<FailedMessage[]>([]);
  const failedIdRef = useRef(-1);

  itemsRef.current = items;
  failedRef.current = failed;

  const select = useCallback((id: string | null) => {
    if (selectedRef.current === id) return;
    selectedRef.current = id;
    setSelectedId(id);
    setDetail(null);
    setDetailLoading(id !== null);
    setError("");
  }, []);

  const loadList = useCallback(async (): Promise<void> => {
    const seq = ++listSeq.current;
    try {
      const rows = await api.conversations(scope);
      if (seq !== listSeq.current) return;
      const before = itemsRef.current.reduce((sum, row) => sum + (row.unread || 0), 0);
      const after = rows.reduce((sum, row) => sum + (row.unread || 0), 0);
      setItems(rows);
      if (before !== after) notifyAttention();
      pollFails.current = 0;
      setConnectionLost(false);
      setError("");
      setLoading(false);
      if (supervisor) {
        const [summaryResult, agentsResult] = await Promise.allSettled([
          api.conversationSummary(),
          api.agents(),
        ]);
        if (seq !== listSeq.current) return;
        if (summaryResult.status === "fulfilled") setSummary(summaryResult.value);
        if (agentsResult.status === "fulfilled") setAgents(agentsResult.value);
      } else {
        // 改派要用同事名单：客服也需要，不再只在主管视图拉一次。
        const agentsResult = await Promise.allSettled([api.agents()]);
        if (seq !== listSeq.current) return;
        if (agentsResult[0].status === "fulfilled") setAgents(agentsResult[0].value);
      }
    } catch (err) {
      if (seq !== listSeq.current) return;
      pollFails.current += 1;
      setLoading(false);
      if (itemsRef.current.length === 0) setError(messageOf(err, "会话加载失败"));
      if (pollFails.current >= FAIL_THRESHOLD) setConnectionLost(true);
    }
  }, [scope, supervisor]);

  const loadDetail = useCallback(async (id: string): Promise<ConversationDetail | null> => {
    const seq = ++detailSeq.current;
    try {
      const data = await api.conversation(id);
      if (seq !== detailSeq.current || selectedRef.current !== id) return null;
      setDetail(data);
      setDetailLoading(false);
      // 打开就看到了：行内角标马上灭，别等下一轮列表，更别等导航自己轮询
      if (itemsRef.current.some((row) => row.session_id === id && row.unread > 0)) {
        setItems((prev) =>
          prev.map((row) => (row.session_id === id ? { ...row, unread: 0 } : row)),
        );
        notifyAttention();
      }
      return data;
    } catch (err) {
      if (seq !== detailSeq.current || selectedRef.current !== id) return null;
      setDetailLoading(false);
      setError(messageOf(err, "会话加载失败"));
      return null;
    }
  }, []);

  useEffect(() => {
    void loadList();
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadList();
    }, POLL_MS);
    const onVisible = () => {
      if (!document.hidden) void loadList();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [loadList]);

  useEffect(() => {
    if (!selectedId) return;
    void loadDetail(selectedId);
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadDetail(selectedId);
    }, POLL_MS);
    const onVisible = () => {
      if (!document.hidden) void loadDetail(selectedId);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [selectedId, loadDetail]);

  const runAction = useCallback(
    async (action: () => Promise<ConversationDetail>): Promise<boolean> => {
      const id = selectedRef.current;
      if (!id) return false;
      setBusy(true);
      setError("");
      try {
        const result = await action();
        if (selectedRef.current === id) setDetail(result);
        await loadList();
        return true;
      } catch (err) {
        setError(messageOf(err, "操作失败"));
        if (err instanceof ApiError && (err.status === 409 || err.status === 403)) {
          void loadDetail(id);
          void loadList();
        }
        return false;
      } finally {
        setBusy(false);
      }
    },
    [loadDetail, loadList],
  );

  const takeover = useCallback(async (): Promise<boolean> => {
    const id = selectedRef.current;
    if (!id) return false;
    return runAction(() => api.takeover(id));
  }, [runAction]);

  const handback = useCallback(async (): Promise<boolean> => {
    const id = selectedRef.current;
    if (!id) return false;
    return runAction(() => api.handback(id));
  }, [runAction]);

  const close = useCallback(
    async (reason: string, conclusion: string): Promise<boolean> => {
      const id = selectedRef.current;
      if (!id) return false;
      return runAction(() => api.closeConversation(id, reason, conclusion));
    },
    [runAction],
  );

  const reassign = useCallback(
    async (ownerId: number): Promise<boolean> => {
      const id = selectedRef.current;
      if (!id) return false;
      return runAction(() => api.reassign(id, ownerId));
    },
    [runAction],
  );

  /** 重试这一轮：失败卡片上的主按钮，跑通后详情里会多出一条 AI 回复 */
  const retryAgentTurn = useCallback(async (): Promise<boolean> => {
    const id = selectedRef.current;
    if (!id) return false;
    return runAction(() => api.retryAgentTurn(id));
  }, [runAction]);

  const refreshAfterSend = useCallback(
    async (id: string): Promise<void> => {
      try {
        const data = await api.conversation(id);
        if (selectedRef.current === id) setDetail(data);
      } catch {
        setError("消息已发送，会话刷新稍后自动恢复");
      }
      await loadList();
    },
    [loadList],
  );

  const send = useCallback(
    async (content: string, attachments: string[] = []): Promise<boolean> => {
      const id = selectedRef.current;
      const text = content.trim();
      if (!id || (!text && attachments.length === 0)) return false;
      const clientMessageId = crypto.randomUUID();
      setBusy(true);
      setError("");
      try {
        await api.sendConversationMessage(id, text, clientMessageId, attachments);
      } catch (err) {
        const message = messageOf(err, "发送失败");
        const failedId = failedIdRef.current;
        failedIdRef.current -= 1;
        setFailed((prev) => [
          ...prev,
          {
            id: failedId,
            sessionId: id,
            content: text,
            attachments,
            clientMessageId,
            error: message,
          },
        ]);
        setBusy(false);
        return false;
      }
      setFailed((prev) =>
        prev.filter((item) => item.clientMessageId !== clientMessageId),
      );
      await refreshAfterSend(id);
      setBusy(false);
      return true;
    },
    [refreshAfterSend],
  );

  const retry = useCallback(
    async (failedId: number): Promise<boolean> => {
      const entry = failedRef.current.find((item) => item.id === failedId);
      if (!entry) return false;
      setBusy(true);
      setError("");
      try {
        await api.sendConversationMessage(
          entry.sessionId,
          entry.content,
          entry.clientMessageId,
          entry.attachments ?? [],
        );
      } catch (err) {
        const message = messageOf(err, "发送失败");
        setFailed((prev) =>
          prev.map((item) => (item.id === failedId ? { ...item, error: message } : item)),
        );
        setBusy(false);
        return false;
      }
      setFailed((prev) => prev.filter((item) => item.id !== failedId));
      await refreshAfterSend(entry.sessionId);
      setBusy(false);
      return true;
    },
    [refreshAfterSend],
  );

  const refresh = useCallback(async (): Promise<void> => {
    setConnectionLost(false);
    pollFails.current = 0;
    await loadList();
    const id = selectedRef.current;
    if (id) await loadDetail(id);
  }, [loadList, loadDetail]);

  const clearError = useCallback(() => setError(""), []);

  return {
    items,
    detail,
    selectedId,
    loading,
    detailLoading,
    error,
    connectionLost,
    busy,
    agents,
    summary,
    failed,
    select,
    refresh,
    clearError,
    takeover,
    handback,
    send,
    retry,
    close,
    reassign,
    retryAgentTurn,
  };
}
