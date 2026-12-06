import { useEffect, useState } from "react";

import { api, ApiError, loadUser } from "../../api";
import { SkeletonForm, SkeletonList } from "../../components/ui/Skeleton";
import type { Role, User } from "../../types";
import {
  FEATURE_GROUPS,
  FEATURE_LABELS,
  FEATURES,
  isLockedFeature,
  isWritableFeature,
  type FeatureKey,
} from "../page-roles";
import "./accounts.css";
import "./permissions-page.css";

type PermLevel = "" | "view" | "edit";
type StaffRole = "agent" | "supervisor" | "developer";
type Mode = "member" | "role";

const ROLE_LABELS: Record<Role, string> = {
  developer: "开发者",
  supervisor: "管理员",
  agent: "客服",
  customer: "顾客",
};

const ROLE_KEYS: StaffRole[] = ["agent", "supervisor", "developer"];

const LEVELS: { value: PermLevel; label: string }[] = [
  { value: "", label: "无" },
  { value: "view", label: "查看" },
  { value: "edit", label: "编辑" },
];

function permCount(perms: Record<string, string> | undefined, role: string): number {
  return FEATURES.filter(
    (feature) => perms?.[feature.key] || isLockedFeature(role, feature.key),
  ).length;
}

/** 一套功能分组 + 三档按钮，成员和角色两种模式共用。 */
function FeatureGroups({
  values,
  role,
  disabled,
  onPick,
}: {
  values: Record<string, string>;
  role: string;
  disabled: boolean;
  onPick: (feature: FeatureKey, next: PermLevel) => void;
}) {
  return (
    <div className="pm-groups">
      {[FEATURE_GROUPS.slice(0, 2), FEATURE_GROUPS.slice(2)].map((column, columnIndex) => (
        <div className="pm-col" key={columnIndex}>
          {column.map((group) => (
            <section className="pm-group" key={group.key}>
              <h3>
                {group.label}
                <span>
                  {group.features.filter((key) => values[key] || isLockedFeature(role, key)).length}/{group.features.length}
                </span>
              </h3>
              {group.features.map((key) => {
                const locked = isLockedFeature(role, key);
                const level = (locked ? "edit" : (values[key] ?? "")) as PermLevel;
                // 只读功能没有「编辑」这一档，别给一个点了会被后端降级的假选项。
                // 动作型权限反过来：只有开 / 关，「查看」对一个动作没有意义。
                const actionOnly = FEATURES.find((item) => item.key === key)?.action === true;
                const levels = actionOnly
                  ? LEVELS.filter((option) => option.value !== "view")
                  : isWritableFeature(key)
                    ? LEVELS
                    : LEVELS.filter((option) => option.value !== "edit");
                return (
                  <div className={locked ? "pm-row pm-row--locked" : "pm-row"} key={key}>
                    <span className="pm-row__label">
                      {FEATURE_LABELS[key]}
                      {locked ? <i className="pm-row__lock">系统必需</i> : null}
                    </span>
                    <div className="acc-seg" role="group" aria-label={`${FEATURE_LABELS[key]}权限`}>
                      {levels.map((option) => {
                        const active = level === option.value;
                        return (
                          <button
                            key={option.value || "none"}
                            type="button"
                            data-level={option.value || "none"}
                            className={active ? "acc-seg__btn is-on" : "acc-seg__btn"}
                            disabled={disabled || locked}
                            title={locked ? "系统必需，不可关闭" : undefined}
                            onClick={() => {
                              if (!active) onPick(key, option.value);
                            }}
                          >
                            {option.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </section>
          ))}
        </div>
      ))}
    </div>
  );
}

/** 权限管理：按成员配，或者按角色批量配。 */
export default function Permissions() {
  const me = loadUser();
  const isDeveloper = me?.role === "developer";
  const [mode, setMode] = useState<Mode>("member");
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<Record<string, Record<string, string>>>({});
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [roleKey, setRoleKey] = useState<StaffRole>("agent");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [flash, setFlash] = useState("");
  const [memberDraft, setMemberDraft] = useState<Record<string, string>>({});
  const [roleDraft, setRoleDraft] = useState<Record<string, string>>({});
  const [memberDirty, setMemberDirty] = useState(false);
  const [roleDirty, setRoleDirty] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const [list, roleMap] = await Promise.all([api.listUsers(), api.getRolePermissions()]);
      setUsers(list);
      setRoles(roleMap);
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取权限失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  // 选中的人被删掉或首次进入时，落到第一个人。
  useEffect(() => {
    if (users.length === 0) return;
    if (!users.some((user) => user.id === selectedId)) setSelectedId(users[0].id);
  }, [users, selectedId]);

  const selected = users.find((user) => user.id === selectedId) ?? null;
  // 后端口径：非开发者不能改开发者账号，也不能改自己的权限。
  // 锁定时不再解释一大段，只把右上角保存按钮换成灰色的「无权限」。
  const memberLockReason =
    selected && !isDeveloper
      ? selected.role === "developer"
        ? "开发者账号仅开发者角色可修改"
        : selected.id === me?.id
          ? "不能修改自己的权限，找另一位管理员帮你调"
          : ""
      : "";
  const memberLocked = Boolean(memberLockReason);
  const roleLocked = roleKey === "developer" && !isDeveloper;
  const roleLockReason = roleLocked ? "开发者角色仅开发者可修改" : "";
  const roleMembers = users.filter((user) => user.role === roleKey).length;
  const dirty = mode === "member" ? memberDirty : roleDirty;
  const memberChanges = selected
    ? FEATURES.filter(
        (feature) => (memberDraft[feature.key] ?? "") !== (selected.permissions?.[feature.key] ?? ""),
      ).length
    : 0;
  const roleChanges = FEATURES.filter(
    (feature) => (roleDraft[feature.key] ?? "") !== (roles[roleKey]?.[feature.key] ?? ""),
  ).length;
  const changeCount = mode === "member" ? memberChanges : roleChanges;

  // 切换成员/角色时，把当前已保存值装进草稿；保存前只改草稿，不碰接口。
  useEffect(() => {
    if (!selected) {
      setMemberDraft({});
      setMemberDirty(false);
      return;
    }
    setMemberDraft({ ...(selected.permissions ?? {}) });
    setMemberDirty(false);
  }, [mode, selected?.id, selected?.permissions, users]);

  useEffect(() => {
    setRoleDraft({ ...(roles[roleKey] ?? {}) });
    setRoleDirty(false);
  }, [mode, roleKey, roles]);

  const confirmDiscard = () =>
    window.confirm("权限还没有保存，切换后这次修改会丢失。确定继续吗？");

  const switchMode = (next: Mode) => {
    if (next === mode) return;
    if (dirty && !confirmDiscard()) return;
    if (mode === "member") setMemberDirty(false);
    else setRoleDirty(false);
    setMode(next);
    setFlash("");
  };

  const selectMember = (id: number) => {
    if (id === selectedId) return;
    if (memberDirty && !confirmDiscard()) return;
    setSelectedId(id);
    setFlash("");
  };

  const selectRole = (key: StaffRole) => {
    if (key === roleKey) return;
    if (roleDirty && !confirmDiscard()) return;
    setRoleKey(key);
    setFlash("");
  };

  // 侧栏/页面里的内部链接：有草稿时先拦一下；刷新/关页交给 beforeunload。
  useEffect(() => {
    if (!dirty) return;
    const onDocumentClick = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null;
      const anchor = target?.closest("a[href]") as HTMLAnchorElement | null;
      if (!anchor) return;
      const href = anchor.getAttribute("href") ?? "";
      if (!href.startsWith("/") || href.startsWith("//")) return;
      if (href === `${window.location.pathname}${window.location.search}`) return;
      if (!confirmDiscard()) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    document.addEventListener("click", onDocumentClick, true);
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      document.removeEventListener("click", onDocumentClick, true);
      window.removeEventListener("beforeunload", onBeforeUnload);
    };
  }, [dirty]);

  const changePerm = (feature: FeatureKey, next: PermLevel) => {
    if (!selected || memberLocked) return;
    if (isLockedFeature(selected.role, feature)) return;
    setMemberDraft((prev) => {
      const perms = { ...prev };
      if (next) perms[feature] = next;
      else delete perms[feature];
      return perms;
    });
    setMemberDirty(true);
    setFlash("");
  };

  const changeRolePerm = (feature: FeatureKey, next: PermLevel) => {
    if (roleLocked) return;
    if (isLockedFeature(roleKey, feature)) return;
    setRoleDraft((prev) => {
      const perms = { ...prev };
      if (next) perms[feature] = next;
      else delete perms[feature];
      return perms;
    });
    setRoleDirty(true);
    setFlash("");
  };

  const save = async () => {
    if (!dirty || saving || locked) return;
    setSaving(true);
    setError("");
    try {
      if (mode === "member" && selected) {
        const updated = await api.setPermissions(selected.id, memberDraft);
        setUsers((list) => list.map((user) => (user.id === updated.id ? updated : user)));
        setMemberDirty(false);
        setFlash("权限已保存，对方刷新页面后生效");
      } else if (mode === "role") {
        const updated = await api.setRolePermissions(roleKey, roleDraft);
        setRoles((map) => ({ ...map, [roleKey]: updated.permissions }));
        setUsers(await api.listUsers());
        setRoleDirty(false);
        setFlash("角色权限已保存，已同步到这个角色的成员");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存权限失败");
    } finally {
      setSaving(false);
    }
  };

  // 保存动作只作用于当前选中的人/角色，所以放在右侧配置面板头上，不占页面标题栏。
  const locked = mode === "member" ? memberLocked : roleLocked;
  const lockReason = mode === "member" ? memberLockReason : roleLockReason;
  const saveState = locked
    ? null
    : dirty
      ? <span className="pm-save__state">{changeCount > 0 ? `${changeCount} 项未保存` : "未保存"}</span>
      : flash
        ? <span className="pm-save__state is-saved">{flash}</span>
        : null;
  const saveButton = locked ? (
    <span className="adm-badge" title={lockReason}>
      无权限
    </span>
  ) : (
    <button
      type="button"
      className="adm-btn adm-btn--primary"
      disabled={!dirty || saving || loading}
      onClick={() => void save()}
    >
      {saving ? "保存中…" : "保存权限"}
    </button>
  );

  return (
    <div className="adm-page pm-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">权限管理</h1>
        <p className="adm-page-sub">
          无 = 菜单不出现、直接输地址也被挡；查看 = 能看不能改；编辑 = 能看能改。
        </p>
      </header>

      <div className="adm-toolbar">
        <div className="adm-chips" role="tablist" aria-label="权限配置方式">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "member"}
            className={mode === "member" ? "adm-chip is-active" : "adm-chip"}
            onClick={() => switchMode("member")}
          >
            按成员
            <span>{users.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "role"}
            className={mode === "role" ? "adm-chip is-active" : "adm-chip"}
            onClick={() => switchMode("role")}
          >
            按角色
            <span>{ROLE_KEYS.length}</span>
          </button>
        </div>
      </div>

      {error ? <div className="callout danger">{error}</div> : null}

      <div className="pm-layout">
        <aside className="adm-card pm-people" aria-label={mode === "member" ? "成员列表" : "角色列表"}>
          <div className="pm-people__head">
            <h2>{mode === "member" ? "成员" : "角色"}</h2>
            <span>{mode === "member" ? users.length : ROLE_KEYS.length}</span>
          </div>
          {loading ? (
            <SkeletonList rows={8} height={56} label="正在读取成员" />
          ) : mode === "member" ? (
            users.length === 0 ? (
              <div className="pm-people__empty">还没有账号，先去「员工管理」加人。</div>
            ) : (
              <div className="pm-people__list">
                {users.map((user) => {
                  const active = user.id === selectedId;
                  return (
                    <button
                      key={user.id}
                      type="button"
                      className={active ? "pm-person is-active" : "pm-person"}
                      aria-pressed={active}
                      onClick={() => selectMember(user.id)}
                    >
                      <span className="pm-person__avatar">{user.name.slice(0, 1)}</span>
                      <span className="pm-person__main">
                        <span className="pm-person__name">
                          {user.name}
                          {user.id === me?.id ? <em>我</em> : null}
                        </span>
                        <span className="pm-person__role">
                          {ROLE_LABELS[user.role]} · {permCount(user.permissions, user.role)}/{FEATURES.length} 项
                        </span>
                      </span>
                      {user.enabled === false ? <span className="pm-person__off">已停用</span> : null}
                    </button>
                  );
                })}
              </div>
            )
          ) : (
            <div className="pm-people__list">
              {ROLE_KEYS.map((key) => {
                const active = roleKey === key;
                return (
                  <button
                    key={key}
                    type="button"
                    className={active ? "pm-person pm-role is-active" : "pm-person pm-role"}
                    aria-pressed={active}
                    onClick={() => selectRole(key)}
                  >
                    <span className="pm-role__badge" data-role={key} aria-hidden="true">
                      {ROLE_LABELS[key].slice(0, 1)}
                    </span>
                    <span className="pm-person__main">
                      <span className="pm-person__name">{ROLE_LABELS[key]}</span>
                      <span className="pm-person__role">
                        {users.filter((user) => user.role === key).length} 位成员 ·{" "}
                        {permCount(roles[key], key)}/{FEATURES.length} 项
                      </span>
                    </span>
                  </button>
                );
              })}
            </div>
          )}
        </aside>

        <section className="adm-card pm-detail" aria-label="权限配置">
          {loading ? (
            <SkeletonForm rows={7} label="正在读取权限" />
          ) : mode === "member" ? (
            selected ? (
              <>
                <div className="pm-detail__head">
                  <div>
                    <h2>{selected.name}</h2>
                    <p>
                      {ROLE_LABELS[selected.role]}
                      {selected.employee_no ? ` · 工号 ${selected.employee_no}` : ""}
                      {selected.enabled === false ? " · 已停用" : ""}
                    </p>
                  </div>
                  <div className="pm-detail__aside">
                    <span className="pm-detail__count">
                      {permCount(memberDraft, selected.role)}/{FEATURES.length} 项
                    </span>
                    {saveState}
                    {saveButton}
                  </div>
                </div>

                <FeatureGroups
                  values={memberDraft}
                  role={selected.role}
                  disabled={memberLocked || saving}
                  onPick={changePerm}
                />
              </>
            ) : (
              <div className="pm-detail__empty">左边选一个人配权限</div>
            )
          ) : (
            <>
              <div className="pm-detail__head">
                <div>
                  <h2>{ROLE_LABELS[roleKey]}权限</h2>
                  <p>{roleMembers} 位成员 · 改完点右侧保存才生效</p>
                </div>
                <div className="pm-detail__aside">
                  <span className="pm-detail__count">
                    {permCount(roleDraft, roleKey)}/{FEATURES.length} 项
                  </span>
                  {saveState}
                  {saveButton}
                </div>
              </div>

              {roleLocked ? null : (
                <div className="pm-lock pm-lock--note">
                  按角色改会同步到这个角色下的每个人，单独配过的也会被覆盖。
                </div>
              )}

              <FeatureGroups
                values={roleDraft}
                role={roleKey}
                disabled={roleLocked || saving}
                onPick={changeRolePerm}
              />
            </>
          )}
        </section>
      </div>

      <p className="acc-note">
        选完权限点配置卡片右上角的「保存权限」才生效；没保存就切换成员、角色或离开页面，会先提示。
        标「系统必需」的是该角色的底线权限，关不掉；数据看板、历史会话、操作审计、知识库、订单只能看，
        所以只有「无 / 查看」两档。停用账号、重置密码和角色调整在「员工管理」。
      </p>
    </div>
  );
}
