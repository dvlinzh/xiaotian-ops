// 后台演示身份：点右上角头像切换。三种身份对应 seed 里的演示账号；
// 管理员沿用主管账号（当前后端只有 customer / agent / supervisor 三种角色，管理员=最高演示权限）。
export interface AdminIdentity {
  key: "agent" | "supervisor" | "admin";
  roleLabel: "客服" | "主管" | "管理员";
  name: string;
  email: string;
  password: string;
}

export const DEMO_IDENTITIES: AdminIdentity[] = [
  { key: "agent", roleLabel: "客服", name: "小周", email: "agent@demo.local", password: "demo1234" },
  { key: "supervisor", roleLabel: "主管", name: "林主管", email: "supervisor@demo.local", password: "demo1234" },
  { key: "admin", roleLabel: "管理员", name: "陈工", email: "supervisor@demo.local", password: "demo1234" },
];

const STORAGE_KEY = "ttzm_admin_identity";

export function loadIdentity(): AdminIdentity {
  const key = localStorage.getItem(STORAGE_KEY);
  return DEMO_IDENTITIES.find((item) => item.key === key) ?? DEMO_IDENTITIES[1];
}

export function saveIdentity(identity: AdminIdentity): void {
  localStorage.setItem(STORAGE_KEY, identity.key);
}
