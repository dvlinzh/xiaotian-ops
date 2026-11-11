// 评测体系 · 分组（Split）管理：数据集内部的命名子集。
// 一条用例可同时属于多个分组，如既属于「退款」也属于「不承诺不编造」。
// 版式与用例页一致：左列表 + 右详情。
import { useCallback, useEffect, useState } from "react";
import { api, loadUser } from "../../api";
import type { EvalCapability, EvalEvaluator, EvalExample, EvalSplit } from "../../types";
import ExampleCard from "./ExampleCard";
import "./evalset.css";

type Props = {
  splits: EvalSplit[];
  examples: EvalExample[];
  capabilities: EvalCapability[];
  onChanged: () => void;
};

export default function EvalSplits({
  splits,
  examples,
  capabilities,
  onChanged,
}: Props) {
  const [selectedId, setSelectedId] = useState("");
  const [creating, setCreating] = useState(false);
  /** 展开「加入用例」的候选清单 */
  const [adding, setAdding] = useState(false);
  /** 候选清单里勾选的用例 id */
  const [picked, setPicked] = useState<string[]>([]);
  const [draft, setDraft] = useState({ name: "", description: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editDraft, setEditDraft] = useState({ name: "", description: "" });
  // 评估器挂载：按评估器列出勾选，读写 eval_evaluator_bindings。
  const canWrite = loadUser()?.role === "supervisor";
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);
  const [evLoad, setEvLoad] = useState({ loading: true, error: "" });
  const [mountBusy, setMountBusy] = useState("");

  useEffect(() => {
    if (splits.length === 0) {
      setSelectedId("");
      return;
    }
    if (!splits.some((item) => item.id === selectedId)) setSelectedId(splits[0].id);
  }, [splits, selectedId]);

  const selected = splits.find((item) => item.id === selectedId);
  const members = selected ? examples.filter((item) => item.split_ids.includes(selected.id)) : [];
  /** 候选：不属于本组的用例 */
  const candidates = selected ? examples.filter((item) => !item.split_ids.includes(selected.id)) : [];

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

  /** 把勾选的用例加进本组：split_ids 合并本组 id。 */
  const join = useCallback(async () => {
    if (!selected || picked.length === 0) return;
    setBusy(true);
    setError("");
    try {
      for (const id of picked) {
        const target = examples.find((item) => item.id === id);
        if (!target) continue;
        await api.updateEvalExample(id, {
          split_ids: [...target.split_ids, selected.id],
        });
      }
      setPicked([]);
      setAdding(false);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "加入失败，请重试");
    } finally {
      setBusy(false);
    }
  }, [selected, picked, examples, onChanged]);

  /** 把一条用例移出本组。 */
  const detach = useCallback(
    async (item: EvalExample) => {
      if (!selected) return;
      setBusy(true);
      setError("");
      try {
        await api.updateEvalExample(item.id, {
          split_ids: item.split_ids.filter((id) => id !== selected.id),
        });
        onChanged();
      } catch (err) {
        setError(err instanceof Error ? err.message : "移出失败，请重试");
      } finally {
        setBusy(false);
      }
    },
    [selected, onChanged],
  );

  /** 评估器清单：勾选状态 = 是否挂到当前分组。 */
  const loadEvaluators = useCallback(async () => {
    setEvLoad({ loading: true, error: "" });
    try {
      const resp = await api.getEvalEvaluators();
      setEvaluators(resp.evaluators ?? []);
      setEvLoad({ loading: false, error: "" });
    } catch (err) {
      setEvaluators([]);
      setEvLoad({ loading: false, error: err instanceof Error ? err.message : "读取评估器失败" });
    }
  }, []);

  useEffect(() => {
    void loadEvaluators();
  }, [loadEvaluators]);

  /** 勾上 = 挂到本组（attach 传全量 split_ids），取消 = 单个摘除。 */
  const toggleMount = useCallback(
    async (item: EvalEvaluator) => {
      if (!selected) return;
      const bound = (item.bindings ?? []).some((binding) => binding.split_id === selected.id);
      setMountBusy(item.id);
      setError("");
      try {
        if (bound) {
          await api.detachEvaluator(item.id, selected.id);
        } else {
          await api.attachEvaluator(item.id, [
            ...(item.bindings ?? []).map((binding) => binding.split_id),
            selected.id,
          ]);
        }
        const resp = await api.getEvalEvaluators();
        setEvaluators(resp.evaluators ?? []);
      } catch (err) {
        setError(err instanceof Error ? err.message : "挂载失败，请重试");
      } finally {
        setMountBusy("");
      }
    },
    [selected],
  );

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
                  className={`evs-rail__item evs-rail__item--split${isActive ? " is-active" : ""}`}
                  onClick={() => { setSelectedId(split.id); setEditing(false); }}
                  aria-current={isActive}
                >
                  <span className="evs-rail__id evs-rail__id--name">{split.name}</span>
                  <span className="evs-rail__meta">{split.example_count} 条</span>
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

            <div className="evs-detail__head">
              <h4 className="evc-detail__title">评估器挂载</h4>
              <span className="evc-spacer" />
              {evLoad.loading ? (
                <span className="evc-muted">读取中…</span>
              ) : (
                <span className="evc-muted">
                  {evaluators.filter((item) =>
                    (item.bindings ?? []).some((binding) => binding.split_id === selected.id),
                  ).length}{" "}
                  / {evaluators.length}
                </span>
              )}
              {canWrite ? null : <span className="evc-muted">仅主管可修改</span>}
            </div>

            {evLoad.error ? <p className="evc-error">{evLoad.error}</p> : null}
            {!evLoad.loading && !evLoad.error && evaluators.length === 0 ? (
              <p className="evc-muted">还没有评估器。</p>
            ) : null}
            {evaluators.length > 0 ? (
              <div className="evc-split">
                <ul className="evc-list">
                  {evaluators.map((item) => {
                    const bound = (item.bindings ?? []).some(
                      (binding) => binding.split_id === selected.id,
                    );
                    return (
                      <li className="evc-item" key={item.id}>
                        <label className="evc-item__row">
                          <input
                            type="checkbox"
                            checked={bound}
                            disabled={!canWrite || mountBusy === item.id}
                            onChange={() => void toggleMount(item)}
                          />
                          <span className="evc-item__text">{item.name}</span>
                          <span className="evc-chip">
                            {item.type === "llm_judge" ? "LLM 裁判" : "规则"}
                          </span>
                          <span className="evc-mono">{item.feedback_key}</span>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ) : null}

            <div className="evs-detail__head">
              <h4 className="evc-detail__title">这个 Split 里的 Examples</h4>
              <span className="evc-spacer" />
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--ghost"
                onClick={() => {
                  setAdding((prev) => !prev);
                  setPicked([]);
                  setError("");
                }}
              >
                ＋ 加入用例
              </button>
            </div>

            {adding ? (
              <div className="evc-split evc-split--new">
                <div className="evc-split__row">
                  <span className="evc-muted">
                    {picked.length > 0 ? `已选 ${picked.length} 条` : "勾选要加入本组的用例"}
                  </span>
                  <span className="evc-spacer" />
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void join()}
                    disabled={busy || picked.length === 0}
                  >
                    加入
                  </button>
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--ghost"
                    onClick={() => {
                      setAdding(false);
                      setPicked([]);
                    }}
                  >
                    取消
                  </button>
                </div>
                {candidates.length === 0 ? (
                  <p className="evc-muted">没有别的用例可加了。</p>
                ) : (
                  <ul className="evc-list">
                    {candidates.map((item) => (
                      <li className="evc-item" key={item.id}>
                        <label className="evc-item__row">
                          <input
                            type="checkbox"
                            checked={picked.includes(item.id)}
                            onChange={(event) =>
                              setPicked((prev) =>
                                event.target.checked
                                  ? [...prev, item.id]
                                  : prev.filter((id) => id !== item.id),
                              )
                            }
                          />
                          <span className="evc-mono">{item.id}</span>
                          <span className="evc-item__text">{item.name}</span>
                        </label>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}

            {members.length === 0 ? (
              <p className="evc-muted">还没有 Example 属于这个 Split。</p>
            ) : (
              <div className="evs-detail__cards">
                {members.map((item) => (
                  <ExampleCard
                    key={item.id}
                    example={item}
                    capabilities={capabilities}
                    splits={splits}
                    compact
                    onChanged={() => onChanged()}
                    onDeleted={() => onChanged()}
                    extraActions={
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--ghost"
                        onClick={(event) => {
                          event.stopPropagation();
                          void detach(item);
                        }}
                        disabled={busy}
                      >
                        移出本组
                      </button>
                    }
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
