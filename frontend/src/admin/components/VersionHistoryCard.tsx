import type { ReactNode } from "react";

export type VersionHistoryMetric = {
  label: string;
  value: ReactNode;
};

export type VersionHistoryItem = {
  key: string | number;
  /** 已格式化的上线时间 */
  time: string;
  /** 版本号，如 V6；没有就不显示 */
  version?: string;
  /** 右侧标记，如「上一版」 */
  badge?: string;
  /** 三个数值（检索参数用） */
  metrics?: VersionHistoryMetric[];
  /** 没有 metrics 时显示的摘要内容 */
  summary?: ReactNode;
  who?: string;
  actionLabel?: string;
  actionTitle?: string;
  actionDisabled?: boolean;
  actionLoading?: boolean;
  onAction: () => void;
};

type Props = {
  title?: string;
  limit: number;
  subtitle: string;
  empty: string;
  items: VersionHistoryItem[];
  notice?: string;
  error?: string;
};

/**
 * 开发者后台统一的「历史版本」卡片：与检索参数同级，
 * 只展示上线过的版本，回滚只能先存为草稿。
 */
export default function VersionHistoryCard({
  title = "历史版本",
  limit,
  subtitle,
  empty,
  items,
  notice,
  error,
}: Props) {
  return (
    <section className="adm-card dev-history">
      <div className="dev-history__head">
        <h2 className="dev-section-title">{title}</h2>
        <span
          className="dev-history__count"
          title={`最多保留 ${limit} 个上线过的版本`}
        >
          {items.length} / {limit}
        </span>
      </div>
      <p className="dev-section-sub dev-history__sub">{subtitle}</p>

      {items.length ? (
        <ol className="dev-history__list">
          {items.map((item) => (
            <li key={item.key} className="dev-history__item">
              <div className="dev-history__top">
                <span className="dev-history__when">
                  <em>上线</em>
                  {item.time}
                </span>
                <span className="dev-history__marks">
                  {item.version ? (
                    <span className="dev-history__version">{item.version}</span>
                  ) : null}
                  {item.badge ? (
                    <span className="dev-history__badge">{item.badge}</span>
                  ) : null}
                </span>
              </div>

              {item.metrics?.length ? (
                <div className="dev-history__nums">
                  {item.metrics.map((metric) => (
                    <span key={metric.label}>
                      <b>{metric.value}</b>
                      <em>{metric.label}</em>
                    </span>
                  ))}
                </div>
              ) : null}

              {item.summary ? (
                <div className="dev-history__summary">{item.summary}</div>
              ) : null}

              <div className="dev-history__foot">
                <span className="dev-history__who">{item.who || "—"}</span>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm dev-history__load"
                  disabled={item.actionDisabled || item.actionLoading}
                  onClick={item.onAction}
                  title={item.actionTitle || "存成草稿，发布后才会生效"}
                >
                  {item.actionLoading
                    ? "存草稿中…"
                    : item.actionLabel || "存为草稿"}
                </button>
              </div>
            </li>
          ))}
        </ol>
      ) : (
        <p className="dev-history__empty">{empty}</p>
      )}

      {notice ? <p className="dev-notice">{notice}</p> : null}
      {error ? <p className="dev-error">{error}</p> : null}
    </section>
  );
}
