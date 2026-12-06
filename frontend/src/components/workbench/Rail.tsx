import { useRef } from "react";
import type { KeyboardEvent } from "react";

import type { ConversationListItem, User } from "../../types";
import { SkeletonList } from "../ui/Skeleton";
import { serverDate } from "./listUtils";
import { AGENT_SEGMENTS, DEFAULT_CATEGORIES, categoryOf, closedToday } from "./queueCategories";

const SUP_SEGMENTS = [
  { key: "active", label: "全部" },
  { key: "waiting", label: "待处理" },
  { key: "overdue", label: "超时" },
  { key: "unassigned", label: "未分配" },
  { key: "closed", label: "历史" },
];

const MODE_LABEL: Record<string, string> = {
  waiting_human: "待处理",
  ai: "AI 接待",
  human: "人工",
  silent: "静默",
  closed: "已关闭",
};

function formatRelative(iso: string | null): string {
  const date = serverDate(iso);
  if (!date) return "";
  const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return "刚刚";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时前`;
  const days = Math.floor(seconds / 86400);
  // 一周内说“几天前”，再久就报日期 —— “37 天”这种读数没人能换算
  if (days < 7) return `${days} 天前`;
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日`;
}

function formatSla(seconds: number, timeoutSeconds: number, overdue: boolean): string {
  const remain = Math.max(0, timeoutSeconds - seconds);
  const mm = Math.floor(remain / 60);
  const ss = String(remain % 60).padStart(2, "0");
  return overdue ? `超时 ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}` : `SLA ${mm}:${ss}`;
}

function stateLabel(item: ConversationListItem): { text: string; cls: string } {
  if (item.overdue) return { text: "超时", cls: "bad" };
  if (item.pending) {
    return { text: item.pending_reason || "待处理", cls: "wait" };
  }
  if (!item.owner && item.handling_mode !== "closed") return { text: "未分配", cls: "unassigned" };
  if (item.handling_mode === "waiting_human") return { text: "待处理", cls: "wait" };
  if (item.handling_mode === "silent") return { text: "静默", cls: "silent" };
  if (item.handling_mode === "ai") return { text: "AI 托管", cls: "ai" };
  if (item.handling_mode === "human") return { text: "人工", cls: "human" };
  return { text: "已关闭", cls: "" };
}

const EMPTY_LABELS: Record<string, string> = {
  active: "暂无进行中会话",
  waiting_human: "暂无待处理",
  ai: "暂无 AI 托管",
  human: "暂无接待中会话",
  closed: "今天还没有关闭的会话",
  waiting: "暂无待处理",
  overdue: "暂无超时会话",
  unassigned: "暂无未分配",
  pending_takeover: "暂无待处理",
  mine: "暂无我的会话",
  pending: "暂无待处理",
  history: "今天还没有关闭的会话",
  default: "暂无待处理或接待中会话",
};

function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  if (total >= 86400) return `${Math.floor(total / 86400)} 天`;
  if (total >= 3600) return `${Math.floor(total / 3600)} 小时 ${Math.floor((total % 3600) / 60)} 分`;
  const mm = Math.floor(total / 60);
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

/** 头像取客户名首字；没留名字的统一给“顾”，别把会话号的首字母当成头像。 */
function initialOf(item: ConversationListItem): string {
  const name = (item.customer_name ?? "").trim();
  return name ? name.slice(0, 1) : "顾";
}

function unreadText(count: number): string {
  return count > 99 ? "99+" : String(count);
}

/** 会话行头像：跟主标题栏同一个规格（40px 圆角方块、浅蓝底），右上角挂未读条数。 */
function ConvAvatar({ item }: { item: ConversationListItem }) {
  const count = item.unread ?? 0;
  return (
    <span
      className="wb-avatar"
      aria-hidden={count > 0 ? undefined : true}
      title={count > 0 ? `顾客连发 ${count} 条未回` : undefined}
    >
      {initialOf(item)}
      {count > 0 ? (
        <span className="wb-unread" aria-label={`${count} 条未回`}>
          {unreadText(count)}
        </span>
      ) : null}
    </span>
  );
}

/** 待处理给等待时长，其余用最后消息相对时间；历史用关闭时间。 */
function queueTime(item: ConversationListItem): string {
  const category = categoryOf(item);
  if (category === "pending_takeover" && item.handling_mode === "waiting_human") {
    return `等待 ${formatDuration(item.waiting_seconds)}`;
  }
  if (category === "history") return formatRelative(item.closed_at ?? item.last_message_at);
  return formatRelative(item.last_message_at);
}

const CLOSE_REASON_LABELS: Record<string, string> = {
  resolved: "已解决",
  customer_withdrew: "顾客撤回",
  duplicate: "重复咨询",
  unreachable: "联系不上",
  other: "其他",
  customer_silent: "顾客沉默超时",
  customer_done: "顾客确认完成",
};

function groupRows(
  items: ConversationListItem[],
  groupBy: "status" | "agent",
): { key: string; label: string; rows: ConversationListItem[] }[] {
  if (groupBy === "agent") {
    const groups = new Map<string, ConversationListItem[]>();
    for (const item of items) {
      const key = item.owner?.name ?? "未分配";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(item);
    }
    return [...groups.entries()]
      .sort(([a, ra], [b, rb]) => {
        if (a === "未分配") return 1;
        if (b === "未分配") return -1;
        return rb.length - ra.length || a.localeCompare(b, "zh");
      })
      .map(([label, rows]) => ({ key: label, label, rows }));
  }
  const order = ["waiting_human", "ai", "human", "closed"];
  const groups = new Map<string, ConversationListItem[]>();
  for (const item of items) {
    if (!groups.has(item.handling_mode)) groups.set(item.handling_mode, []);
    groups.get(item.handling_mode)!.push(item);
  }
  return order
    .filter((mode) => groups.has(mode))
    .map((mode) => ({
      key: mode,
      label: MODE_LABEL[mode] ?? mode,
      rows: groups.get(mode)!,
    }));
}

interface RailProps {
  user: User;
  items: ConversationListItem[];
  visible: ConversationListItem[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  filter: string;
  onFilter: (value: string) => void;
  segment: string;
  onSegment: (value: string) => void;
  supervisor: boolean;
  groupBy: "status" | "agent";
  onGroupBy: (value: "status" | "agent") => void;
  onStatus?: (value: string) => void;
  onLogout: () => void;
  loading?: boolean;
  /** 当前在线状态，用于高亮 */
  status?: string;
}
export default function Rail({
  items,
  visible,
  selectedId,
  onSelect,
  filter,
  onFilter,
  segment,
  onSegment,
  supervisor,
  groupBy,
  onGroupBy,
  onStatus,
  status = "online",
  loading = false,
}: RailProps) {
  const rowRefs = useRef(new Map<string, HTMLButtonElement>());
  const segments = supervisor ? SUP_SEGMENTS : AGENT_SEGMENTS;
  const counts: Record<string, number> = supervisor
    ? {
        active: items.filter((item) => item.handling_mode !== "closed").length,
        waiting: items.filter((item) => item.pending).length,
        overdue: items.filter((item) => item.overdue).length,
        unassigned: items.filter(
          (item) => !item.owner && item.handling_mode !== "closed",
        ).length,
        closed: items.filter((item) => closedToday(item)).length,
      }
    : Object.fromEntries(
        AGENT_SEGMENTS.map((item) => [
          item.key,
          items.filter((row) =>
            item.key === "history" ? closedToday(row) : categoryOf(row) === item.key,
          ).length,
        ]),
      );
  const groups = supervisor ? groupRows(visible, groupBy) : [];
  const onListKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const ids = visible.map((item) => item.session_id);
    if (ids.length === 0) return;
    event.preventDefault();
    const index = selectedId ? ids.indexOf(selectedId) : -1;
    const nextIndex =
      event.key === "ArrowDown"
        ? Math.min(ids.length - 1, index + 1)
        : Math.max(0, index < 0 ? 0 : index - 1);
    const nextId = ids[nextIndex];
    onSelect(nextId);
    rowRefs.current.get(nextId)?.focus();
  };

  return (
    <aside className="wb-rail">
      <div className="wb-queue-head">
        <h2 className="wb-queue-title">会话队列</h2>
      </div>
      <div className="wb-search">
        <input
          value={filter}
          onChange={(event) => onFilter(event.target.value)}
          placeholder="筛选会话"
        />
      </div>
      {supervisor ? (
        <nav className="wb-tabs wb-tabs-supervisor">
          {segments.map((item) => (
            <button
              key={item.key}
              type="button"
              className={`wb-tab ${segment === item.key ? "active" : ""}`}
              title={item.key === "closed" ? "只看今天关闭的会话" : undefined}
              onClick={() => onSegment(item.key)}
            >
              {item.label} <b>{counts[item.key] ?? 0}</b>
            </button>
          ))}
        </nav>
      ) : (
        <nav className="wb-seg" aria-label="会话分段">
          {AGENT_SEGMENTS.map((item) => {
            // 默认视图 = 待处理 + 接待中，两枚都亮着；点开单个才算筛选
            const active =
              segment === "default"
                ? DEFAULT_CATEGORIES.includes(item.key)
                : segment === item.key;
            return (
              <button
                key={item.key}
                type="button"
                className={`wb-seg-item ${active ? "active" : ""}`}
                aria-pressed={active}
                title={item.key === "history" ? "只看今天关闭的会话" : undefined}
                onClick={() => onSegment(active ? "default" : item.key)}
              >
                {item.label}
                <b>{counts[item.key] ?? 0}</b>
              </button>
            );
          })}
        </nav>
      )}
      {supervisor ? (
        <div className="wb-groupby">
          <span>分组</span>
          <button
            type="button"
            className={`wb-gb ${groupBy === "status" ? "active" : ""}`}
            onClick={() => onGroupBy("status")}
          >
            状态
          </button>
          <button
            type="button"
            className={`wb-gb ${groupBy === "agent" ? "active" : ""}`}
            onClick={() => onGroupBy("agent")}
          >
            客服
          </button>
        </div>
      ) : null}
      <div className="wb-list" onKeyDown={onListKeyDown}>
        {loading && items.length === 0 ? (
          <SkeletonList
            rows={4}
            height={58}
            label="正在加载会话"
            className="wb-skel-list"
          />
        ) : visible.length === 0 ? (
          <div className="wb-loading">{EMPTY_LABELS[segment] ?? "暂无会话"}</div>
        ) : supervisor ? (
          groups.map((group) => (
            <div key={group.key}>
              <div className="wb-group">
                <span>{group.label}</span>
                <span>{group.rows.length}</span>
              </div>
              {group.rows.map((item) => {
                const state = stateLabel(item);
                return (
                  <button
                    key={item.session_id}
                    type="button"
                    ref={(element) => {
                      if (element) rowRefs.current.set(item.session_id, element);
                      else rowRefs.current.delete(item.session_id);
                    }}
                    aria-current={selectedId === item.session_id ? "true" : undefined}
                    className={`wb-row ${selectedId === item.session_id ? "active" : ""}`}
                    onClick={() => onSelect(item.session_id)}
                  >
                    <ConvAvatar item={item} />
                    <div className="wb-row-main">
                      <div className="wb-row-top">
                        <span className="wb-name">{item.customer_name ?? "顾客"}</span>
                        <span className="wb-time">{formatRelative(item.last_message_at)}</span>
                      </div>
                      <div className="wb-row-last">
                        <span className="wb-last">{item.last_message || "暂无消息"}</span>
                        {item.handling_mode === "waiting_human" ? (
                          <span className={`wb-sla ${item.overdue ? "bad" : "warn"}`}>
                            {formatSla(
                              item.waiting_seconds,
                              item.wait_timeout_seconds,
                              item.overdue,
                            )}
                          </span>
                        ) : (
                          <span className={`wb-state ${state.cls}`}>{state.text}</span>
                        )}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          ))
        ) : (
          visible.map((item) => (
            <button
              key={item.session_id}
              type="button"
              ref={(element) => {
                if (element) rowRefs.current.set(item.session_id, element);
                else rowRefs.current.delete(item.session_id);
              }}
              aria-current={selectedId === item.session_id ? "true" : undefined}
              className={`wb-queue-item ${selectedId === item.session_id ? "active" : ""}`}
              onClick={() => onSelect(item.session_id)}
            >
              <ConvAvatar item={item} />
              <span className="wb-qi-body">
                <span className="wb-qi-top">
                  <span className="wb-qi-name">{item.customer_name ?? "顾客"}</span>
                  <span className={`wb-qi-time ${item.overdue ? "bad" : ""}`}>
                    {queueTime(item)}
                  </span>
                </span>
                <span className="wb-qi-text" title={item.last_message || undefined}>
                  {item.last_message || "暂无消息"}
                </span>
              </span>
            </button>
          ))
        )}
      </div>

      <div className="wb-rail__foot">
        {onStatus ? (
          <div className="wb-rail__states" role="group" aria-label="在线状态">
            {[
              { key: "online", label: "在线", dot: "on" },
              { key: "busy", label: "忙碌", dot: "busy" },
              { key: "away", label: "离开", dot: "off" },
            ].map((item) => (
              <button
                key={item.key}
                type="button"
                className={`wb-rail__state${status === item.key ? " is-active" : ""}`}
                aria-pressed={status === item.key}
                onClick={() => onStatus(item.key)}
              >
                <i className={`wb-dot wb-dot--${item.dot}`} aria-hidden="true" />
                {item.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </aside>
  );
}
