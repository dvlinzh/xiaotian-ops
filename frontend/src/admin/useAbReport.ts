import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api";
import type { EvalExperimentCompare, EvalExperimentDetail } from "../types";

/**
 * A/B 报告的取数口径：A、B 两份实验详情 + 同一套实验对比。
 * 提示词页和运行记录页都从这里取数，避免各自拼一份报告数据。
 */
export function useAbReport(
  aId: number | null | undefined,
  bId: number | null | undefined,
  pollMs = 0,
) {
  const [detailA, setDetailA] = useState<EvalExperimentDetail | null>(null);
  const [detailB, setDetailB] = useState<EvalExperimentDetail | null>(null);
  const [compare, setCompare] = useState<EvalExperimentCompare | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  /** 关掉再开另一份报告时，丢弃上一份的迟到响应 */
  const seq = useRef(0);

  const reload = useCallback(async (silent = false) => {
    if (aId == null || bId == null) return;
    const run = ++seq.current;
    if (!silent) setLoading(true);
    try {
      const [nextA, nextB] = await Promise.all([
        api.getEvalExperiment(aId),
        api.getEvalExperiment(bId),
      ]);
      let nextCompare: EvalExperimentCompare | null = null;
      try {
        // compare 的目标是 B 草稿，基线是 A 线上
        nextCompare = await api.compareEvalExperiments(bId, aId);
      } catch {
        nextCompare = null;
      }
      if (run !== seq.current) return;
      setDetailA(nextA);
      setDetailB(nextB);
      setCompare(nextCompare);
      setError("");
    } catch (err) {
      if (run !== seq.current) return;
      setError(err instanceof Error ? err.message : "读取 A/B 报告失败");
    } finally {
      if (run === seq.current) setLoading(false);
    }
  }, [aId, bId]);

  useEffect(() => {
    seq.current += 1;
    if (aId == null || bId == null) {
      setDetailA(null);
      setDetailB(null);
      setCompare(null);
      setError("");
      setLoading(false);
      return;
    }
    setDetailA(null);
    setDetailB(null);
    setCompare(null);
    setError("");
    void reload();
    if (!pollMs) return;
    const timer = window.setInterval(() => void reload(true), pollMs);
    return () => window.clearInterval(timer);
  }, [aId, bId, pollMs, reload]);

  return { detailA, detailB, compare, loading, error, reload };
}
