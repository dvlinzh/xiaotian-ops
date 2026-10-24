import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError, clearAuth, getToken, loadUser, saveAuth } from "../api";
import AgentWorkbench from "../components/workbench/AgentWorkbench";
import SupervisorLive from "../components/workbench/SupervisorLive";
import type { User } from "../types";
import "../workbench.css";

export default function Workbench() {
  const navigate = useNavigate();
  const [user, setUser] = useState<User | null>(() => loadUser());

  useEffect(() => {
    if (!getToken() || !user) navigate("/login", { replace: true });
  }, [user, navigate]);

  if (!user) return null;

  const logout = () => {
    clearAuth();
    navigate("/login");
  };

  const changeStatus = async (status: string) => {
    const token = getToken();
    if (!token) return;
    try {
      const updated = await api.updateStatus(status as "online" | "busy" | "away" | "offline");
      saveAuth(token, updated);
      setUser(updated);
    } catch (err) {
      // 状态切换失败不打断工作台，保持原状态。
      if (err instanceof ApiError && err.status === 401) navigate("/login", { replace: true });
    }
  };

  if (user.role === "supervisor") {
    return <SupervisorLive user={user} onLogout={logout} onStatus={(status) => void changeStatus(status)} />;
  }
  return <AgentWorkbench user={user} onLogout={logout} onStatus={(status) => void changeStatus(status)} />;
}
