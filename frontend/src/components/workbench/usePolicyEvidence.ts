import { useEffect, useState } from "react";

import { getToken } from "../../api";

export interface PolicyEvidenceItem {
  id: string;
  title: string;
  source: string;
  text: string;
  kind: string;
  highlights: string[];
}

interface Payload {
  enabled?: boolean;
  items?: PolicyEvidenceItem[];
}

/**
 * 右栏制度依据：从已发布知识库检索，不从会话原话里拼“依据”。
 * queryKey 变化（换会话、来新消息、工单状态变化）时才重新检索。
 */
export function usePolicyEvidence(
  sessionId: string | undefined,
  enabled: boolean,
  queryKey: string,
): { items: PolicyEvidenceItem[]; loading: boolean } {
  const [items, setItems] = useState<PolicyEvidenceItem[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!enabled || !sessionId) {
      setItems([]);
      setLoading(false);
      return;
    }
    const token = getToken();
    if (!token) {
      setItems([]);
      return;
    }
    let alive = true;
    const controller = new AbortController();
    setLoading(true);
    fetch(`/api/copilot/evidence/${encodeURIComponent(sessionId)}`, {
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) return null;
        return (await response.json()) as Payload;
      })
      .then((payload) => {
        if (!alive) return;
        setItems(payload?.enabled === false ? [] : payload?.items ?? []);
      })
      .catch(() => {
        if (alive) setItems([]);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
      controller.abort();
    };
  }, [sessionId, enabled, queryKey]);

  return { items, loading };
}
