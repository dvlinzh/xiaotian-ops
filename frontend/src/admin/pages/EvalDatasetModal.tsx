// 评测体系 · 数据集浮窗：点文件夹卡弹出的详情。
// 内容 = 这个集的原信息：多少条 example、改名/说明、删除、挂了哪些评估器（勾选即挂载、取消即摘掉）。
// 挂载的评估器是这个数据集的默认判定组；挂载是默认不是禁令，测试向导里想用谁勾谁。
import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api";
import type { EvalDataset, EvalEvaluator } from "../../types";

type Props = {
  dataset: EvalDataset;
  onClose: () => void;
  onOpenExamples: () => void;
  onChanged: () => void;
};

export default function EvalDatasetModal({ dataset, onClose, onOpenExamples, onChanged }: Props) {
  const navigate = useNavigate();
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);
  const [editing, setEditing] = useState(false);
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

  // Esc 关闭
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const openEdit = () => {
    setEditing(true);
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
      onClose();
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

  /** 挂着的排前面，方便看清这个集现在用哪些评估器判分。 */
  const sorted = [...evaluators].sort(
    (a, b) =>
      Number((b.dataset_ids ?? []).includes(dataset.id)) -
      Number((a.dataset_ids ?? []).includes(dataset.id)),
  );
  const mountedCount = evaluators.filter((item) => (item.dataset_ids ?? []).includes(dataset.id)).length;

  return (
    <div className="evc-modal" role="dialog" aria-modal="true" aria-label={`数据集 ${dataset.name}`}>
      <div className="evc-modal__mask" onClick={onClose} />
      <div className="evc-modal__card">
        <header className="evc-modal__head">
          <div>
            <h3>{dataset.name}</h3>
            <span className="evc-muted">{dataset.example_count} 条 Examples</span>
          </div>
          <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onClose}>
            关闭
          </button>
        </header>

        <div className="evc-modal__body">
          {error ? <p className="evc-error">{error}</p> : null}

          <section className="evs-dsexpand__row">
            <button type="button" className="evc-linkbtn" onClick={openEdit}>
              改名 / 说明
            </button>
            <button type="button" className="evc-linkbtn" disabled={busy} onClick={() => void remove()}>
              删除
            </button>
            <span className="evc-spacer" />
            {/* 跑批统一去 Studio：数据集这边只管「这条数据值得测」 */}
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--ghost"
              onClick={() => {
                onClose();
                navigate(`/admin/eval?dataset=${encodeURIComponent(dataset.id)}`);
              }}
            >
              去 Studio 跑批测
            </button>
          </section>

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
          ) : (
            <p className="evs-dsexpand__desc">{dataset.description || "还没写说明。"}</p>
          )}

          <section className="evs-dsexpand__mounts">
            <h4 className="evs-detail__title">
              挂载评估器
              <span className="evc-muted">{mountedCount} 个</span>
            </h4>
            {evaluators.length === 0 ? (
              <p className="evc-muted">还没有评估器。</p>
            ) : (
              <ul className="evs-mountlist">
                {sorted.map((item) => {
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
                        <span className="evc-muted">{item.feedback_key}</span>
                      </label>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>

        <footer className="evc-modal__foot">
          <button type="button" className="adm-btn adm-btn--primary" onClick={onOpenExamples}>
            查看所有 example
          </button>
        </footer>
      </div>
    </div>
  );
}
