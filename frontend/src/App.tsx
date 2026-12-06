import { lazy, Suspense, useState } from "react";
import type { ReactNode } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import { api, clearAuth, getToken, loadUser, saveAuth } from "./api";
import AdminShell from "./admin/AdminShell";
import { homeFor } from "./admin/page-roles";
import { PageSkeleton } from "./components/ui/Skeleton";
import Account from "./pages/Account";
import Login from "./pages/Login";
import ProductPage from "./pages/ProductPage";
import Settings from "./pages/Settings";
import type { Role } from "./types";

const Workbench = lazy(() => import("./pages/Workbench"));


/** 后台页面：这里只查登录；角色能看哪一页由 AdminShell 判，越权显示 403 页面。 */
function AdminPage({ children }: { children: ReactNode }) {
  return (
    <RequireAuth>
      <AdminShell>
        <Suspense fallback={<PageSkeleton preset="detail" label="正在加载页面" />}>{children}</Suspense>
      </AdminShell>
    </RequireAuth>
  );
}

/** 根路径和未知地址：按角色送回各自的首页，没有会话就去登录。 */
function Home() {
  const user = loadUser();
  if (!getToken() || !user) return <Navigate to="/login" replace />;
  return <Navigate to={homeFor(user)} replace />;
}

/** 保留 query 的重定向（/admin/ops?session=x → /admin/observe?session=x）。 */
function RedirectPreservingQuery({ to }: { to: string }) {
  const location = useLocation();
  return <Navigate to={`${to}${location.search}`} replace />;
}

function RequireAuth({ children }: { children: ReactNode }) {
  const user = loadUser();
  if (!getToken() || !user) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

/** 老顾客工作台与设置页还用它：角色不对直接送回自己的落点。 */
function RequireRole({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const user = loadUser();
  if (!getToken() || !user) return <Navigate to="/login" replace />;
  if (!roles.includes(user.role)) return <Navigate to={homeFor(user)} replace />;
  return <>{children}</>;
}

function Shell({ children, bare = false }: { children: ReactNode; bare?: boolean }) {
  const [user, setUser] = useState(loadUser());
  const location = useLocation();
  const navigate = useNavigate();
  const logout = () => {
    clearAuth();
    navigate("/login");
  };
  const changeStatus = async (status: "online" | "busy" | "away" | "offline") => {
    const token = getToken();
    if (!user || !token) return;
    try {
      const updated = await api.updateStatus(status);
      saveAuth(token, updated);
      setUser(updated);
    } catch {
      // 状态切换失败不打断工作台；保持原状态
    }
  };
  if (bare) return <div className="app-shell bare">{children}</div>;
  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">天天周末</span>
          <span className="brand-sub">客服工作台</span>
          <span className="showcase-tag">演示数据</span>
        </div>
        <nav className="topnav">
          <Link className={location.pathname.startsWith("/workbench") ? "active" : ""} to="/workbench">
            工作台
          </Link>
          {user?.role === "supervisor" && (
            <Link className={location.pathname === "/settings" ? "active" : ""} to="/settings">
              设置
            </Link>
          )}
        </nav>
        <div className="topbar-user">
          {user ? (
            <select
              className="status-select"
              value={user.status}
              onChange={(event) => void changeStatus(event.target.value as "online" | "busy" | "away" | "offline")}
              title="客服在线状态"
            >
              <option value="online">在线</option>
              <option value="busy">忙碌</option>
              <option value="away">离开</option>
              <option value="offline">离线</option>
            </select>
          ) : null}
          <span>
            {user?.name} · {user?.role === "supervisor" ? "主管" : "客服"}
          </span>
          <button className="link-button" onClick={logout}>
            退出
          </button>
        </div>
      </header>
      <main className="shell-main">{children}</main>
    </div>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* 旧版顾客聊天页下线：根路径按角色送回各自首页 */}
        <Route path="/" element={<Home />} />
        <Route path="/product/:id" element={<ProductPage />} />
        <Route path="/login" element={<Login />} />
        <Route
          path="/workbench"
          element={
            <RequireRole roles={["agent", "developer"]}>
              <Shell bare>
                <Suspense fallback={<div className="workbench-loading">加载工作台…</div>}>
                  <Workbench />
                </Suspense>
              </Shell>
            </RequireRole>
          }
        />
        <Route
          path="/settings"
          element={
            <RequireRole roles={["supervisor", "developer"]}>
              <Shell>
                <Settings />
              </Shell>
            </RequireRole>
          }
        />
        {/* 管理后台壳 */}
        <Route path="/admin" element={<Home />} />
        <Route
          path="/account"
          element={
            <RequireAuth>
              <Account />
            </RequireAuth>
          }
        />
        <Route path="/admin/overview" element={<Navigate to="/admin/dashboard" replace />} />
        <Route path="/admin/bad-cases" element={<Navigate to="/admin/diagnosis" replace />} />
        <Route path="/admin/ops" element={<RedirectPreservingQuery to="/admin/observe" />} />
        <Route path="/admin/review" element={<Navigate to="/admin/diagnosis" replace />} />
        {/* 老地址兜底：工单在「工作台」处理，不再有独立页 */}
        <Route path="/admin/tickets" element={<Navigate to="/admin/workbench" replace />} />
        {/* 配置：模型清单；LLM 四节点参数在「开发 · 模型配置」里，老地址一次跳过去 */}
        <Route path="/admin/config" element={<Navigate to="/admin/config/models" replace />} />
        <Route path="/admin/config/llm" element={<Navigate to="/admin/developer/model" replace />} />
        <Route path="/admin/config/llm/snapshots" element={<Navigate to="/admin/developer/model" replace />} />
        <Route path="/admin/config/llm/:node" element={<Navigate to="/admin/developer/model" replace />} />
        <Route path="/admin/config/tools" element={<Navigate to="/admin/developer/skills" replace />} />
        <Route path="/admin/config/skills" element={<Navigate to="/admin/developer/skills" replace />} />
        <Route path="/admin/config/kb" element={<Navigate to="/admin/knowledge-admin" replace />} />
        <Route path="/admin/config/connectors" element={<Navigate to="/admin/developer/skills" replace />} />
        <Route path="/admin/config/resources/kb" element={<Navigate to="/admin/knowledge-admin" replace />} />
        <Route path="/admin/config/resources/connectors" element={<Navigate to="/admin/developer/skills" replace />} />
        {/* 资源与工具已并入开发者后台的 Skill 管理，老地址直接过去 */}
        <Route path="/admin/config/resources/:tab" element={<Navigate to="/admin/developer/skills" replace />} />
        <Route path="/admin/model" element={<Navigate to="/admin/developer/model" replace />} />
        {/* Studio 已并入「开发 · 评测集 / 运行记录」，老地址直接过去 */}
        <Route path="/admin/eval" element={<Navigate to="/admin/developer/evalset" replace />} />
        <Route path="/admin/evalset" element={<Navigate to="/admin/developer/evalset" replace />} />
        {/* 评分器已并入评测集，老地址带着 ?evaluator= 深链一起过去 */}
        <Route
          path="/admin/evaluators"
          element={<RedirectPreservingQuery to="/admin/developer/evalset" />}
        />

        {/* 运行配置与版本与发布已并入「开发」分区，老地址跳过去 */}
        <Route path="/admin/run-config" element={<Navigate to="/admin/developer/model" replace />} />
        <Route path="/admin/release" element={<Navigate to="/admin/developer/release" replace />} />
        {/* 后台：一个外壳 + 按标签常驻的多个页面，页面由 admin-routes 的路径表渲染 */}
        <Route path="/admin/*" element={<AdminPage><span /></AdminPage>} />
        <Route path="*" element={<Home />} />
      </Routes>
    </BrowserRouter>
  );
}
