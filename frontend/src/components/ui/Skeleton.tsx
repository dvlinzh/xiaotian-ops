import type { CSSProperties, ReactNode } from "react";

type Length = number | string;

function toLength(value: Length | undefined): string | undefined {
  if (value == null) return undefined;
  return typeof value === "number" ? `${value}px` : value;
}

/** 骨架块：唯一的原子。宽高只传数字或 CSS 长度，颜色和动画由样式层统一。 */
export function Skeleton({
  w,
  h,
  shape = "block",
  className,
  style: extraStyle,
}: {
  w?: Length;
  h?: Length;
  shape?: "block" | "text" | "title" | "circle" | "pill" | "button" | "chip" | "num";
  className?: string;
  style?: CSSProperties;
}) {
  const style: CSSProperties = { ...extraStyle };
  const width = toLength(w);
  const height = toLength(h);
  if (width) style.width = width;
  if (height) style.height = height;
  return (
    <span
      className={`skl skl--${shape}${className ? ` ${className}` : ""}`}
      style={style}
      aria-hidden="true"
    />
  );
}

/** 多行文字占位：最后一行短一截，读起来像段落。 */
export function SkeletonText({
  lines = 3,
  widths,
  className,
}: {
  lines?: number;
  widths?: Length[];
  className?: string;
}) {
  return (
    <span className={`skl-stack${className ? ` ${className}` : ""}`} aria-hidden="true">
      {Array.from({ length: lines }).map((_, index) => (
        <Skeleton
          key={index}
          shape="text"
          w={widths?.[index] ?? (index === lines - 1 ? "64%" : "100%")}
        />
      ))}
    </span>
  );
}

export function SkeletonCircle({ size = 40, className }: { size?: number; className?: string }) {
  return <Skeleton shape="circle" w={size} h={size} className={className} />;
}

function Status({
  label,
  className = "",
  children,
}: {
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={className} role="status" aria-live="polite" aria-busy="true">
      <span className="skl-sr">{label}</span>
      {children}
    </div>
  );
}

function tableGridStyle(cols: number): CSSProperties {
  return { "--skl-cols": cols } as CSSProperties;
}

/** 表体骨架：放在已有 table / tbody 里，保留真实表头。 */
export function SkeletonTableRows({ rows = 8, cols = 6 }: { rows?: number; cols?: number }) {
  return (
    <>
      {Array.from({ length: rows }).map((_, row) => (
        <tr key={row} className="skl-tr" aria-hidden="true">
          {Array.from({ length: cols }).map((__, col) => (
            <td key={col}>
              <Skeleton shape="text" w={col === 0 ? "72%" : "86%"} />
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** 整张表骨架：带表头，不带外层卡片。 */
export function SkeletonTable({
  rows = 8,
  cols = 6,
  head = true,
  className,
}: {
  rows?: number;
  cols?: number;
  head?: boolean;
  className?: string;
}) {
  const style = tableGridStyle(cols);
  return (
    <div className={`skl-table${className ? ` ${className}` : ""}`} aria-hidden="true">
      {head ? (
        <div className="skl-table__head" style={style}>
          {Array.from({ length: cols }).map((_, col) => (
            <Skeleton key={col} shape="text" w={col === 0 ? "56%" : "44%"} />
          ))}
        </div>
      ) : null}
      {Array.from({ length: rows }).map((_, row) => (
        <div className="skl-table__row" style={style} key={row}>
          {Array.from({ length: cols }).map((__, col) => (
            <Skeleton key={col} shape="text" w={col === 0 ? "72%" : "86%"} />
          ))}
        </div>
      ))}
    </div>
  );
}

function listBody(rows: number, height: Length) {
  return (
    <div className="skl-list">
      {Array.from({ length: rows }).map((_, index) => (
        <Skeleton key={index} h={height} />
      ))}
    </div>
  );
}

/** 行列表骨架：放在已有的列表面板里，外框与工具条保持真实。 */
export function SkeletonList({
  rows = 8,
  height = 44,
  label = "正在加载列表",
  className,
}: {
  rows?: number;
  height?: Length;
  label?: string;
  className?: string;
}) {
  return (
    <Status label={label} className={`skl-list-wrap${className ? ` ${className}` : ""}`}>
      {listBody(rows, height)}
    </Status>
  );
}

function cardsBody(count: number) {
  return (
    <div className="skl-cards">
      {Array.from({ length: count }).map((_, index) => (
        <div className="skl-card skl-cards__card" key={index}>
          <Skeleton shape="title" w="55%" />
          <SkeletonText lines={2} />
          <Skeleton shape="chip" w={88} />
        </div>
      ))}
    </div>
  );
}

/** 卡片网格：看板、提供商、评分器、知识库管理共用。 */
export function SkeletonCards({
  count = 6,
  label = "正在加载卡片",
  className,
}: {
  count?: number;
  label?: string;
  className?: string;
}) {
  return (
    <Status label={label} className={className ?? ""}>
      {cardsBody(count)}
    </Status>
  );
}

function booksBody(count: number) {
  return (
    <div className="skl-books">
      {Array.from({ length: count }).map((_, index) => (
        <div className="skl-book" key={index}>
          <Skeleton className="skl-book__cover" />
          <Skeleton shape="text" w="82%" />
          <Skeleton shape="text" w="52%" />
        </div>
      ))}
    </div>
  );
}

/** 书架：知识库这类 4:5 书封的页面用这一套。 */
export function SkeletonBooks({
  count = 8,
  label = "正在加载书架",
}: {
  count?: number;
  label?: string;
}) {
  return <Status label={label}>{booksBody(count)}</Status>;
}

function formBody(rows: number) {
  return (
    <div className="skl-fields">
      {Array.from({ length: rows }).map((_, index) => (
        <div className="skl-field" key={index}>
          <Skeleton shape="text" w="58%" />
          <Skeleton h={40} />
        </div>
      ))}
    </div>
  );
}

/** 表单 / 设置页骨架：标签在左、控件在右，一行一个字段。 */
export function SkeletonForm({
  rows = 4,
  label = "正在加载表单",
  className,
}: {
  rows?: number;
  label?: string;
  className?: string;
}) {
  return (
    <Status label={label} className={`skl-card${className ? ` ${className}` : ""}`}>
      {formBody(rows)}
    </Status>
  );
}

function detailBody(rows: number) {
  return (
    <div className="skl-detail">
      <div className="skl-card">
        <Skeleton shape="title" w="38%" />
        <div style={{ height: 10 }} />
        <SkeletonText lines={2} />
        <div style={{ height: 12 }} />
        <div className="skl-inline">
          <Skeleton shape="chip" w={76} />
          <Skeleton shape="chip" w={92} />
          <Skeleton shape="chip" w={64} />
        </div>
      </div>
      <div className="skl-split">
        <div className="skl-card">
          <Skeleton shape="title" w="30%" />
          <div className="skl-list" style={{ marginTop: 16 }}>
            {Array.from({ length: rows }).map((_, index) => (
              <Skeleton key={index} h={46} />
            ))}
          </div>
        </div>
        <div className="skl-card">
          <Skeleton shape="title" w="46%" />
          <div className="skl-list" style={{ marginTop: 16 }}>
            {Array.from({ length: Math.max(2, rows - 1) }).map((_, index) => (
              <Skeleton key={index} h={40} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

/** 详情 / 发布页骨架：头卡 + 左右分栏。 */
export function SkeletonDetail({
  rows = 4,
  label = "正在加载详情",
  className,
}: {
  rows?: number;
  label?: string;
  className?: string;
}) {
  return (
    <Status label={label} className={className ?? ""}>
      {detailBody(rows)}
    </Status>
  );
}

function workbenchBody() {
  return (
    <div className="skl-workbench">
      <div className="skl-workbench__col">
        <Skeleton className="skl-workbench__bar" />
        {listBody(6, 58)}
      </div>
      <div className="skl-workbench__col">
        <Skeleton className="skl-workbench__bar" />
        <div className="skl-stack" style={{ flex: 1, padding: "24px 8%" }}>
          <Skeleton h={54} w="58%" />
          <Skeleton h={72} w="72%" style={{ alignSelf: "flex-end" }} />
          <Skeleton h={54} w="46%" />
          <Skeleton h={88} w="64%" />
          <Skeleton h={54} w="52%" />
        </div>
        <Skeleton className="skl-workbench__bar" />
      </div>
      <div className="skl-workbench__col">
        <Skeleton className="skl-workbench__bar" />
        <div className="skl-card">
          <Skeleton shape="title" w="42%" />
          <div style={{ height: 12 }} />
          <SkeletonText lines={3} />
        </div>
        <div className="skl-card">
          <Skeleton shape="title" w="52%" />
          <div style={{ height: 12 }} />
          <SkeletonText lines={4} />
        </div>
      </div>
    </div>
  );
}

/** 工作台三栏骨架：队列 / 对话 / 会话信息。 */
export function SkeletonWorkbench({ label = "正在加载工作台" }: { label?: string }) {
  return <Status label={label}>{workbenchBody()}</Status>;
}

export type SkeletonPreset = "table" | "cards" | "books" | "form" | "detail" | "workbench";

function panelBody(preset: SkeletonPreset, rows: number, cols: number) {
  if (preset === "table") {
    return (
      <>
        <div className="skl-toolbar">
          <Skeleton className="skl-toolbar__search" h={40} />
          <Skeleton shape="chip" w={88} />
          <Skeleton shape="chip" w={72} />
          <Skeleton shape="chip" w={96} />
          <Skeleton className="skl-toolbar__end" shape="button" w={104} />
        </div>
        <SkeletonTable rows={rows} cols={cols} />
      </>
    );
  }
  if (preset === "cards") return cardsBody(Math.max(3, Math.round(rows / 1.5)));
  if (preset === "books") return booksBody(Math.max(6, rows));
  if (preset === "form") return formBody(rows);
  if (preset === "workbench") return workbenchBody();
  return detailBody(rows);
}

/** 页内区块骨架：页面自己的标题栏保留，只替换内容区。 */
export function PanelSkeleton({
  preset = "detail",
  rows = 8,
  cols = 6,
  label = "正在加载内容",
  className,
}: {
  preset?: SkeletonPreset;
  rows?: number;
  cols?: number;
  label?: string;
  className?: string;
}) {
  return (
    <Status label={label} className={`skl-panel${className ? ` ${className}` : ""}`}>
      {panelBody(preset, rows, cols)}
    </Status>
  );
}

/** 路由级骨架：带页头，用在 Suspense 兜底和整页首次加载。 */
export function PageSkeleton({
  preset = "detail",
  rows = 8,
  cols = 6,
  label = "正在加载页面",
  className,
}: {
  preset?: SkeletonPreset;
  rows?: number;
  cols?: number;
  label?: string;
  className?: string;
}) {
  return (
    <Status label={label} className={`skl-page${className ? ` ${className}` : ""}`}>
      <div className="skl-page__head">
        <Skeleton shape="title" w={180} />
        <Skeleton shape="text" w={320} />
      </div>
      <div className="skl-panel">{panelBody(preset, rows, cols)}</div>
    </Status>
  );
}

/** 已有数据后再次加载：只留一条“刷新中”，不切回骨架、不跳版。 */
export function RefreshHint({
  show = true,
  label = "刷新中…",
}: {
  show?: boolean;
  label?: string;
}) {
  if (!show) return null;
  return (
    <div className="skl-refresh-row">
      <span className="skl-refresh" role="status" aria-live="polite">
        {label}
      </span>
    </div>
  );
}

/** 统一出口：无数据时显示骨架，有数据时显示内容；刷新时保留内容并提示。 */
export function SkeletonGate({
  loading,
  refreshing = false,
  preset = "detail",
  rows,
  cols,
  label = "正在加载…",
  refreshLabel = "刷新中…",
  children,
}: {
  loading: boolean;
  refreshing?: boolean;
  preset?: SkeletonPreset;
  rows?: number;
  cols?: number;
  label?: string;
  refreshLabel?: string;
  children: ReactNode;
}) {
  if (loading) {
    return (
      <PanelSkeleton
        preset={preset}
        rows={rows}
        cols={cols}
        label={label}
      />
    );
  }
  return (
    <>
      <RefreshHint show={refreshing} label={refreshLabel} />
      {children}
    </>
  );
}
