import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ChangeEvent, DragEvent } from "react";

import { api } from "../../api";
import { SkeletonCards, SkeletonForm } from "../../components/ui/Skeleton";
import { markInboxSeen } from "../../inbox";
import type {
  KnowledgeAdminDetail,
  KnowledgeAdminDoc,
  KnowledgeAdminOverview,
  KnowledgeAdminStatus,
  KnowledgeCategory,
  KnowledgeDraftPayload,
} from "../../types";
import { AddBook, BookCover } from "./BookShelf";
import { renderMarkdown } from "./knowledgeMarkdown";
import Drawer from "../components/Drawer";
import FieldTip from "../components/FieldTip";
import "./knowledge.css";
import "./knowledge-admin.css";

const STATUS_BADGE: Record<KnowledgeAdminStatus, string> = {
  queued: "adm-badge adm-badge--info",
  parsing: "adm-badge adm-badge--info",
  draft: "adm-badge adm-badge--draft",
  published: "adm-badge adm-badge--ok",
  failed: "adm-badge adm-badge--danger",
};

function fmtDate(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 10);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

function bumpVersion(version: string): string {
  const match = version.match(/^(.*?)(\d+)(\.\d+)*$/);
  if (!match) return "v1.1";
  const parts = version.replace(/^v/i, "").split(".");
  const last = Number.parseInt(parts[parts.length - 1], 10);
  if (Number.isNaN(last)) return `${version}.1`;
  parts[parts.length - 1] = String(last + 1);
  return `v${parts.join(".")}`;
}

type DiffLine = { type: "same" | "add" | "del"; text: string };

/** 行级差异：够看清改了哪几句，不做字符级。 */
function lineDiff(before: string, after: string): DiffLine[] {
  const a = before.split("\n");
  const b = after.split("\n");
  const rows = a.length + 1;
  const cols = b.length + 1;
  if (rows * cols > 900_000) {
    return [
      { type: "del", text: before },
      { type: "add", text: after },
    ];
  }
  const table: number[][] = Array.from({ length: rows }, () => new Array(cols).fill(0));
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      table[i][j] =
        a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ type: "same", text: a[i] });
      i += 1;
      j += 1;
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      out.push({ type: "del", text: a[i] });
      i += 1;
    } else {
      out.push({ type: "add", text: b[j] });
      j += 1;
    }
  }
  while (i < a.length) {
    out.push({ type: "del", text: a[i] });
    i += 1;
  }
  while (j < b.length) {
    out.push({ type: "add", text: b[j] });
    j += 1;
  }
  return out;
}

function condenseDiff(lines: DiffLine[]): (DiffLine | { type: "gap"; text: string })[] {
  const keep = new Set<number>();
  lines.forEach((line, index) => {
    if (line.type === "same") return;
    for (let offset = -2; offset <= 2; offset += 1) {
      const target = index + offset;
      if (target >= 0 && target < lines.length) keep.add(target);
    }
  });
  const out: (DiffLine | { type: "gap"; text: string })[] = [];
  let hiding = 0;
  lines.forEach((line, index) => {
    if (!keep.has(index)) {
      hiding += 1;
      return;
    }
    if (hiding) {
      out.push({ type: "gap", text: `${hiding} 行未改动` });
      hiding = 0;
    }
    out.push(line);
  });
  if (hiding) out.push({ type: "gap", text: `${hiding} 行未改动` });
  return out;
}

type UploadForm = {
  title: string;
  doc_no: string;
  version: string;
  category: string;
  supplier: string;
  summary: string;
  effective_from: string;
  effective_to: string;
};

const EMPTY_FORM: UploadForm = {
  title: "",
  doc_no: "",
  version: "v1.0",
  category: "general",
  supplier: "",
  summary: "",
  effective_from: new Date().toISOString().slice(0, 10),
  effective_to: "",
};

function UploadDialog({
  categories,
  suppliers,
  onClose,
  onDone,
}: {
  categories: KnowledgeCategory[];
  suppliers: string[];
  onClose: () => void;
  onDone: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState<UploadForm>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [invalid, setInvalid] = useState<{ field: "file" | "title"; text: string } | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const setValue = (key: keyof UploadForm, value: string) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    if (key === "title") setInvalid(null);
  };

  const pickFile = (picked: File | null) => {
    setFile(picked);
    setInvalid(null);
    if (picked) {
      const name = picked.name.replace(/\.[^.]+$/, "");
      setForm((prev) => ({ ...prev, title: prev.title || name }));
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    const picked = event.dataTransfer.files?.[0] ?? null;
    if (picked) pickFile(picked);
  };

  const submit = async () => {
    if (!file) {
      setInvalid({ field: "file", text: "请选择要上传的制度文件" });
      return;
    }
    if (!form.title.trim()) {
      setInvalid({ field: "title", text: "请填写制度名称" });
      return;
    }
    setInvalid(null);
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("title", form.title.trim());
      body.append("doc_no", form.doc_no.trim());
      body.append("version", form.version.trim());
      body.append("category", form.category);
      body.append("supplier", form.supplier.trim());
      body.append("summary", form.summary.trim());
      body.append("effective_from", form.effective_from);
      body.append("effective_to", form.effective_to);
      await api.uploadKnowledgeDoc(body);
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "上传失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="kba-modal-root" role="dialog" aria-modal="true" aria-label="上传制度">
      <button type="button" className="kba-modal__mask" aria-label="关闭" onClick={onClose} />
      <section className="kba-modal">
        <header className="kba-modal__head">
          <div>
            <h2>上传制度</h2>
            <p>上传后会在后台解析，解析完成先进入「未上架」，确认无误再上架给所有人。</p>
          </div>
          <button type="button" className="kba-icon-btn" aria-label="关闭" onClick={onClose}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
              <path d="m6 6 12 12M18 6 6 18" />
            </svg>
          </button>
        </header>

        <div className="kba-modal__body">
          <FieldTip
            open={invalid?.field === "file"}
            text={invalid?.field === "file" ? invalid.text : ""}
          >
            <div
              className={dragging ? "kba-drop is-dragging" : "kba-drop"}
              onDragOver={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
              onClick={() => inputRef.current?.click()}
              role="button"
              tabIndex={0}
            >
              <input
                ref={inputRef}
                type="file"
                accept=".pdf,.docx,.md,.markdown,.txt"
                hidden
                onChange={(event: ChangeEvent<HTMLInputElement>) => pickFile(event.target.files?.[0] ?? null)}
              />
              <strong>{file ? file.name : "拖入文件，或点击选择"}</strong>
              <span>{file ? `${(file.size / 1024).toFixed(0)} KB` : "支持 PDF、Word（.docx）、Markdown、TXT"}</span>
            </div>
          </FieldTip>

          <div className="kba-form">
            <label className="kba-field kba-field--wide">
              <span>制度名称</span>
              <FieldTip
                open={invalid?.field === "title"}
                text={invalid?.field === "title" ? invalid.text : ""}
              >
                <input className="adm-input" value={form.title} onChange={(e) => setValue("title", e.target.value)} placeholder="如 温泉类产品售前售后规则" />
              </FieldTip>
            </label>
            <label className="kba-field">
              <span>制度编号</span>
              <input className="adm-input" value={form.doc_no} onChange={(e) => setValue("doc_no", e.target.value)} placeholder="如 TZ-WQ-008" />
            </label>
            <label className="kba-field">
              <span>版本号</span>
              <input className="adm-input" value={form.version} onChange={(e) => setValue("version", e.target.value)} placeholder="v1.0" />
            </label>
            <label className="kba-field">
              <span>产品品类</span>
              <select className="adm-select" value={form.category} onChange={(e) => setValue("category", e.target.value)}>
                {categories.map((item) => (
                  <option value={item.key} key={item.key}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="kba-field">
              <span>关联供应商（可选）</span>
              <input
                className="adm-input"
                list="kba-suppliers"
                value={form.supplier}
                onChange={(e) => setValue("supplier", e.target.value)}
                placeholder="不关联就留空"
              />
              <datalist id="kba-suppliers">
                {suppliers.map((item) => (
                  <option value={item} key={item} />
                ))}
              </datalist>
            </label>
            <label className="kba-field">
              <span>有效期起</span>
              <input className="adm-input" type="date" value={form.effective_from} onChange={(e) => setValue("effective_from", e.target.value)} />
            </label>
            <label className="kba-field">
              <span>有效期止（留空=长期）</span>
              <input className="adm-input" type="date" value={form.effective_to} onChange={(e) => setValue("effective_to", e.target.value)} />
            </label>
            <label className="kba-field kba-field--wide">
              <span>概述（可选，留空自动截取）</span>
              <textarea className="adm-textarea" rows={2} value={form.summary} onChange={(e) => setValue("summary", e.target.value)} />
            </label>
          </div>
        </div>

        <footer className="kba-modal__foot">
          {error ? <span className="kba-error">{error}</span> : <span className="kba-hint">解析失败会显示原因，可重新解析。</span>}
          <div className="kba-modal__actions">
            <button type="button" className="adm-btn" onClick={onClose}>
              取消
            </button>
            <button type="button" className="adm-btn adm-btn--primary" disabled={busy} onClick={() => void submit()}>
              {busy ? "上传中…" : "上传并解析"}
            </button>
          </div>
        </footer>
      </section>
    </div>
  );
}

export default function KnowledgeAdmin() {
  // 进过知识库管理就算看过：待上架/解析失败的数字随之清掉
  useEffect(() => {
    void markInboxSeen("knowledge");
  }, []);

  const [data, setData] = useState<KnowledgeAdminOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [openedId, setOpenedId] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const overview = await api.getKnowledgeAdminOverview();
      setData(overview);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // 有排队/解析中的书就轮询，解析完自动停
  useEffect(() => {
    const active = data?.docs.some((doc) => doc.status === "queued" || doc.status === "parsing");
    if (!active) return;
    const timer = window.setInterval(() => void load(), 2500);
    return () => window.clearInterval(timer);
  }, [data, load]);

  const counts = data?.counts ?? {};
  const docs = data?.docs ?? [];
  // 刚上传/解析中的书才算待处理；下架退回「未上架」的书不进这个区
  const pending = docs.filter(
    (doc) =>
      ["queued", "parsing", "failed"].includes(doc.status) ||
      (doc.status === "draft" && !doc.published_at),
  );

  const filtered = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    return docs.filter((doc) => {
      if (statusFilter !== "all" && doc.status !== statusFilter) return false;
      if (!keyword) return true;
      return [doc.title, doc.doc_no, doc.supplier, doc.category_label, doc.status_label]
        .join(" ")
        .toLowerCase()
        .includes(keyword);
    });
  }, [docs, query, statusFilter]);

  const chips: { key: string; label: string; count: number }[] = [
    { key: "all", label: "全部", count: docs.length },
    { key: "published", label: "已发布", count: counts.published ?? 0 },
    { key: "draft", label: "未上架", count: counts.draft ?? 0 },
    { key: "parsing", label: "解析中", count: (counts.parsing ?? 0) + (counts.queued ?? 0) },
    { key: "failed", label: "失败", count: counts.failed ?? 0 },
  ];

  const refreshAndOpen = async (docId: number) => {
    await load();
    setOpenedId(docId);
  };

  return (
    <div className="adm-page kba-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">知识库管理</h1>
      </header>

      {loading ? (
        <SkeletonCards count={6} label="正在加载知识库管理" />
      ) : error ? (
        <div className="adm-empty">
          {error}
          <button type="button" className="adm-btn" onClick={() => void load()}>
            重试
          </button>
        </div>
      ) : (
        <>
          {pending.length ? (
            <section className="kba-pending" aria-label="待处理制度">
              <div className="kba-pending__head">
                <strong>待处理</strong>
                <span>{pending.length} 本刚上传或还在解析，确认后可上架</span>
              </div>
              <div className="kba-pending__list">
                {pending.map((doc) => (
                  <button
                    type="button"
                    className={`kba-card kba-card--${doc.status}`}
                    key={doc.id}
                    onClick={() => void refreshAndOpen(doc.id)}
                  >
                    <span className={STATUS_BADGE[doc.status]}>{doc.status_label}</span>
                    <strong className="kba-card__title">{doc.title}</strong>
                    <span className="kba-card__meta">
                      {doc.doc_no || "未填编号"} · {doc.version}
                      {doc.source_filename ? ` · ${doc.source_filename}` : ""}
                    </span>
                    {doc.status === "failed" ? (
                      <span className="kba-card__err">{doc.parse_error || "解析失败"}</span>
                    ) : doc.status === "draft" ? (
                      <span className="kba-card__meta">解析完成，待审核上架</span>
                    ) : (
                      <span className="kba-card__meta">后台解析中，可先去看别的</span>
                    )}
                  </button>
                ))}
              </div>
            </section>
          ) : null}

          <div className="adm-toolbar">
            <div className="adm-chips">
              {chips.map((chip) => (
                <button
                  type="button"
                  key={chip.key}
                  className={statusFilter === chip.key ? "adm-chip is-active" : "adm-chip"}
                  onClick={() => setStatusFilter(chip.key)}
                >
                  {chip.label}
                  <span>{chip.count}</span>
                </button>
              ))}
            </div>
            <div className="adm-toolbar__end">
              <input
                className="kba-search adm-search"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜制度名、编号或供应商"
                aria-label="搜索制度"
              />
            </div>
          </div>

          <section className="kb-shelf" aria-label="制度书架">
            <div className="kb-grid">
              <AddBook
                label="上传制度"
                hint="PDF / Word / Markdown"
                onClick={() => setUploadOpen(true)}
              />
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
                  stateLabel={doc.status_label}
                  stateTone={doc.status}
                  hasDraft={doc.has_draft && doc.status === "published"}
                  onClick={() => void refreshAndOpen(doc.id)}
                />
              ))}
            </div>
            {filtered.length === 0 ? (
              <div className="adm-empty">没有匹配的制度。</div>
            ) : null}
          </section>

          <p className="kba-foot">
            只有已发布且在有效期内的制度才能用于回答。回答时优先匹配供应商细则，其次品类细则，最后平台通用规则。
          </p>
        </>
      )}

      {uploadOpen && data ? (
        <UploadDialog
          categories={data.categories}
          suppliers={data.suppliers}
          onClose={() => setUploadOpen(false)}
          onDone={() => {
            setUploadOpen(false);
            void load();
          }}
        />
      ) : null}

      {openedId != null ? (
        <AdminDrawer
          docId={openedId}
          onClose={() => setOpenedId(null)}
          onChanged={() => void load()}
        />
      ) : null}
    </div>
  );
}

function AdminDrawer({
  docId,
  onClose,
  onChanged,
}: {
  docId: number;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [detail, setDetail] = useState<KnowledgeAdminDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [draftText, setDraftText] = useState("");
  const [draftVersion, setDraftVersion] = useState("");
  const [changeNote, setChangeNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [actionBusy, setActionBusy] = useState("");
  const [saveError, setSaveError] = useState("");
  const [diffBase, setDiffBase] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const response = await api.getKnowledgeAdminDoc(docId);
      const payload = response.doc;
      // 点已发布的书写「更新」时，弹窗直接显示新版本草稿
      const shown = payload.status === "published" && payload.draft ? payload.draft : payload;
      setDetail(shown);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "打开失败");
    } finally {
      setLoading(false);
    }
  }, [docId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !saving) onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose, saving]);

  const beginEdit = () => {
    if (!detail) return;
    const base =
      detail.status === "draft" && detail.prev_content ? detail.prev_content : detail.content;
    setDiffBase(base);
    setDraftText(detail.content);
    setDraftVersion(detail.status === "draft" ? detail.version : bumpVersion(detail.version));
    setChangeNote(detail.status === "draft" ? detail.change_note : "");
    setSaveError("");
    setEditing(true);
  };

  const diff = useMemo(() => condenseDiff(lineDiff(diffBase, draftText)), [diffBase, draftText]);
  const addedCount = useMemo(() => lineDiff(diffBase, draftText).filter((l) => l.type === "add").length, [diffBase, draftText]);
  const removedCount = useMemo(() => lineDiff(diffBase, draftText).filter((l) => l.type === "del").length, [diffBase, draftText]);

  const save = async () => {
    if (!detail) return;
    if (!draftVersion.trim()) {
      setSaveError("请填写新版本号");
      return;
    }
    if (detail.status === "published" && draftVersion.trim() === detail.version) {
      setSaveError("版本号必须和当前运行版本不同");
      return;
    }
    if (changeNote.trim().length < 5) {
      setSaveError("更改说明至少 5 个字");
      return;
    }
    if (!draftText.trim()) {
      setSaveError("正文不能为空");
      return;
    }
    setSaving(true);
    setSaveError("");
    const payload: KnowledgeDraftPayload = {
      title: detail.title,
      version: draftVersion.trim(),
      change_note: changeNote.trim(),
      content: draftText,
      summary: detail.summary,
      effective_from: detail.effective_from ? detail.effective_from.slice(0, 10) : "",
      effective_to: detail.effective_to ? detail.effective_to.slice(0, 10) : "",
      supplier: detail.supplier,
      category: detail.category,
    };
    try {
      const response = await api.saveKnowledgeDraft(detail.id, payload);
      setDetail(response.doc);
      setEditing(false);
      onChanged();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const runAction = async (action: "publish" | "offline" | "reparse" | "delete") => {
    if (!detail) return;
    if (action === "delete" && !window.confirm("删除后这份制度及其草稿都会消失，前台也不再可见。确定删除？")) {
      return;
    }
    if (action === "offline" && !window.confirm("下架后所有人知识库里都看不到这本制度，它会退回「未上架」，可随时重新上架。确定下架？")) {
      return;
    }
    setActionBusy(action);
    setError("");
    try {
      if (action === "publish") await api.publishKnowledgeDoc(detail.id);
      if (action === "offline") await api.offlineKnowledgeDoc(detail.id);
      if (action === "reparse") await api.reparseKnowledgeDoc(detail.id);
      if (action === "delete") {
        await api.deleteKnowledgeDoc(detail.id);
        onChanged();
        onClose();
        return;
      }
      await load();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setActionBusy("");
    }
  };

  return (
    <Drawer
      onClose={onClose}
      width="wide"
      closeOnEsc={false}
      className="kb-drawer"
      ariaLabel="制度详情"
      eyebrow={
        detail ? (
          <>
            <span className={STATUS_BADGE[detail.status]}>{detail.status_label}</span>
            {detail.category_label}
            {detail.supplier ? ` · ${detail.supplier}` : ""}
          </>
        ) : null
      }
      title={detail?.title}
      sub={
        detail ? (
          <div className="kb-drawer__meta">
            <span>{detail.doc_no || "未填编号"}</span>
            <span>{detail.version}</span>
            <span>更新 {fmtDate(detail.updated_at)}</span>
            <span>
              有效{" "}
              {detail.effective_from
                ? `${fmtDate(detail.effective_from)} 至 ${detail.effective_to ? fmtDate(detail.effective_to) : "长期"}`
                : "未设置"}
            </span>
            {detail.source_filename ? <span>来源 {detail.source_filename}</span> : null}
          </div>
        ) : null
      }
      subhead={
        detail ? (
          <>
            {error ? (
              <div className="kba-parse-error">
                <p>{error}</p>
              </div>
            ) : null}

            {!editing ? (
              <div className="kba-actions">
                {detail.status === "draft" ? (
                  <button
                    type="button"
                    className="adm-btn adm-btn--ok"
                    disabled={actionBusy !== ""}
                    onClick={() => void runAction("publish")}
                  >
                    {actionBusy === "publish" ? "上架中…" : "上架"}
                  </button>
                ) : null}
                {detail.status !== "queued" && detail.status !== "parsing" ? (
                  <button
                    type="button"
                    className={detail.status === "published" ? "adm-btn adm-btn--primary" : "adm-btn"}
                    onClick={beginEdit}
                  >
                    {detail.status === "published" ? "更新" : "编辑"}
                  </button>
                ) : null}
                {detail.status === "published" ? (
                  <button
                    type="button"
                    className="adm-btn"
                    disabled={actionBusy !== ""}
                    onClick={() => void runAction("offline")}
                  >
                    {actionBusy === "offline" ? "下架中…" : "下架"}
                  </button>
                ) : null}
                {detail.status === "failed" || (detail.status === "draft" && detail.source_filename) ? (
                  <button
                    type="button"
                    className="adm-btn"
                    disabled={actionBusy !== ""}
                    onClick={() => void runAction("reparse")}
                  >
                    {actionBusy === "reparse" ? "重新解析中…" : "重新解析"}
                  </button>
                ) : null}
                <button
                  type="button"
                  className="adm-btn adm-btn--danger"
                  disabled={actionBusy !== ""}
                  onClick={() => void runAction("delete")}
                >
                  删除
                </button>
                {detail.draft_of_id ? (
                  <span className="kba-actions__hint">这是新版本，上架后才会替换在架版本</span>
                ) : null}
                {detail.status === "draft" && detail.published_at ? (
                  <span className="kba-actions__hint">这本已退回未上架，版本和内容没动，可随时再上架</span>
                ) : null}
              </div>
            ) : null}

            {detail.status === "failed" && detail.parse_error ? (
              <div className="kba-parse-error">
                <strong>解析失败</strong>
                <p>{detail.parse_error}</p>
              </div>
            ) : null}
          </>
        ) : null
      }
      bodyClassName="kb-drawer__body"
      flush
      footer={
        editing ? (
          <div className="kba-savebar">
            <label className="kba-field kba-field--inline">
              <span>新版本号</span>
              <input value={draftVersion} onChange={(event) => setDraftVersion(event.target.value)} />
            </label>
            <label className="kba-field kba-field--note">
              <span>更改说明（≥5 字）</span>
              <input
                value={changeNote}
                onChange={(event) => setChangeNote(event.target.value)}
                placeholder="如：补充温泉设备检修的退款时限"
              />
            </label>
            <div className="kba-savebar__right">
              {saveError ? <span className="kba-error">{saveError}</span> : null}
              <button type="button" className="adm-btn" disabled={saving} onClick={() => setEditing(false)}>
                取消
              </button>
              <button type="button" className="adm-btn adm-btn--primary" disabled={saving} onClick={() => void save()}>
                {saving ? "保存中…" : "保存"}
              </button>
            </div>
          </div>
        ) : null
      }
    >
      {loading ? (
        <SkeletonForm rows={6} label="正在打开文档" />
      ) : error && !detail ? (
        <div className="kb-drawer__loading">
          <p>{error}</p>
          <button type="button" className="adm-btn" onClick={onClose}>
            关闭
          </button>
        </div>
      ) : detail ? (
        editing ? (
          <>
            <div className="kba-editor">
              <div className="kba-editor__head">
                <span>编辑正文（Markdown）</span>
                <span>{draftText.length} 字</span>
              </div>
              <textarea
                className="kba-editor__area"
                value={draftText}
                onChange={(event) => setDraftText(event.target.value)}
                spellCheck={false}
              />
            </div>
            <aside className="kba-live-diff">
              <div className="kba-live-diff__head">
                <strong>改动对比</strong>
                <span>
                  +{addedCount} / −{removedCount}
                </span>
              </div>
              <div className="kba-live-diff__list">
                {diff.map((line, index) =>
                  line.type === "gap" ? (
                    <div className="kba-diff-gap" key={`g${index}`}>
                      {line.text}
                    </div>
                  ) : (
                    <div className={`kba-diff-line is-${line.type}`} key={`l${index}`}>
                      <span className="kba-diff-sign">
                        {line.type === "add" ? "+" : line.type === "del" ? "−" : " "}
                      </span>
                      <span>{line.text || "\u00a0"}</span>
                    </div>
                  ),
                )}
              </div>
            </aside>
          </>
        ) : (
          <div className="kba-reader">
            <div className="kba-reader__doc kb-doc">{renderMarkdown(detail.content)}</div>
          </div>
        )
      ) : null}
    </Drawer>
  );
}
