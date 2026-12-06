import type { CSSProperties } from "react";

import "../../styles/book.css";

/** 书封颜色按品类取，只做区分，不表达状态。 */
export const BOOK_COLORS: Record<string, string> = {
  general: "#465768",
  scenic: "#5d7062",
  study: "#8a6b4a",
  show: "#6a5a74",
  hotel: "#7a6757",
};

export function fmtBookDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 10);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

type BookCoverProps = {
  title: string;
  docNo?: string | null;
  categoryLabel: string;
  version: string;
  updatedAt?: string | null;
  supplier?: string | null;
  category?: string;
  /** 新版本未读红点（知识库前台） */
  hasUpdate?: boolean;
  /** 书封右上角状态角标（知识库管理） */
  stateLabel?: string | null;
  stateTone?: "published" | "draft" | "parsing" | "queued" | "failed" | null;
  /** 已发布但挂着草稿 */
  hasDraft?: boolean;
  onClick: () => void;
};

export function BookCover({
  title,
  docNo,
  categoryLabel,
  version,
  updatedAt,
  supplier,
  category,
  hasUpdate,
  stateLabel,
  stateTone,
  hasDraft,
  onClick,
}: BookCoverProps) {
  const showState = Boolean(stateLabel) && stateTone !== "published";
  return (
    <button
      type="button"
      className={`kb-book${hasUpdate ? " has-update" : ""}`}
      onClick={onClick}
      aria-label={`${title} ${version}${hasUpdate ? "，有更新未查看" : ""}${
        stateLabel ? `，${stateLabel}` : ""
      }`}
    >
      <span
        className="kb-book__face"
        style={{ "--book": BOOK_COLORS[category ?? "general"] ?? "#465768" } as CSSProperties}
      >
        <span className="kb-book__top">
          <span className="kb-book__no">{docNo || "未编号"}</span>
          {hasUpdate ? <span className="kb-book__dot" title="有新版本，还没看过" /> : null}
        </span>
        {showState ? (
          <span className={`kb-book__state kb-book__state--${stateTone}`}>{stateLabel}</span>
        ) : null}
        <span className="kb-book__cat">
          {categoryLabel}
          {supplier ? " · 供应商" : ""}
        </span>
        <span className="kb-book__title">{title}</span>
        <span className="kb-book__brand">天天周末 · 平台制度</span>
        <span className="kb-book__foot">
          <span className="kb-book__version">
            {version}
            {hasDraft ? " · 有草稿" : ""}
          </span>
          <span className="kb-book__date">{fmtBookDate(updatedAt)} 更新</span>
        </span>
      </span>
      {supplier ? <span className="kb-book__tag">供应商细则</span> : null}
    </button>
  );
}

export function AddBook({
  label = "新增制度",
  hint,
  onClick,
}: {
  label?: string;
  hint?: string;
  onClick: () => void;
}) {
  return (
    <button type="button" className="kb-add" onClick={onClick} aria-label={label}>
      <span className="kb-add__plus" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
          <path d="M12 5v14M5 12h14" />
        </svg>
      </span>
      <span className="kb-add__label">{label}</span>
      {hint ? <span className="kb-add__hint">{hint}</span> : null}
    </button>
  );
}
