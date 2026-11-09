// 评测体系 · Dataset 页：一份数据集 + 若干分组 + 若干用例。
//
// 术语对齐 LangSmith：Dataset 是一份用例，Split 是内部的命名子集，
// Example 是一条用例（输入 + 期望 + 元信息）。
//
// 版式：左列表 + 右详情。左栏是紧凑列表（用例 / 分组），右栏是选中对象的完整内容。
// 窄栏阅读更舒服，也避免一条用例铺满整个屏宽。
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import type {
  EvalCaseLatestRun,
  EvalCaseRun,
  EvalExample,
  EvalSplit,
  EvalToolsResponse,
} from "../../types";
import ExampleCard from "./ExampleCard";
import EvalSplits from "./EvalSplits";
import "./evalset.css";

type Tab = "examples" | "splits" | "runs";

export default function EvalSet() {
  const [tab, setTab] = useState<Tab>("examples");
  const [splits, setSplits] = useState<EvalSplit[]>([]);
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [tools, setTools] = useState<EvalToolsResponse>({ tools: [], metrics: [], levels: [] });
  const [latest, setLatest] = useState<Record<string, EvalCaseLatestRun>>({});
  const [activeSplit, setActiveSplit] = useState("");
  const [keyword, setKeyword] = useState("");
  const [riskFilter, setRiskFilter] = useState("全部");
  const [selectedId, setSelectedId] = useState("");
  const [load, setLoad] = useState({ loading: true, error: "" });
  const [runs, setRuns] = useState<{ loading: boolean; error: string; rows: EvalCaseRun[] }>({
    loading: true,
    error: "",
    rows: [],
  });

  const loadSplits = useCallback(async () => {
    try {
      const resp = await api.getEvalSplits();
      setSplits(resp.splits ?? []);
    } catch (err) {
      setLoad((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "读取 Splits 失败",
      }));
    }
  }, []);

  const loadExamples = useCallback(async () => {
    setLoad((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const resp = activeSplit
        ? await api.getEvalExamplesBySplit(activeSplit)
        : await api.getEvalExamples();
      setExamples(resp.examples ?? []);
      setLoad({ loading: false, error: "" });
    } catch (err) {
      setExamples([]);
      setLoad({
        loading: false,
        error: err instanceof Error ? err.message : "读取 Examples 失败",
      });
    }
  }, [activeSplit]);

  useEffect(() => {
    void loadSplits();
    api
      .getEvalTools()
      .then((resp) => setTools(resp))
      .catch(() => undefined);
  }, [loadSplits]);

  useEffect(() => {
    void loadExamples();
  }, [loadExamples]);

  useEffect(() => {
    api
      .getEvalCaseLatest()
      .then((resp) =>
        setLatest(Object.fromEntries((resp.cases ?? []).map((item) => [item.case_id, item]))),
      )
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (tab !== "runs") return;
    setRuns((prev) => ({ ...prev, loading: true, error: "" }));
    api
      .getEvalRecentRuns(100)
      .then((resp) => setRuns({ loading: false, error: "", rows: resp.runs ?? [] }))
      .catch((err: unknown) =>
        setRuns({
          loading: false,
          error: err instanceof Error ? err.message : "读取 Runs 失败",
          rows: [],
        }),
      );
  }, [tab]);

  const filtered = useMemo(() => {
    const needle = keyword.trim().toLowerCase();
    return examples.filter((item) => {
      if (riskFilter !== "全部" && item.risk !== riskFilter) return false;
      if (!needle) return true;
      return (
        item.id.toLowerCase().includes(needle) ||
        item.name.toLowerCase().includes(needle) ||
        item.goal.toLowerCase().includes(needle)
      );
    });
  }, [examples, keyword, riskFilter]);

  // 默认选中第一条
  useEffect(() => {
    if (filtered.length === 0) {
      setSelectedId("");
      return;
    }
    if (!filtered.some((item) => item.id === selectedId)) {
      setSelectedId(filtered[0].id);
    }
  }, [filtered, selectedId]);

  const onExampleChanged = useCallback(
    (updated: EvalExample) => {
      setExamples((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      void loadSplits();
    },
    [loadSplits],
  );

  const selected = filtered.find((item) => item.id === selectedId);

  return (
    <div className="adm-page evs-page">
      <header className="adm-page-head">
        <div>
          <h1 className="adm-page-title">Dataset</h1>
          <p className="adm-page-sub">
            一份用例数据集，用 Split 划分；一条 Example 可同时属于多个 Split。
          </p>
        </div>
        <div className="adm-page-actions">
          <label className="evs-field-inline">
            <span>Split</span>
            <select
              className="adm-input"
              value={activeSplit}
              onChange={(event) => setActiveSplit(event.target.value)}
            >
              <option value="">全部（{examples.length}）</option>
              {splits.map((split) => (
                <option key={split.id} value={split.id}>
                  {split.name}（{split.example_count}）
                </option>
              ))}
            </select>
          </label>
        </div>
      </header>

      <div className="evs-tabbar">
        <nav className="evs-tabs">
          <button type="button" className={tab === "examples" ? "is-active" : ""} onClick={() => setTab("examples")}>
            Examples
          </button>
          <button type="button" className={tab === "splits" ? "is-active" : ""} onClick={() => setTab("splits")}>
            Splits
          </button>
          <button type="button" className={tab === "runs" ? "is-active" : ""} onClick={() => setTab("runs")}>
            Runs
          </button>
        </nav>
        <span className="evs-tabbar__spacer" />
        <span className="evs-tabbar__summary">
          {load.loading ? "加载中…" : `${splits.length} 个 Splits · ${examples.length} 条 Examples`}
        </span>
      </div>

      {load.error ? <p className="evc-error">读取失败：{load.error}</p> : null}

      {tab === "examples" ? (
        <div className="evs-split">
          <aside className="evs-rail">
            <div className="evs-rail__tools">
              <input
                className="adm-input"
                type="search"
                placeholder="搜索编号、名称或目标"
                aria-label="搜索 Example"
                value={keyword}
                onChange={(event) => setKeyword(event.target.value)}
              />
              <select
                className="adm-input"
                value={riskFilter}
                onChange={(event) => setRiskFilter(event.target.value)}
                aria-label="风险筛选"
              >
                <option value="全部">全部风险</option>
                <option value="高">高风险</option>
                <option value="中">中风险</option>
                <option value="低">低风险</option>
              </select>
              <span className="evc-muted">共 {filtered.length} 条 Examples</span>
            </div>
            <ul className="evs-rail__list">
              {filtered.map((item) => {
                const run = latest[item.id];
                const isActive = item.id === selectedId;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      className={`evs-rail__item${isActive ? " is-active" : ""}`}
                      onClick={() => setSelectedId(item.id)}
                      aria-current={isActive}
                    >
                      <span className="evc-dot" data-tone={run ? (run.verdict === "通过" ? "ok" : run.verdict === "不通过" ? "bad" : "warn") : "muted"} />
                      <span className="evs-rail__id">{item.id}</span>
                      <span className="evs-rail__name">{item.name}</span>
                      <span className="evs-rail__meta">
                        {item.split_names.join(" / ") || "无 Split"}
                      </span>
                    </button>
                  </li>
                );
              })}
              {!load.loading && filtered.length === 0 ? (
                <li className="evs-rail__empty">
                  {examples.length === 0 ? "还没有 Example。" : "这个筛选下没有 Example。"}
                </li>
              ) : null}
            </ul>
          </aside>

          <section className="evs-detail">
            {selected ? (
              <ExampleCard
                key={selected.id}
                example={selected}
                metrics={tools.metrics}
                tools={tools.tools}
                latestRun={latest[selected.id]}
                onChanged={onExampleChanged}
              />
            ) : (
              <p className="evc-muted">左边选一条 Example。</p>
            )}
          </section>
        </div>
      ) : null}

      {tab === "splits" ? (
        <EvalSplits
          splits={splits}
          examples={examples}
          onChanged={() => { void loadSplits(); void loadExamples(); }}
        />
      ) : null}

      {tab === "runs" ? (
        <section className="evs-detail">
          <p className="evc-muted">
            每条用例跑一次就是一条记录。这里是明细；跨用例的汇总对比在 Experiment 页，还没做。
          </p>
          <ul className="evc-list evc-list--runs">
            {runs.rows.map((run) => (
              <li className="evc-run" key={`${run.case_id}-${run.ran_at}`}>
                <span className="evc-mono">{run.case_id}</span>
                <span className="evc-run__name">{run.case_name}</span>
                <span className={`adm-state adm-state--${run.verdict === "通过" ? "ok" : run.verdict === "不通过" ? "bad" : "warn"}`}>
                  <i className="adm-state__dot" />{run.verdict}
                </span>
                <span className="evc-version__at">{run.ran_at?.replace("T", " ").slice(0, 16)}</span>
                <span>{run.elapsed_ms} ms</span>
                <span className="evc-run__reply">{run.reply}</span>
              </li>
            ))}
          </ul>
          {!runs.loading && runs.rows.length === 0 && !runs.error ? (
            <p className="evc-muted">还没有测试记录。在用例详情里点「单次测试」跑一次。</p>
          ) : null}
          {runs.error ? <p className="evc-error">{runs.error}</p> : null}
        </section>
      ) : null}
    </div>
  );
}
