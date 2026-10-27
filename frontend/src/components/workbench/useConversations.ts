import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "../../api";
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
  clientMessageId: string;
  error: string;
}

function messageOf(error: unknown, fallback: string): string {
  if (error instanceof ApiError) return error.message || fallback;
  return fallback;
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
      setItems(rows);
      pollFails.current = 0;
      setConnectionLost(false);
      setLoading(false);
      if (supervisor) {
        const [summaryResult, agentsResult] = await Promise.allSettled([
          api.conversationSummary(),
          api.agents(),
        ]);
        if (seq !== listSeq.current) return;
        if (summaryResult.status === "fulfilled") setSummary(summaryResult.value);
        if (agentsResult.status === "fulfilled") setAgents(agentsResult.value);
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

  const handback = useCallback(
    async (reason: string, commitments: string[]): Promise<boolean> => {
      const id = selectedRef.current;
      if (!id) return false;
      return runAction(() => api.handback(id, reason, commitments));
    },
    [runAction],
  );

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
    async (content: string): Promise<boolean> => {
      const id = selectedRef.current;
      const text = content.trim();
      if (!id || !text) return false;
      const clientMessageId = crypto.randomUUID();
      setBusy(true);
      setError("");
      try {
        await api.sendConversationMessage(id, text, clientMessageId);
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
  };
}
