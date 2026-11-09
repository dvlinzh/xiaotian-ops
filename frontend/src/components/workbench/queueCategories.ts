import type { ConversationListItem } from "../../types";

export type QueueCategory = "pending_takeover" | "ai" | "human" | "history";

export const AGENT_SEGMENTS: { key: QueueCategory; label: string }[] = [
  { key: "pending_takeover", label: "待接管" },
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
  // silent 仍由 AI 侧托管，归到 AI 段
  if (item.handling_mode === "ai" || item.handling_mode === "silent") return "ai";
  return "pending_takeover";
}

export function queueRank(item: ConversationListItem): number {
  return RANK[categoryOf(item)];
}

export function inDefaultView(item: ConversationListItem): boolean {
  return DEFAULT_CATEGORIES.includes(categoryOf(item));
}
