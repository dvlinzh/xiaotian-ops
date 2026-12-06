import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { api, ApiError, clearAuth, getToken, loadUser } from "../api";

const ROLE_LABELS: Record<string, string> = {
  developer: "开发者",
  supervisor: "管理员",
  agent: "客服",
  customer: "顾客",
};

/** 改自己的密码。改完令牌作废，必须重新登录。 */
export default function Account() {
  const navigate = useNavigate();
  const user = loadUser();
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  if (!getToken() || !user) {
    return (
      <div className="login-page">
        <div className="login-card">
          <p className="muted">请先登录。</p>
          <Link to="/login">去登录</Link>
        </div>
      </div>
    );
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    if (newPassword !== confirm) {
      setError("两次输入的新密码不一样");
      return;
    }
    if (newPassword.length < 8) {
      setError("新密码至少 8 位");
      return;
    }
    setBusy(true);
    try {
      await api.changePassword(oldPassword, newPassword);
      setDone(true);
      clearAuth();
      window.setTimeout(() => navigate("/login", { replace: true }), 1200);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "改密码失败，请稍后再试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <h1>修改密码</h1>
          <p className="muted">
            {user.name}
            {user.name !== (ROLE_LABELS[user.role] ?? user.role)
              ? ` · ${ROLE_LABELS[user.role] ?? user.role}`
              : ""}
            {` · ${user.email}`}
          </p>
        </div>
        {done ? (
          <div className="callout">密码已改，正在回到登录页…</div>
        ) : (
          <form onSubmit={submit} className="form-stack">
            <label>
              原密码
              <input
                type="password"
                value={oldPassword}
                autoComplete="current-password"
                required
                autoFocus
                onChange={(event) => setOldPassword(event.target.value)}
              />
            </label>
            <label>
              新密码
              <input
                type="password"
                value={newPassword}
                autoComplete="new-password"
                required
                minLength={8}
                onChange={(event) => setNewPassword(event.target.value)}
              />
            </label>
            <label>
              再输一次
              <input
                type="password"
                value={confirm}
                autoComplete="new-password"
                required
                minLength={8}
                onChange={(event) => setConfirm(event.target.value)}
              />
            </label>
            {error ? <div className="callout danger">{error}</div> : null}
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? "保存中…" : "保存"}
            </button>
          </form>
        )}
        <p className="login-hint muted small">
          <Link to="/admin/overview">返回后台</Link>
        </p>
      </div>
    </div>
  );
}
