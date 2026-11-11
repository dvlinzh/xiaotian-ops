// 评测体系 · Dataset 页：一份数据集 + 若干分组 + 若干用例。
//
// 术语对齐 LangSmith：Dataset 是一份用例，Split 是内部的命名子集，
// Example 是一条用例（输入 + 期望 + 元信息）。
//
// 版式：左列表 + 右详情。左栏是紧凑列表（用例 / 分组），右栏是选中对象的完整内容。
// 窄栏阅读更舒服，也避免一条用例铺满整个屏宽。
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import type {
  EvalExample,
  EvalLatestRun,
  EvalRun,
  EvalSplit,
  EvalToolsResponse,
} from "../../types";
import ExampleCard from "./ExampleCard";
import EvalSplits from "./EvalSplits";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "./ExampleForm";
import type { ExampleFormValue } from "./ExampleForm";
import "./evalset.css";

type Tab = "examples" | "splits" | "runs";

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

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

/** 通过率：后端给 0–1 小数，分母为 0 时给 null。 */
const passRateText = (summary: EvalRun["summary"]) =>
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
  const [tab, setTab] = useState<Tab>("examples");
  const [splits, setSplits] = useState<EvalSplit[]>([]);
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [tools, setTools] = useState<EvalToolsResponse>({
    capabilities: [],
    tools: [],
    levels: [],
  });
  const [latest, setLatest] = useState<Record<string, EvalLatestRun>>({});
  const [activeSplit, setActiveSplit] = useState("");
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
  /** 全量用例：Splits 页的候选清单要它，不受左栏筛选影响 */
  const [allExamples, setAllExamples] = useState<EvalExample[]>([]);
  const [load, setLoad] = useState({ loading: true, error: "" });
  const [runs, setRuns] = useState<{ loading: boolean; error: string; rows: EvalRun[] }>({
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

  /** 读用例列表；splitId 传空串表示不要筛选。 */
  const loadExamples = useCallback(async (splitId?: string) => {
    const target = splitId === undefined ? activeSplit : splitId;
    setLoad((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const resp = target
        ? await api.getEvalExamplesBySplit(target)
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

  /** 全量用例：Splits 页的候选清单要它，不受左栏筛选影响。 */
  const loadAllExamples = useCallback(async () => {
    try {
      const resp = await api.getEvalExamples();
      setAllExamples(resp.examples ?? []);
    } catch {
      setAllExamples([]);
    }
  }, []);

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
    if (tab !== "splits") return;
    void loadAllExamples();
  }, [tab, loadAllExamples]);

  // 从 Observe 跳过来：切到 Examples 页签，清掉 Split 筛选（否则会把这条藏掉），选中它
  useEffect(() => {
    if (!urlExample) return;
    setTab("examples");
    setActiveSplit("");
    setPendingSelectId(urlExample);
  }, [urlExample]);

  useEffect(() => {
    api
      .getEvalLatestRuns()
      .then((resp) =>
        setLatest(Object.fromEntries((resp.cases ?? []).map((item) => [item.case_id, item]))),
      )
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (tab !== "runs") return;
    setRuns((prev) => ({ ...prev, loading: true, error: "" }));
    api
      .getEvalRunHistory(100)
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
      setAllExamples((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      void loadSplits();
    },
    [loadSplits],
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
      // 新用例默认不属于任何 Split，筛选开着会把它藏掉：清掉筛选再刷新
      setActiveSplit("");
      void loadExamples("");
      void loadSplits();
      void loadAllExamples();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "新建失败，请重试");
    } finally {
      setSaving(false);
    }
  }, [form, loadExamples, loadSplits, loadAllExamples]);

  /** 删掉一条用例：从列表里剔掉并清掉选中态。 */
  const onExampleDeleted = useCallback(
    (id: string) => {
      setExamples((prev) => prev.filter((item) => item.id !== id));
      setAllExamples((prev) => prev.filter((item) => item.id !== id));
      setSelectedId("");
      void loadSplits();
    },
    [loadSplits],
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

  return (
    <div className="adm-page evs-page">
      <header className="adm-page-head">
        <div>
          <h1 className="adm-page-title">Dataset</h1>
          <p className="adm-page-sub">
            一份用例数据集，用 Split 划分；一条 Example 可同时属于多个 Split。
          </p>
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
              <div className="evs-rail__filters">
                <select
                  className="adm-input"
                  value={activeSplit}
                  onChange={(event) => setActiveSplit(event.target.value)}
                  aria-label="按 Split 筛选"
                >
                  <option value="">全部 Split</option>
                  {splits.map((split) => (
                    <option key={split.id} value={split.id}>
                      {split.name}（{split.example_count}）
                    </option>
                  ))}
                </select>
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

            <div className="evs-rail__foot">
              <button
                type="button"
                className="adm-btn adm-btn--primary"
                onClick={() => {
                  setForm(emptyExampleForm());
                  setFormError("");
                  setCreating(true);
                }}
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
                  splits={splits}
                  capabilities={tools.capabilities}
                />
                <div className="evc-block__foot">{formActions}</div>
              </article>
            ) : selected ? (
              <ExampleCard
                key={selected.id}
                example={selected}
                capabilities={tools.capabilities}
                splits={splits}
                latestRun={latest[selected.id]}
                onChanged={onExampleChanged}
                onDeleted={onExampleDeleted}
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
          examples={allExamples}
          capabilities={tools.capabilities}
          onChanged={() => {
            void loadSplits();
            void loadExamples();
            void loadAllExamples();
          }}
        />
      ) : null}

      {tab === "runs" ? (
        <section className="evs-detail">
          <p className="evc-muted">
            一次运行 = 用例 × 配置 × N 轮，判定粒度是轮次；逐轮明细在用例卡片的 Run 区。
          </p>
          {runs.error ? <p className="evc-error">{runs.error}</p> : null}
          {runs.loading ? <p className="evc-muted">读取中…</p> : null}
          {runs.rows.length > 0 ? (
            <div className="adm-table-wrap">
              <table className="adm-table">
                <thead>
                  <tr>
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
                  </tr>
                </thead>
                <tbody>
                  {runs.rows.map((run) => {
                    const summary = run.summary;
                    return (
                      <tr key={run.id}>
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
                      </tr>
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
      ) : null}
    </div>
  );
}
