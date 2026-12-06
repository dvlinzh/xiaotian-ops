import type { ConversationListItem } from "../../types";
import { serverDate } from "../../format";

export type QueueCategory = "pending_takeover" | "ai" | "human" | "history";

export const AGENT_SEGMENTS: { key: QueueCategory; label: string }[] = [
  { key: "pending_takeover", label: "待处理" },
  { key: "ai", label: "AI 托管" },
  { key: "human", label: "接待中" },
  { key: "history", label: "历史" },
];

/** 默认只展示「需要人处理」的两段，AI 托管与历史点分段才出现。 */
export const DEFAULT_CATEGORIES: QueueCategory[] = ["pending_takeover", "human"];

const RANK: Record<QueueCategory, number> = {
  pending_takeover: 0,
  human: 1,
  ai: 2,
  history: 3,
};

export function categoryOf(item: ConversationListItem): QueueCategory {
  if (item.handling_mode === "closed") return "history";
  if (item.handling_mode === "human") return "human";
  // AI 已经备好单/等退款确认，也进待处理；不只是 waiting_human。
  if (item.pending) return "pending_takeover";
  if (item.handling_mode === "ai" || item.handling_mode === "silent") return "ai";
  return "pending_takeover";
}

export function queueRank(item: ConversationListItem): number {
  return RANK[categoryOf(item)];
}

/** 工作台的「历史」只留当天关闭的会话，更早的完整记录去「会话历史」页看。 */
export function closedToday(item: ConversationListItem, now = new Date()): boolean {
  if (item.handling_mode !== "closed") return false;
  const closed = serverDate(item.closed_at);
  if (!closed) return false;
  return (
    closed.getFullYear() === now.getFullYear() &&
    closed.getMonth() === now.getMonth() &&
    closed.getDate() === now.getDate()
  );
}

export function inDefaultView(item: ConversationListItem): boolean {
  return DEFAULT_CATEGORIES.includes(categoryOf(item));
}
