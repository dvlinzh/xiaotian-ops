// 评测体系 · Studio：选数据集、选配置，开一次实验；上面是这次跑的详情表，下面是历史。
//
// 对齐 LangSmith：发起区常驻在页面上（配置与「跑什么」定全），这次跑的逐条结论
// 直接摊在状态条下面，不用人去历史列表里点开；历史列表点一行就切到那次实验的报告。
// 一次实验 = 一份配置 × 一个数据集全量跑一遍；配置与评估器在发起时快照进实验。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import type {
  EvalDataset,
  EvalExperiment,
  EvalExperimentCompare,
} from "../../types";
import EvalExperimentForm from "./EvalExperimentForm";
import ExperimentResult from "./ExperimentResult";
import { deltaTone, passCountText } from "./EvalSet";
import "./evalstudio.css";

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
  /** 正在跑的那次：顶部就盯它，状态与进度在页面上方 */
  const [activeId, setActiveId] = useState<number | null>(null);
  /** 弹窗看的那次：人点历史里某一行时弹出来 */
  const [popupId, setPopupId] = useState<number | null>(null);
  /** 顶部详情：跑完自动滚到眼前 */
  const reportRef = useRef<HTMLDivElement | null>(null);
  /** 已经为哪次实验滚过：只滚一次，别把人正在看的地方拽走 */
  const scrolledForRef = useRef<number | null>(null);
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

  // 跑完把顶部的详情滚到眼前：结果一直在上头，跑完自动带过去。
  useEffect(() => {
    if (!activeId || scrolledForRef.current === activeId) return;
    const target = experiments.rows.find((item) => item.id === activeId);
    if (!target || (target.status !== "done" && target.status !== "failed")) return;
    scrolledForRef.current = activeId;
    window.setTimeout(
      () => reportRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }),
      120,
    );
  }, [activeId, experiments.rows]);

  // 弹窗开着时 ESC 关掉。
  useEffect(() => {
    if (!popupId) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPopupId(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [popupId]);

  // ?exp=<id> 直接看某次批跑的报告，方便从别处深链过来。
  useEffect(() => {
    const id = Number(searchParams.get("exp") ?? "");
    if (!id) return;
    setPopupId(id);
  }, [searchParams]);

  /** 看某次实验的报告：弹出那张详情卡，不动上面的当前这次。 */
  const showReport = (id: number) => setPopupId(id);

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
      if (activeId === experiment.id) setActiveId(null);
      if (popupId === experiment.id) setPopupId(null);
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

  /** 顶部详情看的那次实验：正在跑的那次。 */
  const activeRun = useMemo(
    () => experiments.rows.find((item) => item.id === activeId) ?? null,
    [experiments.rows, activeId],
  );

  /** 弹窗看的那次实验：人点历史里某一行时弹出来。 */
  const popupRun = useMemo(
    () => experiments.rows.find((item) => item.id === popupId) ?? null,
    [experiments.rows, popupId],
  );

  /** 与基线比：通过轮次差多少轮（不写百分比）。 */
  const baselineDelta = (experiment: EvalExperiment) => {
    if (!experiment.baseline_experiment_id) return null;
    const base = experiments.rows.find(
      (item) => item.id === experiment.baseline_experiment_id,
    );
    const now = experiment.summary;
    const then = base?.summary;
    if (!now || !then) return null;
    return { base, delta: now.passed - then.passed, now, then };
  };

  const compareBase = compare.data?.base;
  const compareTarget = compare.data?.target;
  const compareData = compare.data;

  return (
    <div className="adm-page evs-page evx-page">
      <header className="adm-page-head">
        <div>
          <h1 className="adm-page-title">Studio</h1>
          <p className="adm-page-sub">选数据集、选配置，发起一次实验。</p>
        </div>
      </header>


      {/* 当前这次：状态与进度 + 逐条结论（LangSmith 的看法），状态条与表都在这块 */}
      {activeRun ? (
        <div className="evx-reportwrap" ref={reportRef}>
          <ExperimentResult
            experiment={activeRun}
            onClose={() => setActiveId(null)}
          />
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
            () => reportRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }),
            120,
          );
        }}
      />

      <section className="evs-detail">
        <div className="evs-runs__bar">
          <strong className="evx-nowrap">实验历史</strong>
          <span className="evc-muted">
            {experiments.rows.length} 次 · {running ? "有批跑在跑" : "都已跑完"} · 点一行看那次报告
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
                  <th className="evx-col evx-col--name">版本名</th>
                  <th className="evx-col evx-col--dataset">数据集</th>
                  <th className="evx-col evx-col--config">配置</th>
                  <th className="evx-col evx-col--evals">评估器</th>
                  <th className="evx-col evx-col--rounds">轮次</th>
                  <th className="evx-col evx-col--status">状态 / 进度</th>
                  <th className="evx-col evx-col--rate">通过/计分</th>
                  <th className="evx-col evx-col--baseline">与基线</th>
                  <th className="evx-col evx-col--time">时间</th>
                  <th className="evx-col evx-col--ops" aria-label="操作" />
                </tr>
              </thead>
              <tbody>
                {experiments.rows.map((experiment) => {
                  const config = experiment.config;
                  const delta = baselineDelta(experiment);
                  const evaluatorText = (config?.evaluator_names ?? []).join("、");
                  const configText = [config?.model || "—", promptSummary(config?.prompt_versions)]
                    .filter(Boolean)
                    .join(" · ");
                  return (
                    <tr
                      key={experiment.id}
                      className="evs-runs__row"
                      onClick={() => showReport(experiment.id)}
                    >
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
                          {(() => {
                            const statusTone =
                              experiment.status === "running"
                                ? "running"
                                : experiment.status === "failed"
                                  ? "failed"
                                  : "done";
                            const text =
                              experiment.status === "running"
                                ? `运行中 ${experiment.done_cases}/${experiment.case_count}${
                                    experiment.progress.current_case
                                      ? ` · ${experiment.progress.current_case}`
                                      : ""
                                  }`
                                : experiment.status === "failed"
                                  ? `失败${experiment.progress.error ? `：${experiment.progress.error}` : ""}`
                                  : `${experiment.done_cases}/${experiment.case_count} 完成`;
                            const pct =
                              experiment.case_count > 0
                                ? Math.round((experiment.done_cases / experiment.case_count) * 100)
                                : 0;
                            return (
                              <div className="evx-statuscell" title={text}>
                                <span className={`evx-runbar__dot evx-runbar__dot--${statusTone}`} />
                                <span className="evx-statuscell__text">{text}</span>
                                {experiment.status === "running" ? (
                                  <span className="evx-progress">
                                    <span className="evx-progress__fill" style={{ width: `${pct}%` }} />
                                  </span>
                                ) : null}
                              </div>
                            );
                          })()}
                        </td>
                        <td>{passCountText(experiment.summary)}</td>
                        <td>
                          {delta ? (
                            <span
                              className={`evx-delta evx-delta--${delta.delta > 0 ? "ok" : delta.delta < 0 ? "bad" : "warn"}`}
                              title={`基线 ${delta.base?.name ?? ""} · ${delta.then.passed}/${delta.then.scored_rounds} · 本次 ${delta.now.passed}/${delta.now.scored_rounds}`}
                            >
                              {delta.delta > 0 ? "+" : ""}
                              {delta.delta} 轮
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
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        {!experiments.loading && experiments.rows.length === 0 && !experiments.error ? (
          <div className="evs-placeholder">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18.5v-13Z" />
              <path d="m8 12 3 3 5-6" />
            </svg>
            <span>还没有实验。在上面选好数据集与配置，点「开跑」。</span>
          </div>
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

      {/* 历史里某一次的详情：弹一张卡片，不动上面当前这次 */}
      {popupRun ? (
        <div className="evc-modal evx-reportmodal" role="dialog" aria-modal="true" aria-label="批跑详情">
          <div className="evc-modal__mask" onClick={() => setPopupId(null)} />
          <div className="evc-modal__card evc-modal__card--wide">
            <header className="evc-modal__head">
              <div>
                <h3>{popupRun.name}</h3>
                {/* 条数与评分项数在下面的结果区有，标题只留数据集 */}
                <span className="evc-muted">{datasetName(popupRun.dataset_id)}</span>
              </div>
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--ghost"
                onClick={() => setPopupId(null)}
              >
                关闭
              </button>
            </header>
            <div className="evc-modal__body">
              <ExperimentResult experiment={popupRun} variant="modal" />
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
