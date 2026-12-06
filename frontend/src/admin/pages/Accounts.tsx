import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError, loadUser } from "../../api";
import { RefreshHint, SkeletonTable } from "../../components/ui/Skeleton";
import type { Role, User } from "../../types";
import { ListEmpty, ListHead, ListPanel } from "../components/ListManager";
import "./accounts.css";

type StaffRole = "agent" | "supervisor" | "developer";

const ROLE_LABELS: Record<Role, string> = {
  developer: "开发者",
  supervisor: "管理员",
  agent: "客服",
  customer: "顾客",
};

const ASSIGNABLE: StaffRole[] = ["agent", "supervisor", "developer"];

function hireDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function maskPhone(phone?: string | null): string {
  if (!phone) return "";
  if (phone.length !== 11) return phone;
  return `${phone.slice(0, 3)}****${phone.slice(7)}`;
}

/** 员工管理：这个团队有谁、什么角色、手机绑没绑、账号在不在用。权限去「权限管理」配。 */
export default function Accounts() {
  const me = loadUser();
  const isDeveloper = me?.role === "developer";
  const creatableRoles = ASSIGNABLE.filter((item) => isDeveloper || item !== "developer");
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [creating, setCreating] = useState(false);
  const [employeeNo, setEmployeeNo] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState<StaffRole>("agent");
  const [phone, setPhone] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      setUsers(await api.listUsers());
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取账号失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (!creating) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setCreating(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [creating]);

  const openCreate = () => {
    setEmployeeNo("");
    setName("");
    setRole(creatableRoles[0] ?? "agent");
    setPhone("");
    setPassword("");
    setError("");
    setCreating(true);
  };

  const create = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.createUser({
        employee_no: employeeNo.trim(),
        name: name.trim(),
        role,
        password,
        phone: phone.trim() || undefined,
      });
      setCreating(false);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "新建失败");
    } finally {
      setBusy(false);
    }
  };

  const toggleEnabled = async (user: User) => {
    try {
      await api.patchUser(user.id, { enabled: !user.enabled });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
    }
  };

  const changeRole = async (user: User, next: string) => {
    try {
      await api.patchUser(user.id, { role: next as StaffRole });
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "改角色失败");
    }
  };

  const resetPassword = async (user: User) => {
    const next = window.prompt(`给「${user.name}」设一个新密码（至少 6 位）`);
    if (!next) return;
    if (next.length < 6) {
      setError("密码至少 6 位");
      return;
    }
    try {
      await api.patchUser(user.id, { password: next });
      setError("");
      window.alert(`已重置。把新密码单独发给${user.name}，他登录后可以自己改。`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重置失败");
    }
  };

  const enabledCount = users.filter((user) => user.enabled !== false).length;
  const disabledCount = users.length - enabledCount;

  return (
    <div className="adm-page acc-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">员工管理</h1>
        <RefreshHint show={loading && users.length > 0} />
      </header>

      {error && !creating ? <div className="callout danger">{error}</div> : null}

      <div className="acc-stats" aria-label="员工账号统计">
        <div className="acc-stat">
          <span className="acc-stat__label">员工账号</span>
          <strong>{users.length}</strong>
          <span className="acc-stat__unit">位</span>
        </div>
        <div className="acc-stat acc-stat--on">
          <span className="acc-stat__label">已启用</span>
          <strong>{enabledCount}</strong>
        </div>
        <div className="acc-stat acc-stat--off">
          <span className="acc-stat__label">已停用</span>
          <strong>{disabledCount}</strong>
        </div>
      </div>

      <ListPanel label="员工列表">
        <ListHead
          title="员工列表"
          count={`${users.length} 位`}
          actions={
            <button type="button" className="adm-btn adm-btn--primary" onClick={openCreate}>
              添加账号
            </button>
          }
        />
        {loading && users.length === 0 ? (
          <SkeletonTable rows={8} cols={5} />
        ) : users.length === 0 ? (
          <ListEmpty>还没有账号，点「添加账号」开第一个。</ListEmpty>
        ) : (
          <div className="acc-table-wrap">
            <table className="acc-table acc-table--people">
              <thead>
                <tr>
                  <th>员工</th>
                  <th>入职日期</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => {
                  const self = user.id === me?.id;
                  const locked = user.role === "developer" && !isDeveloper;
                  return (
                    <tr key={user.id} className={user.enabled === false ? "is-off" : undefined}>
                      <td>
                        <div className="acc-person">
                          <span className={`acc-avatar acc-avatar--${user.role}`} aria-hidden="true">
                            {user.name.slice(0, 1)}
                          </span>
                          <span className="acc-person__main">
                            <span className="acc-person__name">
                              <span className="acc-name">{user.name}</span>
                              {self ? <span className="acc-self">我</span> : null}
                              {locked ? <span className="acc-lock">开发者账号</span> : null}
                            </span>
                            <span className="acc-person__meta">
                              工号 {user.employee_no ?? "—"} · {user.phone ? maskPhone(user.phone) : "未绑手机"}
                            </span>
                          </span>
                        </div>
                      </td>
                      <td className="acc-date">{hireDate(user.hired_at)}</td>
                      <td>
                        <select
                          value={user.role}
                          disabled={self || locked}
                          onChange={(event) => void changeRole(user, event.target.value)}
                        >
                          {ASSIGNABLE.map((item) => (
                            <option key={item} value={item}>
                              {ROLE_LABELS[item]}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <span className={user.enabled === false ? "acc-state is-off" : "acc-state"}>
                          {user.enabled === false ? "已停用" : "正常"}
                        </span>
                      </td>
                      <td>
                        <div className="acc-actions">
                          <button type="button" disabled={locked} onClick={() => void resetPassword(user)}>
                            重置密码
                          </button>
                          <button
                            type="button"
                            disabled={self || locked}
                            className={user.enabled === false ? "" : "is-danger"}
                            onClick={() => void toggleEnabled(user)}
                          >
                            {user.enabled === false ? "启用" : "停用"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </ListPanel>

      {creating ? (
        <div className="acc-modal" role="dialog" aria-modal="true" aria-label="添加账号">
          <div className="acc-modal__mask" onClick={() => (busy ? null : setCreating(false))} />
          <form className="acc-modal__card" onSubmit={create}>
            <header className="acc-modal__head">
              <h3>添加账号</h3>
              <p>工号是登录名，建好后不能改；手机号可以后补。</p>
            </header>

            {error ? <div className="callout danger">{error}</div> : null}

            <div className="acc-modal__grid">
              <label className="acc-field">
                <span>工号</span>
                <input
                  className="adm-input"
                  type="text"
                  value={employeeNo}
                  required
                  inputMode="numeric"
                  maxLength={7}
                  placeholder="7 位数字"
                  onChange={(event) => setEmployeeNo(event.target.value.replace(/\D/g, ""))}
                />
              </label>
              <label className="acc-field">
                <span>姓名</span>
                <input
                  className="adm-input"
                  value={name}
                  required
                  placeholder="真名或常用称呼"
                  onChange={(event) => setName(event.target.value)}
                />
              </label>
              <label className="acc-field">
                <span>角色</span>
                <select
                  className="adm-select"
                  value={role}
                  onChange={(event) => setRole(event.target.value as StaffRole)}
                >
                  {creatableRoles.map((item) => (
                    <option key={item} value={item}>
                      {ROLE_LABELS[item]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="acc-field">
                <span>手机号（可后补）</span>
                <input
                  className="adm-input"
                  type="text"
                  value={phone}
                  inputMode="numeric"
                  maxLength={11}
                  placeholder="11 位数字"
                  onChange={(event) => setPhone(event.target.value.replace(/\D/g, ""))}
                />
              </label>
              <label className="acc-field acc-field--wide">
                <span>初始密码</span>
                <input
                  className="adm-input"
                  type="text"
                  value={password}
                  required
                  minLength={6}
                  placeholder="至少 6 位，由你单独告诉本人"
                  onChange={(event) => setPassword(event.target.value)}
                />
              </label>
            </div>

            <footer className="acc-modal__foot">
              <button type="button" className="adm-btn" onClick={() => setCreating(false)} disabled={busy}>
                取消
              </button>
              <button type="submit" className="adm-btn adm-btn--primary" disabled={busy}>
                {busy ? "创建中…" : "创建账号"}
              </button>
            </footer>
          </form>
        </div>
      ) : null}
    </div>
  );
}
