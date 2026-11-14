// 评测体系 · Dataset 页一级：数据集文件夹平铺，点卡片弹浮窗看详情（不跳页、不往下撑）。
// 第一张空心「＋」卡 = 新建数据集，点开就地出草稿表单，保存才落库。
import { useState } from "react";
import { api } from "../../api";
import type { EvalDataset } from "../../types";

type Props = {
  datasets: EvalDataset[];
  /** 点卡片：弹详情浮窗 */
  onOpen: (dataset: EvalDataset) => void;
  onChanged: () => void;
};

export default function EvalDatasets({ datasets, onOpen, onChanged }: Props) {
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
    <section className="evs-folders">
      {error ? <p className="evc-error">{error}</p> : null}
      <div className="evs-folder-grid">
        {creating ? (
          <div className="evs-folder evs-folder--form">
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
          <button type="button" className="evs-folder evs-folder--new" onClick={openCreate}>
            <span className="evs-folder__plus" aria-hidden="true">
              ＋
            </span>
            <span className="evs-folder__name">新建数据集</span>
          </button>
        )}
        {datasets.map((item) => (
          <button
            key={item.id}
            type="button"
            className="evs-folder"
            onClick={() => onOpen(item)}
          >
            <span className="evs-folder__icon" aria-hidden="true" />
            <span className="evs-folder__name">{item.name}</span>
            {item.description ? (
              <span className="evs-folder__desc">{item.description}</span>
            ) : null}
            <span className="evs-folder__meta">{item.example_count} 条 Examples</span>
          </button>
        ))}
      </div>
      {!creating && datasets.length === 0 ? (
        <p className="evc-muted">还没有数据集，点「＋」建第一个。</p>
      ) : null}
    </section>
  );
}
