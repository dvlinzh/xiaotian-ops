import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import type { User } from "../types";
import { ADMIN_NAV_SECTIONS, type AdminNavItem } from "./nav";
import { homeFor, levelOf } from "./page-roles";

/** 最多同时开着的页面数；再多就收进 » */
const MAX_TABS = 12;

const ALL_ITEMS: AdminNavItem[] = ADMIN_NAV_SECTIONS.flatMap((section) => section.items);

/** 当前地址落在哪个导航项上（子路径算到父项） */
export function itemOf(pathname: string, allowed: AdminNavItem[]): AdminNavItem | null {
  for (const item of allowed) {
    if (item.exact) {
      if (pathname === item.to) return item;
      continue;
    }
    const prefixes = item.match ?? [item.to];
    if (prefixes.some((p) => pathname === p || pathname.startsWith(`${p}/`))) return item;
  }
  return null;
}

export type OpenTab = {
  /** 导航项的 to，一个导航项只占一个标签 */
  key: string;
  /** 这个标签最后一次停的地址（子页面会变） */
  path: string;
};

type TabsValue = {
  tabs: OpenTab[];
  activeKey: string | null;
  labelOf: (key: string) => string;
  open: (path: string) => void;
  close: (key: string) => void;
};

const TabsContext = createContext<TabsValue | null>(null);

export function useTabs(): TabsValue {
  const value = useContext(TabsContext);
  if (!value) throw new Error("useTabs 必须在 TabsProvider 里用");
  return value;
}

export function TabsProvider({ user, children }: { user: User | null; children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [tabs, setTabs] = useState<OpenTab[]>([]);
  const loadedKey = useRef("");

  const allowed = useMemo(
    () => ALL_ITEMS.filter((item) => levelOf(user, item.feature) !== null),
    [user],
  );
  const storageKey = user ? `admin-tabs:${user.role}:${user.id}` : "";
  /** 首页（开发者的看板 / 客服主管的工作台）不占标签：关掉所有标签就回这里 */
  const homePath = user ? homeFor(user) : "";
  const homeKey = useMemo(() => itemOf(homePath, allowed)?.to ?? "", [homePath, allowed]);

  // 换人 / 换角色时读回自己的那一组；同一个 key 只读一次，免得被后面的写入回冲
  useEffect(() => {
    if (!storageKey) {
      loadedKey.current = "";
      setTabs([]);
      return;
    }
    if (loadedKey.current === storageKey) return;
    loadedKey.current = storageKey;
    let saved: unknown = [];
    try {
      saved = JSON.parse(localStorage.getItem(storageKey) ?? "[]");
    } catch {
      saved = [];
    }
    const keep = Array.isArray(saved)
      ? (saved as OpenTab[]).filter(
          (tab) =>
            tab &&
            typeof tab.key === "string" &&
            tab.key !== homeKey &&
            allowed.some((item) => item.to === tab.key),
        )
      : [];
    setTabs((prev) => (prev.length ? prev : keep));
  }, [storageKey, allowed, homeKey]);

  const currentItem = useMemo(() => itemOf(location.pathname, allowed), [location.pathname, allowed]);
  /** 标签记的是"页面 + 查询串"，切回来连原来的子页/筛选一起还原 */
  const here = location.pathname + location.search;
  const activeKey = currentItem?.to ?? null;

  // 每到一页：没有这个标签就开一个，有就只更新它停在哪；首页不开标签
  useEffect(() => {
    if (!currentItem) return;
    if (currentItem.to === homeKey) {
      // 首页不开标签，顺带清掉早期存下来的那一个
      setTabs((prev) => (prev.some((tab) => tab.key === homeKey) ? prev.filter((tab) => tab.key !== homeKey) : prev));
      return;
    }
    setTabs((prev) => {
      const index = prev.findIndex((tab) => tab.key === currentItem.to);
      if (index === -1) {
        const next = [...prev, { key: currentItem.to, path: here }];
        return next.length > MAX_TABS ? next.slice(next.length - MAX_TABS) : next;
      }
      if (prev[index].path === here) return prev;
      const next = prev.slice();
      next[index] = { ...next[index], path: here };
      return next;
    });
  }, [currentItem, here, homeKey]);

  const persist = (list: OpenTab[]) => {
    if (storageKey) localStorage.setItem(storageKey, JSON.stringify(list));
  };

  useEffect(() => {
    if (!storageKey || loadedKey.current !== storageKey) return;
    localStorage.setItem(storageKey, JSON.stringify(tabs));
  }, [storageKey, tabs]);

  const value = useMemo<TabsValue>(() => {
    const labelOf = (key: string) => ALL_ITEMS.find((item) => item.to === key)?.label ?? key;

    const open = (path: string) => {
      const item = itemOf(path, allowed);
      if (!item) return;
      if (item.to === homeKey) {
        // 回首页：不开标签，已有的那个也抹掉
        setTabs((prev) => prev.filter((tab) => tab.key !== homeKey));
        navigate(path);
        return;
      }
      setTabs((prev) => {
        const index = prev.findIndex((tab) => tab.key === item.to);
        if (index === -1) return [...prev, { key: item.to, path }];
        if (prev[index].path === path) return prev;
        const next = prev.slice();
        next[index] = { ...next[index], path };
        return next;
      });
      navigate(path);
    };

    const close = (key: string) => {
      const index = tabs.findIndex((tab) => tab.key === key);
      const next = tabs.filter((tab) => tab.key !== key);
      if (next.length === 0) {
        // 全部关掉就回首页；首页本身不占标签，所以这里标签归零是正常状态
        setTabs([]);
        persist([]);
        navigate(homePath || "/admin");
        return;
      }
      setTabs(next);
      persist(next);
      if (key !== activeKey) return;
      const fallback = next[index] ?? next[index - 1];
      if (fallback) navigate(fallback.path);
    };

    return { tabs, activeKey, labelOf, open, close };
  }, [tabs, activeKey, allowed, user, navigate, homeKey, homePath]);

  return <TabsContext.Provider value={value}>{children}</TabsContext.Provider>;
}

