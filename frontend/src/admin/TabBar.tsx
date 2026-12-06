import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";

import type { User } from "../types";
import { FILL_PATHS } from "./admin-routes";
import { useTabs } from "./tabs";
import "./tabs.css";

/** 每个标签等宽，方便一眼扫过 */
const TAB_W = 184;
const TAB_GAP = 2;

const Fillet = ({ side }: { side: "l" | "r" }) => (
  <svg className={`adp-tab__fillet adp-tab__fillet--${side}`} viewBox="0 0 8 8" fill="none" aria-hidden="true">
    <path
      d={side === "l" ? "M8 0 L8 8 L0 8 C3.6 8 8 4.4 8 0 Z" : "M0 0 L0 8 L8 8 C4.4 8 0 4.4 0 0 Z"}
      fill="#fff"
    />
  </svg>
);

interface Props {
  user: User | null;
  /** 二级导航收起 / 单页分区时，内容面左边缘会往左挪 */
  flush?: boolean;
}

export default function TabBar({ user, flush = false }: Props) {
  const location = useLocation();
  const { tabs, activeKey, labelOf, open, close } = useTabs();
  const stripRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [limit, setLimit] = useState(6);
  const [menuOpen, setMenuOpen] = useState(false);

  // 宽度不够就折叠：留一个 » 的位置
  useEffect(() => {
    const measure = () => {
      const el = stripRef.current;
      const host = el?.parentElement;
      if (!el || !host) return;
      const avail = host.clientWidth - el.offsetLeft - 152;
      setLimit(Math.max(2, Math.floor(avail / (TAB_W + TAB_GAP))));
    };
    measure();
    const ro = new ResizeObserver(measure);
    if (stripRef.current?.parentElement) ro.observe(stripRef.current.parentElement);
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [flush, user]);

  const activeIndex = tabs.findIndex((tab) => tab.key === activeKey);

  const shown = useMemo(() => {
    if (tabs.length <= limit) return tabs;
    const size = Math.max(1, limit - 1);
    if (activeIndex >= size) {
      // 当前页一定要在明面上，挤掉最后一个
      return [...tabs.slice(0, size - 1), tabs[activeIndex]];
    }
    return tabs.slice(0, size);
  }, [tabs, limit, activeIndex]);
  const hidden = tabs.filter((tab) => !shown.some((item) => item.key === tab.key));

  // 让外壳知道「第一个标签就是当前页」，此时内容面左上角要抹平成直角。
  // 标记挂到 <html> 上：React 每次重渲染都会重写 shell 的 className，挂它身上会被冲掉。
  const firstActive = shown[0]?.key === activeKey && shown.length > 0;
  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("has-tabs", tabs.length > 0);
    root.classList.toggle("has-tabs-first", firstActive);
    root.classList.toggle("has-tabs-flush", firstActive && flush);
  }, [tabs.length, firstActive, flush]);
  useEffect(
    () => () => {
      document.documentElement.classList.remove("has-tabs", "has-tabs-first", "has-tabs-flush");
    },
    [],
  );

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [menuOpen]);

  useEffect(() => setMenuOpen(false), [location.pathname]);

  return (
    <div ref={stripRef} className={`adp-tabs${flush ? " adp-tabs--flush" : ""}`} role="tablist" aria-label="已打开的页面">
      {shown.map((tab) => {
        const on = tab.key === activeKey;
        return (
          <div
            key={tab.key}
            role="tab"
            tabIndex={0}
            aria-selected={on}
            title={labelOf(tab.key)}
            className={`adp-tab${on ? " is-on" : ""}`}
            onClick={() => open(tab.path)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                open(tab.path);
              }
            }}
            onAuxClick={(event) => {
              if (event.button === 1) close(tab.key);
            }}
          >
            <span className="adp-tab__label">{labelOf(tab.key)}</span>
            <button
              type="button"
              className="adp-tab__x"
              tabIndex={on ? 0 : -1}
              aria-label={`关闭${labelOf(tab.key)}`}
              onClick={(event) => {
                event.stopPropagation();
                close(tab.key);
              }}
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
                <path d="M4.6 4.6l6.8 6.8M11.4 4.6l-6.8 6.8" />
              </svg>
            </button>
            {on ? (
              <>
                <Fillet side="l" />
                <Fillet side="r" />
              </>
            ) : null}
          </div>
        );
      })}

      {hidden.length > 0 ? (
        <div className="adp-tabs__more-wrap" ref={menuRef}>
          <button
            type="button"
            className="adp-tabs__more"
            aria-label={`还有 ${hidden.length} 个页面`}
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((openMenu) => !openMenu)}
          >
            »
          </button>
          {menuOpen ? (
            <div className="adp-tabs__menu">
              {hidden.map((tab) => (
                <div key={tab.key} className="adp-tabs__menu-row">
                  <button
                    type="button"
                    className="adp-tabs__menu-go"
                    onClick={() => {
                      open(tab.path);
                      setMenuOpen(false);
                    }}
                  >
                    {labelOf(tab.key)}
                  </button>
                  <button
                    type="button"
                    className="adp-tabs__menu-x"
                    aria-label={`关闭${labelOf(tab.key)}`}
                    onClick={() => close(tab.key)}
                  >
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round">
                      <path d="M4.6 4.6l6.8 6.8M11.4 4.6l-6.8 6.8" />
                    </svg>
                  </button>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
