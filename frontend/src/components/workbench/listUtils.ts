import type { ConversationListItem } from "../../types";

/** 与后端 CONVERSATION_WAIT_TIMEOUT_MINUTES 默认 10 分钟保持一致。 */
export const WAIT_TIMEOUT_SECONDS = 600;

/** 后端返回的是无时区 UTC 时间；按 UTC 解析，避免浏览器当成本地时间。 */
export function serverDate(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const text = /[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function timeValue(iso: string | null | undefined): number {
  return serverDate(iso)?.getTime() ?? 0;
}

export function matchesFilter(item: ConversationListItem, keyword: string): boolean {
  const text = keyword.trim().toLowerCase();
  if (!text) return true;
  return [
    item.customer_name,
    item.conversation_no,
    item.order_no,
    item.product_name,
    item.last_message,
    item.owner?.name,
  ]
    .filter(Boolean)
    .some((value) => String(value).toLowerCase().includes(text));
}

/** 待接管按等待时间从长到短；历史按关闭时间倒序；其余按最后消息倒序。 */
export function sortConversations(items: ConversationListItem[]): ConversationListItem[] {
  return [...items].sort((a, b) => {
    if (a.handling_mode === "waiting_human" && b.handling_mode === "waiting_human") {
      return b.waiting_seconds - a.waiting_seconds;
    }
    if (a.handling_mode === "closed" && b.handling_mode === "closed") {
      return timeValue(b.closed_at) - timeValue(a.closed_at);
    }
    return timeValue(b.last_message_at) - timeValue(a.last_message_at);
  });
}

/** 未分配视图：越旧越靠前，待接管优先。 */
export function sortUnassigned(items: ConversationListItem[]): ConversationListItem[] {
  return [...items].sort((a, b) => {
    if (a.handling_mode === "waiting_human" && b.handling_mode === "waiting_human") {
      return b.waiting_seconds - a.waiting_seconds;
    }
    return timeValue(a.last_message_at) - timeValue(b.last_message_at);
  });
}
