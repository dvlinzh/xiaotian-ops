import { useRef } from "react";
import type { KeyboardEvent } from "react";

import type { ConversationListItem, User } from "../../types";
import { serverDate } from "./listUtils";

const AGENT_SEGMENTS = [
  { key: "pending_takeover", label: "待接管" },
  { key: "mine", label: "我的会话" },
  { key: "pending", label: "待处理" },
  { key: "history", label: "历史" },
];

const SUP_SEGMENTS = [
  { key: "active", label: "全部" },
  { key: "waiting", label: "待接管" },
  { key: "overdue", label: "超时" },
  { key: "unassigned", label: "未分配" },
  { key: "closed", label: "历史" },
];

const MODE_LABEL: Record<string, string> = {
  waiting_human: "待接管",
  ai: "AI 接待",
  human: "人工",
  silent: "静默",
  closed: "已关闭",
};

const STATUS_OPTIONS = [
  ["online", "在线"],
  ["busy", "忙碌"],
  ["away", "离开"],
  ["offline", "离线"],
];

function formatRelative(iso: string | null): string {
  const date = serverDate(iso);
  if (!date) return "";
  const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return "刚刚";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时`;
  return `${Math.floor(seconds / 86400)} 天`;
}

function formatSla(seconds: number, timeoutSeconds: number, overdue: boolean): string {
  const remain = Math.max(0, timeoutSeconds - seconds);
  const mm = Math.floor(remain / 60);
  const ss = String(remain % 60).padStart(2, "0");
  return overdue ? `超时 ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}` : `SLA ${mm}:${ss}`;
}

function stateLabel(item: ConversationListItem): { text: string; cls: string } {
  if (item.overdue) return { text: "超时", cls: "bad" };
  if (!item.owner && item.handling_mode !== "closed") return { text: "未分配", cls: "unassigned" };
  if (item.handling_mode === "waiting_human") return { text: "待接管", cls: "wait" };
  if (item.handling_mode === "silent") return { text: "静默", cls: "silent" };
  if (item.handling_mode === "ai") return { text: "AI 接待", cls: "ai" };
  if (item.handling_mode === "human") return { text: "人工", cls: "human" };
  return { text: "已关闭", cls: "" };
}

const EMPTY_LABELS: Record<string, string> = {
  active: "暂无进行中会话",
  waiting_human: "暂无待接管",
  ai: "暂无 AI 会话",
  human: "暂无人工会话",
  closed: "暂无历史",
  waiting: "暂无待接管",
  overdue: "暂无超时会话",
  unassigned: "暂无未分配",
  pending_takeover: "暂无待接管",
  mine: "暂无我的会话",
  pending: "暂无待处理",
  history: "暂无历史",
};

const CLOSE_REASON_LABELS: Record<string, string> = {
  resolved: "已解决",
  customer_withdrew: "顾客撤回",
  duplicate: "重复咨询",
  unreachable: "联系不上",
  other: "其他",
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

function historyGroup(iso: string | null): string {
  const date = serverDate(iso);
  if (!date) return "更早";
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const value = date.getTime();
  if (value >= today) return "今天";
  const weekday = (now.getDay() + 6) % 7;
  const weekStart = today - weekday * 86400000;
  if (value >= weekStart) return "本周";
  const monthStart = new Date(now.getFullYear(), now.getMonth(), 1).getTime();
  if (value >= monthStart) return "本月";
  return "更早";
}

function groupHistoryRows(
  items: ConversationListItem[],
): { key: string; label: string; rows: ConversationListItem[] }[] {
  const order = ["今天", "本周", "本月", "更早"];
  const groups = new Map<string, ConversationListItem[]>();
  for (const item of items) {
    const key = historyGroup(item.last_message_at);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(item);
  }
  return order
    .filter((key) => groups.has(key))
    .map((key) => ({ key, label: key, rows: groups.get(key)! }));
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
  onStatus: (value: string) => void;
  onLogout: () => void;
  loading?: boolean;
}

export default function Rail({
  user,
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
  onLogout,
  loading = false,
}: RailProps) {
  const rowRefs = useRef(new Map<string, HTMLButtonElement>());
  const segments = supervisor ? SUP_SEGMENTS : AGENT_SEGMENTS;
  const counts: Record<string, number> = supervisor
    ? {
        active: items.filter((item) => item.handling_mode !== "closed").length,
        waiting: items.filter((item) => item.handling_mode === "waiting_human").length,
        overdue: items.filter((item) => item.overdue).length,
        unassigned: items.filter(
          (item) => !item.owner && item.handling_mode !== "closed",
        ).length,
        closed: items.filter((item) => item.handling_mode === "closed").length,
      }
    : {
        pending_takeover: items.filter((item) => item.bucket === "pending_takeover").length,
        mine: items.filter((item) => item.bucket === "mine").length,
        pending: items.filter((item) => item.bucket === "pending").length,
        history: items.filter((item) => item.bucket === "history").length,
      };
  const groups =
    !supervisor && segment === "history"
      ? groupHistoryRows(visible)
      : groupRows(visible, supervisor ? groupBy : "status");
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
      <div className="wb-brand">
        <span className="wb-mark">天</span>
        <div>
          <b>天天周末</b>
          <span>{supervisor ? "主管工作台" : "客服工作台"}</span>
        </div>
      </div>
      <div className="wb-search">
        <input
          value={filter}
          onChange={(event) => onFilter(event.target.value)}
          placeholder="筛选会话"
        />
      </div>
      {supervisor ? (
        <nav className="wb-modules">
          <button type="button" className="wb-module active">
            实时会话 <span className="count">{items.length}</span>
          </button>
        </nav>
      ) : null}
      <nav className={`wb-tabs ${supervisor ? "wb-tabs-supervisor" : ""}`}>
        {segments.map((item) => (
          <button
            key={item.key}
            type="button"
            className={`wb-tab ${segment === item.key ? "active" : ""}`}
            onClick={() => onSegment(item.key)}
          >
            {item.label} <b>{counts[item.key] ?? 0}</b>
          </button>
        ))}
      </nav>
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
          Array.from({ length: 4 }).map((_, index) => <div className="wb-skel" key={index} />)
        ) : visible.length === 0 ? (
          <div className="wb-loading">{EMPTY_LABELS[segment] ?? "暂无会话"}</div>
        ) : (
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
                    <div className="wb-row-top">
                      <span className="wb-name">{item.customer_name ?? "顾客"}</span>
                      <span className="wb-time">{formatRelative(item.last_message_at)}</span>
                    </div>
                    <div className="wb-row-mid">
                      <span className="wb-cid">{item.conversation_no || "—"}</span>
                      {" · "}
                      {item.order_no ? `订单 ${item.order_no}` : "未关联订单"}
                      {item.handling_mode === "closed"
                        ? ` · 关闭 ${formatRelative(item.closed_at)}${
                            item.close_reason
                              ? ` · ${CLOSE_REASON_LABELS[item.close_reason] ?? item.close_reason}`
                              : ""
                          }`
                        : supervisor && groupBy === "agent"
                          ? ` · 客服 ${item.owner?.name ?? "未分配"}`
                          : item.product_name
                            ? ` · ${item.product_name}`
                            : ""}
                    </div>
                    <div className="wb-row-last">
                      <span className="wb-last">{item.last_message || "暂无消息"}</span>
                      {supervisor && item.handling_mode === "waiting_human" ? (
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
                  </button>
                );
              })}
            </div>
          ))
        )}
      </div>
      <div className="wb-rail-foot">
        <span className="wb-avatar">{user.name.slice(0, 1)}</span>
        <div className="wb-who">
          <div className="wb-who-name">{user.name}</div>
          <div className="wb-who-sub">{user.role === "supervisor" ? "主管" : "客服"}</div>
        </div>
        <div className="wb-foot-right">
          <select
            className="wb-status"
            value={user.status}
            onChange={(event) => onStatus(event.target.value)}
            title="在线状态"
          >
            {STATUS_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <button type="button" className="wb-logout" onClick={onLogout}>
            退出
          </button>
        </div>
      </div>
    </aside>
  );
}
