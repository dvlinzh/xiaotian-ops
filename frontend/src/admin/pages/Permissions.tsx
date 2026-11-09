import { useState } from "react";

import { loadUser } from "../../api";
import "./permissions.css";
import {
  PERMISSION_ABILITIES,
  PERMISSION_MATRIX,
  PERMISSION_MEMBERS,
  type MemberStatus,
  type PermissionAbility,
  type PermissionLevel,
  type PermissionMember,
  type PermissionRole,
  type PermissionRow,
} from "../data/permissions";


const LEVEL_CLASS: Record<PermissionLevel, string> = {
  可改: "perm-level--edit",
  只读: "perm-level--read",
  无权限: "perm-level--none",
};

const LEVEL_MARK: Record<PermissionLevel, string> = {
  可改: "✓",
  只读: "●",
  无权限: "—",
};

const LEVEL_NEXT: Record<PermissionLevel, PermissionLevel> = {
  可改: "只读",
  只读: "无权限",
  无权限: "可改",
};

const STATUS_CLASS: Record<MemberStatus, string> = {
  在线: "adm-state--run",
  忙碌: "adm-state--warn",
  离开: "adm-state--muted",
  已停用: "adm-state--muted",
};

function cloneRow(row: PermissionRow): PermissionRow {
  return { ...row, levels: { ...row.levels } };
}

/** 权限页：权限矩阵 / 成员管理 / 操作审计从上到下平铺，不再分页签藏内容。 */
export default function Permissions() {
  const [matrix, setMatrix] = useState<PermissionRow[]>(() => PERMISSION_MATRIX.map(cloneRow));
  // draft 为 null 表示只读态；编辑期间的改动都落在 draft 上，取消即丢弃。
  const [draft, setDraft] = useState<PermissionRow[] | null>(null);
  const [members, setMembers] = useState<PermissionMember[]>(() => PERMISSION_MEMBERS.map((member) => ({ ...member })));
  const [adding, setAdding] = useState(false);
  const [addName, setAddName] = useState("");
  const [addEmail, setAddEmail] = useState("");
  const [addRole, setAddRole] = useState<PermissionRole>("客服");

  // 后台演示身份默认是客服，只有主管能进编辑态。
  const canEdit = loadUser()?.role === "supervisor";
  const editing = draft !== null;
  const rows = draft ?? matrix;

  const cycleLevel = (rowIndex: number, ability: PermissionAbility) => {
    setDraft((current) => {
      if (!current) return current;
      return current.map((row, index) => {
        if (index !== rowIndex) return row;
        const next = LEVEL_NEXT[row.levels[ability]];
        return { ...row, levels: { ...row.levels, [ability]: next } };
      });
    });
  };

  const startEdit = () => setDraft(matrix.map(cloneRow));
  const cancelEdit = () => setDraft(null);
  const saveEdit = () => {
    if (draft) setMatrix(draft);
    setDraft(null);
  };

  const toggleRole = (index: number) => {
    setMembers((current) =>
      current.map((member, i) =>
        i === index ? { ...member, role: member.role === "主管" ? "客服" : "主管" } : member,
      ),
    );
  };

  const toggleStatus = (index: number) => {
    setMembers((current) =>
      current.map((member, i) =>
        i === index
          ? { ...member, status: member.status === "已停用" ? "在线" : "已停用" }
          : member,
      ),
    );
  };

  const confirmAdd = () => {
    if (!addName.trim() || !addEmail.trim()) return;
    setMembers((current) => [
      ...current,
      { name: addName.trim(), email: addEmail.trim(), role: addRole, status: "离开", lastActive: "刚刚" },
    ]);
    setAdding(false);
    setAddName("");
    setAddEmail("");
    setAddRole("客服");
  };


  return (
    <div className="adm-page permissions-page">
      <header className="adm-page-head">
        <h1 className="adm-page-title">权限</h1>
        <span className="perm-tag">示例数据</span>
        <div className="adm-page-actions">
          {editing ? (
            <>
              <span className="perm-edit-hint">编辑中 · 点击单元格切换</span>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={cancelEdit}>
                取消
              </button>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={saveEdit}>
                保存权限
              </button>
            </>
          ) : (
            <>
              {canEdit ? null : <span className="perm-edit-hint">当前身份为客服，权限只读</span>}
              {canEdit ? (
                <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={startEdit}>
                  编辑权限
                </button>
              ) : null}
            </>
          )}
        </div>
      </header>

      <section className="perm-panel" aria-label="权限矩阵">
        <header className="perm-panel__head">
          <h2>权限矩阵</h2>
        </header>
        <div className="adm-table-wrap">
          <table className="adm-table perm-matrix">
            <colgroup>
              <col style={{ width: 168 }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">成员</th>
                {PERMISSION_ABILITIES.map((ability) => (
                  <th scope="col" key={ability}>
                    {ability}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rowIndex) => (
                <tr key={row.name} className={row.role === "主管" ? "perm-row--sup" : undefined}>
                  <th scope="row" className="perm-who">
                    {row.name}
                    <span className="perm-who__role">{row.role}</span>
                  </th>
                  {PERMISSION_ABILITIES.map((ability) => {
                    const level = row.levels[ability];
                    return (
                      <td className={editing ? "perm-cell perm-cell--editable" : "perm-cell"} key={ability}>
                        {editing ? (
                          <button
                            type="button"
                            className={`perm-level ${LEVEL_CLASS[level]}`}
                            aria-label={`${row.name} ${ability} ${level}，点击切换`}
                            onClick={() => cycleLevel(rowIndex, ability)}
                          >
                            <span className="perm-level__mark">{LEVEL_MARK[level]}</span>
                          </button>
                        ) : (
                          <span
                            className={`perm-level ${LEVEL_CLASS[level]}`}
                            title={level}
                            aria-label={`${row.name} ${ability} ${level}`}
                          >
                            <span className="perm-level__mark">{LEVEL_MARK[level]}</span>
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="perm-legend">✓ 可改 · ● 只读 · — 无权限</p>
      </section>

      <section className="perm-panel" aria-label="成员管理">
        <header className="perm-panel__head">
          <h2>成员管理</h2>
          <div className="perm-panel__actions">
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--primary"
              onClick={() => setAdding((open) => !open)}
            >
              添加成员
            </button>
          </div>
        </header>
        <div className="adm-table-wrap">
          <table className="adm-table perm-members">
            <colgroup>
              <col />
              <col style={{ width: 96 }} />
              <col style={{ width: 104 }} />
              <col style={{ width: 132 }} />
              <col style={{ width: 180 }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">姓名</th>
                <th scope="col">角色</th>
                <th scope="col">状态</th>
                <th scope="col">最近活跃</th>
                <th scope="col" className="num">
                  操作
                </th>
              </tr>
            </thead>
            <tbody>
              {adding ? (
                <tr className="perm-add-row">
                  <td>
                    <div className="perm-add-cell">
                      <input
                        className="adm-input"
                        value={addName}
                        onChange={(event) => setAddName(event.target.value)}
                        placeholder="姓名"
                        aria-label="新成员姓名"
                      />
                      <input
                        className="adm-input"
                        value={addEmail}
                        onChange={(event) => setAddEmail(event.target.value)}
                        placeholder="name@ttzm.com"
                        aria-label="新成员邮箱"
                      />
                    </div>
                  </td>
                  <td>
                    <select
                      className="adm-input perm-add-select"
                      value={addRole}
                      onChange={(event) => setAddRole(event.target.value as PermissionRole)}
                      aria-label="新成员角色"
                    >
                      <option value="客服">客服</option>
                      <option value="主管">主管</option>
                    </select>
                  </td>
                  <td colSpan={2} />
                  <td className="num perm-member-actions">
                    <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={confirmAdd}>
                      确认
                    </button>
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--ghost"
                      onClick={() => setAdding(false)}
                    >
                      取消
                    </button>
                  </td>
                </tr>
              ) : null}
              {members.map((member, index) => (
                <tr key={`${member.name}-${member.email}`}>
                  <td>
                    <span className="perm-person">
                      <span className="perm-person__name">{member.name}</span>
                      <span className="perm-person__mail">{member.email}</span>
                    </span>
                  </td>
                  <td className="perm-role">{member.role}</td>
                  <td>
                    <span className={`adm-state ${STATUS_CLASS[member.status]}`}>
                      <i className="adm-state__dot" />
                      {member.status}
                    </span>
                  </td>
                  <td className="perm-member-active">{member.lastActive}</td>
                  <td className="num perm-member-actions">
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--ghost"
                      onClick={() => toggleRole(index)}
                    >
                      改角色
                    </button>
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--ghost perm-btn-danger"
                      onClick={() => toggleStatus(index)}
                    >
                      {member.status === "已停用" ? "启用" : "停用"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
