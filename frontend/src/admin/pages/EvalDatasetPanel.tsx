// 评测体系 · 数据集右栏：挂载的评分器（开关即挂载、关掉即摘掉）+ 选中 Example 的运行面板
//（由父级传进来，避免数据集栏反过来依赖用例状态）。
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { api } from "../../api";
import type { EvalDataset, EvalEvaluator, EvalEvaluatorType } from "../../types";

type Props = {
  dataset: EvalDataset;
  /** 选中 Example 的运行面板；没选用例时传空 */
  runPanel?: ReactNode;
};

/** 分组顺序跟 Evaluator 页一致：先规则裁判，再模型裁判。 */
const TYPE_ORDER: EvalEvaluatorType[] = ["code", "llm_judge"];
const TYPE_LABEL: Record<string, string> = { code: "规则裁判", llm_judge: "模型裁判" };

export default function EvalDatasetPanel({ dataset, runPanel }: Props) {
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);
  const [error, setError] = useState("");
  /** 正在保存挂载的评估器：开关先动，存完再定 */
  const [saving, setSaving] = useState<string[]>([]);

  const mountedOf = (item: EvalEvaluator) => (item.dataset_ids ?? []).includes(dataset.id);

  const loadEvaluators = useCallback(async () => {
    try {
      const resp = await api.getEvalEvaluators();
      const rows = resp.evaluators ?? [];
      // 挂着的排前面；顺序定了就别再随开关跳来跳去
      setEvaluators(
        [...rows].sort(
          (a, b) =>
            Number((b.dataset_ids ?? []).includes(dataset.id)) -
            Number((a.dataset_ids ?? []).includes(dataset.id)),
        ),
      );
    } catch {
      setEvaluators([]);
    }
  }, [dataset.id]);

  useEffect(() => {
    void loadEvaluators();
  }, [loadEvaluators]);

  /** 挂载是开关：先按新状态渲染，接口失败再退回。 */
  const toggleMount = async (item: EvalEvaluator) => {
    const current = item.dataset_ids ?? [];
    const mounted = current.includes(dataset.id);
    const next = mounted ? current.filter((id) => id !== dataset.id) : [...current, dataset.id];
    setError("");
    setEvaluators((prev) =>
      prev.map((row) => (row.id === item.id ? { ...row, dataset_ids: next } : row)),
    );
    setSaving((prev) => [...prev, item.id]);
    try {
      await api.updateEvalEvaluator(item.id, { dataset_ids: next });
    } catch (err) {
      setEvaluators((prev) =>
        prev.map((row) => (row.id === item.id ? { ...row, dataset_ids: current } : row)),
      );
      setError(err instanceof Error ? err.message : "改挂载失败");
    } finally {
      setSaving((prev) => prev.filter((id) => id !== item.id));
    }
  };

  const mountedCount = evaluators.filter(mountedOf).length;
  /** 按裁判类型分组；没见过的类型排最后，别被吞掉。 */
  const groups = Array.from(new Set(evaluators.map((item) => item.type)))
    .sort((a, b) => {
      const rank = (type: EvalEvaluatorType) => {
        const i = TYPE_ORDER.indexOf(type);
        return i < 0 ? 99 : i;
      };
      return rank(a) - rank(b);
    })
    .map((type) => ({
      type,
      label: TYPE_LABEL[type] ?? type,
      rows: evaluators.filter((item) => item.type === type),
    }));

  return (
    <aside className="evs-rail evs-rail--right">
      <section className="evs-dspanel">
        <div className="evs-dspanel__head">
          <h4 className="evs-dspanel__title">评分器</h4>
          <span className="evc-spacer" />
          <span className="evs-dspanel__meta">
            已挂 {mountedCount} / {evaluators.length}
          </span>
        </div>
        <div className="evs-dspanel__body">
          {error ? <p className="evc-error">{error}</p> : null}
          {evaluators.length === 0 ? (
            <p className="evs-empty">还没有评估器。</p>
          ) : (
            groups.map((group) => (
              <div key={group.type} className="evs-mountgroup">
                <div className="evs-mountgroup__head">
                  <span className="evs-mountgroup__label">{group.label}</span>
                  <span className="evs-mountgroup__count">{group.rows.length}</span>
                </div>
                <ul className="evs-dspanel__list">
                  {group.rows.map((item) => {
                    const mounted = mountedOf(item);
                    const busy = saving.includes(item.id);
                    return (
                      <li key={item.id}>
                        <div
                          className={`evs-evalrow${mounted ? " is-on" : ""}${busy ? " is-busy" : ""}`}
                          title={item.feedback_key}
                        >
                          <button
                            type="button"
                            role="switch"
                            aria-checked={mounted}
                            aria-label={`${mounted ? "摘掉" : "挂上"}${item.name}`}
                            className={`switch switch--sm switch--soft${mounted ? " is-on" : ""}`}
                            disabled={busy}
                            onClick={() => void toggleMount(item)}
                          />
                          <span className="evs-evalrow__name">{item.name}</span>
                          {busy ? <span className="evs-evalrow__pending">保存中</span> : null}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))
          )}
        </div>
      </section>

      {runPanel}
    </aside>
  );
}
