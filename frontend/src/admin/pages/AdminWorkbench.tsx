import { useNavigate } from "react-router-dom";

import { clearAuth, loadUser } from "../../api";
import AgentWorkbench from "../../components/workbench/AgentWorkbench";
import { canEditPath } from "../page-roles";
import "../../workbench.css";
import "./AdminWorkbench.css";

/** 管理后台里的客服工作台：客服只看自己的会话；主管看全部且能接管；开发者看全部但只读。 */
export default function AdminWorkbench() {
  const navigate = useNavigate();
  const user = loadUser();
  if (!user) return null;
  const scope = user.role === "agent" ? "mine" : "all";
  const readOnly = !canEditPath(user, "/admin/workbench");

  const logout = () => {
    clearAuth();
    navigate("/login");
  };

  return (
    <AgentWorkbench
      user={user}
      onLogout={logout}
      scope={scope}
      readOnly={readOnly}
    />
  );
}
