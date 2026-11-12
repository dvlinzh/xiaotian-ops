// 评测体系 · 数据集详情卡：名称/说明（可改名）/删除 + 挂载评估器勾选。
// 挂载的评估器是这个数据集的默认判定组；挂载是默认不是禁令，测试向导里想用谁勾谁。
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type { EvalDataset, EvalEvaluator, EvalExample } from "../../types";

type Props = {
  dataset: EvalDataset;
  /** 这个数据集下的用例；换集瞬间旧数据没回来，调用方按 dataset_id 先筛一道 */
  examples: EvalExample[];
  loadingExamples: boolean;
  onOpenExample: (id: string) => void;
  onChanged: () => void;
  onExperimentStarted: () => void;
};

export default function EvalDatasetCard({
  dataset,
  examples,
  loadingExamples,
  onOpenExample,
  onChanged,
  onExperimentStarted,
}: Props) {
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);
  const [editing, setEditing] = useState(false);
  const [batching, setBatching] = useState(false);
  const [showMounts, setShowMounts] = useState(false);
  const [experimentName, setExperimentName] = useState("");
  const [experimentRounds, setExperimentRounds] = useState("1");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const loadEvaluators = useCallback(async () => {
    try {
      const resp = await api.getEvalEvaluators();
      setEvaluators(resp.evaluators ?? []);
    } catch {
      setEvaluators([]);
    }
  }, []);

  useEffect(() => {
    void loadEvaluators();
  }, [loadEvaluators]);

  const openEdit = () => {
    setEditing(true);
    setBatching(false);
    setName(dataset.name);
    setDescription(dataset.description);
    setError("");
  };

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.updateEvalDataset(dataset.id, { name: trimmed, description: description.trim() });
      setEditing(false);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!window.confirm(`删掉数据集「${dataset.name}」？\n连带下面的 ${dataset.example_count} 条用例一起删。`)) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.deleteEvalDataset(dataset.id);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    } finally {
      setBusy(false);
    }
  };

  const toggleMount = async (item: EvalEvaluator) => {
    const current = item.dataset_ids ?? [];
    const dataset_ids = current.includes(dataset.id)
      ? current.filter((id) => id !== dataset.id)
      : [...current, dataset.id];
    try {
      await api.updateEvalEvaluator(item.id, { dataset_ids });
      await loadEvaluators();
    } catch (err) {
      setError(err instanceof Error ? err.message : "改挂载失败");
    }
  };

  const startExperiment = async () => {
    const trimmed = experimentName.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.createEvalExperiment({
        name: trimmed,
        dataset_id: dataset.id,
        repetitions: Number(experimentRounds) || 1,
      });
      setBatching(false);
      setExperimentName("");
      onExperimentStarted();
    } catch (err) {
      setError(err instanceof Error ? err.message : "批跑失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="evc-card evc-card--ds">
      <div className="evc-card__row">
        <h3 className="evc-card__name">{dataset.name}</h3>
        <span className="evc-chip">{dataset.example_count} 条 Examples</span>
        <span className="evs-dscard__desc" title={dataset.description || undefined}>
          {dataset.description || "还没写说明。"}
        </span>
        <button
          type="button"
          className="evc-linkbtn"
          onClick={() => {
            setBatching((prev) => !prev);
            setEditing(false);
          }}
        >
          跑批测
        </button>
        <button type="button" className="evc-linkbtn" onClick={openEdit}>
          改名 / 说明
        </button>
        <button type="button" className="evc-linkbtn" disabled={busy} onClick={() => void remove()}>
          删除
        </button>
      </div>
      {batching ? (
        <div className="evs-dsedit">
          <input
            className="adm-input"
            value={experimentName}
            placeholder="版本名，如「退款提示词 v2」"
            onChange={(event) => setExperimentName(event.target.value)}
          />
          <select
            className="adm-input"
            value={experimentRounds}
            aria-label="每条用例轮次"
            onChange={(event) => setExperimentRounds(event.target.value)}
          >
            {Array.from({ length: 10 }, (_, index) => index + 1).map((count) => (
              <option key={count} value={count}>
                每条 {count} 轮
              </option>
            ))}
          </select>
          <div className="evs-dsedit__ops">
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--primary"
              onClick={() => void startExperiment()}
              disabled={busy || !experimentName.trim()}
            >
              {busy ? "开跑中…" : "开跑"}
            </button>
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--ghost"
              onClick={() => setBatching(false)}
            >
              取消
            </button>
          </div>
        </div>
      ) : null}
      {error ? <p className="evc-error">{error}</p> : null}
      {editing ? (
        <div className="evs-dsedit">
          <input
            className="adm-input"
            value={name}
            placeholder="数据集名称，如「退款」"
            onChange={(event) => setName(event.target.value)}
          />
          <input
            className="adm-input"
            value={description}
            placeholder="说明（可留空）"
            onChange={(event) => setDescription(event.target.value)}
          />
          <div className="evs-dsedit__ops">
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--primary"
              onClick={() => void save()}
              disabled={busy || !name.trim()}
            >
              {busy ? "保存中…" : "保存"}
            </button>
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--ghost"
              onClick={() => setEditing(false)}
            >
              取消
            </button>
          </div>
        </div>
      ) : null}

      <section className="evs-mounts">
        <h4 className="evs-detail__title">用例</h4>
        {loadingExamples ? (
          <p className="evc-muted">读取中…</p>
        ) : examples.length === 0 ? (
          <p className="evc-muted">还没有用例。</p>
        ) : (
          <ul className="evs-exlist">
            {examples.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  className="evs-rail__item"
                  onClick={() => onOpenExample(item.id)}
                >
                  <span className="evs-rail__id">{item.id}</span>
                  <span className="evs-rail__name">{item.name}</span>
                  <span className="evs-rail__meta">{item.goal}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="evs-mounts">
        <button
          type="button"
          className="evs-mounts__toggle"
          aria-expanded={showMounts}
          onClick={() => setShowMounts((prev) => !prev)}
        >
          <span className="evs-mounts__caret" aria-hidden="true">
            {showMounts ? "▾" : "▸"}
          </span>
          挂载评估器
          <span className="evc-muted">
            {evaluators.filter((item) => (item.dataset_ids ?? []).includes(dataset.id)).length} 个
          </span>
        </button>
        {showMounts ? (
          evaluators.length === 0 ? (
            <p className="evc-muted">还没有评估器。</p>
          ) : (
            <ul className="evs-mountlist">
              {[...evaluators]
                .sort(
                  (a, b) =>
                    Number((b.dataset_ids ?? []).includes(dataset.id)) -
                    Number((a.dataset_ids ?? []).includes(dataset.id)),
                )
                .map((item) => {
                  const mounted = (item.dataset_ids ?? []).includes(dataset.id);
                  return (
                    <li key={item.id}>
                      <label className={`evs-mountrow${mounted ? " is-on" : ""}`}>
                        <input
                          type="checkbox"
                          checked={mounted}
                          onChange={() => void toggleMount(item)}
                        />
                        <span className="evs-mountrow__name">{item.name}</span>
                      </label>
                    </li>
                  );
                })}
            </ul>
          )
        ) : null}
      </section>
    </article>
  );
}
