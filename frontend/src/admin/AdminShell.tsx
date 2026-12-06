import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import type { ReactNode } from "react";
import { api, clearAuth, getToken, loadUser, saveAuth } from "../api";
import { onAttentionChange } from "../attention";
import { refreshInbox, useInbox } from "../inbox";
import type { User } from "../types";
import { PageSkeleton } from "../components/ui/Skeleton";
import FeedbackSubmitDrawer from "../components/feedback/FeedbackSubmitDrawer";
import { SHOWCASE_LABEL } from "./showcase";
import { DUTY_NOTICE_EVENT, isDutyUnread } from "./data/duty-notice";
import { ADMIN_NAV, ADMIN_NAV_SECTIONS } from "./nav";
import { canSeePath, homeFor, pageKeyOf } from "./page-roles";
import AdminPanes from "./AdminPanes";
import TabBar from "./TabBar";
import { TabsProvider } from "./tabs";
import "./rail.css";

/** 导航项对应的提醒 key：进过这个页面就清 */
const INBOX_KEY_BY_PATH: Record<string, string> = {
  "/admin/workbench": "chat",
  "/admin/duty": "duty",
  "/admin/shift-schedule": "schedule",
  "/admin/developer/release": "release",
  "/admin/developer/feedback": "feedback",
  "/admin/integrations": "integration",
  "/admin/diagnosis": "diagnosis",
  "/admin/knowledge-admin": "knowledge",
};

type BootState = "booting" | "ready" | "error";

const ROLE_LABELS: Record<string, string> = {
  developer: "开发者",
  supervisor: "管理员",
  agent: "客服",
  customer: "顾客",
};

const WORK_STATUSES: { key: "online" | "busy" | "away"; label: string }[] = [
  { key: "online", label: "在线" },
  { key: "busy", label: "忙碌" },
  { key: "away", label: "暂离" },
];

interface Props {
  children: ReactNode;
  // 铺满型页面（工作台、顾客端）自己去管滚动，这里不再加内边距。
  fill?: boolean;
}

const ICONS: Record<string, ReactNode> = {
  chat: <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />,
  phone: (
    <>
      <rect x="5.5" y="2.5" width="13" height="19" rx="2.6" />
      <path d="M12 18.2h.01" />
    </>
  ),
  book: (
    <>
      <path d="M2.5 3.5h5.6a3.9 3.9 0 0 1 3.9 3.9v13a3 3 0 0 0-3-3H2.5z" />
      <path d="M21.5 3.5h-5.6a3.9 3.9 0 0 0-3.9 3.9v13a3 3 0 0 1 3-3h6.5z" />
    </>
  ),
  users: (
    <>
      <circle cx="9" cy="7" r="3.7" />
      <path d="M2.6 20.4v-1.7a4.1 4.1 0 0 1 4.1-4.1h4.6a4.1 4.1 0 0 1 4.1 4.1v1.7" />
      <circle cx="17.3" cy="7.4" r="2.7" />
      <path d="M16.3 14.4a4.1 4.1 0 0 1 3.1 4.1v1.9" />
    </>
  ),
  gear: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </>
  ),
  code: (
    <>
      <path d="M8.6 8.4 5 12l3.6 3.6" />
      <path d="M15.4 8.4 19 12l-3.6 3.6" />
      <path d="M13.3 5.4 10.7 18.6" />
    </>
  ),
  board: (
    <>
      <rect x="3" y="3" width="7.4" height="7.4" rx="1.8" />
      <rect x="13.6" y="3" width="7.4" height="7.4" rx="1.8" />
      <rect x="3" y="13.6" width="7.4" height="7.4" rx="1.8" />
      <rect x="13.6" y="13.6" width="7.4" height="7.4" rx="1.8" />
    </>
  ),
  plug: (
    <>
      <path d="M9 3v5.4M15 3v5.4" />
      <path d="M6.4 8.4h11.2v2.2a5.6 5.6 0 0 1-11.2 0z" />
      <path d="M12 16.2V21" />
    </>
  ),
};

function pathMatch(pathname: string, prefix: string) {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

function isNavActive(pathname: string, to: string, match?: string[], exact?: boolean) {
  if (exact) return pathname === to;
  return match ? match.some((p) => pathMatch(pathname, p)) : pathMatch(pathname, to);
}

export default function AdminShell({ children, fill = false }: Props) {
  const location = useLocation();
  const navigate = useNavigate();
  const [state, setState] = useState<BootState>("booting");
  const [user, setUser] = useState<User | null>(() => loadUser());
  const [error, setError] = useState<string>("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuAt, setMenuAt] = useState<"me" | "settings">("me");
  const [statusSaving, setStatusSaving] = useState(false);
  const [statusError, setStatusError] = useState("");
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("admin-sidebar-collapsed") === "1");
  /** 临时点开的工作空间：只换二级列表，不动当前页面 */
  const [picked, setPicked] = useState<string | null>(null);
  const [dutyUnread, setDutyUnread] = useState(() => isDutyUnread());
  const [maximized, setMaximized] = useState(false);
  /** 统一提醒：红点/数字都从这一份里取 */
  const inbox = useInbox();
  const menuRef = useRef<HTMLDivElement | null>(null);
  const setRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const sync = () => setDutyUnread(isDutyUnread());
    sync();
    window.addEventListener(DUTY_NOTICE_EVENT, sync);
    return () => window.removeEventListener(DUTY_NOTICE_EVENT, sync);
  }, [location.pathname]);

  // Electron 无边框窗口：标题栏三个按钮走 preload，浏览器里不渲染这组按钮。
  useEffect(() => {
    const desktop = window.desktop;
    if (!desktop) return;
    let alive = true;
    void desktop.isMaximized().then((value) => { if (alive) setMaximized(value); });
    const off = desktop.onMaximizedChange(setMaximized);
    return () => { alive = false; off(); };
  }, []);

  // 工作台里读完一条会话会喊一声，这里立刻重取，不等轮询
  useEffect(() => onAttentionChange(() => void refreshInbox()), []);

  const changeWorkStatus = async (next: "online" | "busy" | "away") => {
    if (!user || user.status === next || statusSaving) return;
    setStatusSaving(true);
    setStatusError("");
    try {
      const updated = await api.updateStatus(next);
      setUser(updated);
      const token = getToken();
      if (token) saveAuth(token, updated);
    } catch (err) {
      setStatusError(err instanceof Error ? err.message : "状态切换失败");
    } finally {
      setStatusSaving(false);
    }
  };

  const boot = useCallback(async () => {
    const token = getToken();
    if (!token) {
      setUser(null);
      setError("还没有登录");
      setState("error");
      return;
    }
    setState("booting");
    setError("");
    try {
      // 用后端校验一次会话：账号被停用、改过密码或令牌过期，都会在这里被挡住。
      const me = await api.me();
      saveAuth(token, me);
      setUser(me);
      setState("ready");
    } catch (err) {
      clearAuth();
      setUser(null);
      setError(err instanceof Error ? err.message : "登录已失效");
      setState("error");
    }
  }, []);

  useEffect(() => {
    void boot();
  }, [boot]);

  const logout = async () => {
    try {
      await api.logout();
    } catch {
      // 令牌本来就失效时也照常退出。
    }
    clearAuth();
    navigate("/login", { replace: true });
  };

  // 页面级权限：按这个人配的功能级别判断，没有就整页 403，不跳走。
  const visible = user ? canSeePath(user, location.pathname) : false;
  const forbidden = state === "ready" && !visible;

  useEffect(() => {
    localStorage.setItem("admin-sidebar-collapsed", collapsed ? "1" : "0");
  }, [collapsed]);

  // 一级只有图标，二级才是页面名；当前空间跟着路由走，点图标只是临时换列表
  const navSections = useMemo(
    () =>
      ADMIN_NAV_SECTIONS.map((section) => ({
        ...section,
        items: user ? section.items.filter((item) => Boolean(user.permissions?.[item.feature])) : [],
      })).filter((section) => section.items.length > 0),
    [user],
  );
  const routeSection = navSections.find((section) =>
    section.items.some((item) => isNavActive(location.pathname, item.to, item.match, item.exact)),
  );
  const sectionKey = picked ?? routeSection?.key ?? navSections[0]?.key;
  const currentSection = navSections.find((section) => section.key === sectionKey) ?? navSections[0];
  // 只有一个页面时不再占一列二级导航，图标点击直接进页面。
  const showSubNav = (currentSection?.items.length ?? 0) > 1;

  const inboxOf = (to: string) => {
    const key = INBOX_KEY_BY_PATH[to];
    return key ? inbox[key] : undefined;
  };
  /** 一级图标和二级栏标题都按「这一区所有数字之和」显示，红点单独算 */
  const sectionTotals = (items: { to: string }[]) => {
    let num = 0;
    let dot = false;
    for (const item of items) {
      const entry = inboxOf(item.to);
      if (!entry || entry.count <= 0) continue;
      if (entry.kind === "dot") dot = true;
      else num += entry.count;
    }
    return { num, dot };
  };

  useEffect(() => {
    setPicked(null);
  }, [location.pathname]);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      const inMe = menuRef.current?.contains(target);
      const inSet = setRef.current?.contains(target);
      if (!inMe && !inSet) {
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

  if (forbidden) {
    const pageKey = pageKeyOf(location.pathname);
    return (
      <div className="admin-forbidden">
        <div className="admin-forbidden__card">
          <span className="admin-forbidden__tag">无权进入</span>
          <h1>{pageKey ? "这个页面不开放给你" : "这个地址没有对应的页面"}</h1>
          <p>
            {`当前账号 ${user?.name}（${ROLE_LABELS[user?.role ?? ""] ?? user?.role}），这一页只有有权限的人能看。`}
          </p>
          <div className="admin-forbidden__actions">
            <button
              type="button"
              className="primary-button"
              onClick={() => navigate(homeFor(user), { replace: true })}
            >
              回到我的首页
            </button>
            <button type="button" className="link-button" onClick={() => void logout()}>
              退出当前账号
            </button>
          </div>
        </div>
      </div>
    );
  }

  const statusLabel = (value?: string) =>
    WORK_STATUSES.find((item) => item.key === value)?.label ?? (value === "offline" ? "离线" : "未知");

  const feedbackPageLabel =
    ADMIN_NAV.find((item) =>
      isNavActive(location.pathname, item.to, item.match, item.exact),
    )?.label ?? "后台";

  // 头像点开只放信息；状态、界面、改密、退出都收在左下角「设置」里。
  const accountMenu = (variant: "me" | "settings" = "me") => {
    const isSettings = variant === "settings";
    const accountRole = user ? ROLE_LABELS[user.role] ?? user.role : "";
    const accountMeta = user
      ? [accountRole !== user.name ? accountRole : "", user.employee_no ? `工号 ${user.employee_no}` : ""]
          .filter(Boolean)
          .join(" · ")
      : "";
    return (
      <div
        className={`admin-user__menu${isSettings ? " is-settings" : " is-info"}`}
        role={isSettings ? "menu" : "dialog"}
        aria-label={isSettings ? "账号设置" : "账号信息"}
      >
        {isSettings ? (
          <div className="admin-user__menu-title">账号设置</div>
        ) : null}

        <div className="admin-user__menu-head">
          <span className="admin-user__menu-avatar">{user?.name.slice(0, 1) ?? "?"}</span>
          <div className="admin-user__menu-id">
            <span className="adp-menu-title">
              {user?.name ?? "未登录"}
              <em className="adp-showcase-tag">{SHOWCASE_LABEL}</em>
            </span>
            {accountMeta ? <span className="admin-user__menu-role">{accountMeta}</span> : null}
            <span className="admin-user__menu-mail">{user?.email}</span>
          </div>
        </div>

        {isSettings ? (
          <div className="admin-user__status" role="group" aria-label="在线状态">
            <div className="admin-user__status-head">
              <span>在线状态</span>
              {statusSaving ? <em>切换中…</em> : null}
            </div>
            <div className="admin-user__statusopts">
              {WORK_STATUSES.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  className={`admin-user__statusopt${user?.status === item.key ? " is-on" : ""}`}
                  disabled={statusSaving}
                  onClick={() => void changeWorkStatus(item.key)}
                >
                  <i className={`admin-user__dot is-${item.key}`} />
                  {item.label}
                </button>
              ))}
            </div>
            <p className="admin-user__statushint">
              {user?.status === "away"
                ? "暂离：新的顾客会话不会分配给你。"
                : "只有「在线」会接收新分配的顾客会话。"}
            </p>
            {statusError ? <p className="admin-user__statuserr">{statusError}</p> : null}
          </div>
        ) : (
          <>
            <div className="admin-user__status admin-user__status--readonly">
              <div className="admin-user__status-head">
                <span>在线状态</span>
                <span className="admin-user__statusnow">
                  <i className={`admin-user__dot is-${user?.status ?? "offline"}`} />
                  {statusLabel(user?.status)}
                </span>
              </div>
              <p className="admin-user__statushint">
                {user?.status === "away"
                  ? "暂离：新的顾客会话不会分配给你。"
                  : "只有「在线」会接收新分配的顾客会话。"}
              </p>
            </div>
            <p className="admin-user__menuhint">账号操作在左下角「设置」里。</p>
          </>
        )}

        {isSettings ? (
          <>
            <div className="admin-user__actions">
              <button
                type="button"
                role="menuitem"
                className="admin-user__opt"
                onClick={() => {
                  setMenuOpen(false);
                  navigate("/account");
                }}
              >
                <span className="admin-user__opt-name">修改密码</span>
              </button>
              <button
                type="button"
                role="menuitem"
                className="admin-user__opt admin-user__opt--danger"
                onClick={() => void logout()}
              >
                <span className="admin-user__opt-name">退出登录</span>
              </button>
            </div>
          </>
        ) : null}
      </div>
    );
  };

  return (
    <TabsProvider user={user}>
    <div className={`admin-shell admin-pro${fill ? " admin-shell--fill" : ""}${collapsed ? " is-collapsed" : ""}`}>
      {/* 标题栏：Electron 下整条是拖拽区，左边放当前操作人头像，右侧三个按钮给主进程接管 */}
      <header className="adp-titlebar">
        <TabBar user={user} flush={!showSubNav || collapsed} />
        {window.desktop ? (
          <div className="adp-wincontrols">
            <button
              type="button"
              className="adp-wincontrols__btn"
              title="最小化"
              aria-label="最小化"
              onClick={() => void window.desktop?.minimize()}
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
                <path d="M4 8h8" />
              </svg>
            </button>
            <button
              type="button"
              className="adp-wincontrols__btn"
              title={maximized ? "还原" : "最大化"}
              aria-label={maximized ? "还原" : "最大化"}
              onClick={() => void window.desktop?.toggleMaximize()}
            >
              {maximized ? (
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round">
                  <rect x="3.4" y="5.2" width="6" height="6" rx="1" />
                  <path d="M5.4 5.2V3.6h7v7h-1.6" />
                </svg>
              ) : (
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round">
                  <rect x="4.4" y="4.4" width="7.2" height="7.2" rx="1.2" />
                </svg>
              )}
            </button>
            <button
              type="button"
              className="adp-wincontrols__btn adp-wincontrols__btn--close"
              title="关闭"
              aria-label="关闭"
              onClick={() => void window.desktop?.close()}
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
                <path d="M4.6 4.6l6.8 6.8M11.4 4.6l-6.8 6.8" />
              </svg>
            </button>
          </div>
        ) : null}
      </header>

      <aside className="adp-rail" aria-label="主导航">
        <div className="admin-user-wrap adp-rail__me" ref={menuRef}>
          <button
            type="button"
            className={menuOpen ? "admin-user is-open" : "admin-user"}
            title={user ? `${user.name} · ${ROLE_LABELS[user.role] ?? user.role}` : "未登录"}
            aria-label={
              user
                ? `当前操作人 ${user.name} · ${ROLE_LABELS[user.role] ?? user.role}`
                : "未登录"
            }
            aria-haspopup="dialog"
            aria-expanded={menuOpen && menuAt === "me"}
            onClick={() => {
              setMenuAt("me");
              setMenuOpen((open) => !open);
            }}
          >
            <span className="admin-user__avatar">{user?.name.slice(0, 1) ?? "?"}</span>
          </button>
          {menuOpen && menuAt === "me" ? accountMenu() : null}
        </div>

        <nav className="adp-rail__nav">
          {navSections.map((section) => {
            const on = section.key === sectionKey;
            const single = section.items.length === 1;
            const totals = sectionTotals(section.items);
            return (
              <div
                key={section.key}
                className={`adp-mode-wrap${on ? " is-active" : ""}`}
              >
                <button
                  type="button"
                  className={`adp-mode${on ? " is-active" : ""}`}
                  title={section.label}
                  aria-label={section.label}
                  aria-pressed={on}
                  onClick={() => {
                    if (single) {
                      if (collapsed) setCollapsed(false);
                      navigate(section.items[0].to);
                      return;
                    }
                    // 折叠时点图标直接展开并切到该分区；展开后再点同一个图标就收起
                    if (collapsed) {
                      setPicked(section.key);
                      setCollapsed(false);
                      return;
                    }
                    if (section.key === sectionKey) {
                      setCollapsed(true);
                      return;
                    }
                    setPicked(section.key);
                  }}
                >
                  <svg
                    className="adp-mode__icon"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    {ICONS[section.icon] ?? ICONS.chat}
                  </svg>
                  {section.key === "service" && dutyUnread && !on ? (
                    <i className="adp-mode__dot" title="值班有变动" aria-label="值班有变动" />
                  ) : null}
                  {totals.num > 0 ? (
                    <i className="adp-mode__badge" aria-label={`${totals.num} 条待看`}>
                      {totals.num > 99 ? "99+" : totals.num}
                    </i>
                  ) : totals.dot ? (
                    <i className="adp-mode__dot" aria-label="有新变化" />
                  ) : null}
                </button>

                {/* 悬停即弹出该分区的页面名；单页分区没有二级导航，直接点图标进页面 */}
                {single ? null : (
                  <div className="adp-flyout" role="group" aria-label={`${section.label}下的页面`}>
                    <div className="adp-flyout__head">{section.label}</div>
                    <div className="adp-flyout__nav">
                      {section.items.map((item) => {
                        const active = isNavActive(location.pathname, item.to, item.match, item.exact);
                        return (
                          <Link
                            key={item.to}
                            to={item.to}
                            aria-current={active ? "page" : undefined}
                            className={`adp-flyout__item${active ? " is-active" : ""}`}
                          >
                            <span>{item.label}</span>
                            {(() => {
                              const entry = inboxOf(item.to);
                              if (!entry || entry.count <= 0) return null;
                              if (entry.kind === "dot") {
                                return <i className="adp-sublink__dot" aria-hidden="true" />;
                              }
                              return (
                                <i className="adp-sublink__num">
                                  {entry.count > 99 ? "99+" : entry.count}
                                </i>
                              );
                            })()}
                            {item.to === "/admin/duty" && dutyUnread ? (
                              <i className="adp-sublink__dot" aria-hidden="true" />
                            ) : null}
                          </Link>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </nav>

        <div className="adp-rail__foot">
          <button
            type="button"
            className="adp-rail__toggle"
            title="问题反馈"
            aria-label="问题反馈"
            aria-haspopup="dialog"
            aria-expanded={feedbackOpen}
            onClick={() => setFeedbackOpen(true)}
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="12" cy="12" r="9" />
              <path d="M9.6 9.2a2.5 2.5 0 1 1 3.8 2.1c-.8.5-1.4 1-1.4 2.1" />
              <path d="M12 16.8h.01" />
            </svg>
          </button>
          <div className="admin-user-wrap adp-rail__set" ref={setRef}>
            <button
              type="button"
              className={menuOpen && menuAt === "settings" ? "adp-rail__toggle is-open" : "adp-rail__toggle"}
              onClick={() => {
                setMenuAt("settings");
                setMenuOpen((open) => !open);
              }}
              title="设置"
              aria-label="设置"
              aria-haspopup="menu"
              aria-expanded={menuOpen && menuAt === "settings"}
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true">
                <path d="M4 7h16M4 12h16M4 17h10" />
              </svg>
            </button>
            {menuOpen && menuAt === "settings" ? accountMenu("settings") : null}
          </div>
        </div>
      </aside>

      {/* 卡片：二级导航 + 内容面合成一整张，四角 16，四周由外壳带包住 */}
      <div className={`adp-card${showSubNav ? "" : " adp-card--single"}`}>
        {showSubNav ? (
          <aside className="adp-sub" aria-label="当前工作空间的页面">
            <div className="adp-sub__head">
              <h2 className="adp-sub__title">
                {currentSection?.label ?? ""}
                {currentSection && sectionTotals(currentSection.items).num > 0 ? (
                  <span className="adp-sub__count">
                    待办 {sectionTotals(currentSection.items).num}
                  </span>
                ) : null}
              </h2>
            </div>
            <nav className="adp-sub__nav">
              {currentSection?.items.map((item) => {
                const active = isNavActive(location.pathname, item.to, item.match, item.exact);
                const entry = inboxOf(item.to);
                return (
                  <Link
                    key={item.to}
                    to={item.to}
                    aria-current={active ? "page" : undefined}
                    className={`adp-sublink${active ? " is-active" : ""}`}
                  >
                    <span>{item.label}</span>
                    {entry && entry.count > 0 ? (
                      entry.kind === "dot" ? (
                        <i className="adp-sublink__dot" title="有新变化" aria-label="有新变化" />
                      ) : (
                        <i className="adp-sublink__num">
                          {entry.count > 99 ? "99+" : entry.count}
                        </i>
                      )
                    ) : null}
                  </Link>
                );
              })}
            </nav>
          </aside>
        ) : null}

        <div className="adp-main">
          {state === "error" ? (
            <div className="admin-error" role="alert">
              <span>进入后台失败：{error}</span>
              <button
                type="button"
                className="admin-error__retry"
                onClick={() => navigate("/login", { replace: true })}
              >
                去登录
              </button>
            </div>
          ) : null}

          {state === "ready" ? (
            <AdminPanes user={user} />
          ) : (
            <main className="admin-main">
              {state === "error" ? (
                <div className="admin-empty">登录后才能进入后台。</div>
              ) : (
                <PageSkeleton preset="detail" label="正在进入后台" />
              )}
            </main>
          )}
        </div>
      </div>

      {feedbackOpen && user ? (
        <FeedbackSubmitDrawer
          open={feedbackOpen}
          onClose={() => setFeedbackOpen(false)}
          source="app"
          user={user}
          pagePath={location.pathname}
          pageLabel={feedbackPageLabel}
        />
      ) : null}
    </div>
    </TabsProvider>
  );
}
