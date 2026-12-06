// 引用制度选择器：从知识库已发布的制度里挑，支持输入筛选、多选。
//
// 选中的是「制度名」（规则引擎按回复或检索引用里的标题/编号匹配）；
// 库里临时没有的制度也允许直接回车引用，老数据里的手填写法不被堵死。
import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { api } from "../../api";
import "./policypicker.css";

export type PolicyDoc = {
  id: number;
  doc_no: string;
  title: string;
  version: string;
  category_label: string;
};

type Props = {
  /** 选中的制度名（也兼容历史数据里的制度编号） */
  value: string[];
  onChange: (next: string[]) => void;
  placeholder?: string;
  ariaLabel?: string;
  disabled?: boolean;
};

/** 制度库全站共用一份：组件多处挂载也只请求一次，失败后下次打开可重试。 */
const cache: {
  docs: PolicyDoc[] | null;
  request: Promise<PolicyDoc[]> | null;
} = { docs: null, request: null };

function loadDocs(): Promise<PolicyDoc[]> {
  if (cache.docs) return Promise.resolve(cache.docs);
  if (!cache.request) {
    cache.request = api
      .getKnowledgeDocs()
      .then((resp) => {
        const docs: PolicyDoc[] = (resp.docs ?? []).map((doc) => ({
          id: doc.id,
          doc_no: doc.doc_no,
          title: doc.title,
          version: doc.version,
          category_label: doc.category_label ?? "",
        }));
        cache.docs = docs;
        return docs;
      })
      .catch((err: unknown) => {
        cache.request = null;
        throw err;
      });
  }
  return cache.request;
}

export default function PolicyPicker({
  value,
  onChange,
  placeholder = "搜索制度名或编号",
  ariaLabel = "引用制度",
  disabled = false,
}: Props) {
  const baseId = useId();
  const listId = `${baseId}-list`;
  const rootRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [docs, setDocs] = useState<PolicyDoc[]>(cache.docs ?? []);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [active, setActive] = useState(0);

  // 第一次展开时才读制度库，平时不占请求
  useEffect(() => {
    if (!open || cache.docs) return;
    let alive = true;
    setLoading(true);
    setLoadError("");
    loadDocs()
      .then((list) => {
        if (alive) setDocs(list);
      })
      .catch((err: unknown) => {
        if (alive) setLoadError(err instanceof Error ? err.message : "制度库没读出来");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open]);

  // 点外面收起；用 click 而不是 pointerdown，避免下拉先收起来、底下的按钮位移导致点空
  useEffect(() => {
    if (!open) return;
    const onDocumentClick = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
        setQuery("");
      }
    };
    document.addEventListener("click", onDocumentClick);
    return () => document.removeEventListener("click", onDocumentClick);
  }, [open]);

  /** 制度名 / 编号 → 制度，用于把历史编号还原成可读标题 */
  const docByText = useMemo(() => {
    const map = new Map<string, PolicyDoc>();
    docs.forEach((doc) => {
      map.set(doc.title, doc);
      map.set(doc.doc_no, doc);
    });
    return map;
  }, [docs]);

  const labelOf = (text: string) => docByText.get(text)?.title ?? text;

  const needle = query.trim().toLowerCase();
  const options = useMemo(() => {
    if (!needle) return docs;
    return docs.filter((doc) =>
      [doc.title, doc.doc_no, doc.category_label, doc.version].some((text) =>
        text.toLowerCase().includes(needle),
      ),
    );
  }, [docs, needle]);

  const selected = useMemo(() => new Set(value), [value]);
  const isDocSelected = (doc: PolicyDoc) =>
    selected.has(doc.title) || selected.has(doc.doc_no);

  // 只有「库里一条都没筛到」时才给自由输入：避免把「景区」这种半截词当成制度
  const canCreate = Boolean(needle) && options.length === 0 && !selected.has(query.trim());
  const trimmed = query.trim();

  const toggleDoc = (doc: PolicyDoc) => {
    const rest = value.filter((item) => item !== doc.title && item !== doc.doc_no);
    onChange(rest.length === value.length ? [...value, doc.title] : rest);
    setQuery("");
    // 选完不默认高亮第一条：再按回车不会误加一条，要键盘选就先按方向键
    setActive(-1);
    inputRef.current?.focus();
  };

  const addFreeText = () => {
    if (!canCreate) return;
    onChange([...value, trimmed]);
    setQuery("");
    setActive(-1);
    inputRef.current?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((prev) => Math.min(prev + 1, Math.max(options.length + (canCreate ? 1 : 0) - 1, 0)));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      setActive((prev) => Math.max(prev - 1, 0));
      return;
    }
    if (event.key === "Enter") {
      if (!open) {
        setOpen(true);
        return;
      }
      event.preventDefault();
      if (active >= 0 && active < options.length) toggleDoc(options[active]);
      else if (canCreate) addFreeText();
      return;
    }
    if (event.key === "Escape") {
      if (open) {
        event.preventDefault();
        setOpen(false);
        setQuery("");
      }
      return;
    }
    if (event.key === "Backspace" && !query && value.length) {
      onChange(value.slice(0, -1));
    }
  };

  const activeId = !open
    ? undefined
    : active >= 0 && active < options.length
      ? `${listId}-${options[active]?.id}`
      : canCreate && active === options.length
        ? `${listId}-create`
        : undefined;

  return (
    <div
      className={`pol-pick${open ? " is-open" : ""}${disabled ? " is-disabled" : ""}`}
      ref={rootRef}
      onBlur={(event) => {
        // Tab 去下一个控件时收起，别把下面的表单一直顶着
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          setOpen(false);
          setQuery("");
        }
      }}
    >
      <div
        className="pol-pick__control"
        onClick={(event) => {
          if (disabled) return;
          if ((event.target as HTMLElement).closest("button")) return;
          inputRef.current?.focus();
          setOpen(true);
        }}
      >
        {value.map((item) => {
          const label = labelOf(item);
          const doc = docByText.get(item);
          return (
            <span
              className="pol-pick__chip"
              key={item}
              title={doc ? `${doc.title} · ${doc.doc_no}` : item}
            >
              <span className="pol-pick__chip-text">{label}</span>
              {disabled ? null : (
                <button
                  type="button"
                  className="pol-pick__chip-x"
                  aria-label={`移除 ${label}`}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={(event) => {
                    event.stopPropagation();
                    onChange(value.filter((next) => next !== item));
                  }}
                >
                  ×
                </button>
              )}
            </span>
          );
        })}
        <input
          ref={inputRef}
          className="pol-pick__input"
          value={query}
          placeholder={value.length ? "" : placeholder}
          aria-label={ariaLabel}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          aria-activedescendant={activeId}
          disabled={disabled}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
            setOpen(true);
          }}
          onFocus={() => {
            if (!disabled) {
              setOpen(true);
              setActive(0);
            }
          }}
          onKeyDown={onKeyDown}
        />
        <span className="pol-pick__caret" aria-hidden="true">
          ▾
        </span>
      </div>

      {open ? (
        <div
          className="pol-pick__menu"
          id={listId}
          role="listbox"
          aria-label={ariaLabel}
          aria-multiselectable="true"
          tabIndex={-1}
        >
          {loading ? <p className="pol-pick__state">正在读制度库…</p> : null}
          {loadError ? (
            <p className="pol-pick__state pol-pick__state--bad">
              制度库没读出来：{loadError}。仍可直接输入后回车引用。
            </p>
          ) : null}
          {!loading && !loadError && options.length === 0 ? (
            <p className="pol-pick__state">没有匹配的制度。</p>
          ) : null}

          {options.map((doc, index) => {
            const picked = isDocSelected(doc);
            return (
              <button
                type="button"
                role="option"
                aria-selected={picked}
                key={doc.id}
                id={`${listId}-${doc.id}`}
                tabIndex={-1}
                className={`pol-pick__opt${index === active ? " is-active" : ""}${
                  picked ? " is-selected" : ""
                }`}
                onMouseEnter={() => setActive(index)}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => toggleDoc(doc)}
              >
                <span className="pol-pick__check" aria-hidden="true">
                  {picked ? "✓" : ""}
                </span>
                <span className="pol-pick__optbody">
                  <span className="pol-pick__opttitle">{doc.title}</span>
                  <span className="pol-pick__optmeta">
                    {doc.doc_no}
                    {doc.version ? ` · ${doc.version}` : ""}
                    {doc.category_label ? ` · ${doc.category_label}` : ""}
                  </span>
                </span>
              </button>
            );
          })}

          {canCreate ? (
            <button
              type="button"
              role="option"
              aria-selected={false}
              id={`${listId}-create`}
              tabIndex={-1}
              className={`pol-pick__create${active === options.length ? " is-active" : ""}`}
              onMouseEnter={() => setActive(options.length)}
              onMouseDown={(event) => event.preventDefault()}
              onClick={addFreeText}
            >
              引用「{trimmed}」
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
