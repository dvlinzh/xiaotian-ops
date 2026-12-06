import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { api, ApiError, getToken, loadUser, saveAuth } from "../api";
import { homeFor } from "../admin/page-roles";
import type { User } from "../types";
import "./login.css";

const ROLE_LABELS: Record<string, string> = {
  developer: "开发者",
  supervisor: "管理员",
  agent: "客服",
};

type QuickAccount = { employee_no: string; name: string; role: string };
type ShowcaseAccount = QuickAccount & { phone?: string | null };

const RECENT_KEY = "ttzm_recent_logins";

function readRecent(): QuickAccount[] {
  try {
    const raw = localStorage.getItem(RECENT_KEY);
    if (!raw) return [];
    const list = JSON.parse(raw);
    if (!Array.isArray(list)) return [];
    return list.filter((item) => item && typeof item.employee_no === "string" && item.employee_no);
  } catch {
    return [];
  }
}

function writeRecent(list: QuickAccount[]) {
  localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 5)));
}

/** 登录：外层「账号登录 / 快捷登录」二选一，内层「工号密码 / 手机验证码」二选一。 */
export default function Login() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"account" | "quick">("account");
  const [tab, setTab] = useState<"no" | "phone">("no");

  const [employeeNo, setEmployeeNo] = useState("");
  const [password, setPassword] = useState("");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [remember, setRemember] = useState(true);

  const [error, setError] = useState("");
  const [forgot, setForgot] = useState(false);
  const [busy, setBusy] = useState(false);
  const [quickBusy, setQuickBusy] = useState("");

  const [recent, setRecent] = useState<QuickAccount[]>([]);
  const [showcase, setShowcase] = useState<ShowcaseAccount[]>([]);
  const [showcaseEnabled, setShowcaseEnabled] = useState(false);

  const [countdown, setCountdown] = useState(0);
  const [devCode, setDevCode] = useState("");
  const [sending, setSending] = useState(false);
  const timer = useRef<number | null>(null);
  const hintRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const user = loadUser();
    if (getToken() && user) navigate(homeFor(user), { replace: true });
  }, [navigate]);

  useEffect(() => {
    setRecent(readRecent());
    api
      .showcaseAccounts()
      .then((result) => {
        setShowcaseEnabled(result.enabled);
        setShowcase(result.accounts);
      })
      .catch(() => {
        // 名单拿不到就不显示演示账号，不挡路
      });
  }, []);

  useEffect(() => {
    if (countdown <= 0) return;
    timer.current = window.setTimeout(() => setCountdown((value) => value - 1), 1000);
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [countdown]);

  // 提示是浮层：点外面或按 Esc 收回，不占表单的位置。
  useEffect(() => {
    if (!forgot) return;
    const onPointerDown = (event: MouseEvent) => {
      if (hintRef.current && !hintRef.current.contains(event.target as Node)) {
        setForgot(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setForgot(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [forgot]);

  const finish = (result: { access_token: string; user: User }) => {
    if (result.user.role === "customer") {
      setError("这是顾客账号，进不了后台");
      return;
    }
    saveAuth(result.access_token, result.user);
    const no = result.user.employee_no ?? "";
    if (no) {
      const item: QuickAccount = { employee_no: no, name: result.user.name, role: result.user.role };
      const next = remember
        ? [item, ...readRecent().filter((row) => row.employee_no !== no)]
        : readRecent().filter((row) => row.employee_no !== no);
      writeRecent(next);
      setRecent(next);
    }
    navigate(homeFor(result.user), { replace: true });
  };

  const submitNo = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      finish(await api.login(employeeNo.trim(), password));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登录失败，请稍后再试");
    } finally {
      setBusy(false);
    }
  };

  const sendCode = async () => {
    if (!/^1\d{10}$/.test(phone)) {
      setError("手机号要 11 位，1 开头");
      return;
    }
    setSending(true);
    setError("");
    try {
      const result = await api.sendCode(phone);
      setCountdown(60);
      if (result.dev_code) {
        setDevCode(result.dev_code);
        setCode(result.dev_code);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "发验证码失败");
    } finally {
      setSending(false);
    }
  };

  const submitPhone = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      finish(await api.loginPhone(phone, code.trim()));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登录失败，请稍后再试");
    } finally {
      setBusy(false);
    }
  };

  const quickEnter = async (no: string) => {
    setQuickBusy(no);
    setError("");
    try {
      finish(await api.quickLogin(no));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "快捷登录失败，请用账号登录");
      const next = readRecent().filter((row) => row.employee_no !== no);
      writeRecent(next);
      setRecent(next);
    } finally {
      setQuickBusy("");
    }
  };

  const forget = (no: string) => {
    const next = readRecent().filter((row) => row.employee_no !== no);
    writeRecent(next);
    setRecent(next);
  };

  const switchMode = (next: "account" | "quick") => {
    setMode(next);
    setError("");
    setForgot(false);
  };

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="login-brand">
          <span className="brand-mark">天天周末</span>
          <h1>{mode === "account" ? "登录" : "快捷登录"}</h1>
        </div>

        <div className="login-modes" role="tablist" aria-label="登录方式">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "account"}
            className={mode === "account" ? "login-modes__btn is-active" : "login-modes__btn"}
            onClick={() => switchMode("account")}
          >
            账号登录
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "quick"}
            className={mode === "quick" ? "login-modes__btn is-active" : "login-modes__btn"}
            onClick={() => switchMode("quick")}
          >
            快捷登录
          </button>
        </div>

        {mode === "account" ? (
          <>
            <div className="login-tabs" role="tablist" aria-label="账号登录方式">
              <button
                type="button"
                role="tab"
                aria-selected={tab === "no"}
                className={tab === "no" ? "login-tabs__btn is-active" : "login-tabs__btn"}
                onClick={() => {
                  setTab("no");
                  setError("");
                  setForgot(false);
                }}
              >
                工号登录
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "phone"}
                className={tab === "phone" ? "login-tabs__btn is-active" : "login-tabs__btn"}
                onClick={() => {
                  setTab("phone");
                  setError("");
                  setForgot(false);
                }}
              >
                手机号登录
              </button>
            </div>

            {tab === "no" ? (
              <form onSubmit={submitNo} className="form-stack">
                <label>
                  工号
                  <input
                    type="text"
                    value={employeeNo}
                    inputMode="numeric"
                    autoComplete="username"
                    maxLength={7}
                    placeholder="7 位数字"
                    autoFocus
                    required
                    onChange={(event) => setEmployeeNo(event.target.value.replace(/\D/g, ""))}
                  />
                </label>
                <div className="login-field">
                  <div className="login-field__head">
                    <span>密码</span>
                    <div className="login-hint-wrap" ref={hintRef}>
                      <button
                        type="button"
                        className="login-forgot-link"
                        aria-expanded={forgot}
                        onClick={() => setForgot((open) => !open)}
                      >
                        <i className="login-forgot-link__icon">?</i>
                        忘记密码
                      </button>
                      {forgot ? (
                        <p className="login-hint" role="status">
                          请联系你的主管或管理员重置密码
                        </p>
                      ) : null}
                    </div>
                  </div>
                  <input
                    type="password"
                    value={password}
                    autoComplete="current-password"
                    required
                    onChange={(event) => setPassword(event.target.value)}
                  />
                </div>
                {error ? <div className="callout danger">{error}</div> : null}
                <button type="submit" className="primary-button" disabled={busy}>
                  {busy ? "登录中…" : "登录"}
                </button>
                <label className="login-remember">
                  <input
                    type="checkbox"
                    checked={remember}
                    onChange={(event) => setRemember(event.target.checked)}
                  />
                  <span>下次用快捷登录</span>
                </label>
              </form>
            ) : (
              <form onSubmit={submitPhone} className="form-stack">
                <label>
                  手机号
                  <input
                    type="tel"
                    value={phone}
                    inputMode="numeric"
                    autoComplete="tel"
                    maxLength={11}
                    placeholder="11 位手机号"
                    autoFocus
                    required
                    onChange={(event) => setPhone(event.target.value.replace(/\D/g, ""))}
                  />
                </label>
                <label>
                  验证码
                  <div className="login-code">
                    <input
                      type="text"
                      value={code}
                      inputMode="numeric"
                      maxLength={6}
                      placeholder="6 位数字"
                      required
                      onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
                    />
                    <button
                      type="button"
                      className="login-code__send"
                      disabled={sending || countdown > 0}
                      onClick={() => void sendCode()}
                    >
                      {countdown > 0 ? `${countdown} 秒后重发` : sending ? "发送中…" : "获取验证码"}
                    </button>
                  </div>
                </label>
                {devCode ? (
                  <p className="login-devcode">
                    演示验证码 <b>{devCode}</b>，已自动填入（没接短信网关）
                  </p>
                ) : null}
                {error ? <div className="callout danger">{error}</div> : null}
                <button type="submit" className="primary-button" disabled={busy}>
                  {busy ? "登录中…" : "登录"}
                </button>
                <label className="login-remember">
                  <input
                    type="checkbox"
                    checked={remember}
                    onChange={(event) => setRemember(event.target.checked)}
                  />
                  <span>下次用快捷登录</span>
                </label>
              </form>
            )}
          </>
        ) : (
          <>
            {error ? <div className="callout danger">{error}</div> : null}

            <div className="quick-list">
              <div className="quick-list__title">这台电脑登录过的</div>
              {recent.length === 0 ? (
                <p className="quick-empty">
                  用账号登录一次并勾选记住，这里就会出现。
                </p>
              ) : (
                recent.map((item) => (
                  <div key={item.employee_no} className="quick-row">
                    <button
                      type="button"
                      className="quick-row__main"
                      disabled={Boolean(quickBusy)}
                      onClick={() => void quickEnter(item.employee_no)}
                    >
                      <span className="quick-avatar">{item.name.slice(0, 1)}</span>
                      <span className="quick-row__text">
                        <b>{item.name}</b>
                        <small>
                          {ROLE_LABELS[item.role] ?? item.role} · {item.employee_no}
                        </small>
                      </span>
                      <span className="quick-row__go">
                        {quickBusy === item.employee_no ? "进入中…" : "进入"}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="quick-row__forget"
                      title="从这台电脑移除"
                      onClick={() => forget(item.employee_no)}
                    >
                      ×
                    </button>
                  </div>
                ))
              )}
            </div>

            {showcaseEnabled && showcase.length > 0 ? (
              <div className="quick-showcase">
                <div className="quick-showcase__title">演示账号</div>
                <div className="quick-showcase__grid">
                  {showcase.map((item) => (
                    <button
                      key={item.employee_no}
                      type="button"
                      className="quick-showcase__btn"
                      disabled={Boolean(quickBusy)}
                      onClick={() => void quickEnter(item.employee_no)}
                    >
                      {item.name}
                      <small>{item.employee_no}</small>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            <button type="button" className="login-back" onClick={() => switchMode("account")}>
              ← 回到账号登录
            </button>
          </>
        )}
      </div>
    </div>
  );
}
