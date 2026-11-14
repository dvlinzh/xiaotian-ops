import { lazy, Suspense, useState } from "react";
import type { ReactNode } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import { api, clearAuth, getToken, loadUser, saveAuth } from "./api";
import AdminShell from "./admin/AdminShell";
import AdminCustomer from "./admin/pages/AdminCustomer";
import Login from "./pages/Login";
import ProductPage from "./pages/ProductPage";
import Settings from "./pages/Settings";
import type { Role } from "./types";

const Workbench = lazy(() => import("./pages/Workbench"));

const AdminOverview = lazy(() => import("./admin/pages/Overview"));
const AdminWorkbench = lazy(() => import("./admin/pages/AdminWorkbench"));
const AdminOrders = lazy(() => import("./admin/pages/Orders"));
const AdminPermissions = lazy(() => import("./admin/pages/Permissions"));
const AdminAudit = lazy(() => import("./admin/pages/PermissionAudit"));
const AdminObserve = lazy(() => import("./admin/pages/Observe"));
const AdminReview = lazy(() => import("./admin/pages/Review"));
const AdminSignalRules = lazy(() => import("./admin/pages/SignalRules"));
const AdminSessions = lazy(() => import("./admin/pages/Sessions"));
const AdminTickets = lazy(() => import("./admin/pages/AdminTickets"));
const AdminConfigLlmNode = lazy(() => import("./admin/pages/ConfigLlmNode"));
const AdminConfigSnapshots = lazy(() => import("./admin/pages/ConfigSnapshots"));
const AdminConfigResources = lazy(() => import("./admin/pages/ConfigResources"));
const AdminEval = lazy(() => import("./admin/pages/Eval"));
const AdminEvalSet = lazy(() => import("./admin/pages/EvalSet"));
const AdminEvaluators = lazy(() => import("./admin/pages/Evaluators"));


function AdminPage({ children }: { children: ReactNode }) {
  return (
    <AdminShell>
      <Suspense fallback={<div className="admin-empty">加载中…</div>}>{children}</Suspense>
    </AdminShell>
  );
}

/** 保留 query 的重定向（/admin/ops?session=x → /admin/observe?session=x）。 */
function RedirectPreservingQuery({ to }: { to: string }) {
  const location = useLocation();
  return <Navigate to={`${to}${location.search}`} replace />;
}

function RequireAuth({ roles, children }: { roles: Role[]; children: ReactNode }) {
  const user = loadUser();
  if (!getToken() || !user) return <Navigate to="/login" replace />;
  if (!roles.includes(user.role)) {
    return <Navigate to={user.role === "customer" ? "/" : "/workbench"} replace />;
  }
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
          <span className="brand-sub">退款工作台</span>
          <span className="demo-tag">示例数据 · 记忆重建</span>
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
        {/* 旧版顾客聊天页下线：根路径直接进新后台 */}
        <Route path="/" element={<Navigate to="/admin/overview" replace />} />
        <Route path="/product/:id" element={<ProductPage />} />
        <Route path="/login" element={<Login />} />
        <Route
          path="/workbench"
          element={
            <RequireAuth roles={["agent", "supervisor"]}>
              <Shell bare>
                <Suspense fallback={<div className="workbench-loading">加载工作台…</div>}>
                  <Workbench />
                </Suspense>
              </Shell>
            </RequireAuth>
          }
        />
        <Route
          path="/settings"
          element={
            <RequireAuth roles={["supervisor"]}>
              <Shell>
                <Settings />
              </Shell>
            </RequireAuth>
          }
        />
        {/* 管理后台壳：不登录，直接挂现有页面 */}
        <Route path="/admin" element={<Navigate to="/admin/overview" replace />} />
        <Route
          path="/admin/customer"
          element={
            <AdminShell fill>
              <AdminCustomer />
            </AdminShell>
          }
        />
        <Route
          path="/admin/workbench"
          element={
            <AdminShell fill>
              <Suspense fallback={<div className="workbench-loading">加载工作台…</div>}>
                <AdminWorkbench />
              </Suspense>
            </AdminShell>
          }
        />
        <Route path="/admin/overview" element={<AdminPage><AdminOverview /></AdminPage>} />
        <Route path="/admin/orders" element={<AdminPage><AdminOrders /></AdminPage>} />
        <Route path="/admin/permissions" element={<AdminPage><AdminPermissions /></AdminPage>} />
        <Route path="/admin/audit" element={<AdminPage><AdminAudit /></AdminPage>} />
        <Route path="/admin/ops" element={<RedirectPreservingQuery to="/admin/observe" />} />
        <Route path="/admin/observe" element={<AdminPage><AdminObserve /></AdminPage>} />
        <Route path="/admin/review" element={<AdminPage><AdminReview /></AdminPage>} />
        <Route path="/admin/config/signal-rules" element={<AdminPage><AdminSignalRules /></AdminPage>} />
        <Route path="/admin/sessions" element={<AdminPage><AdminSessions /></AdminPage>} />
        <Route path="/admin/tickets" element={<AdminPage><AdminTickets /></AdminPage>} />
        {/* 配置：LLM 四节点 + 配置快照 / Tools / Skills / 知识库 */}
        <Route path="/admin/config" element={<Navigate to="/admin/config/llm/safety" replace />} />
        <Route path="/admin/config/llm" element={<Navigate to="/admin/config/llm/safety" replace />} />
        <Route path="/admin/config/llm/snapshots" element={<AdminPage><AdminConfigSnapshots /></AdminPage>} />
        <Route path="/admin/config/llm/:node" element={<AdminPage><AdminConfigLlmNode /></AdminPage>} />
        <Route path="/admin/config/tools" element={<Navigate to="/admin/config/resources/tools" replace />} />
        <Route path="/admin/config/skills" element={<Navigate to="/admin/config/resources/skills" replace />} />
        <Route path="/admin/config/kb" element={<Navigate to="/admin/config/resources/kb" replace />} />
        <Route path="/admin/config/connectors" element={<Navigate to="/admin/config/resources/connectors" replace />} />
        <Route
          path="/admin/config/resources/:tab"
          element={<AdminPage><AdminConfigResources /></AdminPage>}
        />
        <Route path="/admin/model" element={<Navigate to="/admin/config/llm/safety" replace />} />
        <Route path="/admin/eval" element={<AdminPage><AdminEval /></AdminPage>} />
        <Route path="/admin/evalset" element={<AdminPage><AdminEvalSet /></AdminPage>} />
        <Route path="/admin/evaluators" element={<AdminPage><AdminEvaluators /></AdminPage>} />

        {/* 运行配置与版本与发布已并入「配置 · LLM 节点」，老地址跳过去 */}
        <Route path="/admin/run-config" element={<Navigate to="/admin/config/llm/safety" replace />} />
        <Route path="/admin/release" element={<Navigate to="/admin/config/llm/snapshots" replace />} />
        <Route path="/admin/*" element={<Navigate to="/admin/overview" replace />} />
        <Route path="*" element={<Navigate to="/admin/overview" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
