/**
 * 统一提醒的客户端仓库。
 *
 * 规则只有两条：红点 = 有变化，数字 = 有几件；两者都是「看过就清」。
 * 页面挂载时喊 markInboxSeen(key)，角标立刻灭，不等轮询。
 */
import { useEffect, useState } from "react";

import { api } from "./api";
import type { InboxItem } from "./types";

type InboxState = Record<string, InboxItem>;

let state: InboxState = {};
const listeners = new Set<() => void>();
let timer: number | null = null;

function emit(): void {
  for (const listener of listeners) listener();
}

export function getInbox(): InboxState {
  return state;
}

export async function refreshInbox(): Promise<void> {
  try {
    const data = await api.inboxSummary();
    state = data.items ?? {};
    emit();
  } catch {
    /* 取不到就等下一轮，不打扰人 */
  }
}

function ensurePolling(): void {
  if (timer !== null) return;
  void refreshInbox();
  timer = window.setInterval(() => {
    if (!document.hidden) void refreshInbox();
  }, 15000);
  window.addEventListener("focus", () => void refreshInbox());
}

/** 进过这个页面：先本地清零，再告诉后端记下看过的时间 */
export async function markInboxSeen(key: string): Promise<void> {
  const current = state[key];
  if (current && current.count > 0) {
    state = { ...state, [key]: { ...current, count: 0 } };
    emit();
  }
  try {
    await api.inboxSeen(key);
  } catch {
    /* 记不上就等下一次进页面再记 */
  }
  void refreshInbox();
}

export function useInbox(): InboxState {
  const [snapshot, setSnapshot] = useState<InboxState>(state);

  useEffect(() => {
    const listener = () => setSnapshot({ ...state });
    listeners.add(listener);
    ensurePolling();
    setSnapshot({ ...state });
    return () => {
      listeners.delete(listener);
    };
  }, []);

  return snapshot;
}
