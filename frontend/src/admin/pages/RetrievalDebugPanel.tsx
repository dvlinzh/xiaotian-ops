import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../../api";
import type { RagOverview, RagRetrievalVersion, RagSearchResponse } from "../../types";
import FieldTip from "../components/FieldTip";
import VersionHistoryCard from "../components/VersionHistoryCard";

const EXAMPLES = [
  "深圳欢乐谷夜场票能退吗",
  "退款多久到账",
  "演出票开演前能退吗",
  "小朋友身高不到一米二要买票吗",
];

/** 历史只留最近 5 个上线过的版本 */
const HISTORY_LIMIT = 5;

type Params = {
  keyword_top_n: number;
  semantic_top_n: number;
  final_top_k: number;
  semantic_engine: "llm" | "local";
};

/** 后端返回的参数是宽松对象，收窄成面板用的四项 */
function toParams(src: Record<string, unknown> | Params): Params {
  const engine = String(src.semantic_engine ?? "llm");
  return {
    keyword_top_n: Number(src.keyword_top_n ?? 0),
    semantic_top_n: Number(src.semantic_top_n ?? 0),
    final_top_k: Number(src.final_top_k ?? 0),
    semantic_engine: engine === "local" ? "local" : "llm",
  };
}

const fmtAt = (iso: string | null) => {
  if (!iso) return "—";
  const at = new Date(/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(at.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
};

export function RetrievalDebugPanel({
  overview,
  onSaved,
}: {
  overview: RagOverview;
  onSaved: () => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const [params, setParams] = useState<Params>(() => toParams(overview.settings));
  const [result, setResult] = useState<RagSearchResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [queryInvalid, setQueryInvalid] = useState("");

  const [versions, setVersions] = useState<RagRetrievalVersion[]>([]);
  const [draftId, setDraftId] = useState<number | null>(null);
  const [onlineId, setOnlineId] = useState<number | null>(null);
  const [loadingHistoryId, setLoadingHistoryId] = useState<number | null>(null);
  const [historyNotice, setHistoryNotice] = useState("");
  const [historyError, setHistoryError] = useState("");

  const loadVersions = useCallback(async () => {
    try {
      const data = await api.getRetrievalVersions();
      setVersions(data.versions);
      setDraftId(data.draft_id);
      setOnlineId(data.online_id);
    } catch {
      /* 版本列表读不到不挡检索测试 */
    }
  }, []);

  useEffect(() => {
    void loadVersions();
  }, [loadVersions]);

  /* 编辑区跟着版本走：有草稿显示草稿，没草稿显示线上；
     只在草稿切换时重置，不打断正在敲的值 */
  const appliedRef = useRef<number | null | undefined>(undefined);
  const draftParams = versions.find((item) => item.id === draftId)?.params ?? null;

  useEffect(() => {
    if (appliedRef.current === draftId) return;
    appliedRef.current = draftId;
    setParams(toParams(draftParams ?? overview.settings));
  }, [draftId, draftParams, overview.settings]);

  const updateNumber = (key: keyof Params, value: string) => {
    const number = Number(value);
    setParams((current) => ({ ...current, [key]: Number.isFinite(number) ? number : 0 }));
  };

  const run = async (text?: string) => {
    const question = (text ?? query).trim();
    if (!question) {
      setQueryInvalid("请先输入一条顾客问题");
      return;
    }
    setQueryInvalid("");
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const data = await api.searchRag({
        query: question,
        keyword_top_n: params.keyword_top_n,
        semantic_top_n: params.semantic_top_n,
        final_top_k: params.final_top_k,
        semantic_engine: params.semantic_engine,
      });
      setResult(data);
      if (!text) setQuery(question);
    } catch (err) {
      setError(err instanceof Error ? err.message : "检索失败");
    } finally {
      setBusy(false);
    }
  };

  const saveDraft = async () => {
    setSaving(true);
    setError("");
    setNotice("");
    setHistoryNotice("");
    try {
      await api.saveRetrievalDraft({
        keyword_top_n: params.keyword_top_n,
        semantic_top_n: params.semantic_top_n,
        final_top_k: params.final_top_k,
        semantic_engine: params.semantic_engine,
      });
      await loadVersions();
      setNotice("已存成草稿。草稿只有一个，再存会覆盖；发布后才影响线上。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "存草稿失败");
    } finally {
      setSaving(false);
    }
  };

  const onlineVersion = versions.find((item) => item.id === onlineId) ?? null;
  const draftVersion = versions.find((item) => item.id === draftId) ?? null;
  /** 只展示上线过的版本（archived），按最近上线时间倒序 */
  const historyVersions = versions
    .filter((item) => item.status === "archived")
    .sort(
      (a, b) =>
        (b.published_at ?? b.updated_at ?? "").localeCompare(
          a.published_at ?? a.updated_at ?? "",
        ) || b.id - a.id,
    )
    .slice(0, HISTORY_LIMIT);

  /** 历史版本不能直接生效，先落成草稿，再走发布 */
  const loadAsDraft = async (item: RagRetrievalVersion) => {
    setLoadingHistoryId(item.id);
    setHistoryNotice("");
    setHistoryError("");
    try {
      const next = toParams(item.params);
      await api.saveRetrievalDraft({
        keyword_top_n: next.keyword_top_n,
        semantic_top_n: next.semantic_top_n,
        final_top_k: next.final_top_k,
        semantic_engine: next.semantic_engine,
      });
      await loadVersions();
      setParams(next);
      setNotice("");
      setHistoryNotice(
        `已把 ${fmtAt(item.published_at ?? item.updated_at)} 的参数存成草稿，发布后才会生效。`,
      );
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "存草稿失败");
    } finally {
      setLoadingHistoryId(null);
    }
  };

  const baseline = toParams(draftParams ?? overview.settings);
  const dirty =
    params.keyword_top_n !== baseline.keyword_top_n ||
    params.semantic_top_n !== baseline.semantic_top_n ||
    params.final_top_k !== baseline.final_top_k ||
    params.semantic_engine !== baseline.semantic_engine;

  return (
    <div className="dev-work">
      <aside className="dev-rail">
        <section className="adm-card dev-params">
          <h2 className="dev-section-title">检索参数</h2>

          <div className="dev-param-block dev-param-block--live">
            <div className="dev-param-block__head">
              <span className="dev-param-block__tag">线上运行</span>
              <em>
                {fmtAt(onlineVersion?.published_at ?? overview.meta?.retrieval_updated_at ?? null)}
                {onlineVersion?.created_by ? ` · ${onlineVersion.created_by}` : ""}
              </em>
            </div>
            <div className="dev-read">
              <span>{overview.settings.keyword_top_n}</span>
              <span>{overview.settings.semantic_top_n}</span>
              <span>{overview.settings.final_top_k}</span>
            </div>
            <p className="dev-param-block__caption">
              关键词 / 语义 / Top K ·{" "}
              {overview.settings.semantic_engine === "local" ? "本地向量" : "大模型改写"}
            </p>
          </div>

          <div className="dev-param-block">
            <div className="dev-param-block__head">
              <span className="dev-param-block__tag">草稿</span>
              <em className={dirty ? "is-dirty" : ""}>
                {dirty ? "有改动未保存" : draftVersion ? "待发布" : "与线上一致"}
              </em>
            </div>

            <div className="dev-param-stack">
            <div className="dev-param-nums">
              <label className="dev-field">
                <span className="dev-field__label">
                  关键词候选
                  <i className="dev-q" data-tip="BM25 通道召回的切片数上限。">
                    ?
                  </i>
                </span>
                <input
                  className="adm-input"
                  type="number"
                  min={1}
                  max={100}
                  value={params.keyword_top_n}
                  onChange={(event) => updateNumber("keyword_top_n", event.target.value)}
                />
              </label>
              <label className="dev-field">
                <span className="dev-field__label">
                  语义候选
                  <i className="dev-q" data-tip="语义通道召回的切片数上限。">
                    ?
                  </i>
                </span>
                <input
                  className="adm-input"
                  type="number"
                  min={1}
                  max={100}
                  value={params.semantic_top_n}
                  onChange={(event) => updateNumber("semantic_top_n", event.target.value)}
                />
              </label>
              <label className="dev-field">
                <span className="dev-field__label">
                  Top K
                  <i className="dev-q" data-tip="融合重排后交给 Agent 的切片数。">
                    ?
                  </i>
                </span>
                <input
                  className="adm-input"
                  type="number"
                  min={1}
                  max={20}
                  value={params.final_top_k}
                  onChange={(event) => updateNumber("final_top_k", event.target.value)}
                />
              </label>
            </div>

            <label className="dev-field">
              <span className="dev-field__label">
                语义通道
                <i
                  className="dev-q"
                  data-tip="语义召回使用的算法。模型不可用时回退为本地同义词 + BM25。"
                >
                  ?
                </i>
              </span>
              <div className="dev-engine" role="radiogroup" aria-label="语义通道">
                <button
                  type="button"
                  role="radio"
                  aria-checked={params.semantic_engine === "llm"}
                  className={`dev-engine__opt${
                    params.semantic_engine === "llm" ? " is-on" : ""
                  }`}
                  onClick={() =>
                    setParams((current) => ({ ...current, semantic_engine: "llm" }))
                  }
                >
                  大模型改写
                </button>
                <button
                  type="button"
                  role="radio"
                  aria-checked={params.semantic_engine === "local"}
                  className={`dev-engine__opt${
                    params.semantic_engine === "local" ? " is-on" : ""
                  }`}
                  onClick={() =>
                    setParams((current) => ({ ...current, semantic_engine: "local" }))
                  }
                >
                  本地向量
                </button>
              </div>
            </label>
            </div>
          </div>

          <div className="dev-params__ops">
            <button
              type="button"
              className="adm-btn adm-btn--block dev-params__save"
              disabled={saving}
              onClick={() => void saveDraft()}
            >
              {saving ? "保存中…" : "保存草稿"}
            </button>
          </div>

          {notice ? <p className="dev-notice">{notice}</p> : null}
          {error ? <p className="dev-error">{error}</p> : null}
        </section>

        <VersionHistoryCard
          limit={HISTORY_LIMIT}
          subtitle="只保留上线过的版本，按最近上线时间排序。不能直接切回线上，先存为草稿，发布后才会生效。"
          empty="还没有上线记录。发布新版本后，上一版会留在这里。"
          notice={historyNotice}
          error={historyError}
          items={historyVersions.map((item, index) => {
            const saved = toParams(item.params);
            return {
              key: item.id,
              time: fmtAt(item.published_at ?? item.updated_at),
              badge: index === 0 ? "上一版" : undefined,
              metrics: [
                { label: "关键词", value: saved.keyword_top_n },
                { label: "语义", value: saved.semantic_top_n },
                { label: "Top K", value: saved.final_top_k },
              ],
              who: `${item.created_by ? `${item.created_by} · ` : ""}${
                saved.semantic_engine === "local" ? "本地向量" : "大模型改写"
              }`,
              actionLoading: loadingHistoryId === item.id,
              actionDisabled: loadingHistoryId !== null,
              actionTitle: "把这一版参数存成草稿，发布后才会生效",
              onAction: () => void loadAsDraft(item),
            };
          })}
        />
      </aside>

      <div className="dev-panel">
        <section className="adm-card dev-search">
          <h2 className="dev-section-title">检索测试</h2>
          <FieldTip open={Boolean(queryInvalid)} text={queryInvalid}>
            <div className="dev-search__bar">
              <input
                ref={inputRef}
                className="adm-input dev-search__input"
                type="text"
                value={query}
                placeholder="输入一条顾客问题，例如：深圳欢乐谷夜场票能退吗？"
                onChange={(event) => {
                  setQuery(event.target.value);
                  setQueryInvalid("");
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") void run();
                }}
              />
              <button
                type="button"
                className="adm-btn adm-btn--primary dev-search__run"
                disabled={busy}
                onClick={() => void run()}
              >
                {busy ? "检索中…" : "检索"}
              </button>
            </div>
          </FieldTip>

          <div className="dev-search__examples">
            <span className="dev-search__examples-label">试试</span>
            {EXAMPLES.map((example) => (
              <button
                key={example}
                type="button"
                className="dev-example"
                title="点击填入输入框"
                onClick={() => {
                  setQuery(example);
                  setQueryInvalid("");
                  inputRef.current?.focus();
                }}
              >
                {example}
              </button>
            ))}
          </div>
        </section>

        {result ? (
          <section className="adm-card dev-results">
            <div className="dev-result-head">
              <div>
                <h2 className="dev-section-title">检索结果</h2>
                <p className="dev-section-sub">
                  {result.stats.published_docs} 份在架制度 · {result.stats.indexed_chunks} 段切片 · 用时{" "}
                  {result.took_ms} ms
                </p>
              </div>
              <div className="dev-result-counts">
                <span>
                  关键词 <b>{result.stats.keyword_candidates}</b>
                </span>
                <span>
                  语义 <b>{result.stats.semantic_candidates}</b>
                </span>
                <span>
                  融合 <b>{result.stats.merged_candidates}</b>
                </span>
                <span>
                  最终 <b>{result.results.length}</b>
                </span>
              </div>
            </div>

            {result.results.length === 0 ? (
              <p className="dev-empty-line">
                没有命中任何原文。换一种问法，或检查该制度是否已上架、切片是否建好。
              </p>
            ) : (
              <div className="dev-hit-list">
                {result.results.map((hit) => (
                  <article key={hit.chunk_id} className="dev-hit">
                    <div className="dev-hit__head">
                      <span className="dev-hit__rank">{hit.rank}</span>
                      <span className="dev-hit__doc">
                        <strong>{hit.doc_title}</strong>
                        <small>
                          {hit.doc_no} · {hit.doc_version} · 第 {hit.chunk_no} 段 · {hit.section_path}
                        </small>
                      </span>
                      <span className={`dev-layer dev-layer--${hit.layer}`}>{hit.layer_label}</span>
                      <span className="dev-hit__score">{hit.score.toFixed(3)}</span>
                    </div>

                    <p className="dev-hit__text">{hit.text}</p>

                    <dl className="dev-hit__scores">
                      <div>
                        <dt>关键词</dt>
                        <dd>
                          {hit.keyword_score.toFixed(3)}
                          <em>{hit.keyword_rank ? `#${hit.keyword_rank}` : "未命中"}</em>
                        </dd>
                      </div>
                      <div>
                        <dt>语义</dt>
                        <dd>
                          {hit.semantic_score.toFixed(3)}
                          <em>{hit.semantic_rank ? `#${hit.semantic_rank}` : "未命中"}</em>
                        </dd>
                      </div>
                      <div>
                        <dt>融合</dt>
                        <dd>{hit.fused_score.toFixed(3)}</dd>
                      </div>
                      <div>
                        <dt>长度</dt>
                        <dd>{hit.char_len} 字</dd>
                      </div>
                    </dl>
                  </article>
                ))}
              </div>
            )}
          </section>
        ) : (
          <p className="dev-empty-line">还没有检索结果。输入一条顾客问题，按 Enter 或点「检索」。</p>
        )}
      </div>
    </div>
  );
}
