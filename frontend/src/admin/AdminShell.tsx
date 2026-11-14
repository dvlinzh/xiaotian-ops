import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import type { ReactNode } from "react";
import { api, getToken, loadUser, saveAuth } from "../api";
import type { User } from "../types";
import { DEMO_IDENTITIES, loadIdentity, saveIdentity } from "./identities";
import type { AdminIdentity } from "./identities";
import { ADMIN_NAV, ADMIN_NAV_GROUPS } from "./nav";
import { ensureSession } from "./silentAuth";
import "./admin.css";
import "./admin-pro.css";

type BootState = "booting" | "ready" | "error";

interface Props {
  children: ReactNode;
  // 铺满型页面（工作台、顾客端）自己去管滚动，这里不再加内边距。
  fill?: boolean;
}

const ICONS: Record<string, ReactNode> = {
  overview: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </>
  ),
  customer: <path d="M21 12a8 8 0 0 1-8 8H4l1.8-2.7A8 8 0 1 1 21 12Z" />,
  workbench: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16M9 9h12" />
    </>
  ),
  orders: (
    <>
      <path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z" />
      <path d="M9 8h6M9 12h6" />
    </>
  ),
  permissions: (
    <>
      <path d="M12 3 5 6v6c0 4 3 7 7 9 4-2 7-5 7-9V6l-7-3Z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  ops: <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />,
  config: (
    <>
      <path d="M4 6h16M4 12h16M4 18h16" />
      <circle cx="9" cy="6" r="2" />
      <circle cx="15" cy="12" r="2" />
      <circle cx="7" cy="18" r="2" />
    </>
  ),
  eval: (
    <>
      <path d="M9 3h6M10 3v6l-5 8a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-8V3" />
      <path d="M7.5 15h9" />
    </>
  ),
  evalset: (
    <>
      <ellipse cx="12" cy="5" rx="8" ry="3" />
      <path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5" />
      <path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" />
    </>
  ),
  evaluator: (
    <>
      <path d="M4 5h16v11H8l-4 3V5Z" />
      <path d="m9 10 2 2 4-4" />
    </>
  ),
  ticket: (
    <>
      <path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z" />
      <path d="M13 5v2M13 11v2M13 17v2" />
    </>
  ),
  sessions: (
    <>
      <path d="M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-8l-4 4v-4H6a2 2 0 0 1-2-2Z" />
      <path d="M8 9h8M8 12.5h5" />
    </>
  ),
  tools: (
    <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z" />
  ),
  audit: (
    <>
      <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
      <path d="M3 3v5h5" />
      <path d="M12 7v5l4 2" />
    </>
  ),
};

const NAV_ICON: Record<string, string> = {
  "/admin/overview": "overview",
  "/admin/customer": "customer",
  "/admin/workbench": "workbench",
  "/admin/orders": "orders",
  "/admin/permissions": "permissions",
  "/admin/ops": "ops",
  "/admin/observe": "ops",
  "/admin/review": "eval",
  "/admin/config/signal-rules": "config",
  "/admin/config/llm/safety": "config",
  "/admin/eval": "eval",
  "/admin/evalset": "evalset",
  "/admin/evaluators": "evaluator",
  "/admin/tickets": "ticket",
  "/admin/sessions": "sessions",
  "/admin/config/resources/tools": "tools",
  "/admin/audit": "audit",
};

function pathMatch(pathname: string, prefix: string) {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

function isNavActive(pathname: string, to: string, match?: string[]) {
  return match ? match.some((p) => pathMatch(pathname, p)) : pathMatch(pathname, to);
}

export default function AdminShell({ children, fill = false }: Props) {
  const location = useLocation();
  const [state, setState] = useState<BootState>(() => (getToken() && loadUser() ? "ready" : "booting"));
  const [user, setUser] = useState<User | null>(() => loadUser());
  const [error, setError] = useState<string>("");
  const [identity, setIdentity] = useState<AdminIdentity>(() => loadIdentity());
  const [menuOpen, setMenuOpen] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("admin-sidebar-collapsed") === "1");
  const menuRef = useRef<HTMLDivElement | null>(null);

  const boot = useCallback(async () => {
    setState("booting");
    setError("");
    try {
      const session = await ensureSession();
      setUser(session);
      setState("ready");
    } catch (err) {
      setUser(null);
      setError(err instanceof Error ? err.message : "演示账号不可用");
      setState("error");
    }
  }, []);

  useEffect(() => {
    if (getToken() && loadUser()) {
      setUser(loadUser());
      setState("ready");
      return;
    }
    void boot();
  }, [boot]);

  useEffect(() => {
    localStorage.setItem("admin-sidebar-collapsed", collapsed ? "1" : "0");
  }, [collapsed]);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [menuOpen]);

  // 换身份＝换演示账号重新登录；权限相关页面靠重新加载保证状态一致。
  const switchIdentity = async (next: AdminIdentity) => {
    if (next.key === identity.key || switching) {
      setMenuOpen(false);
      return;
    }
    setSwitching(true);
    try {
      const session = await api.login(next.email, next.password);
      saveAuth(session.access_token, session.user);
      saveIdentity(next);
      setIdentity(next);
      window.location.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "切换身份失败");
      setSwitching(false);
      setMenuOpen(false);
    }
  };

  return (
    <div className={`admin-shell admin-pro${fill ? " admin-shell--fill" : ""}${collapsed ? " is-collapsed" : ""}`}>
      <aside className="adp-side" aria-label="管理后台主导航">
        <div className="adp-side__brand">
          {collapsed ? (
            <button
              type="button"
              className="adp-collapse"
              onClick={() => setCollapsed(false)}
              title="展开侧边栏"
              aria-label="展开侧边栏"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <path d="m9 6 6 6-6 6" />
              </svg>
            </button>
          ) : (
            <>
              <span className="adp-side__logo">周</span>
              <span className="adp-side__brandtext">
                <b>天天周末</b>
                <em>Admin</em>
              </span>
              <button
                type="button"
                className="adp-collapse"
                onClick={() => setCollapsed(true)}
                title="收起侧边栏"
                aria-label="收起侧边栏"
                aria-expanded={true}
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                  <path d="m15 6-6 6 6 6" />
                </svg>
              </button>
            </>
          )}
        </div>

        <nav className="adp-side__nav">
          {ADMIN_NAV_GROUPS.map((group) => (
            <div className="adp-side__section" key={group.key}>
              {!collapsed ? <div className="adp-side__sectionlabel">{group.label}</div> : null}
              {group.items.map((item) => {
                const active = isNavActive(location.pathname, item.to, item.match);
                return (
                  <Link
                    key={item.to}
                    to={item.to}
                    title={collapsed ? item.label : undefined}
                    className={`adp-navlink${active ? " is-active" : ""}`}
                  >
                    <svg className="adp-navlink__icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
                      {ICONS[NAV_ICON[item.to] ?? "overview"]}
                    </svg>
                    {!collapsed ? <span>{item.label}</span> : null}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="adp-side__foot">
          <div className="admin-user-wrap" ref={menuRef}>
            <button
              type="button"
              className={menuOpen ? "admin-user is-open" : "admin-user"}
              title={`${identity.name} · ${identity.roleLabel}（点击切换演示身份）`}
              aria-label={`当前操作人 ${identity.name} · ${identity.roleLabel}，点击切换演示身份`}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((open) => !open)}
            >
              <span className="admin-user__avatar">{identity.name.slice(0, 1)}</span>
              {!collapsed ? (
                <span className="adp-user__meta">
                  <span className="adp-user__name">{identity.name}</span>
                  <span className="adp-user__role">{identity.roleLabel}</span>
                </span>
              ) : null}
            </button>
            {menuOpen ? (
              <div className="admin-user__menu" role="menu" aria-label="切换演示身份">
                <div className="admin-user__menu-title">
                  演示身份
                  <span>{switching ? "切换中…" : "权限随身份变化"}</span>
                </div>
                {DEMO_IDENTITIES.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    role="menuitemradio"
                    aria-checked={item.key === identity.key}
                    className={item.key === identity.key ? "admin-user__opt is-active" : "admin-user__opt"}
                    disabled={switching}
                    onClick={() => void switchIdentity(item)}
                  >
                    <span className="admin-user__opt-name">{item.name}</span>
                    <span className="admin-user__opt-role">{item.roleLabel}</span>
                    {item.key === identity.key ? <i className="admin-user__opt-mark">✓</i> : null}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </div>
      </aside>

      <div className="adp-main">
        {state === "error" ? (
          <div className="admin-error" role="alert">
            <span>进入后台失败：{error}</span>
            <button type="button" className="admin-error__retry" onClick={() => void boot()}>
              重试
            </button>
          </div>
        ) : null}

        <main className={fill ? "admin-main admin-main--fill" : "admin-main"}>
          {state === "ready" ? (
            children
          ) : (
            <div className="admin-empty">
              {state === "error" ? "演示账号不可用，修复后点上面的「重试」。" : "正在进入后台…"}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
