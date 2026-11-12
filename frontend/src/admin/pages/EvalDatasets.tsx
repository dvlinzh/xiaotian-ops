// 评测体系 · 数据集左栏：清单 + 新建。改名/说明、删除与挂载在数据集详情卡（EvalDatasetCard）。
import { useState } from "react";
import { api } from "../../api";
import type { EvalDataset } from "../../types";

type Props = {
  datasets: EvalDataset[];
  selectedId: string;
  onSelect: (dataset: EvalDataset) => void;
  onChanged: () => void;
};

export default function EvalDatasets({ datasets, selectedId, onSelect, onChanged }: Props) {
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const openCreate = () => {
    setCreating(true);
    setName("");
    setDescription("");
    setError("");
  };

  const close = () => {
    setCreating(false);
    setError("");
  };

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.createEvalDataset({ name: trimmed, description: description.trim() });
      close();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <aside className="evs-rail">
      <div className="evs-rail__tools">
        <span className="evc-muted">数据集 · {datasets.length} 个</span>
      </div>
      {error ? <p className="evc-error">{error}</p> : null}
      {creating ? (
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
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={close}>
              取消
            </button>
          </div>
        </div>
      ) : (
        <ul className="evs-rail__list">
          {datasets.map((item) => (
            <li className="evs-rail__li" key={item.id}>
              <button
                type="button"
                className={`evs-rail__item${item.id === selectedId ? " is-active" : ""}`}
                onClick={() => onSelect(item)}
              >
                <span className="evs-rail__name">{item.name}</span>
                <span className="evs-rail__meta">{item.example_count} 条</span>
              </button>
            </li>
          ))}
          {!datasets.length ? <li className="evs-rail__empty">还没有数据集，先建一个。</li> : null}
        </ul>
      )}
      <div className="evs-rail__foot">
        {!creating ? (
          <button type="button" className="adm-btn adm-btn--primary" onClick={openCreate}>
            ＋ 新建数据集
          </button>
        ) : null}
      </div>
    </aside>
  );
}
