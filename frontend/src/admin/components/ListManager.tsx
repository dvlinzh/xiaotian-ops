// 列表管理器：管理后台所有「记录列表页」共用的唯一外壳。
// 结构固定为：面板 → 工具条（搜索 / 选择器 / 状态胶囊 / 右侧清除）→ 列表或表格 → 底栏（计数 + 翻页）。
// 页面只提供数据与行内容，不再自己写搜索框、筛选器外观与分页条。
import { useEffect, useState, type ReactNode } from "react";

import "./list-manager.css";

/** 全站列表每页条数：分页行为与文案只认这一个常量。 */
export const LIST_PAGE_SIZE = 12;

/** 输入防抖：停下 260ms 再筛，打字时列表不跟着跳。 */
export function useDebouncedValue<T>(value: T, delay = 260): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/** 列表面板：一张白卡装下工具条、内容与底栏。 */
export function ListPanel({
  label,
  className,
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={`adm-lm${className ? ` ${className}` : ""}`} aria-label={label}>
      {children}
    </section>
  );
}

/** 可选卡头：只有「标题 + 数量 + 主操作」的列表才需要，带筛选的列表直接上工具条。 */
export function ListHead({
  title,
  count,
  actions,
}: {
  title: string;
  count?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="adm-lm__head">
      <h2 className="adm-lm__title">
        {title}
        {count ? <em>{count}</em> : null}
      </h2>
      {actions ? <div className="adm-lm__head-actions">{actions}</div> : null}
    </div>
  );
}

/** 工具条：左侧一排筛选，右侧放清除或页面级动作。 */
export function ListToolbar({ children, end }: { children: ReactNode; end?: ReactNode }) {
  return (
    <div className="adm-lm__bar">
      <div className="adm-lm__filters">{children}</div>
      {end ? <div className="adm-lm__end">{end}</div> : null}
    </div>
  );
}

/** 关键词搜索：宽度、边框、焦点环全站一致。 */
export function ListSearch({
  value,
  onChange,
  placeholder,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  label: string;
}) {
  return (
    <input
      className="adm-lm__search"
      type="search"
      value={value}
      placeholder={placeholder}
      aria-label={label}
      autoComplete="off"
      spellCheck={false}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

/** 下拉筛选：第一项固定是「全部…」，页面只传实际选项。 */
export function ListSelect({
  value,
  onChange,
  options,
  allLabel,
  label,
}: {
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  allLabel?: string;
  label: string;
}) {
  return (
    <select
      className="adm-lm__select"
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    >
      {allLabel ? <option value="">{allLabel}</option> : null}
      {options.map((item) => (
        <option key={item.value} value={item.value}>
          {item.label}
        </option>
      ))}
    </select>
  );
}

/** 状态胶囊：切换视图用，不带「全部」，数量跟在标签后面。 */
export function ListTabs<T extends string>({
  items,
  value,
  onChange,
  label,
}: {
  items: { key: T; label: string; count?: number }[];
  value: T;
  onChange: (value: T) => void;
  label: string;
}) {
  return (
    <div className="adm-lm__tabs" role="tablist" aria-label={label}>
      {items.map((item) => (
        <button
          key={item.key}
          type="button"
          role="tab"
          aria-selected={value === item.key}
          className={`adm-lm__tab${value === item.key ? " is-on" : ""}`}
          onClick={() => onChange(item.key)}
        >
          {item.label}
          {typeof item.count === "number" ? <em>{item.count}</em> : null}
        </button>
      ))}
    </div>
  );
}

/** 单个日期筛选：与搜索框同高，原生日期控件。 */
export function ListDate({
  value,
  onChange,
  label,
  min,
  max,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  min?: string;
  max?: string;
}) {
  return (
    <input
      className="adm-lm__date"
      type="date"
      value={value}
      min={min || undefined}
      max={max || undefined}
      aria-label={label}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

/** 一条已生效的筛选：字段名 + 值 + 单独的移除动作。 */
export type ListFilterChip = {
  key: string;
  label: string;
  value: string;
  onRemove: () => void;
};

/** 已生效筛选：一条条件一颗胶囊，各自带叉可单独去掉；整排在有条件时才出现。 */
export function ListFilterChips({
  items,
  onClearAll,
}: {
  items: ListFilterChip[];
  onClearAll?: () => void;
}) {
  if (!items.length) return null;
  return (
    <div className="adm-lm__active" role="group" aria-label="已生效的筛选">
      <div className="adm-lm__chips">
        {items.map((item) => (
          <span key={item.key} className="adm-lm__chip" title={`${item.label}：${item.value}`}>
            <span className="adm-lm__chip-label">{item.label}</span>
            <span className="adm-lm__chip-value">{item.value}</span>
            <button
              type="button"
              className="adm-lm__chip-x"
              aria-label={`去掉筛选：${item.label} ${item.value}`}
              onClick={item.onRemove}
            >
              <svg
                viewBox="0 0 24 24"
                width="14"
                height="14"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                aria-hidden="true"
              >
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          </span>
        ))}
      </div>
      {onClearAll ? (
        <button type="button" className="adm-lm__chip-clear" onClick={onClearAll}>
          清除全部
        </button>
      ) : null}
    </div>
  );
}

/** 清除筛选：有任何条件时才出现，始终在工具条右端。 */
export function ListClear({
  active,
  onClick,
  children = "清除筛选",
}: {
  active: boolean;
  onClick: () => void;
  children?: ReactNode;
}) {
  if (!active) return null;
  return (
    <button type="button" className="adm-lm__clear" onClick={onClick}>
      {children}
    </button>
  );
}

/** 列表空态：行式列表用。 */
export function ListEmpty({ children }: { children: ReactNode }) {
  return <p className="adm-lm__empty">{children}</p>;
}

/** 列表空态：表格用，占满整行。 */
export function ListEmptyRow({ colSpan, children }: { colSpan: number; children: ReactNode }) {
  return (
    <tr>
      <td colSpan={colSpan} className="adm-lm__empty-cell">
        {children}
      </td>
    </tr>
  );
}

/** 表格列表：一行一条记录，表头吸顶、整表可横向滚动。
 *  widths 与列一一对应，0 表示这一列吃掉剩余宽度；minWidth 保证窄屏可读。 */
export function ListTable({
  widths,
  label,
  minWidth,
  children,
}: {
  widths: number[];
  label: string;
  minWidth?: number;
  children: ReactNode;
}) {
  return (
    <div className="adm-lm__tablewrap">
      <table
        className="adm-table adm-lm__table"
        aria-label={label}
        style={minWidth ? { minWidth } : undefined}
      >
        <colgroup>
          {widths.map((width, index) => (
            <col key={index} style={width ? { width } : undefined} />
          ))}
        </colgroup>
        {children}
      </table>
    </div>
  );
}

/** 底栏：左侧「共 N 条 / 筛出 X / Y 条」，右侧上一页 · 第 x / y 页 · 下一页。 */
export function ListFooter({
  total,
  filtered,
  page,
  pageCount,
  onPage,
  pageSize = LIST_PAGE_SIZE,
  pageSizeOptions,
  onPageSize,
  unit = "条",
}: {
  total: number;
  filtered?: number;
  page: number;
  pageCount: number;
  onPage: (page: number) => void;
  pageSize?: number;
  pageSizeOptions?: number[];
  onPageSize?: (pageSize: number) => void;
  unit?: string;
}) {
  const shown = filtered ?? total;
  const showSizePicker = Boolean(pageSizeOptions?.length && onPageSize);
  const summary =
    shown === total
      ? `共 ${total} ${unit}${showSizePicker ? "" : ` · 每页 ${pageSize} ${unit}`}`
      : `筛出 ${shown} / ${total} ${unit}${showSizePicker ? "" : ` · 每页 ${pageSize} ${unit}`}`;

  return (
    <div className="adm-lm__foot">
      <span className="adm-lm__count">{summary}</span>
      <div className="adm-lm__pager">
        {showSizePicker ? (
          <label className="adm-lm__size">
            每页
            <select
              value={pageSize}
              aria-label="每页条数"
              onChange={(event) => onPageSize?.(Number(event.target.value))}
            >
              {pageSizeOptions?.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
            {unit}
          </label>
        ) : null}
        {pageCount > 1 ? (
          <>
            <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)}>
              上一页
            </button>
            <span className="adm-lm__pos">
              第 {page} / {pageCount} 页
            </span>
            <button type="button" disabled={page >= pageCount} onClick={() => onPage(page + 1)}>
              下一页
            </button>
          </>
        ) : null}
      </div>
    </div>
  );
}
