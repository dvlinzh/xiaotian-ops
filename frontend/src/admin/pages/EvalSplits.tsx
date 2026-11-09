// 评测体系 · 分组（Split）管理：数据集内部的命名子集。
// 一条用例可同时属于多个分组，如既属于「退款」也属于「不承诺不编造」。
// 版式与用例页一致：左列表 + 右详情。
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type { EvalCapability, EvalExample, EvalSplit } from "../../types";
import ExampleCard from "./ExampleCard";
import "./evalset.css";

type Props = {
  splits: EvalSplit[];
  examples: EvalExample[];
  metrics: string[];
  capabilities: EvalCapability[];
  onChanged: () => void;
};

export default function EvalSplits({
  splits,
  examples,
  metrics,
  capabilities,
  onChanged,
}: Props) {
  const [selectedId, setSelectedId] = useState("");
  const [creating, setCreating] = useState(false);
  const [draft, setDraft] = useState({ name: "", description: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editDraft, setEditDraft] = useState({ name: "", description: "" });

  useEffect(() => {
    if (splits.length === 0) {
      setSelectedId("");
      return;
    }
    if (!splits.some((item) => item.id === selectedId)) setSelectedId(splits[0].id);
  }, [splits, selectedId]);

  const selected = splits.find((item) => item.id === selectedId);
  const members = selected ? examples.filter((item) => item.split_ids.includes(selected.id)) : [];

  const create = useCallback(async () => {
    const name = draft.name.trim();
    if (!name) {
      setError("Split 名称不能为空");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const resp = await api.createEvalSplit({ name, description: draft.description.trim() });
      setDraft({ name: "", description: "" });
      setCreating(false);
      onChanged();
      setSelectedId(resp.split.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "新建失败，请重试");
    } finally {
      setBusy(false);
    }
  }, [draft, onChanged]);

  const rename = useCallback(async () => {
    if (!selected) return;
    const name = editDraft.name.trim();
    if (!name) {
      setError("Split 名称不能为空");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await api.updateEvalSplit(selected.id, { name, description: editDraft.description.trim() });
      setEditing(false);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setBusy(false);
    }
  }, [selected, editDraft, onChanged]);

  const remove = useCallback(async () => {
    if (!selected) return;
    const ok = window.confirm(
      `删掉分组「${selected.name}」？\n下面的用例本身留着，只是不再属于这个分组。`,
    );
    if (!ok) return;
    setBusy(true);
    setError("");
    try {
      await api.deleteEvalSplit(selected.id);
      setSelectedId("");
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setBusy(false);
    }
  }, [selected, onChanged]);

  useEffect(() => {
    if (!creating) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setCreating(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [creating]);

  return (
    <div className="evs-split">
      <aside className="evs-rail">
        <div className="evs-rail__tools">
          <span className="evc-muted">共 {splits.length} 个 Splits</span>
          <span className="evs-tabbar__spacer" />
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--primary"
            onClick={() => { setCreating(true); setError(""); }}
          >
            ＋ 新建
          </button>
        </div>

        {creating ? (
          <div className="evc-split evc-split--new">
            <input
              className="adm-input"
              placeholder="Split 名称，如「退款」"
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
            />
            <input
              className="adm-input"
              placeholder="这个 Split 考什么（可留空）"
              value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
            />
            <div className="evc-split__actions">
              <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={() => void create()} disabled={busy}>
                创建
              </button>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => setCreating(false)}>
                取消
              </button>
            </div>
          </div>
        ) : null}

        <ul className="evs-rail__list">
          {splits.map((split) => {
            const isActive = split.id === selectedId;
            return (
              <li key={split.id}>
                <button
                  type="button"
                  className={`evs-rail__item${isActive ? " is-active" : ""}`}
                  onClick={() => { setSelectedId(split.id); setEditing(false); }}
                  aria-current={isActive}
                >
                  <span className="evs-rail__id evs-rail__id--name">{split.name}</span>
                  <span className="evs-rail__meta">{split.example_count} 条 Examples</span>
                </button>
              </li>
            );
          })}
          {splits.length === 0 && !creating ? (
            <li className="evs-rail__empty">还没有 Split，先建一个。</li>
          ) : null}
        </ul>
      </aside>

      <section className="evs-detail">
        {error ? <p className="evc-error">{error}</p> : null}

        {selected ? (
          <>
            <article className="evc-card evc-card--open">
              <div className="evc-card__row">
                <h3 className="evc-card__name">{selected.name}</h3>
                <span className="evc-chip">{members.length} 条 Examples</span>
                <span className="evs-tabbar__spacer" />
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--ghost"
                  onClick={() => {
                    setEditing((prev) => !prev);
                    setEditDraft({ name: selected.name, description: selected.description });
                  }}
                >
                  改名 / 说明
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--danger"
                  onClick={() => void remove()}
                  disabled={busy}
                >
                  删除
                </button>
              </div>

              {editing ? (
                <div className="evc-sec">
                  <label className="evc-pick">
                    <span>名称</span>
                    <input
                      className="adm-input"
                      value={editDraft.name}
                      onChange={(event) => setEditDraft({ ...editDraft, name: event.target.value })}
                    />
                  </label>
                  <label className="evc-pick">
                    <span>说明：这个 Split 考什么</span>
                    <input
                      className="adm-input"
                      value={editDraft.description}
                      onChange={(event) => setEditDraft({ ...editDraft, description: event.target.value })}
                    />
                  </label>
                  <div className="evc-item__actions">
                    <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={() => void rename()} disabled={busy}>
                      保存
                    </button>
                    <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => setEditing(false)}>
                      取消
                    </button>
                  </div>
                </div>
              ) : (
                <p className="evc-text">{selected.description || "这个 Split 还没写说明。"}</p>
              )}
            </article>

            <h4 className="evc-detail__title">这个 Split 里的 Examples</h4>
            {members.length === 0 ? (
              <p className="evc-muted">还没有 Example 属于这个 Split。</p>
            ) : (
              <div className="evs-detail__cards">
                {members.map((item) => (
                  <ExampleCard
                    key={item.id}
                    example={item}
                    metrics={metrics}
                    capabilities={capabilities}
                    splits={splits}
                    compact
                    onChanged={() => onChanged()}
                  />
                ))}
              </div>
            )}
          </>
        ) : (
          <p className="evc-muted">左边选一个 Split。</p>
        )}
      </section>
    </div>
  );
}
