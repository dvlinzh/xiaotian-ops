import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";

import { api } from "../../api";
import { RefreshHint, SkeletonBooks, SkeletonForm } from "../../components/ui/Skeleton";
import type {
  KnowledgeCategory,
  KnowledgeDoc,
  KnowledgeDocDetail,
  KnowledgeInlinePart,
  KnowledgeSegment,
} from "../../types";
import "./knowledge.css";
import Drawer from "../components/Drawer";
import { BookCover } from "./BookShelf";
import { renderInline, renderMarkdown } from "./knowledgeMarkdown";

const STATE_LABEL: Record<string, string> = {
  active: "生效中",
  pending: "未生效",
  expired: "已失效",
};

function fmtDate(value: string | null, withTime = false): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 10);
  const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
  if (!withTime) return day;
  return `${day} ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

function fmtPeriod(from: string | null, to: string | null): string {
  const start = fmtDate(from);
  if (!to) return `${start} 起长期有效`;
  return `${start} 至 ${fmtDate(to)}`;
}

type DiffToken =
  | { kind: "line"; text: string }
  | { kind: "change"; no: number; old: string; new: string; inline: KnowledgeInlinePart[] };

function toDiffTokens(segments: KnowledgeSegment[]): DiffToken[] {
  const tokens: DiffToken[] = [];
  segments.forEach((segment) => {
    if (segment.type === "equal") {
      segment.text.split("\n").forEach((text) => tokens.push({ kind: "line", text }));
      return;
    }
    tokens.push({
      kind: "change",
      no: segment.no,
      old: segment.old,
      new: segment.new,
      inline: segment.inline,
    });
  });
  return tokens;
}

function splitCells(line: string): string[] {
  return line
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function isTableLine(text: string): boolean {
  return text.trim().startsWith("|");
}

function isSeparatorRow(cells: string[]): boolean {
  return cells.length > 0 && cells.every((cell) => /^:?-{2,}:?$/.test(cell));
}

/** 改动清单里的整块文本按行拆开，表格行变成「列 ｜ 列」。 */
function changeLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      if (line.startsWith("|")) {
        const cells = splitCells(line);
        return isSeparatorRow(cells) ? "" : cells.filter(Boolean).join(" ｜ ");
      }
      return line.replace(/^#{1,6}\s*/, "").replace(/^[-*]\s+/, "· ");
    })
    .filter(Boolean);
}

/** 表格在 Diff 里保持结构：未改的行原样，改动的行「新行黄底 + 旧行划掉」。 */
function renderTableBlock(tokens: DiffToken[], key: string): ReactNode {
  type Row =
    | { kind: "equal"; cells: string[] }
    | { kind: "change"; change: Extract<DiffToken, { kind: "change" }> };

  const rows: Row[] = [];
  tokens.forEach((token) => {
    if (token.kind === "line") {
      const cells = splitCells(token.text);
      if (isSeparatorRow(cells)) return;
      rows.push({ kind: "equal", cells });
      return;
    }
    rows.push({ kind: "change", change: token });
  });

  const head = rows[0];
  const body = rows.slice(1);

  return (
    <table className="kb-table kb-diff-table" key={key}>
      <thead>
        {head?.kind === "equal" ? (
          <tr>
            {head.cells.map((cell, index) => (
              <th key={index}>{renderInline(cell, `th${index}`)}</th>
            ))}
          </tr>
        ) : head?.kind === "change" ? (
          <>
            <tr className="is-new">
              {splitCells(head.change.new).map((cell, index) => (
                <th key={index}>
                  <mark>{cell}</mark>
                </th>
              ))}
            </tr>
            <tr className="is-old">
              {splitCells(head.change.old).map((cell, index) => (
                <th key={index}>
                  <del>{cell}</del>
                </th>
              ))}
            </tr>
          </>
        ) : null}
      </thead>
      <tbody>
        {body.map((row, index) => {
          if (row.kind === "equal") {
            return (
              <tr key={index}>
                {row.cells.map((cell, cellIndex) => (
                  <td key={cellIndex}>{renderInline(cell, `td${index}-${cellIndex}`)}</td>
                ))}
              </tr>
            );
          }
          const newRows = row.change.new.split("\n").filter((line) => line.trim());
          const oldRows = row.change.old.split("\n").filter((line) => line.trim());
          return (
            <Fragment key={index}>
              {newRows.map((line, lineIndex) => (
                <tr
                  className="is-new"
                  key={`n-${lineIndex}`}
                  data-change={lineIndex === 0 ? row.change.no : undefined}
                >
                  {splitCells(line).map((cell, cellIndex) => (
                    <td key={cellIndex}>
                      <mark>{cell || "\u00a0"}</mark>
                    </td>
                  ))}
                </tr>
              ))}
              {oldRows.map((line, lineIndex) => (
                <tr className="is-old" key={`o-${lineIndex}`}>
                  {splitCells(line).map((cell, cellIndex) => (
                    <td key={cellIndex}>
                      <del>{cell || "\u00a0"}</del>
                    </td>
                  ))}
                </tr>
              ))}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

function renderChangeBlock(
  token: Extract<DiffToken, { kind: "change" }>,
  key: string,
): ReactNode {
  return (
    <div className="kb-diff__block" data-change={token.no} key={key}>
      <div className="kb-diff__new">
        {token.inline.map((part, index) =>
          part.type === "ins" ? (
            <mark key={index}>{part.text}</mark>
          ) : (
            <span key={index}>{part.text}</span>
          ),
        )}
      </div>
      {token.old ? (
        <div className="kb-diff__old">
          <del>{token.old}</del>
        </div>
      ) : null}
    </div>
  );
}

/** Diff 正文：未变部分按原文排；改动处「新句在上、旧句划掉在下」，表格保持结构、只标改动的行。 */
function renderDiff(segments: KnowledgeSegment[]): ReactNode[] {
  const tokens = toDiffTokens(segments);
  const nodes: ReactNode[] = [];
  let index = 0;

  while (index < tokens.length) {
    const token = tokens[index];
    const tableLike =
      (token.kind === "line" && isTableLine(token.text)) ||
      (token.kind === "change" && (isTableLine(token.new) || isTableLine(token.old)));

    if (tableLike) {
      const group: DiffToken[] = [];
      while (index < tokens.length) {
        const current = tokens[index];
        const inTable =
          (current.kind === "line" && isTableLine(current.text)) ||
          (current.kind === "change" && (isTableLine(current.new) || isTableLine(current.old)));
        if (!inTable) break;
        group.push(current);
        index += 1;
      }
      nodes.push(renderTableBlock(group, `table-${index}`));
      continue;
    }

    if (token.kind === "change") {
      nodes.push(renderChangeBlock(token, `change-${token.no}`));
      index += 1;
      continue;
    }

    const lines: string[] = [];
    while (index < tokens.length) {
      const current = tokens[index];
      if (current.kind !== "line" || isTableLine(current.text)) break;
      lines.push(current.text);
      index += 1;
    }
    nodes.push(
      <div className="kb-diff__same" key={`equal-${index}`}>
        {renderMarkdown(lines.join("\n"))}
      </div>,
    );
  }

  return nodes;
}

export default function Knowledge() {
  const [categories, setCategories] = useState<KnowledgeCategory[]>([]);
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [query, setQuery] = useState("");
  const [activeCategory, setActiveCategory] = useState("all");

  const [openedId, setOpenedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<KnowledgeDocDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [diffOn, setDiffOn] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getKnowledgeDocs();
      setCategories(data.categories);
      setDocs(data.docs);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "知识库加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const close = useCallback(() => {
    setOpenedId(null);
    setDetail(null);
    setDetailError("");
    setDiffOn(false);
  }, []);

  useEffect(() => {
    if (openedId == null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [openedId, close]);

  const openDoc = async (doc: KnowledgeDoc) => {
    setOpenedId(doc.id);
    setDetail(null);
    setDetailError("");
    setDiffOn(false);
    setDetailLoading(true);
    try {
      const { doc: full } = await api.getKnowledgeDoc(doc.id);
      setDetail(full);
      if (doc.has_update) {
        // 打开即视为看过这一版；标记失败就保留红点，下次进来还能提醒。
        try {
          await api.markKnowledgeRead(doc.id);
          setDocs((list) =>
            list.map((item) => (item.id === doc.id ? { ...item, has_update: false } : item)),
          );
        } catch {
          // 忽略：红点保留
        }
      }
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "打开失败");
    } finally {
      setDetailLoading(false);
    }
  };

  const countByCategory = useMemo(() => {
    const counts: Record<string, number> = {};
    docs.forEach((doc) => {
      counts[doc.category] = (counts[doc.category] ?? 0) + 1;
    });
    return counts;
  }, [docs]);

  const filtered = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    return docs.filter((doc) => {
      if (activeCategory !== "all" && doc.category !== activeCategory) return false;
      if (!keyword) return true;
      return [doc.title, doc.doc_no, doc.summary, doc.supplier, doc.category_label]
        .join(" ")
        .toLowerCase()
        .includes(keyword);
    });
  }, [docs, query, activeCategory]);

  const updatedCount = docs.filter((doc) => doc.has_update).length;

  const jumpToChange = (no: number) => {
    const node = document.querySelector<HTMLElement>(`[data-change="${no}"]`);
    if (!node) return;
    node.scrollIntoView({ behavior: "smooth", block: "center" });
    node.classList.remove("is-active");
    void node.offsetWidth;
    node.classList.add("is-active");
    window.setTimeout(() => node.classList.remove("is-active"), 1600);
  };

  return (
    <div className="adm-page kb-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">知识库</h1>
        <RefreshHint show={loading && docs.length > 0} />
      </header>

      <div className="adm-toolbar">
        <div className="kb-chips adm-chips" role="tablist" aria-label="制度分类">
          <button
            type="button"
            role="tab"
            aria-selected={activeCategory === "all"}
            className={activeCategory === "all" ? "adm-chip is-active" : "adm-chip"}
            onClick={() => setActiveCategory("all")}
          >
            全部
            <span>{docs.length}</span>
          </button>
          {categories.map((category) => (
            <button
              type="button"
              role="tab"
              aria-selected={activeCategory === category.key}
              className={activeCategory === category.key ? "adm-chip is-active" : "adm-chip"}
              onClick={() => setActiveCategory(category.key)}
              key={category.key}
            >
              {category.label}
              <span>{countByCategory[category.key] ?? 0}</span>
            </button>
          ))}
        </div>
        <div className="adm-toolbar__end">
          <div className="kb-head__stat">
            <span>{docs.length} 本制度</span>
            {updatedCount > 0 ? (
              <span className="kb-head__unread">{updatedCount} 本有更新</span>
            ) : (
              <span className="kb-head__read">全部已读</span>
            )}
          </div>
          <input
            className="kb-search adm-search"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜制度名、编号或概述"
            aria-label="搜索制度"
          />
        </div>
      </div>

      {loading && docs.length === 0 ? (
        <SkeletonBooks count={8} label="正在取制度" />
      ) : error ? (
        <div className="admin-error" role="alert">
          <span>知识库加载失败：{error}</span>
          <button type="button" className="admin-error__retry" onClick={() => void load()}>
            重试
          </button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="adm-empty">没有匹配的制度。换个关键词，或切回「全部」。</div>
      ) : (
        <section className="kb-shelf" aria-label="制度书架">
          <div className="kb-grid">
            {filtered.map((doc) => (
              <BookCover
                key={doc.id}
                title={doc.title}
                docNo={doc.doc_no}
                categoryLabel={doc.category_label}
                category={doc.category}
                version={doc.version}
                updatedAt={doc.updated_at}
                supplier={doc.supplier}
                hasUpdate={doc.has_update}
                onClick={() => void openDoc(doc)}
              />
            ))}
          </div>
        </section>
      )}

      {openedId != null ? (
        <Drawer
          onClose={close}
          width="wide"
          closeOnEsc={false}
          className={diffOn && detail?.diff ? "kb-drawer is-diff" : "kb-drawer"}
          ariaLabel="制度原文"
          eyebrow={
            detail ? (
              <>
                {detail.category_label}
                {detail.supplier ? ` · ${detail.supplier}` : ""}
                <em className={`kb-state kb-state--${detail.effective_state}`}>
                  {STATE_LABEL[detail.effective_state] ?? detail.effective_state}
                </em>
              </>
            ) : null
          }
          title={detail?.title}
          sub={
            detail ? (
              <div className="kb-drawer__meta">
                <span>{detail.doc_no}</span>
                <span>{detail.version}</span>
                <span>更新 {fmtDate(detail.updated_at)}</span>
                <span>有效 {fmtPeriod(detail.effective_from, detail.effective_to)}</span>
              </div>
            ) : null
          }
          subhead={
            detail ? (
              <div className="kb-drawer__tools">
                <button
                  type="button"
                  role="switch"
                  aria-checked={diffOn}
                  className={diffOn ? "kb-toggle is-on" : "kb-toggle"}
                  disabled={!detail.diff}
                  onClick={() => setDiffOn(!diffOn)}
                >
                  <span className="kb-toggle__track">
                    <span className="kb-toggle__thumb" />
                  </span>
                  查看 Diff
                </button>
                <span className="kb-drawer__hint">
                  {detail.diff
                    ? `对比 ${detail.prev_version} → ${detail.version}，共 ${detail.diff.changes.length} 处改动`
                    : "首次发布，暂无上一版"}
                </span>
              </div>
            ) : null
          }
          bodyClassName="kb-drawer__body"
        >
          {detailLoading ? (
            <SkeletonForm rows={6} label="正在打开制度" />
          ) : detailError ? (
            <div className="kb-drawer__loading">
              <p>打开失败：{detailError}</p>
              <button type="button" className="adm-btn" onClick={close}>
                关闭
              </button>
            </div>
          ) : detail ? (
            <>
              <div className="kb-drawer__main">
                    <div className="kb-summary">
                      <span className="kb-summary__label">概述</span>
                      <p>{detail.summary}</p>
                    </div>
                    <article className="kb-doc">
                      {diffOn && detail.diff
                        ? renderDiff(detail.diff.segments)
                        : renderMarkdown(detail.content)}
                    </article>
                    {detail.change_note ? (
                      <p className="kb-note">本版更新：{detail.change_note}</p>
                    ) : null}
                    <p className="kb-doc__foot">
                      本文为内部制度演示数据，用于客服口径对齐，不对外发布。
                    </p>
                  </div>

                  {diffOn && detail.diff ? (
                    <aside className="kb-changes" aria-label="改动清单">
                      <div className="kb-changes__head">改动清单</div>
                      <div className="kb-changes__sub">{detail.diff.changes.length} 处，按原文顺序</div>
                      <ol>
                        {detail.diff.changes.map((change) => (
                          <li
                            className="kb-change"
                            key={change.no}
                            onClick={() => jumpToChange(change.no)}
                          >
                            <span className="kb-change__no">{change.no}</span>
                            <div className="kb-change__text">
                              <p className="kb-change__old">
                                {change.old
                                  ? changeLines(change.old).map((line, index) => (
                                      <span className="kb-change__line" key={`o${index}`}>
                                        {line}
                                      </span>
                                    ))
                                  : "（新增条款）"}
                              </p>
                              <p className="kb-change__new">
                                {change.new
                                  ? changeLines(change.new).map((line, index) => (
                                      <span className="kb-change__line" key={`n${index}`}>
                                        {line}
                                      </span>
                                    ))
                                  : "（删除）"}
                              </p>
                            </div>
                          </li>
                        ))}
                      </ol>
                    </aside>
                  ) : null}
            </>
          ) : null}
        </Drawer>
      ) : null}
    </div>
  );
}
