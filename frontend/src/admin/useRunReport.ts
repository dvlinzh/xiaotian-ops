import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api";
import type { EvalExperimentDetail } from "../types";

/**
 * 单次运行的报告取数：后端按实验详情的形状返回，
 * 运行记录页就能和批跑 / A/B 共用同一套报告模板。
 */
export function useRunReport(runId: number | null, pollMs = 0) {
  const [report, setReport] = useState<EvalExperimentDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  /** 关掉再开另一条时，丢弃上一条的迟到响应 */
  const seq = useRef(0);

  const reload = useCallback(async (silent = false) => {
    if (runId == null) return;
    const current = ++seq.current;
    if (!silent) setLoading(true);
    try {
      const next = await api.getEvalRunReport(runId);
      if (current !== seq.current) return;
      setReport(next);
      setError("");
    } catch (err) {
      if (current !== seq.current) return;
      setError(err instanceof Error ? err.message : "读取运行报告失败");
    } finally {
      if (current === seq.current) setLoading(false);
    }
  }, [runId]);

  useEffect(() => {
    seq.current += 1;
    if (runId == null) {
      setReport(null);
      setError("");
      setLoading(false);
      return;
    }
    setReport(null);
    setError("");
    void reload();
    if (!pollMs) return;
    const timer = window.setInterval(() => void reload(true), pollMs);
    return () => window.clearInterval(timer);
  }, [runId, pollMs, reload]);

  return { report, loading, error, reload };
}
