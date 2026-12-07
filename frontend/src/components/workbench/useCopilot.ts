import { useEffect, useState } from "react";

import { getToken } from "../../api";

export interface CopilotOverview {
  enabled: boolean;
  suggestionLimit: number;
  showEvidenceLink: boolean;
}

interface OverviewPayload {
  config?: {
    enabled?: boolean;
    suggestion_limit?: number;
    show_evidence_link?: boolean;
  };
  effective_enabled?: boolean;
}

/**
 * 工作台只认「最终生效」的 Copilot 开关：全局开 + 本人开。
 * 配置页改完后回到工作台会重新拉一次，不需要重启应用。
 */
export function useCopilotOverview(): CopilotOverview {
  const [overview, setOverview] = useState<CopilotOverview>({
    enabled: false,
    suggestionLimit: 2,
    showEvidenceLink: true,
  });

  useEffect(() => {
    let alive = true;

    const load = async () => {
      const token = getToken();
      if (!token) {
        if (alive) setOverview((prev) => ({ ...prev, enabled: false }));
        return;
      }
      try {
        const response = await fetch("/api/copilot/overview", {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!response.ok) return;
        const payload = (await response.json()) as OverviewPayload;
        if (!alive) return;
        setOverview({
          enabled: Boolean(payload.effective_enabled),
          suggestionLimit: Math.min(3, Math.max(1, Number(payload.config?.suggestion_limit) || 2)),
          showEvidenceLink: payload.config?.show_evidence_link !== false,
        });
      } catch {
        // 配置接口不可用时宁可不显示建议，也不冒充 Copilot 已开启。
      }
    };

    void load();
    const onFocus = () => void load();
    window.addEventListener("focus", onFocus);
    return () => {
      alive = false;
      window.removeEventListener("focus", onFocus);
    };
  }, []);

  return overview;
}
