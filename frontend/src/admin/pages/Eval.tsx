// 评测体系 · Studio：选数据集、选配置，开一次实验；下面看这次跑的逐条结论。
//
// 对齐 LangSmith：配置与「跑什么」定在页面上（发起区常驻），结果与对比在下面。
// 一次实验 = 一份配置 × 一个数据集全量跑一遍；配置与评估器在发起时快照进实验。
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import type {
  EvalDataset,
  EvalExperiment,
  EvalExperimentCompare,
  EvalExperimentDetail,
  EvalRun,
} from "../../types";
import EvalExperimentForm from "./EvalExperimentForm";
import RunDetail from "./RunDetail";
import { deltaTone, passRateText } from "./EvalSet";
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

const promptSummary = (versions: Record<string, string>) =>
  Object.entries(versions ?? {})
    .filter(([, version]) => version)
    .map(([node, version]) => version)
    .join(" · ");

/** 本地时间：库里存的是 naive UTC，不带 Z 会被当本地时间，这里补上再转。 */
const fmtLocal = (iso: string | null) => {
  if (!iso) return "—";
  const date = new Date(/[Zz]|[+-]\d{2}:\d{2}$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(
    date.getMinutes(),
  )}`;
};

export default function Eval() {
  const [searchParams] = useSearchParams();
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [experiments, setExperiments] = useState<{
    loading: boolean;
    error: string;
    rows: EvalExperiment[];
  }>({ loading: true, error: "", rows: [] });
  const [datasetFilter, setDatasetFilter] = useState(searchParams.get("dataset") ?? "");
  /** 正在跟踪的这次实验：页头下方给出进度条 */
  const [activeId, setActiveId] = useState<number | null>(null);
  const runbarRef = useRef<HTMLDivElement | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<{
    loading: boolean;
    error: string;
    data: EvalExperimentDetail | null;
  }>({ loading: false, error: "", data: null });
  const [detailRunId, setDetailRunId] = useState<number | null>(null);
  const [verdictFilter, setVerdictFilter] = useState("全部");
  const [keyword, setKeyword] = useState("");
  const [compare, setCompare] = useState<{
    forId: number | null;
    baselineId: number | null;
    loading: boolean;
    error: string;
    data: EvalExperimentCompare | null;
  }>({ forId: null, baselineId: null, loading: false, error: "", data: null });

  const loadExperiments = useCallback(async () => {
    try {
      const resp = await api.getEvalExperiments(datasetFilter || undefined);
      setExperiments({ loading: false, error: "", rows: resp.experiments ?? [] });
    } catch (err) {
      setExperiments({
        loading: false,
        error: err instanceof Error ? err.message : "读取实验失败",
        rows: [],
      });
    }
  }, [datasetFilter]);

  useEffect(() => {
    void loadExperiments();
    api
      .getEvalDatasets()
      .then((resp) => setDatasets(resp.datasets ?? []))
      .catch(() => undefined);
  }, [loadExperiments]);

  // 有批跑在跑就轮询：进度条要自己走，不靠人点刷新。
  const running = experiments.rows.some((item) => item.status === "running");
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => void loadExperiments(), 3000);
    return () => window.clearInterval(timer);
  }, [running, loadExperiments]);
  const openDetail = async (experiment: EvalExperiment) => {
    if (expandedId === experiment.id) {
      setExpandedId(null);
      return;
    }
    setExpandedId(experiment.id);
    setDetail({ loading: true, error: "", data: null });
    setDetailRunId(null);
    setVerdictFilter("全部");
    setKeyword("");
    try {
      const resp = await api.getEvalExperiment(experiment.id);
      setDetail({ loading: false, error: "", data: resp });
    } catch (err) {
      setDetail({
        loading: false,
        error: err instanceof Error ? err.message : "读取结果失败",
        data: null,
      });
    }
  };

  // ?exp=<id> 直接展开某次批跑的结果表，方便从别处深链过来。
  useEffect(() => {
    const id = Number(searchParams.get("exp") ?? "");
    if (!id || expandedId === id) return;
    const target = experiments.rows.find((item) => item.id === id);
    if (target) void openDetail(target);
  }, [experiments.rows, expandedId, searchParams]);

  const openCompare = (experiment: EvalExperiment) => {
    setCompare({
      forId: experiment.id,
      baselineId: experiment.baseline_experiment_id,
      loading: false,
      error: "",
      data: null,
    });
  };

  const setCompareBaseline = (baselineId: number | null) =>
    setCompare((prev) => ({ ...prev, baselineId }));

  useEffect(() => {
    if (!compare.forId || !compare.baselineId) return;
    setCompare((prev) => ({ ...prev, loading: true, error: "" }));
    api
      .compareEvalExperiments(compare.forId, compare.baselineId)
      .then((data) => setCompare((prev) => ({ ...prev, loading: false, error: "", data })))
      .catch((err) =>
        setCompare((prev) => ({
          ...prev,
          loading: false,
          error: err instanceof Error ? err.message : "对比失败",
          data: null,
        })),
      );
  }, [compare.forId, compare.baselineId]);

  const rememberBaseline = async () => {
    if (!compare.forId) return;
    try {
      await api.setEvalExperimentBaseline(compare.forId, compare.baselineId);
      await loadExperiments();
    } catch (err) {
      setCompare((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "记住基线失败",
      }));
    }
  };

  const removeExperiment = async (experiment: EvalExperiment) => {
    if (
      !window.confirm(`删掉批跑「${experiment.name}」？\n成员单条运行与判定记录一起删。`)
    ) {
      return;
    }
    try {
      await api.deleteEvalExperiment(experiment.id);
      if (expandedId === experiment.id) setExpandedId(null);
      setCompare((prev) => ({ ...prev, forId: null, data: null }));
      await loadExperiments();
    } catch (err) {
      setExperiments((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "删除失败",
      }));
    }
  };

  const datasetName = (id: string) =>
    datasets.find((item) => item.id === id)?.name ?? "—";

  /** 正在跟踪的这次实验（列表里的最新状态，进度条靠轮询刷新）。 */
  const activeRun = useMemo(
    () => experiments.rows.find((item) => item.id === activeId) ?? null,
    [experiments.rows, activeId],
  );

  /** 与基线比：通过率差多少个百分点。 */
  const baselineDelta = (experiment: EvalExperiment) => {
    if (!experiment.baseline_experiment_id) return null;
    const base = experiments.rows.find(
      (item) => item.id === experiment.baseline_experiment_id,
    );
    const rate = experiment.summary?.pass_rate;
    const baseRate = base?.summary?.pass_rate;
    if (rate == null || baseRate == null) return null;
    return { base, delta: rate - baseRate };
  };

  // 结果表：列 = 每个反馈键，行 = 每条用例。
  const keyColumns = useMemo(() => {
    const keys = new Set<string>();
    (detail.data?.rows ?? []).forEach((row) =>
      Object.keys(row.key_verdicts ?? {}).forEach((key) => keys.add(key)),
    );
    return Array.from(keys).sort();
  }, [detail.data]);

  const visibleRows = useMemo(() => {
    const rows = detail.data?.rows ?? [];
    return rows.filter((row) => {
      if (verdictFilter !== "全部") {
        const hit =
          (row.verdict && row.verdict === verdictFilter) ||
          keyColumns.some(
            (key) => row.key_verdicts?.[key]?.value === verdictFilter,
          );
        if (!hit) return false;
      }
      if (keyword.trim()) {
        const text = `${row.case_id} ${row.case_name}`.toLowerCase();
        if (!text.includes(keyword.trim().toLowerCase())) return false;
      }
      return true;
    });
  }, [detail.data, verdictFilter, keyword, keyColumns]);

  const memberRun = (runId: number): EvalRun | undefined =>
    (detail.data?.members ?? []).find((member) => member.id === runId);

  const compareBase = compare.data?.base;
  const compareTarget = compare.data?.target;
  const compareData = compare.data;

  return (
    <div className="adm-page evs-page evx-page">
      <header className="adm-page-head">
        <div>
          <h1 className="adm-page-title">Studio</h1>
          <p className="adm-page-sub">选数据集、选配置，开一次实验。</p>
        </div>
      </header>

      {activeRun ? (
        <div className="evx-runbar" ref={runbarRef}>
          <span className={`evx-runbar__dot evx-runbar__dot--${activeRun.status}`} />
          <strong className="evx-nowrap">{activeRun.name}</strong>
          <span className="evx-runbar__text">
            {activeRun.status === "running"
              ? `运行中 ${activeRun.done_cases}/${activeRun.case_count}${
                  activeRun.progress.current_case
                    ? ` · 正在跑「${activeRun.progress.current_case}」`
                    : ""
                }`
              : activeRun.status === "failed"
                ? `失败${activeRun.progress.error ? `：${activeRun.progress.error}` : ""}`
                : `已完成 ${activeRun.done_cases}/${activeRun.case_count}${
                    activeRun.summary?.pass_rate == null
                      ? ""
                      : ` · 通过率 ${Math.round(activeRun.summary.pass_rate * 100)}%`
                  }`}
          </span>
          <span className="evx-progress">
            <span
              className="evx-progress__fill"
              style={{
                width: `${
                  activeRun.case_count
                    ? Math.round((activeRun.done_cases / activeRun.case_count) * 100)
                    : 0
                }%`,
              }}
            />
          </span>
          <span className="evc-muted evx-nowrap">
            {activeRun.done_cases}/{activeRun.case_count}
          </span>
          <button
            type="button"
            className="evc-linkbtn"
            onClick={() => setActiveId(null)}
            title="不再跟踪这次实验"
          >
            不跟踪
          </button>
        </div>
      ) : null}

      <EvalExperimentForm
        datasets={datasets}
        experiments={experiments.rows}
        defaultDatasetId={datasetFilter || undefined}
        onStarted={(experimentId) => {
          setActiveId(experimentId);
          void loadExperiments();
          window.setTimeout(
            () => runbarRef.current?.scrollIntoView({ behavior: "smooth", block: "center" }),
            120,
          );
        }}
      />

      <section className="evs-detail">
        <div className="evs-runs__bar">
          <strong className="evx-nowrap">实验结果</strong>
          <span className="evc-muted">
            {experiments.rows.length} 次 · {running ? "有批跑在跑" : "都已跑完"}
          </span>
          <select
            className="adm-input evx-filter"
            value={datasetFilter}
            aria-label="按数据集筛选"
            onChange={(event) => setDatasetFilter(event.target.value)}
          >
            <option value="">全部数据集</option>
            {datasets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
          <span className="evc-spacer" />
          <button type="button" className="evc-linkbtn" onClick={() => void loadExperiments()}>
            刷新
          </button>
        </div>
        {experiments.error ? <p className="evc-error">{experiments.error}</p> : null}
        {experiments.loading ? <p className="evc-muted">读取中…</p> : null}
        {experiments.rows.length > 0 ? (
          <div className="adm-table-wrap">
            <table className="adm-table evx-table">
              <thead>
                <tr>
                  <th className="evx-col evx-col--caret" aria-label="展开" />
                  <th className="evx-col evx-col--name">版本名</th>
                  <th className="evx-col evx-col--dataset">数据集</th>
                  <th className="evx-col evx-col--config">配置</th>
                  <th className="evx-col evx-col--evals">评估器</th>
                  <th className="evx-col evx-col--rounds">轮次</th>
                  <th className="evx-col evx-col--status">状态 / 进度</th>
                  <th className="evx-col evx-col--rate">通过率</th>
                  <th className="evx-col evx-col--baseline">与基线</th>
                  <th className="evx-col evx-col--time">时间</th>
                  <th className="evx-col evx-col--ops" aria-label="操作" />
                </tr>
              </thead>
              <tbody>
                {experiments.rows.map((experiment) => {
                  const open = expandedId === experiment.id;
                  const config = experiment.config;
                  const delta = baselineDelta(experiment);
                  const evaluatorText = (config?.evaluator_names ?? []).join("、");
                  const configText = [config?.model || "—", promptSummary(config?.prompt_versions)]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <Fragment key={experiment.id}>
                      <tr
                        className={`evs-runs__row${open ? " is-open" : ""}`}
                        onClick={() => void openDetail(experiment)}
                      >
                        <td className="evs-runs__caret">
                          <span className="evc-rcard__caret">{open ? "▾" : "▸"}</span>
                        </td>
                        <td title={experiment.name}>
                          <span className="evx-ellipsis">{experiment.name}</span>
                          {experiment.baseline_experiment_id ? (
                            <span className="evc-chip evc-chip--ghost">基线</span>
                          ) : null}
                        </td>
                        <td title={datasetName(experiment.dataset_id)}>
                          <span className="evx-ellipsis">{datasetName(experiment.dataset_id)}</span>
                        </td>
                        <td title={configText}>
                          <span className="evx-ellipsis evc-mono">{configText}</span>
                        </td>
                        <td title={evaluatorText}>
                          {config?.evaluator_names?.length ? `${config.evaluator_names.length} 个` : "—"}
                        </td>
                        <td>{experiment.repetitions}</td>
                        <td>
                          {experiment.status === "running"
                            ? `运行中 · ${experiment.done_cases}/${experiment.case_count}${
                                experiment.progress.current_case
                                  ? ` · ${experiment.progress.current_case}`
                                  : ""
                              }`
                            : experiment.status === "failed"
                              ? `失败${experiment.progress.error ? `：${experiment.progress.error}` : ""}`
                              : `${experiment.done_cases}/${experiment.case_count} 完成`}
                        </td>
                        <td>{passRateText(experiment.summary)}</td>
                        <td>
                          {delta ? (
                            <span
                              className={`evx-delta evx-delta--${delta.delta > 0 ? "ok" : delta.delta < 0 ? "bad" : "warn"}`}
                              title={`基线：${delta.base?.name ?? ""}`}
                            >
                              {delta.delta > 0 ? "+" : ""}
                              {Math.round(delta.delta * 100)}%
                            </span>
                          ) : experiment.baseline_experiment_id ? (
                            <span className="evc-muted">基线 #{experiment.baseline_experiment_id}</span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td title={fmtLocal(experiment.created_at)}>
                          <span className="evx-nowrap">{fmtLocal(experiment.created_at)}</span>
                        </td>
                        <td className="evx-ops">
                          <button
                            type="button"
                            className="evc-linkbtn"
                            onClick={(event) => {
                              event.stopPropagation();
                              openCompare(experiment);
                            }}
                          >
                            对比
                          </button>
                          <button
                            type="button"
                            className="evc-linkbtn evc-runrow__del"
                            onClick={(event) => {
                              event.stopPropagation();
                              void removeExperiment(experiment);
                            }}
                          >
                            删除
                          </button>
                        </td>
                      </tr>
                      {open ? (
                        <tr className="evs-runs__detail">
                          <td colSpan={11}>
                            {detail.loading ? <p className="evc-muted">读取结果中…</p> : null}
                            {detail.error ? <p className="evc-error">{detail.error}</p> : null}
                            {detail.data ? (
                              <div className="evx-result">
                                <div className="evs-runs__bar">
                                  <strong>结果</strong>
                                  <span className="evc-muted">
                                    {detail.data.rows.length} 条用例 · {keyColumns.length} 个反馈键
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
                                    {["全部", "通过", "不通过", "不确定", "错误"].map((item) => (
                                      <option key={item} value={item}>
                                        {item}
                                      </option>
                                    ))}
                                  </select>
                                </div>
                                {keyColumns.length > 0 ? (
                                  <div className="adm-table-wrap">
                                    <table className="adm-table evx-matrix">
                                      <thead>
                                        <tr>
                                          <th className="evx-col evx-col--case">用例</th>
                                          {keyColumns.map((key) => (
                                            <th key={key}>{key}</th>
                                          ))}
                                          <th className="evx-col evx-col--rounds">轮次</th>
                                          <th className="evx-col evx-col--rate">结论</th>
                                          <th aria-label="明细" />
                                        </tr>
                                      </thead>
                                      <tbody>
                                        {visibleRows.map((row) => {
                                          const run = memberRun(row.run_id);
                                          const openRun = detailRunId === row.run_id;
                                          return (
                                            <Fragment key={row.case_id}>
                                              <tr
                                                className={`evs-runs__row${openRun ? " is-open" : ""}`}
                                                onClick={() =>
                                                  setDetailRunId(openRun ? null : row.run_id)
                                                }
                                              >
                                                <td>
                                                  <span className="evc-mono">{row.case_id}</span>
                                                  <span className="evc-run__name"> {row.case_name}</span>
                                                </td>
                                                {keyColumns.map((key) => {
                                                  const item = row.key_verdicts?.[key];
                                                  const value = item?.value ?? "—";
                                                  return (
                                                    <td key={key}>
                                                      <span
                                                        className={`evx-verdict evx-verdict--${verdictTone(value)}`}
                                                        title={item?.rounds?.join(" / ")}
                                                      >
                                                        {value}
                                                      </span>
                                                    </td>
                                                  );
                                                })}
                                                <td>
                                                  {row.rounds}/{row.repetitions}
                                                </td>
                                                <td>
                                                  {row.summary
                                                    ? passRateText(row.summary)
                                                    : row.verdict || "—"}
                                                </td>
                                                <td>
                                                  <span className="evc-rcard__caret">
                                                    {openRun ? "▾" : "▸"}
                                                  </span>
                                                </td>
                                              </tr>
                                              {openRun && run ? (
                                                <tr className="evs-runs__detail">
                                                  <td colSpan={keyColumns.length + 4}>
                                                    <RunDetail
                                                      run={run}
                                                      baselineId={null}
                                                      onRunChanged={() => undefined}
                                                    />
                                                  </td>
                                                </tr>
                                              ) : null}
                                            </Fragment>
                                          );
                                        })}
                                      </tbody>
                                    </table>
                                  </div>
                                ) : (
                                  <p className="evc-muted">这次批跑还没有判定结果。</p>
                                )}
                              </div>
                            ) : null}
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
        {!experiments.loading && experiments.rows.length === 0 && !experiments.error ? (
          <p className="evc-muted">还没有实验。上面选好数据集与配置，点「开始实验」。</p>
        ) : null}

        {compare.forId ? (
          <div className="evx-compare">
            <div className="evs-runs__bar">
              <strong>基线对比</strong>
              <span className="evc-muted">
                {compareTarget?.name ?? ""} ← {compareBase?.name ?? ""}
              </span>
              <select
                className="adm-input"
                value={compare.baselineId ? String(compare.baselineId) : ""}
                aria-label="选基线实验"
                onChange={(event) => setCompareBaseline(Number(event.target.value) || null)}
              >
                <option value="">选基线实验</option>
                {experiments.rows
                  .filter(
                    (item) =>
                      item.id !== compare.forId &&
                      item.dataset_id ===
                        (experiments.rows.find((row) => row.id === compare.forId)?.dataset_id ??
                          ""),
                  )
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
              </select>
              <button
                type="button"
                className="evc-linkbtn"
                disabled={!compare.baselineId}
                onClick={() => void rememberBaseline()}
              >
                记住为基线
              </button>
              <span className="evc-spacer" />
              <button
                type="button"
                className="evc-linkbtn"
                onClick={() =>
                  setCompare({ forId: null, baselineId: null, loading: false, error: "", data: null })
                }
              >
                收起
              </button>
            </div>
            {compare.error ? <p className="evc-error">{compare.error}</p> : null}
            {compare.loading ? <p className="evc-muted">对比中…</p> : null}
            {compareData ? (
              <>
                <div className="evs-mountrow">
                  {Object.entries(compareData.summary).map(([key, count]) => (
                    <span key={key} className={`evx-verdict evx-verdict--${deltaTone(key)}`}>
                      {key} {count}
                    </span>
                  ))}
                </div>
                {Object.keys(compareData.key_deltas ?? {}).length > 0 ? (
                  <div className="evs-mountrow">
                    {Object.entries(compareData.key_deltas).map(([key, counts]) => (
                      <span key={key} className="evc-chip" title="按反馈键的变化计数">
                        {key} 变好 {counts["变好"] ?? 0} · 变差 {counts["变差"] ?? 0}
                      </span>
                    ))}
                  </div>
                ) : null}
                <div className="adm-table-wrap">
                  <table className="adm-table evx-matrix">
                    <thead>
                      <tr>
                        <th className="evx-col evx-col--case">用例</th>
                        <th>基线结论</th>
                        <th>新结论</th>
                        <th>变化</th>
                        {Object.keys(compareData.key_deltas ?? {}).map((key) => (
                          <th key={key}>{key}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {compareData.rows.map((row) => (
                        <tr key={row.case_id}>
                          <td>
                            <span className="evc-mono">{row.case_id}</span>
                            <span className="evc-run__name"> {row.case_name}</span>
                          </td>
                          <td>{row.base_verdict}</td>
                          <td>{row.new_verdict}</td>
                          <td>
                            <span className={`evx-verdict evx-verdict--${deltaTone(row.delta)}`}>
                              {row.delta}
                            </span>
                          </td>
                          {Object.keys(compareData.key_deltas ?? {}).map((key) => (
                            <td key={key}>
                              <span
                                className={`evx-verdict evx-verdict--${deltaTone(
                                  row.key_deltas?.[key] ?? "",
                                )}`}
                              >
                                {row.key_deltas?.[key] ?? "—"}
                              </span>
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : null}
          </div>
        ) : null}
      </section>
    </div>
  );
}
