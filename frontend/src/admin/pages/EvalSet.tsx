// 评测体系 · 评测集页：文件夹平铺打底，点卡片从右侧滑出评测集详情抽屉，
// 平铺层留在原处、关掉即回；另一条页签 Runs 管单次运行记录。
//
// 术语对齐 LangSmith：Dataset = 一场景一集，Example 住一个集（家）+ 标签，
// 评估器挂载到评测集（默认判定组）；批跑实验（整集跑一遍）在 Experiment 页发起。
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import type {
  EvalDataset,
  EvalExample,
  EvalLatestRun,
  EvalRecycleBinItem,
  EvalRun,
} from "../../types";
import Drawer from "../components/Drawer";
import Evaluators from "./Evaluators";
import ExampleCard from "./ExampleCard";
import EvalDatasets from "./EvalDatasets";
import EvalRuns from "./EvalRuns";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "./ExampleForm";
import type { ExampleFormInvalid, ExampleFormValue } from "./ExampleForm";
import "./evalset.css";

type Tab = "dataset" | "runs";

export const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

/** diff 变化徽标配色：变好绿、变差/错误红、其余中性。 */
export const deltaTone = (delta: string) =>
  delta === "变好" ? "ok" : delta === "变差" || delta === "错误" ? "bad" : "warn";

/** 通过轮次：后端给计数，分母是计分轮次（通过 + 不通过）。不写百分比。 */
export const passCountText = (summary: EvalRun["summary"]) =>
  summary?.scored_rounds ? `${summary.passed}/${summary.scored_rounds}` : "—";

export default function EvalSet({
  embedded = false,
  view,
}: {
  embedded?: boolean;
  /** 外部接管页签（开发者后台把「运行记录」提到自己那排 tab 里） */
  view?: Tab;
}) {
  const [searchParams] = useSearchParams();
  /** Observe 那边存完用例会跳到 ?example=<用例 id> */
  const urlExample = searchParams.get("example") ?? "";
  const [innerTab, setInnerTab] = useState<Tab>("dataset");
  const tab = view ?? innerTab;
  const setTab = (next: Tab) => {
    if (!view) setInnerTab(next);
  };
  /** 评测集详情抽屉：点文件夹卡从右侧滑出，平铺层不跳页 */
  const [dsOpen, setDsOpen] = useState(false);
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  /** 第一次拉完评测集才算「列表可信」：没拉完前不拿空列表去关抽屉 */
  const [datasetsReady, setDatasetsReady] = useState(false);
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [latest, setLatest] = useState<Record<string, EvalLatestRun>>({});
  /** 当前打开的评测集（家）：详情页跟着它走 */
  const [activeDatasetId, setActiveDatasetId] = useState("");
  /** 跨场景的标记集：标准集 / 回归集 / 对抗集，不归属某个评测集 */
  const [flagFilter, setFlagFilter] = useState<"" | "standard" | "regression" | "adversarial">("");
  const [keyword, setKeyword] = useState("");
  const [selectedId, setSelectedId] = useState("");
  /** URL 里指定的用例：等它加载出来再选 */
  const [pendingSelectId, setPendingSelectId] = useState("");
  /** 新建用例的草稿 */
  const [creating, setCreating] = useState(false);
  /** 评测集改名草稿 */
  const [renaming, setRenaming] = useState(false);
  const [dsName, setDsName] = useState("");
  const [dsDescription, setDsDescription] = useState("");
  const [busyDs, setBusyDs] = useState(false);
  const [form, setForm] = useState<ExampleFormValue>(emptyExampleForm());
  const [formError, setFormError] = useState("");
  const [formInvalid, setFormInvalid] = useState<ExampleFormInvalid | null>(null);
  const [saving, setSaving] = useState(false);
  const [load, setLoad] = useState({ loading: true, error: "" });
  /** 从用例详情跳到 Runs 时，定位并展开的那条运行 */
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);
  /** 回收站：列表开关与彻底删除的二次确认 */
  const [recycleOpen, setRecycleOpen] = useState(false);
  const [recycleItems, setRecycleItems] = useState<EvalRecycleBinItem[]>([]);
  const [purgeTarget, setPurgeTarget] = useState<EvalRecycleBinItem | null>(null);
  const [purgeInput, setPurgeInput] = useState("");
  /** 跨场景标记集的道数：卡片上直接显示 */
  const [flagCounts, setFlagCounts] = useState({ standard: 0, regression: 0, adversarial: 0 });

  const loadFlagCounts = useCallback(async () => {
    try {
      const data = await api.getEvalExampleStats();
      setFlagCounts({
        standard: data.standard,
        regression: data.regression,
        adversarial: data.adversarial,
      });
    } catch {
      setFlagCounts({ standard: 0, regression: 0, adversarial: 0 });
    }
  }, []);

  const loadDatasets = useCallback(async () => {
    try {
      const resp = await api.getEvalDatasets();
      setDatasets(resp.datasets ?? []);
      void loadFlagCounts();
    } catch (err) {
      setLoad((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "读取评测集失败",
      }));
    } finally {
      setLoad((prev) => ({ ...prev, loading: false }));
      setDatasetsReady(true);
    }
  }, [loadFlagCounts]);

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
        error: err instanceof Error ? err.message : "读取用例失败",
      });
    }
  }, [activeDatasetId]);

  useEffect(() => {
    void loadDatasets();
  }, [loadDatasets]);

  /** 用例列表按需拉：只有抽屉打开才读，平铺层不占请求。 */
  useEffect(() => {
    if (!dsOpen || tab !== "dataset") return;
    void loadExamples();
  }, [dsOpen, tab, loadExamples]);

  // 当前评测集自愈：删掉的正好是打开的那个，收起抽屉
  useEffect(() => {
    if (!datasetsReady) return;
    if (flagFilter) return;
    if (!datasets.length) {
      if (activeDatasetId) setActiveDatasetId("");
      if (dsOpen) setDsOpen(false);
      return;
    }
    if (!datasets.some((item) => item.id === activeDatasetId)) {
      setActiveDatasetId(datasets[0].id);
      if (dsOpen) setDsOpen(false);
    }
  }, [datasets, datasetsReady, activeDatasetId, dsOpen, flagFilter]);

  // 抽屉开着时：Esc 关闭（焦点由 Drawer 组件自己收放）
  useEffect(() => {
    if (!dsOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDsOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [dsOpen]);

  // 从 Observe 跳过来：找到这条用例的家，打开它的抽屉并选中它
  useEffect(() => {
    if (!urlExample) return;
    api
      .getEvalExamples()
      .then((resp) => {
        const hit = (resp.examples ?? []).find((item) => item.id === urlExample);
        if (hit) setActiveDatasetId(hit.dataset_id);
        setTab("dataset");
        setDsOpen(true);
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

  const activeDataset = datasets.find((item) => item.id === activeDatasetId) ?? null;

  const filtered = useMemo(() => {
    const needle = keyword.trim().toLowerCase();
    return examples.filter((item) => {
      if (flagFilter === "standard" && !item.is_standard) return false;
      if (flagFilter === "regression" && !item.is_regression) return false;
      if (flagFilter === "adversarial" && !item.is_adversarial) return false;
      if (!needle) return true;
      return (
        item.id.toLowerCase().includes(needle) ||
        item.name.toLowerCase().includes(needle) ||
        item.goal.toLowerCase().includes(needle)
      );
    });
  }, [examples, keyword, flagFilter]);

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
      setFormInvalid({ field: "name", text: "请填写用例名称" });
      return;
    }
    if (!form.message.trim()) {
      setFormInvalid({ field: "message", text: "请填写本轮输入" });
      return;
    }
    if (!form.goal.trim()) {
      setFormInvalid({ field: "goal", text: "请填写正确做法" });
      return;
    }
    setFormInvalid(null);
    setSaving(true);
    setFormError("");
    try {
      const resp = await api.createEvalExample(toExamplePayload(form));
      setForm(emptyExampleForm());
      setFormInvalid(null);
      setCreating(false);
      setPendingSelectId(resp.example.id);
      // 新用例有自己的家：把当前评测集切到它的家，它才看得见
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
          setFormInvalid(null);
        }}
      >
        取消
      </button>
    </>
  );

  const selected = filtered.find((item) => item.id === selectedId);

  /** 评测集改名 / 说明：就地改，改完刷新列表。 */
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

  /** 删掉当前评测集：先进回收站（保留 7 天），删完收起抽屉。 */
  const removeDataset = async () => {
    if (!activeDataset) return;
    if (
      !window.confirm(
        `把评测集「${activeDataset.name}」移入回收站？\n连带下面的 ${activeDataset.example_count} 条用例一起移入，保留 7 天，到期自动彻底删除。`,
      )
    ) {
      return;
    }
    await api.deleteEvalDataset(activeDataset.id);
    setDsOpen(false);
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

  /** 打开评测集抽屉：换家、清选中与草稿，平铺层原地不动 */
  const openDataset = (item: EvalDataset) => {
    setFlagFilter("");
    setActiveDatasetId(item.id);
    setSelectedId("");
    setCreating(false);
    setRenaming(false);
    setFormError("");
    setKeyword("");
    setDsOpen(true);
  };

  /** 打开跨场景的标记集：标准集 / 回归集 / 对抗集，从各评测集里按标记聚合 */
  const openFlag = (flag: "standard" | "regression" | "adversarial") => {
    setFlagFilter(flag);
    setActiveDatasetId("");
    setSelectedId("");
    setCreating(false);
    setRenaming(false);
    setFormError("");
    setKeyword("");
    setDsOpen(true);
  };

  const closeDataset = () => {
    setDsOpen(false);
    setFlagFilter("");
    setCreating(false);
    setRenaming(false);
    setFormError("");
  };

  /** 进详情页：新建表单里的家锁定成当前评测集，不用再选。 */
  const openCreateExample = () => {
    setForm({ ...emptyExampleForm(), datasetId: activeDatasetId });
    setFormError("");
    setFormInvalid(null);
    setCreating(true);
  };

  return (
    <div className={`adm-page evs-page${embedded ? " evs-page--embedded" : ""}`}>
      {embedded ? null : (
        <header className="adm-page-head adm-page-head--rule">
          <h1 className="adm-page-title">{tab === "runs" ? "运行记录" : "评测集"}</h1>
        </header>
      )}

      {view ? null : (
        <div className="adm-toolbar">
          <div className="adm-toolbar__end">
            <button type="button" className="adm-btn adm-btn--sm" onClick={() => void openRecycleBin()}>
              回收站
            </button>
          </div>
        </div>
      )}

      {recycleOpen ? (
        <div className="evc-modal" role="dialog" aria-modal="true" aria-label="评测集回收站">
          <div className="evc-modal__mask" onClick={() => setRecycleOpen(false)} />
          <div className="evc-modal__card">
            <header className="evc-modal__head">
              <div>
                <h3>评测集回收站</h3>
                <span className="evc-muted">删除的评测集保留 7 天，到期自动彻底删除。</span>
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
                  <p className="evc-muted">二次确认：输入评测集名「{purgeTarget.name}」后点确认。</p>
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

      {tab === "dataset" ? (
        <>
          <EvalDatasets
            datasets={datasets}
            activeId={dsOpen && !flagFilter ? activeDatasetId : ""}
            activeFlag={dsOpen ? flagFilter : ""}
            flagCounts={flagCounts}
            onOpen={openDataset}
            onOpenFlag={openFlag}
            onChanged={() => void loadDatasets()}
            loading={load.loading}
          />
          {/* 评分器跟评测集同页：文件夹下方两组紧凑卡片，新建与编辑仍在右侧抽屉 */}
          <Evaluators embedded />
        </>
      ) : null}

      {tab === "dataset" && dsOpen && (activeDataset || flagFilter) ? (
        <Drawer
          onClose={closeDataset}
          width="wide"
          closeOnEsc={false}
          className="evs-drawer"
          bodyClassName="evs-drawer__body"
          title={
            flagFilter === "standard"
              ? "标准集"
              : flagFilter === "regression"
                ? "回归集"
                : flagFilter === "adversarial"
                  ? "对抗集"
                  : activeDataset?.name
          }
          titleExtra={
            <span className="evc-chip">
              {flagFilter ? filtered.length : activeDataset?.example_count ?? 0} 条用例
            </span>
          }
          sub={
            <p>
              {flagFilter === "standard"
                ? "跨场景：各评测集里标了标准用例的题，按标记聚合。"
                : flagFilter === "regression"
                  ? "跨场景：各评测集里标了回归用例的题，按标记聚合。"
                  : flagFilter === "adversarial"
                    ? "跨场景：各评测集里标了对抗用例的题，按标记聚合。"
                    : activeDataset?.description || "还没写说明。"}
            </p>
          }
          headActions={
            !flagFilter && activeDataset ? (
              <>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--ghost"
                  onClick={() => {
                    setDsName(activeDataset.name);
                    setDsDescription(activeDataset.description);
                    setFormError("");
                    setRenaming(true);
                  }}
                >
                  编辑名称与说明
                </button>
                <button
                  type="button"
                  className="evc-linkbtn evs-drawer__danger"
                  onClick={() => void removeDataset()}
                >
                  删除
                </button>
              </>
            ) : null
          }
          subhead={
            renaming ? (
              <div className="evs-drawer__rename">
                {formError ? <p className="evc-error">{formError}</p> : null}
                <div className="evs-drawer__renamerow">
                  <input
                    className="adm-input"
                    value={dsName}
                    placeholder="评测集名称，如「退款」"
                    onChange={(event) => setDsName(event.target.value)}
                  />
                  <input
                    className="adm-input"
                    value={dsDescription}
                    placeholder="说明（可留空）"
                    onChange={(event) => setDsDescription(event.target.value)}
                  />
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
            ) : null
          }
        >
              <div className="evs-ds3col">
                <aside className="evs-rail">
                  <div className="evs-rail__tools">
                    <input
                      className="adm-input"
                      type="search"
                      placeholder="搜索编号、名称或正确做法"
                      aria-label="搜索 Example"
                      value={keyword}
                      onChange={(event) => setKeyword(event.target.value)}
                    />
                    <span className="evc-muted">共 {filtered.length} 条用例</span>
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
                            title={`${item.name} — ${item.goal}`}
                          >
                            {(item.is_standard && flagFilter !== "standard") ||
                            (item.is_regression && flagFilter !== "regression") ||
                            (item.is_adversarial && flagFilter !== "adversarial") ? (
                              <span className="evs-rail__flags">
                                {item.is_standard && flagFilter !== "standard" ? (
                                  <span className="evs-flag evs-flag--std">标准</span>
                                ) : null}
                                {item.is_regression && flagFilter !== "regression" ? (
                                  <span className="evs-flag evs-flag--reg">回归</span>
                                ) : null}
                                {item.is_adversarial && flagFilter !== "adversarial" ? (
                                  <span className="evs-flag evs-flag--adv">对抗</span>
                                ) : null}
                              </span>
                            ) : null}
                            <span className="evs-rail__name">{item.name}</span>
                            <span className="evs-rail__id">{item.id}</span>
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
                    <button type="button" className="adm-btn adm-btn--primary" onClick={openCreateExample}>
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
                        onChange={(next) => {
                          setForm(next);
                          setFormInvalid(null);
                        }}
                        datasets={datasets}
                        omit={["datasetId"]}
                        invalid={formInvalid}
                      />
                    </article>
                  ) : selected ? (
                    <ExampleCard
                      key={selected.id}
                      example={selected}
                      datasets={datasets}
                      latestRun={latest[selected.id]}
                      onChanged={onExampleChanged}
                      onDeleted={onExampleDeleted}
                    />
                  ) : (
                    <div className="evs-placeholder">
                      <svg
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.6"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M4 6.5A1.5 1.5 0 0 1 5.5 5h4l2 2.5h7A1.5 1.5 0 0 1 20 9v8.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5v-11Z" />
                      </svg>
                      <span>从左侧选一条 Example 查看详情</span>
                    </div>
                  )}
                </section>
              </div>
        </Drawer>
      ) : null}

      {tab === "runs" ? (
        <EvalRuns
          focusRunId={expandedRunId}
          onFocusHandled={() => setExpandedRunId(null)}
        />
      ) : null}
    </div>
  );
}
