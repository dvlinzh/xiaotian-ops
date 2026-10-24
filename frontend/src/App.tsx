import { lazy, Suspense, useState } from "react";
import type { ReactNode } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import { api, clearAuth, getToken, loadUser, saveAuth } from "./api";
import CustomerChat from "./pages/CustomerChat";
import EvalPage from "./pages/EvalPage";
import Login from "./pages/Login";
import Settings from "./pages/Settings";
import type { Role } from "./types";

const Workbench = lazy(() => import("./pages/Workbench"));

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
            <>
              <Link className={location.pathname === "/eval" ? "active" : ""} to="/eval">
                评测
              </Link>
              <Link className={location.pathname === "/settings" ? "active" : ""} to="/settings">
                设置
              </Link>
            </>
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
        <Route path="/" element={<CustomerChat />} />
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
        <Route
          path="/eval"
          element={
            <RequireAuth roles={["supervisor"]}>
              <Shell>
                <EvalPage />
              </Shell>
            </RequireAuth>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
