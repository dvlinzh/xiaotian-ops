// Studio 顶部这次实验的详情：跑的时候看进度，跑完直接看结果（用例四态 + pass@k/pass^k + 每个评分项的通过/计分）。
// 逐条用例一表：每个评分项的结论 / 本条结论 / 运行数据（响应时间、token）；输入输出与 trace 点开行后的明细页看。
// 口径：不给整次批跑打一个总分，只给四态计数与逐项计数；数字一律用「通过/计分」这种写法，不用百分比。
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import type { EvalExperiment, EvalExperimentDetail, EvalExperimentRow, EvalRun } from "../../types";
import RunDetail from "./RunDetail";
import "./evalstudio.css";

/** 四态与「不稳定」的语义色：通过绿、不确定与不稳定蓝、其余红；没有结论走中性。 */
const verdictTone = (value: string) =>
  value === "通过"
    ? "ok"
    : value === "不通过" || value === "错误"
      ? "bad"
      : value === "不确定" || value === "不稳定"
        ? "warn"
        : "none";

/** 批跑里的阶段：agent 跑模型，rules/judges 判分，aggregate 汇总 */
const PHASE_LABEL: Record<string, string> = {
  agent: "跑 agent",
  rules: "规则判分",
  judges: "模型判分",
  aggregate: "汇总",
  done: "完成",
};

const fmtMs = (ms: number) =>
  ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)}ms`;

const fmtTokens = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n));

/** 四态的顺序：汇总块与筛选都用它。 */
const STATES = ["通过", "不通过", "不确定", "错误"] as const;

/** 一条用例的结论：单轮用后端给的；多轮按「错 > 不通过 > 不确定 > 全通过」合成（与后端同口径）。 */
const caseVerdictOf = (row: EvalExperimentRow): string => {
  if (row.status === "failed") return "错误";
  if (row.verdict) return row.verdict;
  const summary = row.summary;
  if (!summary) return "";
  if (summary.errors > 0) return "错误";
  if (summary.failed > 0) return "不通过";
  if (summary.unsure > 0) return "不确定";
  if (summary.passed > 0 && summary.passed >= row.rounds) return "通过";
  return "不确定";
};

/** 一条用例的结论色：多轮按通过轮数占计分轮数的比例分档。 */
const rowTone = (row: EvalExperimentRow): string => {
  const summary = row.summary;
  if (!summary || !summary.scored_rounds) return verdictTone(caseVerdictOf(row));
  if (summary.passed === summary.scored_rounds) return "ok";
  return summary.passed === 0 ? "bad" : "warn";
};

type Props = {
  /** 看哪次实验；null = 还没选 */
  experiment: EvalExperiment | null;
  /** 不再跟踪这次实验（页面上那次用） */
  onClose?: () => void;
  /** 弹窗里看的时候，状态条不吸顶 */
  variant?: "page" | "modal";
};

export default function ExperimentResult({ experiment, onClose, variant = "page" }: Props) {
  const [detail, setDetail] = useState<EvalExperimentDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [detailRunId, setDetailRunId] = useState<number | null>(null);
  const [verdictFilter, setVerdictFilter] = useState("全部");
  const [keyword, setKeyword] = useState("");

  const id = experiment?.id ?? null;
  const status = experiment?.status ?? "";

  const load = useCallback(async () => {
    if (!id) return;
    try {
      const data = await api.getEvalExperiment(id);
      setDetail(data);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取结果失败");
    }
  }, [id]);

  // 换实验就重置筛选与展开的行
  useEffect(() => {
    setDetailRunId(null);
    setVerdictFilter("全部");
    setKeyword("");
  }, [id]);

  // 跑的过程中每 3 秒刷一次；状态转 done 再刷一次拿最终结论。
  useEffect(() => {
    if (!id) {
      setDetail(null);
      return;
    }
    setLoading(true);
    void load().finally(() => setLoading(false));
    if (status !== "running") return;
    const timer = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(timer);
  }, [id, status, load]);

  // 反馈键列：发起时定的评估器全摆出来，跑的过程中列先在，判完逐格填上。
  const keyColumns = useMemo(() => {
    const keys = new Set<string>(experiment?.config?.evaluator_keys ?? []);
    (detail?.rows ?? []).forEach((row) =>
      Object.keys(row.key_verdicts ?? {}).forEach((key) => keys.add(key)),
    );
    return Array.from(keys).sort();
  }, [detail, experiment]);

  const keyStats = detail?.experiment.key_stats ?? {};

  // 反馈键 ↔ 评估器中文名：表头竖排用短名，tooltip 给完整键名。
  const keyNames = useMemo(() => {
    const keys = experiment?.config?.evaluator_keys ?? [];
    const names = experiment?.config?.evaluator_names ?? [];
    const map: Record<string, string> = {};
    keys.forEach((key, index) => {
      if (names[index]) map[key] = names[index];
    });
    return map;
  }, [experiment]);

  const visibleRows = useMemo(() => {
    const rows = detail?.rows ?? [];
    return rows.filter((row) => {
      if (verdictFilter !== "全部") {
        const hit =
          (row.verdict && row.verdict === verdictFilter) ||
          keyColumns.some((key) => row.key_verdicts?.[key]?.value === verdictFilter);
        if (!hit) return false;
      }
      if (keyword.trim()) {
        const text = `${row.case_id} ${row.case_name}`.toLowerCase();
        if (!text.includes(keyword.trim().toLowerCase())) return false;
      }
      return true;
    });
  }, [detail, verdictFilter, keyword, keyColumns]);

  const memberRun = (runId: number): EvalRun | undefined =>
    (detail?.members ?? []).find((member) => member.id === runId);

  // 汇总块：用例口径的四态计数（一条用例归一个状态）与总轮次
  const caseTally = useMemo(() => {
    const tally: Record<string, number> = { 通过: 0, 不通过: 0, 不确定: 0, 错误: 0 };
    (detail?.rows ?? []).forEach((row) => {
      const value = caseVerdictOf(row);
      if (value in tally) tally[value] += 1;
    });
    return tally;
  }, [detail]);

  const totalRounds = useMemo(
    () => (detail?.rows ?? []).reduce((sum, row) => sum + (row.rounds || 0), 0),
    [detail],
  );

  // pass@k / pass^k 只在多轮时有意义：@k=至少一轮通过的用例，^k=每轮都通过的用例（LangSmith 同名指标，按用例计）
  const multiRound = totalRounds > (detail?.rows.length ?? 0);
  const passFlags = useMemo(() => {
    const scoredRows = (detail?.rows ?? []).filter((row) => (row.summary?.scored_rounds ?? 0) > 0);
    const total = scoredRows.length;
    const atk = scoredRows.filter((row) => row.summary?.pass_at_k === 1).length;
    const powk = scoredRows.filter((row) => row.summary?.pass_pow_k === 1).length;
    return { atk: total ? `${atk}/${total}` : "—", powk: total ? `${powk}/${total}` : "—" };
  }, [detail]);

  // 性能汇总：全部用例 agent+判分总耗时的分位数与 token 合计（LangSmith 实验级同款：latency_p50/p99、total_tokens）
  const perf = useMemo(() => {
    const rows = detail?.rows ?? [];
    const latencies = rows
      .filter((row) => row.status !== "failed")
      .map((row) => row.agent_ms + row.judge_ms)
      .sort((a, b) => a - b);
    const at = (p: number) => {
      if (latencies.length === 0) return "—";
      const idx = Math.max(
        0,
        Math.min(latencies.length - 1, Math.ceil((p / 100) * latencies.length) - 1),
      );
      return fmtMs(latencies[idx]);
    };
    const tokens = rows.reduce((sum, row) => sum + row.prompt_tokens + row.completion_tokens, 0);
    return { p50: at(50), p99: at(99), tokens: fmtTokens(tokens) };
  }, [detail]);

  // 评分项按裁判类型分两行：规则裁判（code）/ 模型裁判，类型取自成员运行的评估器快照
  const keyGroups = useMemo(() => {
    const types: Record<string, string> = {};
    (detail?.members ?? []).forEach((member) =>
      member.evaluators.forEach((item) => {
        types[item.feedback_key] = item.type;
      }),
    );
    const rule = keyColumns.filter((key) => types[key] === "code");
    const judge = keyColumns.filter((key) => types[key] !== "code");
    return [
      { label: "规则裁判", keys: rule },
      { label: "模型裁判", keys: judge },
    ].filter((group) => group.keys.length > 0);
  }, [detail, keyColumns]);

  const keyCell = (key: string) => {
    const stats = keyStats[key];
    const scored = stats?.scored ?? 0;
    const passed = stats?.通过 ?? 0;
    const tone = scored === 0 ? "" : passed === scored ? "ok" : passed === 0 ? "bad" : "warn";
    const unsure = stats?.不确定 ?? 0;
    const errors = stats?.错误 ?? 0;
    const extra = [unsure ? `不确定 ${unsure}` : "", errors ? `错误 ${errors}` : ""]
      .filter(Boolean)
      .join(" · ");
    return (
      <div
        className="evc-metrics__cell"
        key={key}
        title={`${key} · 通过 ${passed} · 不通过 ${stats?.不通过 ?? 0}${
          extra ? ` · ${extra}` : ""
        }`}
      >
        <span className="evc-metrics__k">{keyNames[key] ?? key}</span>
        <b className={`evc-metrics__v${tone ? ` evx-metrics__v--${tone}` : ""}`}>
          {scored ? `${passed}/${scored}` : "—"}
        </b>
      </div>
    );
  };

  if (!experiment) return null;

  // 进度：已跑完的用例 + 当前用例跑到哪一步（轮次 + 判了几个评估器）。
  const runningMember = (detail?.members ?? []).find((item) => item.status === "running");
  const memberProgress = runningMember?.progress;
  const caseCount = experiment.case_count || 0;
  const doneCases = experiment.done_cases || 0;
  const caseFraction = runningMember
    ? Math.min(
        1,
        ((Math.max(memberProgress?.round ?? 1, 1) - 1) +
          (memberProgress?.evaluators_done ?? 0) /
            Math.max(memberProgress?.evaluators_total ?? 1, 1)) /
          Math.max(runningMember.repetitions || 1, 1),
      )
    : 0;
  const percent = caseCount
    ? Math.min(100, Math.round(((doneCases + caseFraction) / caseCount) * 100))
    : 0;

  const currentCase = experiment.progress?.current_case ?? "";
  const phaseLabel = PHASE_LABEL[memberProgress?.phase ?? ""] ?? "";
  const judgeProgress =
    memberProgress && memberProgress.evaluators_total
      ? ` ${memberProgress.evaluators_done}/${memberProgress.evaluators_total}`
      : "";

  const statusText =
    status === "running"
      ? `运行中 ${doneCases}/${caseCount}${
          currentCase ? ` · 正在跑「${currentCase}」` : ""
        }${phaseLabel ? ` · ${phaseLabel}${judgeProgress}` : ""}`
      : status === "failed"
        ? `失败${experiment.progress?.error ? `：${experiment.progress.error}` : ""}`
        : "已完成";

  const summary = detail?.experiment.summary ?? null;

  return (
    <>
      <div className={`evx-runbar${variant === "modal" ? " evx-runbar--modal" : ""}`}>
        <span className={`evx-runbar__dot evx-runbar__dot--${status}`} />
        {/* 弹窗标题里已有名字，不再重复；页内嵌时这里就是当前实验的标识 */}
        {variant === "page" ? <strong className="evx-nowrap">{experiment.name}</strong> : null}
        <span className="evx-runbar__text">{statusText}</span>
        {/* 进度条只在跑的时候给；跑完只剩结果 */}
        {status === "running" ? (
          <>
            <span className="evx-progress">
              <span className="evx-progress__fill" style={{ width: `${percent}%` }} />
            </span>
            <span className="evc-muted evx-nowrap">
              {doneCases}/{caseCount}
            </span>
          </>
        ) : null}
        {onClose ? (
          <button
            type="button"
            className="evc-linkbtn"
            onClick={onClose}
            title="不再跟踪这次实验"
          >
            不跟踪
          </button>
        ) : null}
      </div>

      <section className="evx-report">
        {/* 汇总：这次批跑的结果总览（用例四态 + 每个评分项的通过/计分），下面表格按这个口径逐条展开 */}
        <div className="evx-sum">
          <div className="evs-runs__bar">
            <strong className="evx-nowrap">结果</strong>
            <span className="evc-muted">
              {detail
                ? `${detail.rows.length} 条用例 · ${totalRounds} 轮 · ${keyColumns.length} 个评分项`
                : "读取中…"}
            </span>
            <span className="evc-spacer" />
            <input
              className="adm-input evx-search"
              value={keyword}
              placeholder="搜用例"
              onChange={(event) => setKeyword(event.target.value)}
            />
            <select
              className="adm-input"
              value={verdictFilter}
              aria-label="按结论筛选"
              onChange={(event) => setVerdictFilter(event.target.value)}
            >
              {["全部", ...STATES].map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </div>

          {detail && detail.rows.length > 0 ? (
            <div className="evc-metrics evx-metrics">
              {STATES.map((state) => (
                <div className="evc-metrics__cell" key={state}>
                  <span className="evc-metrics__k">{state}用例</span>
                  <b
                    className={`evc-metrics__v${
                      caseTally[state] > 0 ? ` evx-metrics__v--${verdictTone(state)}` : ""
                    }`}
                  >
                    {caseTally[state]}
                  </b>
                </div>
              ))}
              {multiRound ? (
                <>
                  <div className="evc-metrics__cell" title="至少一轮通过的用例 / 有计分轮次的用例">
                    <span className="evc-metrics__k">pass@k</span>
                    <b className="evc-metrics__v">{passFlags.atk}</b>
                  </div>
                  <div className="evc-metrics__cell" title="所有轮次都通过的用例 / 有计分轮次的用例">
                    <span className="evc-metrics__k">pass^k</span>
                    <b className="evc-metrics__v">{passFlags.powk}</b>
                  </div>
                  {summary ? (
                    <div className="evc-metrics__cell" title="全部用例的轮次合并：通过轮次 / 计分轮次">
                      <span className="evc-metrics__k">按轮通过/计分</span>
                      <b className="evc-metrics__v">
                        {summary.passed}/{summary.scored_rounds}
                      </b>
                    </div>
                  ) : null}
                </>
              ) : null}
              <div className="evc-metrics__cell" title="全部用例 agent+判分总耗时的中位数">
                <span className="evc-metrics__k">耗时 P50</span>
                <b className="evc-metrics__v">{perf.p50}</b>
              </div>
              <div className="evc-metrics__cell" title="全部用例 agent+判分总耗时的 P99，看最慢的那批">
                <span className="evc-metrics__k">耗时 P99</span>
                <b className="evc-metrics__v">{perf.p99}</b>
              </div>
              <div className="evc-metrics__cell" title="所有轮次 token 合计（输入+输出）">
                <span className="evc-metrics__k">token 合计</span>
                <b className="evc-metrics__v">{perf.tokens}</b>
              </div>
            </div>
          ) : null}

          {keyGroups.length > 0 ? (
            <div className="evx-metricsgroup">
              <span className="evx-metricsgroup__label">按评分项 · 通过/计分轮次</span>
              <div className="evc-metrics evx-metrics">
                {keyGroups.map((group) => (
                  <Fragment key={group.label}>
                    {/* 组标签占满一整行：规则裁判一行、模型裁判一行，同属一块指标带 */}
                    <div className="evx-metrics__grouplabel">{group.label}</div>
                    {group.keys.map(keyCell)}
                  </Fragment>
                ))}
              </div>
            </div>
          ) : null}
        </div>
        {error ? <p className="evc-error">{error}</p> : null}
        {loading && !detail ? <p className="evc-muted">读取结果中…</p> : null}
        {detail && keyColumns.length > 0 ? (
          <div className="adm-table-wrap">
            <table className="adm-table evx-matrix">
              <thead>
                <tr>
                  <th className="evx-col evx-col--case">用例</th>
                  {keyColumns.map((key) => (
                    <th className="evx-col evx-col--key" key={key} title={key}>
                      <span className="evx-keyhead">{keyNames[key] ?? key}</span>
                    </th>
                  ))}
                  <th className="evx-col evx-col--rate" title="这条用例的结论：单轮给状态，多轮给通过/计分轮次">
                    本条结论
                  </th>
                  <th className="evx-col evx-col--basic">运行数据</th>
                  <th aria-label="明细" />
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((row) => {
                  const run = memberRun(row.run_id);
                  const openRun = detailRunId === row.run_id;
                  const basicText = `${fmtMs(row.agent_ms + row.judge_ms)} · token ${fmtTokens(
                    row.prompt_tokens,
                  )}/${fmtTokens(row.completion_tokens)}`;
                  return (
                    <Fragment key={row.case_id}>
                      <tr className={`evs-runs__row${openRun ? " is-open" : ""}`}>
                        <td>
                          <button
                            type="button"
                            className="evx-casebtn"
                            onClick={() => setDetailRunId(openRun ? null : row.run_id)}
                            aria-expanded={openRun}
                          >
                            <span className="evc-mono">{row.case_id}</span>
                            <span className="evx-clip evx-clip--case">{row.case_name}</span>
                          </button>
                          {row.status === "failed" ? (
                            <span className="evc-chip evc-chip--warn">运行失败</span>
                          ) : null}
                        </td>
                        {keyColumns.map((key) => {
                          const item = row.key_verdicts?.[key];
                          const value = item?.value ?? "—";
                          return (
                            <td className="evx-keycell" key={key}>
                              <span
                                className={`evx-verdict evx-verdict--${verdictTone(value)} evx-verdict--sm`}
                                title={`${keyNames[key] ?? key} · ${value}${
                                  item?.rounds?.length ? ` · ${item.rounds.join(" / ")}` : ""
                                }`}
                              >
                                {value}
                              </span>
                            </td>
                          );
                        })}
                        <td title={`${row.rounds}/${row.repetitions} 轮`}>
                          {row.rounds > 1 && row.summary ? (
                            <span className={`evx-verdict evx-verdict--${rowTone(row)}`}>
                              {row.summary.passed}/{row.summary.scored_rounds} 轮
                            </span>
                          ) : (
                            <span className={`evx-verdict evx-verdict--${verdictTone(row.verdict)}`}>
                              {row.verdict || "—"}
                            </span>
                          )}
                        </td>
                        <td title={basicText}>
                          <span className="evx-clip evx-clip--basic">{basicText}</span>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="evx-expandbtn"
                            onClick={() => setDetailRunId(openRun ? null : row.run_id)}
                            aria-expanded={openRun}
                            aria-label={openRun ? "收起这条的明细" : "展开这条的明细"}
                          >
                            <span className="evc-rcard__caret">{openRun ? "▾" : "▸"}</span>
                          </button>
                        </td>
                      </tr>
                      {openRun && run ? (
                        <tr className="evs-runs__detail">
                          <td colSpan={keyColumns.length + 4}>
                            <RunDetail run={run} />
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        {detail && keyColumns.length === 0 ? (
          <p className="evc-muted">
            {status === "running" ? "还在跑，跑完一条出一条出现。" : "这次批跑还没有判定结果。"}
          </p>
        ) : null}
      </section>
    </>
  );
}
