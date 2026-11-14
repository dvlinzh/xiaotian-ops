// 评测体系 · Dataset 页：文件夹平铺（一级）→ 数据集详情（二级）→ 用例子页（三级），
// 左上角面包屑逐级返回；另一条页签 Runs 管单次运行记录。
//
// 术语对齐 LangSmith：Dataset = 一场景一集，Example 住一个集（家）+ 标签，
// 评估器挂载到数据集（默认判定组）；批跑实验（整集跑一遍）在 Experiment 页发起。
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../../api";
import type {
  EvalDataset,
  EvalExample,
  EvalLatestRun,
  EvalRecycleBinItem,
  EvalRun,
  EvalToolsResponse,
} from "../../types";
import ExampleCard from "./ExampleCard";
import ExampleRunPanel from "./ExampleRunPanel";
import EvalDatasetPanel from "./EvalDatasetPanel";
import EvalDatasets from "./EvalDatasets";
import RunDetail from "./RunDetail";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "./ExampleForm";
import type { ExampleFormValue } from "./ExampleForm";
import "./evalset.css";

type Tab = "dataset" | "runs";
/** Dataset 页两层：文件夹平铺 → 数据集详情页（左用例列表 / 中详情 / 右数据集信息） */
type DsView = "grid" | "detail";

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

/** 通过轮次：后端给计数，分母是计分轮次（通过 + 不通过）。不写百分比。 */
export const passCountText = (summary: EvalRun["summary"]) =>
  summary?.scored_rounds ? `${summary.passed}/${summary.scored_rounds}` : "—";

/** pass@k / pass^k：后端按 1.0 / 0.0 / null 返回（types 暂写 boolean），按真假显示。 */
const flagText = (value: unknown) =>
  value === true || value === 1 ? "是" : value === false || value === 0 ? "否" : "—";

export default function EvalSet() {
  const navigate = useNavigate();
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
  /** 当前打开的数据集（家）：详情页跟着它走 */
  const [activeDatasetId, setActiveDatasetId] = useState("");
  const [keyword, setKeyword] = useState("");
  const [riskFilter, setRiskFilter] = useState("全部");
  const [selectedId, setSelectedId] = useState("");
  /** URL 里指定的用例：等它加载出来再选 */
  const [pendingSelectId, setPendingSelectId] = useState("");
  /** 新建用例的草稿 */
  const [creating, setCreating] = useState(false);
  /** 数据集改名草稿 */
  const [renaming, setRenaming] = useState(false);
  const [dsName, setDsName] = useState("");
  const [dsDescription, setDsDescription] = useState("");
  const [busyDs, setBusyDs] = useState(false);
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
  /** 回收站：列表开关与彻底删除的二次确认 */
  const [recycleOpen, setRecycleOpen] = useState(false);
  const [recycleItems, setRecycleItems] = useState<EvalRecycleBinItem[]>([]);
  const [purgeTarget, setPurgeTarget] = useState<EvalRecycleBinItem | null>(null);
  const [purgeInput, setPurgeInput] = useState("");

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

  /** 用例列表按需拉：只有进到数据集详情页才读，平铺层不占请求。 */
  useEffect(() => {
    if (view !== "detail" || tab !== "dataset") return;
    void loadExamples();
  }, [view, tab, loadExamples]);

  // 当前数据集自愈：删掉的正好是打开的那个，回平铺层
  useEffect(() => {
    if (!datasets.length) {
      if (activeDatasetId) setActiveDatasetId("");
      if (view !== "grid") setView("grid");
      return;
    }
    if (!datasets.some((item) => item.id === activeDatasetId)) {
      setActiveDatasetId(datasets[0].id);
      if (view !== "grid") setView("grid");
    }
  }, [datasets, activeDatasetId, view]);

  // 从 Observe 跳过来：找到这条用例的家，进到它的数据集页并选中它
  useEffect(() => {
    if (!urlExample) return;
    api
      .getEvalExamples()
      .then((resp) => {
        const hit = (resp.examples ?? []).find((item) => item.id === urlExample);
        if (hit) setActiveDatasetId(hit.dataset_id);
        setTab("dataset");
        setView("detail");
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

  /** 数据集改名 / 说明：就地改，改完刷新列表。 */
  const renameDataset = async (name: string, description: string) => {
    if (!activeDataset) return;
    await api.updateEvalDataset(activeDataset.id, { name: name.trim(), description: description.trim() });
    void loadDatasets();
  };

  /** 保存改名草稿 */
  const saveDatasetName = async () => {
    if (!dsName.trim() || busyDs) return;
    setBusyDs(true);
    try {
      await renameDataset(dsName, dsDescription);
      setRenaming(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusyDs(false);
    }
  };

  /** 删掉当前数据集：先进回收站（保留 7 天），删完回平铺层。 */
  const removeDataset = async () => {
    if (!activeDataset) return;
    if (
      !window.confirm(
        `把数据集「${activeDataset.name}」移入回收站？\n连带下面的 ${activeDataset.example_count} 条用例一起移入，保留 7 天，到期自动彻底删除。`,
      )
    ) {
      return;
    }
    await api.deleteEvalDataset(activeDataset.id);
    setView("grid");
    void loadDatasets();
  };

  /** 回收站：打开并拉列表 */
  const openRecycleBin = async () => {
    setRecycleOpen(true);
    try {
      const resp = await api.getEvalRecycleBin();
      setRecycleItems(resp.items ?? []);
    } catch {
      setRecycleItems([]);
    }
  };

  const restoreRecycled = async (item: EvalRecycleBinItem) => {
    await api.restoreEvalDataset(item.id);
    setRecycleItems((prev) => prev.filter((row) => row.id !== item.id));
    void loadDatasets();
  };

  const purgeRecycled = async (item: EvalRecycleBinItem) => {
    await api.purgeEvalDataset(item.id);
    setRecycleItems((prev) => prev.filter((row) => row.id !== item.id));
    setPurgeTarget(null);
  };

  /** 面包屑：只在数据集详情层出现（平铺层与页签、标题重复，不另加）。 */
  const crumbs = view === "detail" && activeDataset ? (
    <nav className="evs-crumbs" aria-label="面包屑">
      <button type="button" onClick={() => setView("grid")}>
        Dataset
      </button>
      <span className="evs-crumbs__sep" aria-hidden="true">
        /
      </span>
      <span className="evs-crumbs__current">{activeDataset.name}</span>
    </nav>
  ) : null;

  /** 进详情页：新建表单里的家锁定成当前数据集，不用再选。 */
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
            一个场景一个数据集；跨场景的考题用标签归组，不必重复建。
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
        <span className="evs-tabbar__spacer" />
        <button type="button" className="evc-versionbtn" onClick={() => void openRecycleBin()}>
          回收站
        </button>
      </div>

      {recycleOpen ? (
        <div className="evc-modal" role="dialog" aria-modal="true" aria-label="数据集回收站">
          <div className="evc-modal__mask" onClick={() => setRecycleOpen(false)} />
          <div className="evc-modal__card">
            <header className="evc-modal__head">
              <div>
                <h3>数据集回收站</h3>
                <span className="evc-muted">删除的数据集保留 7 天，到期自动彻底删除。</span>
              </div>
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--ghost"
                onClick={() => setRecycleOpen(false)}
              >
                关闭
              </button>
            </header>
            <div className="evc-modal__body">
              {recycleItems.length === 0 ? (
                <p className="evs-empty">回收站是空的。</p>
              ) : (
                <ul className="evs-recycle__list">
                  {recycleItems.map((item) => (
                    <li className="evs-recycle__row" key={item.id}>
                      <div className="evs-recycle__info">
                        <span className="evs-recycle__name">{item.name}</span>
                        <code className="evc-code">{item.id}</code>
                        <span className="evc-chip">{item.example_count} 条用例</span>
                      </div>
                      <span className="evc-spacer" />
                      <span className="evc-muted">
                        {fmtTime(item.deleted_at)} 删除 · {item.days_left} 天后自动清除
                      </span>
                      <button
                        type="button"
                        className="evc-linkbtn"
                        onClick={() => void restoreRecycled(item)}
                      >
                        恢复
                      </button>
                      <button
                        type="button"
                        className="evc-linkbtn evs-recycle__purge"
                        onClick={() => {
                          setPurgeTarget(item);
                          setPurgeInput("");
                        }}
                      >
                        彻底删除
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {purgeTarget ? (
                <div className="evs-recycle__confirm">
                  <p>
                    彻底删除「{purgeTarget.name}」？连带 {purgeTarget.example_count} 条用例与全部历史版本，不可恢复。
                  </p>
                  <p className="evc-muted">二次确认：输入数据集名「{purgeTarget.name}」后点确认。</p>
                  <div className="evs-recycle__confirmrow">
                    <input
                      className="adm-input"
                      value={purgeInput}
                      placeholder={purgeTarget.name}
                      onChange={(event) => setPurgeInput(event.target.value)}
                    />
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--primary"
                      disabled={purgeInput.trim() !== purgeTarget.name}
                      onClick={() => void purgeRecycled(purgeTarget)}
                    >
                      确认彻底删除
                    </button>
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--ghost"
                      onClick={() => setPurgeTarget(null)}
                    >
                      取消
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      {load.error ? <p className="evc-error">读取失败：{load.error}</p> : null}

      {tab === "dataset" && view === "grid" ? (
        <EvalDatasets
          datasets={datasets}
          onOpen={(item) => {
            setActiveDatasetId(item.id);
            setSelectedId("");
            setCreating(false);
            setView("detail");
          }}
          onChanged={() => void loadDatasets()}
        />
      ) : null}

      {tab === "dataset" && view === "detail" && activeDataset ? (
        <>
          <div className="evs-dsbar">
            <span className="evc-chip">{activeDataset.example_count} 条 Examples</span>
            <span className="evs-dscard__desc">{activeDataset.description || "还没写说明。"}</span>
            <span className="evc-spacer" />
            <button
              type="button"
              className="evc-linkbtn"
              onClick={() => {
                setDsName(activeDataset.name);
                setDsDescription(activeDataset.description);
                setFormError("");
                setRenaming(true);
              }}
            >
              改名 / 说明
            </button>
            <button type="button" className="evc-linkbtn evs-dsbar__remove" onClick={() => void removeDataset()}>
              删除
            </button>
          </div>
          {renaming ? (
            <div className="evs-dsedit evs-dsedit--bar">
              <input
                className="adm-input"
                value={dsName}
                placeholder="数据集名称，如「退款」"
                onChange={(event) => setDsName(event.target.value)}
              />
              <input
                className="adm-input"
                value={dsDescription}
                placeholder="说明（可留空）"
                onChange={(event) => setDsDescription(event.target.value)}
              />
              <div className="evs-dsedit__ops">
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--primary"
                  disabled={busyDs}
                  onClick={() => void saveDatasetName()}
                >
                  {busyDs ? "保存中…" : "保存"}
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--ghost"
                  onClick={() => setRenaming(false)}
                >
                  取消
                </button>
              </div>
            </div>
          ) : null}
          <div className="evs-ds3col">
            <aside className="evs-rail">            <div className="evs-rail__tools">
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
              <span className="evc-muted">共 {filtered.length} 条 Examples</span>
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
                      <span className="evs-rail__meta">{item.goal}</span>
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
              />
            ) : (
              <div className="evs-placeholder">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M4 6.5A1.5 1.5 0 0 1 5.5 5h4l2 2.5h7A1.5 1.5 0 0 1 20 9v8.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5v-11Z" />
                </svg>
                <span>从左侧选一条 Example 查看详情</span>
              </div>
            )}
          </section>

          <EvalDatasetPanel
            key={activeDataset.id}
            dataset={activeDataset}
            runPanel={
              selected ? (
                <ExampleRunPanel
                  key={selected.id}
                  exampleId={selected.id}
                  exampleName={selected.name}
                  onBatchRun={() =>
                    navigate(`/admin/eval?dataset=${encodeURIComponent(activeDataset.id)}`)
                  }
                  onOpenRuns={(runId) => {
                    // 跳到 Runs 页并展开那一次
                    setExpandedRunId(runId);
                    setTab("runs");
                  }}
                />
              ) : null
            }
          />
          </div>
        </>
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
                    <th>通过/计分</th>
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
                          <td>{passCountText(summary)}</td>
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
          {!runs.loading && runs.rows.length === 0 && !runs.error ? (
            <p className="evc-muted">还没有运行记录。在用例详情里点「单次测试」跑一次。</p>
          ) : null}
        </section>
        </>
      ) : null}
    </div>
  );
}
