// 评测体系 · Dataset 页：文件夹平铺（一级）→ 数据集详情（二级）→ 用例子页（三级），
// 左上角面包屑逐级返回；另一条页签 Runs 管单次运行记录。
//
// 术语对齐 LangSmith：Dataset = 一场景一集，Example 住一个集（家）+ 标签，
// 评估器挂载到数据集（默认判定组）；批跑实验（整集跑一遍）在 Experiment 页发起。
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import type {
  EvalDataset,
  EvalExample,
  EvalLatestRun,
  EvalRun,
  EvalToolsResponse,
} from "../../types";
import ExampleCard, { baselineFromRuns } from "./ExampleCard";
import EvalDatasetModal from "./EvalDatasetModal";
import EvalDatasets from "./EvalDatasets";
import RunDetail from "./RunDetail";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "./ExampleForm";
import type { ExampleFormValue } from "./ExampleForm";
import "./evalset.css";

type Tab = "dataset" | "runs";
/** Dataset 页两层：文件夹平铺（卡片就地展开）→ 用例子页 */
type DsView = "grid" | "examples";

export const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

const STAGE_LABELS: Record<string, string> = {
  agent: "跑 Agent",
  rules: "规则判定",
  judges: "模型判定",
  aggregate: "汇总",
  done: "完成",
};

const runStatusText = (run: EvalRun) => {
  if (run.status === "running") return `运行中 · ${STAGE_LABELS[run.stage] ?? run.stage}`;
  if (run.status === "failed") return "失败";
  return "完成";
};

const runStatusTone = (run: EvalRun) =>
  run.status === "failed" ? "bad" : run.status === "running" ? "run" : "ok";

/** diff 变化徽标配色：变好绿、变差/错误红、其余中性。 */
export const deltaTone = (delta: string) =>
  delta === "变好" ? "ok" : delta === "变差" || delta === "错误" ? "bad" : "warn";

/** 通过率：后端给 0–1 小数，分母为 0 时给 null。 */
export const passRateText = (summary: EvalRun["summary"]) =>
  summary?.pass_rate == null
    ? "—"
    : `${Math.round(summary.pass_rate * 100)}%（${summary.passed}/${summary.scored_rounds}）`;

/** pass@k / pass^k：后端按 1.0 / 0.0 / null 返回（types 暂写 boolean），按真假显示。 */
const flagText = (value: unknown) =>
  value === true || value === 1 ? "是" : value === false || value === 0 ? "否" : "—";

export default function EvalSet() {
  const [searchParams] = useSearchParams();
  /** Observe 那边存完用例会跳到 ?example=<用例 id> */
  const urlExample = searchParams.get("example") ?? "";
  const [tab, setTab] = useState<Tab>("dataset");
  /** Dataset 页内部三层：文件夹平铺 → 数据集详情 → 用例子页 */
  const [view, setView] = useState<DsView>("grid");
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [tools, setTools] = useState<EvalToolsResponse>({
    capabilities: [],
    tools: [],
    levels: [],
  });
  const [latest, setLatest] = useState<Record<string, EvalLatestRun>>({});
  /** 当前打开的数据集（家）：用例层跟着它走 */
  const [activeDatasetId, setActiveDatasetId] = useState("");
  /** 弹窗打开的数据集 id；空串表示没开窗 */
  const [modalDatasetId, setModalDatasetId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [riskFilter, setRiskFilter] = useState("全部");
  const [selectedId, setSelectedId] = useState("");
  /** URL 里指定的用例：等它加载出来再选 */
  const [pendingSelectId, setPendingSelectId] = useState("");
  /** 新建用例的草稿 */
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<ExampleFormValue>(emptyExampleForm());
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [load, setLoad] = useState({ loading: true, error: "" });
  const [runs, setRuns] = useState<{ loading: boolean; error: string; rows: EvalRun[] }>({
    loading: true,
    error: "",
    rows: [],
  });
  /** Runs 页展开看明细的运行 */
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);
  /** 从用例卡跳过来要展开的运行 */
  const [pendingRunId, setPendingRunId] = useState<number | null>(null);

  const loadDatasets = useCallback(async () => {
    try {
      const resp = await api.getEvalDatasets();
      setDatasets(resp.datasets ?? []);
    } catch (err) {
      setLoad((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "读取数据集失败",
      }));
    }
  }, []);

  /** 读用例列表；datasetId 传空串表示不按家筛（深链找人时用全量）。 */
  const loadExamples = useCallback(async (datasetId?: string) => {
    const target = datasetId === undefined ? activeDatasetId : datasetId;
    setLoad((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const resp = await api.getEvalExamples(target || undefined);
      setExamples(resp.examples ?? []);
      setLoad({ loading: false, error: "" });
    } catch (err) {
      setExamples([]);
      setLoad({
        loading: false,
        error: err instanceof Error ? err.message : "读取 Examples 失败",
      });
    }
  }, [activeDatasetId]);

  useEffect(() => {
    void loadDatasets();
    api
      .getEvalTools()
      .then((resp) => setTools(resp))
      .catch(() => undefined);
  }, [loadDatasets]);

  /** 用例列表按需拉：只有进到用例层才读，不用例的层级不占请求。 */
  useEffect(() => {
    if (view !== "examples" || tab !== "dataset") return;
    void loadExamples();
  }, [view, tab, loadExamples]);

  // 当前数据集自愈：删掉的正好是打开的那个，关窗、回到平铺
  useEffect(() => {
    if (!datasets.length) {
      if (activeDatasetId) setActiveDatasetId("");
      if (modalDatasetId) setModalDatasetId("");
      if (view !== "grid") setView("grid");
      return;
    }
    if (!datasets.some((item) => item.id === activeDatasetId)) {
      setActiveDatasetId(datasets[0].id);
      if (view !== "grid") setView("grid");
    }
    if (modalDatasetId && !datasets.some((item) => item.id === modalDatasetId)) {
      setModalDatasetId("");
    }
  }, [datasets, activeDatasetId, modalDatasetId, view]);

  // 从 Observe 跳过来：找到这条用例的家，进到它的用例层并选中它
  useEffect(() => {
    if (!urlExample) return;
    api
      .getEvalExamples()
      .then((resp) => {
        const hit = (resp.examples ?? []).find((item) => item.id === urlExample);
        if (hit) setActiveDatasetId(hit.dataset_id);
        setTab("dataset");
        setView("examples");
        setPendingSelectId(urlExample);
      })
      .catch(() => setPendingSelectId(urlExample));
  }, [urlExample]);

  useEffect(() => {
    api
      .getEvalLatestRuns()
      .then((resp) =>
        setLatest(Object.fromEntries((resp.cases ?? []).map((item) => [item.case_id, item]))),
      )
      .catch(() => undefined);
  }, []);

  const loadRuns = useCallback(async () => {
    setRuns((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const resp = await api.getEvalRunHistory(100);
      setRuns({ loading: false, error: "", rows: resp.runs ?? [] });
    } catch (err) {
      setRuns({
        loading: false,
        error: err instanceof Error ? err.message : "读取 Runs 失败",
        rows: [],
      });
    }
  }, []);

  useEffect(() => {
    if (tab !== "runs") return;
    void loadRuns();
  }, [tab, loadRuns]);

  /** 从用例卡跳过来：列表加载出来后展开那条 */
  useEffect(() => {
    if (pendingRunId == null || runs.loading) return;
    if (runs.rows.some((run) => run.id === pendingRunId)) setExpandedRunId(pendingRunId);
    setPendingRunId(null);
  }, [pendingRunId, runs]);

  const onRunChanged = useCallback((next: EvalRun) => {
    setRuns((prev) =>
      prev ? { ...prev, rows: prev.rows.map((run) => (run.id === next.id ? next : run)) } : prev,
    );
  }, []);

  const removeRun = async (runId: number) => {
    if (!window.confirm(`删掉运行 #${runId}？轮次与判定记录会一起删。`)) return;
    try {
      await api.deleteEvalRun(runId);
      setExpandedRunId((prev) => (prev === runId ? null : prev));
      void loadRuns();
    } catch (err) {
      setRuns((prev) =>
        prev ? { ...prev, error: err instanceof Error ? err.message : "删除失败" } : prev,
      );
    }
  };

  const activeDataset = datasets.find((item) => item.id === activeDatasetId) ?? null;
  /** 浮窗打开的那个数据集 */
  const modalDataset = datasets.find((item) => item.id === modalDatasetId) ?? null;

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

  // 默认选中第一条；URL 指定的用例优先，等它加载出来再选
  useEffect(() => {
    if (pendingSelectId) {
      if (filtered.some((item) => item.id === pendingSelectId)) {
        setSelectedId(pendingSelectId);
        setPendingSelectId("");
        return;
      }
      if (load.loading) return;
      setPendingSelectId("");
    }
    if (filtered.length === 0) {
      setSelectedId("");
      return;
    }
    if (!filtered.some((item) => item.id === selectedId)) {
      setSelectedId(filtered[0].id);
    }
  }, [filtered, selectedId, pendingSelectId, load.loading]);

  const onExampleChanged = useCallback(
    (updated: EvalExample) => {
      setExamples((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      void loadDatasets();
    },
    [loadDatasets],
  );

  /** 新建用例：保存后刷新左栏并选中新的一条。 */
  const createExample = useCallback(async () => {
    if (!form.name.trim()) {
      setFormError("名称不能为空");
      return;
    }
    if (!form.message.trim()) {
      setFormError("本轮输入不能为空");
      return;
    }
    setSaving(true);
    setFormError("");
    try {
      const resp = await api.createEvalExample(toExamplePayload(form));
      setForm(emptyExampleForm());
      setCreating(false);
      setPendingSelectId(resp.example.id);
      // 新用例有自己的家：把当前数据集切到它的家，它才看得见
      setActiveDatasetId(resp.example.dataset_id);
      void loadExamples(resp.example.dataset_id);
      void loadDatasets();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "新建失败，请重试");
    } finally {
      setSaving(false);
    }
  }, [form, loadExamples, loadDatasets]);

  /** 删掉一条用例：从列表里剔掉并清掉选中态。 */
  const onExampleDeleted = useCallback(
    (id: string) => {
      setExamples((prev) => prev.filter((item) => item.id !== id));
      setSelectedId("");
      void loadDatasets();
    },
    [loadDatasets],
  );

  /** 新建表单上的两个动作：头尾各放一份，表单长，两头都能点到。 */
  const formActions = (
    <>
      <button
        type="button"
        className="adm-btn adm-btn--sm adm-btn--primary"
        onClick={() => void createExample()}
        disabled={saving}
      >
        {saving ? "保存中…" : "保存"}
      </button>
      <button
        type="button"
        className="adm-btn adm-btn--sm adm-btn--ghost"
        onClick={() => {
          setCreating(false);
          setFormError("");
        }}
      >
        取消
      </button>
    </>
  );

  const selected = filtered.find((item) => item.id === selectedId);

  /** 面包屑：Dataset / 数据集名 / Examples，逐级可点回去。 */
  const crumbs = (
    <nav className="evs-crumbs" aria-label="面包屑">
      <button
        type="button"
        className={view === "grid" ? "is-current" : ""}
        onClick={() => setView("grid")}
      >
        Dataset
      </button>
      {view === "examples" && activeDataset ? (
        <>
          <span className="evs-crumbs__sep" aria-hidden="true">
            /
          </span>
          <span className="evs-crumbs__current">{activeDataset.name}</span>
          <span className="evs-crumbs__sep" aria-hidden="true">
            /
          </span>
          <span className="evs-crumbs__current">Examples</span>
        </>
      ) : null}
    </nav>
  );

  /** 进用例层：新建表单里的家锁定成当前数据集，不用再选。 */
  const openCreateExample = () => {
    setForm({ ...emptyExampleForm(), datasetId: activeDatasetId });
    setFormError("");
    setCreating(true);
  };

  return (
    <div className="adm-page evs-page">
      <header className="adm-page-head">
        <div>
          {tab === "dataset" ? crumbs : null}
          <h1 className="adm-page-title">
            {tab === "runs" ? "Runs" : view === "grid" ? "Dataset" : activeDataset?.name ?? "Dataset"}
          </h1>
          <p className="adm-page-sub">
            一个场景一个数据集；一条 Example 住一个集，横切考题用标签。
          </p>
        </div>
      </header>

      <div className="evs-tabbar">
        <nav className="evs-tabs">
          <button type="button" className={tab === "dataset" ? "is-active" : ""} onClick={() => setTab("dataset")}>
            Dataset
          </button>
          <button type="button" className={tab === "runs" ? "is-active" : ""} onClick={() => setTab("runs")}>
            Runs
          </button>
        </nav>
      </div>

      {load.error ? <p className="evc-error">读取失败：{load.error}</p> : null}

      {tab === "dataset" && view === "grid" ? (
        <EvalDatasets
          datasets={datasets}
          onOpen={(item) => setModalDatasetId(item.id)}
          onChanged={() => void loadDatasets()}
        />
      ) : null}

      {tab === "dataset" && modalDataset ? (
        <EvalDatasetModal
          key={modalDataset.id}
          dataset={modalDataset}
          onClose={() => setModalDatasetId("")}
          onOpenExamples={() => {
            setActiveDatasetId(modalDataset.id);
            setSelectedId("");
            setCreating(false);
            setModalDatasetId("");
            setView("examples");
          }}
          onChanged={() => void loadDatasets()}
        />
      ) : null}

      {tab === "dataset" && view === "examples" ? (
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
              <div className="evs-rail__filters">
                <select
                  className="adm-input"
                  value={riskFilter}
                  onChange={(event) => setRiskFilter(event.target.value)}
                  aria-label="按风险筛选"
                >
                  <option value="全部">全部风险</option>
                  <option value="高">高风险</option>
                  <option value="中">中风险</option>
                  <option value="低">低风险</option>
                </select>
              </div>
              <span className="evc-muted">
                {activeDataset ? `「${activeDataset.name}」 · ` : ""}共 {filtered.length} 条 Examples
              </span>
            </div>
            <ul className="evs-rail__list">
              {filtered.map((item) => {
                const isActive = item.id === selectedId;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      className={`evs-rail__item${isActive ? " is-active" : ""}`}
                      onClick={() => setSelectedId(item.id)}
                      aria-current={isActive}
                    >
                      <span className="evs-rail__id">{item.id}</span>
                      <span className="evs-rail__name">{item.name}</span>
                      <span className="evs-rail__meta">
                        {item.dataset_name || "无数据集"}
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

            <div className="evs-rail__foot">
              <button
                type="button"
                className="adm-btn adm-btn--primary"
                onClick={openCreateExample}
              >
                ＋ 新建
              </button>
            </div>
          </aside>

          <section className="evs-detail">
            {creating ? (
              <article className="evc-card evc-card--open">
                <div className="evc-card__row">
                  <h3 className="evc-card__name">新建用例</h3>
                  <span className="evc-spacer" />
                  {formActions}
                </div>
                {formError ? <p className="evc-error">{formError}</p> : null}
                <ExampleForm
                  value={form}
                  onChange={setForm}
                  datasets={datasets}
                  capabilities={tools.capabilities}
                  omit={["datasetId"]}
                />
                <div className="evc-block__foot">{formActions}</div>
              </article>
            ) : selected ? (
              <ExampleCard
                key={selected.id}
                example={selected}
                capabilities={tools.capabilities}
                datasets={datasets}
                latestRun={latest[selected.id]}
                onChanged={onExampleChanged}
                onDeleted={onExampleDeleted}
                onOpenRun={(runId) => {
                  setTab("runs");
                  setPendingRunId(runId);
                }}
              />
            ) : (
              <p className="evc-muted">左边选一条 Example。</p>
            )}
          </section>
        </div>
      ) : null}

      {tab === "runs" ? (
        <>
        <section className="evs-detail">
          <div className="evs-runs__bar">
            <strong>单次运行记录</strong>
            <p className="evc-muted">
              一次运行 = 用例 × 配置 × N 轮，判定粒度是轮次。
            </p>
            <span className="evc-spacer" />
            <button type="button" className="evc-linkbtn" onClick={() => void loadRuns()}>
              刷新
            </button>
          </div>
          {runs.error ? <p className="evc-error">{runs.error}</p> : null}
          {runs.loading ? <p className="evc-muted">读取中…</p> : null}
          {runs.rows.length > 0 ? (
            <div className="adm-table-wrap">
              <table className="adm-table">
                <thead>
                  <tr>
                    <th aria-label="展开" />
                    <th>用例</th>
                    <th>时间</th>
                    <th>状态</th>
                    <th>轮次</th>
                    <th>通过率</th>
                    <th>pass@k</th>
                    <th>pass^k</th>
                    <th>稳定性</th>
                    <th>不确定 / 错误</th>
                    <th>红线</th>
                    <th>模型</th>
                    <th aria-label="操作" />
                  </tr>
                </thead>
                <tbody>
                  {runs.rows.map((run) => {
                    const summary = run.summary;
                    const open = expandedRunId === run.id;
                    return (
                      <Fragment key={run.id}>
                        <tr
                          className={`evs-runs__row${open ? " is-open" : ""}`}
                          onClick={() => setExpandedRunId(open ? null : run.id)}
                        >
                          <td className="evs-runs__caret">
                            <span className="evc-rcard__caret">{open ? "▾" : "▸"}</span>
                          </td>
                          <td>
                            <span className="evc-mono">{run.case_id}</span>
                            <span className="evc-run__name"> {run.case_name}</span>
                          </td>
                          <td>{fmtTime(run.ran_at)}</td>
                          <td>
                            <span className={`adm-state adm-state--${runStatusTone(run)}`}>
                              <i className="adm-state__dot" />
                              {runStatusText(run)}
                            </span>
                            {run.status === "failed" && run.error ? (
                              <span className="evc-error"> {run.error}</span>
                            ) : null}
                          </td>
                          <td>
                            {run.done_rounds}/{run.repetitions}
                          </td>
                          <td>{passRateText(summary)}</td>
                          <td>{flagText(summary?.pass_at_k)}</td>
                          <td>{flagText(summary?.pass_pow_k)}</td>
                          <td>{summary?.stability ?? "—"}</td>
                          <td>
                            {summary ? `${summary.unsure} / ${summary.errors}` : "—"}
                          </td>
                          <td>{summary ? `${summary.critical_hits} 次` : "—"}</td>
                          <td className="evc-mono">{run.config_snapshot.model || "—"}</td>
                          <td>
                            <button
                              type="button"
                              className="evc-linkbtn evc-runrow__del"
                              onClick={(event) => {
                                event.stopPropagation();
                                void removeRun(run.id);
                              }}
                            >
                              删除
                            </button>
                          </td>
                        </tr>
                        {open ? (
                          <tr className="evs-runs__detail">
                            <td colSpan={13}>
                              <RunDetail
                                run={run}
                                baselineId={baselineFromRuns(
                                  runs.rows.filter((item) => item.case_id === run.case_id),
                                )}
                                onRunChanged={onRunChanged}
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
          ) : null}
          {!runs.loading && runs.rows.length === 0 && !runs.error ? (
            <p className="evc-muted">还没有运行记录。在用例详情里点「单次测试」跑一次。</p>
          ) : null}
        </section>
        </>
      ) : null}
    </div>
  );
}
