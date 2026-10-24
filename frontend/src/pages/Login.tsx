import { useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError, saveAuth } from "../api";

export default function Login() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("agent@demo.local");
  const [password, setPassword] = useState("demo1234");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api.login(email.trim(), password);
      saveAuth(result.access_token, result.user);
      navigate(result.user.role === "customer" ? "/" : "/workbench");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登录失败，请稍后再试");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <span className="brand-mark">天天周末</span>
          <h1>客服工作台</h1>
          <p className="muted">退款链路演示 · 示例数据 · 记忆重建</p>
        </div>
        <form onSubmit={submit} className="form-stack">
          <label>
            邮箱
            <input
              type="email"
              value={email}
              autoComplete="username"
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label>
            密码
            <input
              type="password"
              value={password}
              autoComplete="current-password"
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {error ? <div className="callout danger">{error}</div> : null}
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? "登录中…" : "登录"}
          </button>
        </form>
        <div className="login-hint muted small">
          <p>演示账号（密码都是 demo1234）</p>
          <p>客服：agent@demo.local / agent2@demo.local</p>
          <p>主管：supervisor@demo.local</p>
        </div>
      </div>
    </div>
  );
}
