import { useNavigate } from "react-router-dom";

import { api, clearAuth, getToken, loadUser, saveAuth } from "../../api";
import AgentWorkbench from "../../components/workbench/AgentWorkbench";
import "../../workbench.css";
import "./AdminWorkbench.css";

/** 管理后台里的客服工作台：看全部会话（主管视角），不再按个人归属过滤。 */
export default function AdminWorkbench() {
  const navigate = useNavigate();
  const user = loadUser();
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
    } catch {
      // 状态更新失败不打断工作台
    }
  };

  return <AgentWorkbench user={user} onLogout={logout} onStatus={changeStatus} scope="all" />;
}
