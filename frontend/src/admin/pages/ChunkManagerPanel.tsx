import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api } from "../../api";
import type { RagChunk, RagChunkVersion, RagJobDetail, RagOverview } from "../../types";
import VersionHistoryCard from "../components/VersionHistoryCard";

/** 历史只留最近 5 个上线过的版本 */
const HISTORY_LIMIT = 5;

type ChunkForm = {
  chunk_method: "hierarchical" | "fixed";
  hierarchy_max_chars: number;
  hierarchy_min_chars: number;
  hierarchy_heading_level: number;
  fixed_chunk_size: number;
  fixed_overlap: number;
  other_rules: string;
};

type DocPayload = {
  doc: {
    id: number;
    title: string;
    doc_no: string;
    version: string;
    status?: string;
    content: string;
  };
  chunks: RagChunk[];
  fresh: boolean;
};

function toForm(source: object): ChunkForm {
  const src = source as Record<string, unknown>;
  return {
    chunk_method: String(src.chunk_method ?? "hierarchical") === "fixed" ? "fixed" : "hierarchical",
    hierarchy_max_chars: Number(src.hierarchy_max_chars ?? 1200),
    hierarchy_min_chars: Number(src.hierarchy_min_chars ?? 200),
    hierarchy_heading_level: Number(src.hierarchy_heading_level ?? 3),
    fixed_chunk_size: Number(src.fixed_chunk_size ?? 800),
    fixed_overlap: Number(src.fixed_overlap ?? 80),
    other_rules: String(src.other_rules ?? ""),
  };
}

/** 历史卡片用：标题一句、参数细节一句 */
function chunkHistorySummary(form: ChunkForm): { title: string; detail: string } {
  if (form.chunk_method === "fixed") {
    return {
      title: "按固定长度切分",
      detail: `每段 ${form.fixed_chunk_size} 字 · 两端重复 ${form.fixed_overlap} 字`,
    };
  }
  return {
    title: "按层级切分",
    detail: `最大 ${form.hierarchy_max_chars} 字 / 最小 ${form.hierarchy_min_chars} 字 · 切到 ${form.hierarchy_heading_level} 级标题`,
  };
}

const fmtAt = (iso: string | null) => {
  if (!iso) return "—";
  const at = new Date(/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(at.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
};

function kindLabel(kind: string): string {
  if (kind === "table") return "表格";
  if (kind === "image") return "图片";
  if (kind === "mixed") return "混合";
  return "文本";
}

type NumericField =
  | "hierarchy_max_chars"
  | "hierarchy_min_chars"
  | "hierarchy_heading_level"
  | "fixed_chunk_size"
  | "fixed_overlap";

/** 数字字段的取值范围和中文名：报错时说人话，不甩字段名 */
const FIELD_RULES: Array<{ key: NumericField; label: string; min: number; max: number }> = [
  { key: "hierarchy_max_chars", label: "最大片段长度", min: 200, max: 4000 },
  { key: "hierarchy_min_chars", label: "最小片段长度", min: 0, max: 1000 },
  { key: "hierarchy_heading_level", label: "切到几级标题", min: 1, max: 6 },
  { key: "fixed_chunk_size", label: "每段长度", min: 100, max: 4000 },
  { key: "fixed_overlap", label: "两端重复长度", min: 0, max: 2000 },
];

/** 只校验当前切法用得到的字段，藏着的那套参数不挡提交 */
function formProblem(form: ChunkForm): string {
  const keys: NumericField[] =
    form.chunk_method === "hierarchical"
      ? ["hierarchy_max_chars", "hierarchy_min_chars", "hierarchy_heading_level"]
      : ["fixed_chunk_size", "fixed_overlap"];
  for (const key of keys) {
    const rule = FIELD_RULES.find((item) => item.key === key);
    const value = Number(form[key]);
    if (!rule || !Number.isFinite(value) || value < rule.min || value > rule.max) {
      return rule ? `${rule.label}要填 ${rule.min}–${rule.max} 之间的整数` : "切片参数不合法";
    }
  }
  if (form.chunk_method === "hierarchical" && form.hierarchy_min_chars > form.hierarchy_max_chars) {
    return "最小片段长度不能大于最大片段长度";
  }
  if (form.chunk_method === "fixed" && form.fixed_overlap >= form.fixed_chunk_size) {
    return "两端重复长度要小于每段长度";
  }
  return "";
}

/** 提交只带当前切法的参数，另一套留在库里不动 */
function formPayload(form: ChunkForm): Partial<ChunkForm> {
  if (form.chunk_method === "hierarchical") {
    return {
      chunk_method: "hierarchical",
      hierarchy_max_chars: form.hierarchy_max_chars,
      hierarchy_min_chars: form.hierarchy_min_chars,
      hierarchy_heading_level: form.hierarchy_heading_level,
      other_rules: form.other_rules,
    };
  }
  return {
    chunk_method: "fixed",
    fixed_chunk_size: form.fixed_chunk_size,
    fixed_overlap: form.fixed_overlap,
    other_rules: form.other_rules,
  };
}

export function ChunkManagerPanel({
  overview,
  onOverviewChange,
}: {
  overview: RagOverview;
  onOverviewChange: () => Promise<void>;
}) {
  const [docId, setDocId] = useState<number | null>(overview.docs[0]?.id ?? null);
  const [form, setForm] = useState<ChunkForm>(() => toForm(overview.settings));
  const [docData, setDocData] = useState<DocPayload | null>(null);
  const [jobId, setJobId] = useState<number | null>(null);
  const [jobDetail, setJobDetail] = useState<RagJobDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const timer = useRef<number | null>(null);

  const [versions, setVersions] = useState<RagChunkVersion[]>([]);
  const [draftId, setDraftId] = useState<number | null>(null);
  const [onlineId, setOnlineId] = useState<number | null>(null);
  const [loadingHistoryId, setLoadingHistoryId] = useState<number | null>(null);
  const [historyNotice, setHistoryNotice] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [savedFlash, setSavedFlash] = useState(false);
  const flashTimer = useRef<number | null>(null);

  /** 保存成功不弹提示，按钮上闪一下 */
  const flashSaved = () => {
    setSavedFlash(true);
    if (flashTimer.current) window.clearTimeout(flashTimer.current);
    flashTimer.current = window.setTimeout(() => setSavedFlash(false), 2000);
  };

  useEffect(
    () => () => {
      if (flashTimer.current) window.clearTimeout(flashTimer.current);
    },
    [],
  );

  const loadVersions = useCallback(async () => {
    try {
      const data = await api.getChunkVersions();
      setVersions(data.versions);
      setDraftId(data.draft_id);
      setOnlineId(data.online_id);
    } catch {
      /* 版本读不到不挡试跑 */
    }
  }, []);

  useEffect(() => {
    void loadVersions();
  }, [loadVersions]);

  /* 编辑区跟着版本走：有草稿显示草稿，没草稿显示线上；只在草稿切换时重置 */
  const appliedRef = useRef<number | null | undefined>(undefined);
  const draftVersion = versions.find((item) => item.id === draftId) ?? null;
  const onlineVersion = versions.find((item) => item.id === onlineId) ?? null;

  const onlineForm = toForm({ ...overview.settings, ...(onlineVersion?.params ?? {}) });
  const draftForm = draftVersion ? toForm({ ...overview.settings, ...draftVersion.params }) : null;

  useEffect(() => {
    if (appliedRef.current === draftId) return;
    appliedRef.current = draftId;
    setForm(toForm({ ...overview.settings, ...(draftVersion?.params ?? {}) }));
  }, [draftId, draftVersion, overview.settings]);

  const baseline = draftForm ?? onlineForm;
  const dirty =
    form.chunk_method !== baseline.chunk_method ||
    form.hierarchy_max_chars !== baseline.hierarchy_max_chars ||
    form.hierarchy_min_chars !== baseline.hierarchy_min_chars ||
    form.hierarchy_heading_level !== baseline.hierarchy_heading_level ||
    form.fixed_chunk_size !== baseline.fixed_chunk_size ||
    form.fixed_overlap !== baseline.fixed_overlap ||
    form.other_rules !== baseline.other_rules;

  const historyVersions = versions
    .filter((item) => item.status === "archived")
    .sort(
      (a, b) =>
        (b.published_at ?? b.updated_at ?? "").localeCompare(
          a.published_at ?? a.updated_at ?? "",
        ) || b.id - a.id,
    )
    .slice(0, HISTORY_LIMIT);

  const loadDoc = useCallback(async (target: number) => {
    try {
      const data = await api.getRagDocChunks(target);
      setDocData(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取制度切片失败");
    }
  }, []);

  useEffect(() => {
    if (docId) void loadDoc(docId);
  }, [docId, loadDoc]);

  /* 打开页面或换制度时，接上这道制度最近一次试运行的结果 */
  useEffect(() => {
    if (!docId) return;
    let alive = true;
    void (async () => {
      try {
        const data = await api.getLatestRagPreview(docId);
        if (!alive || !data.job) return;
        setJobDetail({ job: data.job, chunks: data.chunks, docs: data.docs, doc: data.doc });
        if (data.job.status === "queued" || data.job.status === "running") {
          setBusy(true);
          setJobId(data.job.id);
        }
      } catch {
        /* 没有历史试运行不影响页面 */
      }
    })();
    return () => {
      alive = false;
    };
  }, [docId]);

  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    const tick = async () => {
      try {
        const detail = await api.getRagJob(jobId);
        if (stopped) return;
        setJobDetail(detail);
        if (detail.job.status === "succeeded" || detail.job.status === "failed") {
          setBusy(false);
          setNotice("");
          await onOverviewChange();
          if (docId) await loadDoc(docId);
          return;
        }
        timer.current = window.setTimeout(tick, 400);
      } catch (err) {
        if (!stopped) {
          setBusy(false);
          setNotice("");
          setError(err instanceof Error ? err.message : "读取任务状态失败");
        }
      }
    };
    void tick();
    return () => {
      stopped = true;
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [jobId, docId, loadDoc, onOverviewChange]);

  /** 清空输入框时不写 0，避免一点提交就报“必须在 100 到 4000 之间” */
  const setNumber = (key: NumericField, raw: string) => {
    if (raw.trim() === "") return;
    const value = Number(raw);
    if (!Number.isFinite(value)) return;
    setForm((current) => ({ ...current, [key]: value }));
  };

  const saveDraft = async () => {
    const problem = formProblem(form);
    if (problem) {
      setNotice("");
      setError(problem);
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api.saveChunkDraft(formPayload(form));
      await loadVersions();
      flashSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "存草稿失败");
    } finally {
      setSaving(false);
    }
  };

  /** 历史版本不能直接生效，先落成草稿再走发布 */
  const loadAsDraft = async (item: RagChunkVersion) => {
    if (
      (draftVersion || dirty) &&
      !window.confirm("用这一版覆盖当前草稿？线上版本不受影响。")
    ) {
      return;
    }
    setLoadingHistoryId(item.id);
    setHistoryNotice("");
    setHistoryError("");
    try {
      const next = toForm({ ...overview.settings, ...item.params });
      await api.saveChunkDraft(formPayload(next));
      await loadVersions();
      setForm(next);
      flashSaved();
      setHistoryNotice(
        `已把 ${fmtAt(item.published_at ?? item.updated_at)} 的切片参数存成草稿，发布后才会生效。`,
      );
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "存草稿失败");
    } finally {
      setLoadingHistoryId(null);
    }
  };

  const runPreview = async () => {
    if (!docId) {
      setError("先选择一份已发布制度");
      return;
    }
    const problem = formProblem(form);
    if (problem) {
      setNotice("");
      setError(problem);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const { job } = await api.previewRagChunks(docId, formPayload(form));
      setJobId(job.id);
      setJobDetail(null);
    } catch (err) {
      setBusy(false);
      setNotice("");
      setError(err instanceof Error ? err.message : "试跑失败");
    }
  };

  const selectedDoc = useMemo(
    () => overview.docs.find((doc) => doc.id === docId) ?? null,
    [overview.docs, docId],
  );

  const visibleChunks: RagChunk[] = jobDetail?.chunks?.length
    ? jobDetail.chunks
    : docData?.chunks ?? [];
  const chunkStats = useMemo(() => {
    if (!visibleChunks.length) return { count: 0, avg: 0, min: 0, max: 0 };
    const lengths = visibleChunks.map((chunk) => chunk.char_len);
    return {
      count: visibleChunks.length,
      avg: Math.round(lengths.reduce((sum, value) => sum + value, 0) / lengths.length),
      min: Math.min(...lengths),
      max: Math.max(...lengths),
    };
  }, [visibleChunks]);

  const job = jobDetail?.job ?? null;

  return (
    <div className="dev-work">
      <aside className="dev-rail">
        <section className="adm-card dev-params">
          <h2 className="dev-section-title">切片参数</h2>

          <div className="dev-param-block dev-param-block--live">
            <div className="dev-param-block__head">
              <span className="dev-param-block__tag">线上运行</span>
              <em>
                {fmtAt(onlineVersion?.published_at ?? overview.meta?.chunk_updated_at ?? null)}
                {onlineVersion?.created_by ? ` · ${onlineVersion.created_by}` : ""}
              </em>
            </div>
            <div className="dev-read-grid">
              <div className="dev-read-field">
                <span>切片方式</span>
                <b>
                  {onlineForm.chunk_method === "hierarchical" ? "按层级切分" : "按固定长度切分"}
                </b>
              </div>
              {onlineForm.chunk_method === "hierarchical" ? (
                <>
                  <div className="dev-read-field">
                    <span>切到几级标题</span>
                    <b>{onlineForm.hierarchy_heading_level} 级标题</b>
                  </div>
                  <div className="dev-read-field">
                    <span>最大片段长度</span>
                    <b>{onlineForm.hierarchy_max_chars} 字</b>
                  </div>
                  <div className="dev-read-field">
                    <span>最小片段长度</span>
                    <b>{onlineForm.hierarchy_min_chars} 字</b>
                  </div>
                </>
              ) : (
                <>
                  <div className="dev-read-field">
                    <span>每段长度</span>
                    <b>{onlineForm.fixed_chunk_size} 字</b>
                  </div>
                  <div className="dev-read-field">
                    <span>两端重复长度</span>
                    <b>{onlineForm.fixed_overlap} 字</b>
                  </div>
                </>
              )}
            </div>
            {onlineForm.other_rules ? (
              <p className="dev-read-note">其他规则：{onlineForm.other_rules}</p>
            ) : null}
          </div>

          <div className="dev-param-block">
            <div className="dev-param-block__head">
              <span className="dev-param-block__tag">草稿</span>
              <em className={dirty ? "is-dirty" : ""}>
                {dirty ? "有改动未保存" : draftVersion ? "待发布" : "与线上一致"}
                {draftVersion ? ` · ${fmtAt(draftVersion.updated_at)}` : ""}
              </em>
            </div>

            <div className="dev-param-stack">
              <div className="dev-field dev-field--block">
                <span>切片方式</span>
                <div className="dev-segment">
                  <button
                    type="button"
                    className={form.chunk_method === "hierarchical" ? "is-active" : ""}
                    onClick={() =>
                      setForm((current) => ({ ...current, chunk_method: "hierarchical" }))
                    }
                  >
                    按层级切分
                  </button>
                  <button
                    type="button"
                    className={form.chunk_method === "fixed" ? "is-active" : ""}
                    onClick={() => setForm((current) => ({ ...current, chunk_method: "fixed" }))}
                  >
                    按固定长度切分
                  </button>
                </div>
              </div>

              {form.chunk_method === "hierarchical" ? (
                <div className="dev-form-grid">
                  <label className="dev-field">
                    <span>最大片段长度</span>
                    <input
                      className="adm-input"
                      type="number"
                      min={200}
                      max={4000}
                      value={form.hierarchy_max_chars}
                      onChange={(event) => setNumber("hierarchy_max_chars", event.target.value)}
                    />
                  </label>
                  <label className="dev-field">
                    <span>最小片段长度</span>
                    <input
                      className="adm-input"
                      type="number"
                      min={0}
                      max={1000}
                      value={form.hierarchy_min_chars}
                      onChange={(event) => setNumber("hierarchy_min_chars", event.target.value)}
                    />
                  </label>
                  <label className="dev-field dev-field--block">
                    <span>切到几级标题</span>
                    <select
                      className="adm-select"
                      value={form.hierarchy_heading_level}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          hierarchy_heading_level: Number(event.target.value),
                        }))
                      }
                    >
                      {[1, 2, 3, 4, 5, 6].map((level) => (
                        <option key={level} value={level}>
                          {level} 级标题
                        </option>
                      ))}
                    </select>
                    <small>超过最大长度的章节，再按段落拆，不会切碎表格和图片。</small>
                  </label>
                </div>
              ) : (
                <div className="dev-form-grid">
                  <label className="dev-field">
                    <span>每段长度</span>
                    <input
                      className="adm-input"
                      type="number"
                      min={100}
                      max={4000}
                      value={form.fixed_chunk_size}
                      onChange={(event) => setNumber("fixed_chunk_size", event.target.value)}
                    />
                  </label>
                  <label className="dev-field">
                    <span>两端重复长度</span>
                    <input
                      className="adm-input"
                      type="number"
                      min={0}
                      max={2000}
                      value={form.fixed_overlap}
                      onChange={(event) => setNumber("fixed_overlap", event.target.value)}
                    />
                  </label>
                </div>
              )}

              <label className="dev-field dev-field--block">
                <span>其他切片规则</span>
                <textarea
                  className="adm-textarea"
                  rows={3}
                  value={form.other_rules}
                  placeholder="例如：完整保留表格，不将表格切碎；图片也完整保留。"
                  onChange={(event) =>
                    setForm((current) => ({ ...current, other_rules: event.target.value }))
                  }
                />
                <small>直接写人话，系统会把它落成表格/图片保护开关。</small>
              </label>
            </div>
          </div>

          <div className="dev-params__ops">
            <button
              type="button"
              className={`adm-btn adm-btn--block dev-params__save${
                savedFlash ? " is-saved" : ""
              }`}
              disabled={saving}
              onClick={() => void saveDraft()}
            >
              {saving ? "保存中…" : savedFlash ? "已保存草稿" : "保存草稿"}
            </button>
          </div>

          {notice ? <p className="dev-notice">{notice}</p> : null}
          {error ? <p className="dev-error">{error}</p> : null}
        </section>

        <VersionHistoryCard
          limit={HISTORY_LIMIT}
          subtitle="只保留上线过的切片方案，按最近上线时间排序。不能直接切回线上，先存为草稿，发布后才会生效。"
          empty="还没有上线记录。发布新版本后，上一版会留在这里。"
          notice={historyNotice}
          error={historyError}
          items={historyVersions.map((item, index) => {
            const summary = chunkHistorySummary(
              toForm({ ...overview.settings, ...item.params }),
            );
            return {
              key: item.id,
              time: fmtAt(item.published_at ?? item.updated_at),
              badge: index === 0 ? "上一版" : undefined,
              summary: (
                <>
                  <b>{summary.title}</b>
                  <span>{summary.detail}</span>
                </>
              ),
              who: item.created_by || "—",
              actionLoading: loadingHistoryId === item.id,
              actionDisabled: loadingHistoryId !== null,
              actionTitle: "把这一版切片参数存成草稿，发布后才会生效",
              onAction: () => void loadAsDraft(item),
            };
          })}
        />
      </aside>

      <div className="dev-panel">
        <section className="adm-card dev-try">
          <div className="dev-try__head">
            <h2 className="dev-section-title">试运行</h2>
            <span className={`dev-try__state${job?.status === "failed" ? " is-error" : ""}`}>
              {busy
                ? job
                  ? `${job.stage} · ${job.progress}%`
                  : "正在提交…"
                : job
                  ? job.status === "failed"
                    ? "上次试运行失败"
                    : `最近一次 · ${fmtAt(job.finished_at ?? job.created_at)}`
                  : "当前线上索引"}
            </span>
          </div>

          <div className="dev-try__row">
            <div className="dev-try__pick">
              <select
                className="adm-select dev-try__doc"
                value={docId ?? ""}
                onChange={(event) => {
                  const next = Number(event.target.value) || null;
                  setDocId(next);
                  setJobDetail(null);
                }}
              >
                {overview.docs.map((doc) => (
                  <option key={doc.id} value={doc.id}>
                    {doc.title}（{doc.version}）
                  </option>
                ))}
              </select>
              {selectedDoc && !selectedDoc.fresh ? (
                <span className="dev-try__warn">这份制度索引缺失</span>
              ) : null}
            </div>
            <button
              type="button"
              className="adm-btn adm-btn--primary dev-try__run"
              disabled={busy}
              onClick={() => void runPreview()}
            >
              用草稿试运行
            </button>
          </div>

          {job?.status === "failed" ? (
            <p className="dev-error">失败原因：{job.error}</p>
          ) : null}
        </section>

        {jobDetail && !jobDetail.chunks.length && jobDetail.docs.length ? (
          <section className="adm-card dev-doclist">
            <h3 className="dev-section-title">本次重建的制度</h3>
            <ul>
              {jobDetail.docs.map((doc) => (
                <li key={doc.id}>
                  <button type="button" className="link-button" onClick={() => setDocId(doc.id)}>
                    {doc.title}
                  </button>
                  <span>{doc.version}</span>
                  <em>{doc.chunk_count} 段</em>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {visibleChunks.length ? (
          <section className="adm-card dev-chunk-panel">
            <div className="dev-chunk-panel__head">
              <h3 className="dev-section-title">切片明细</h3>
              <span className="dev-chunk-panel__count">
                共 <b>{chunkStats.count}</b> 段 · 平均 <b>{chunkStats.avg}</b> 字 · 区间{" "}
                <b>{chunkStats.min}</b>–<b>{chunkStats.max}</b> 字
              </span>
            </div>
            <div className="dev-chunk-list">
              {visibleChunks.map((chunk) => (
                <article key={`${chunk.chunk_no}-${chunk.char_len}`} className="dev-chunk">
                  <div className="dev-chunk__head">
                    <span className="dev-chunk__no">#{chunk.chunk_no}</span>
                    <strong>{chunk.section_path}</strong>
                    <span className={`dev-kind dev-kind--${chunk.kind}`}>{kindLabel(chunk.kind)}</span>
                    <span className="dev-chunk__len">{chunk.char_len} 字</span>
                  </div>
                  <p className="dev-chunk__text">{chunk.text}</p>
                </article>
              ))}
            </div>
          </section>
        ) : (
          <div className="adm-card dev-empty">还没有切片结果。选一份制度，点「用草稿试运行」。</div>
        )}
      </div>
    </div>
  );
}
