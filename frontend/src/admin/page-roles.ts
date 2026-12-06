import type { Role, User } from "../types";

/** 能进后台的角色 */
export const STAFF_ROLES: Role[] = ["developer", "supervisor", "agent"];

/**
 * 功能清单：菜单、权限页、后端校验用同一套键。
 * 三级权限：edit 可编辑 / view 仅可见 / 没有这个键 = 无权限。
 * writable=false 的功能只有「无 / 查看」两档：天生只能看的东西不该给编辑开关。
 * 这份键和标签要与 backend/app/permissions.py 的 FEATURES 保持一致。
 */
export type FeatureKey =
  | "overview"
  | "customer"
  | "workbench"
  | "sessions"
  | "orders"
  | "knowledge"
  | "knowledge_admin"
  | "observe"
  | "diagnosis"
  | "signals"
  | "diagnosis_eval"
  | "evaluation"
  | "release"
  | "integrations"
  | "developer_tools"
  | "feedback"
  | "config"
  | "admin"
  | "audit";

/**
 * action=true 的是动作型权限：没有独立页面，只有一个开关（无 / 编辑）。
 * 「加入评测集」就是这种：它属于诊断页里的一个按钮，不是一页。
 */
export type FeatureDef = { key: FeatureKey; label: string; writable?: boolean; action?: boolean };

export const FEATURES: FeatureDef[] = [
  { key: "overview", label: "数据看板", writable: false },
  { key: "customer", label: "顾客端", writable: true },
  { key: "workbench", label: "工作台", writable: true },
  { key: "sessions", label: "会话规则", writable: true },
  { key: "orders", label: "订单", writable: false },
  { key: "knowledge", label: "知识库", writable: false },
  { key: "knowledge_admin", label: "知识库管理", writable: true },
  { key: "observe", label: "历史会话", writable: false },
  { key: "diagnosis", label: "会话诊断", writable: true },
  { key: "signals", label: "信号管理", writable: true },
  { key: "diagnosis_eval", label: "加入评测集", writable: true, action: true },
  { key: "evaluation", label: "评测体系", writable: true },
  { key: "release", label: "发布管理", writable: true },
  { key: "integrations", label: "外部接口", writable: true },
  { key: "developer_tools", label: "开发者后台", writable: true },
  { key: "feedback", label: "问题反馈", writable: true },
  { key: "config", label: "配置", writable: true },
  { key: "admin", label: "账号与权限", writable: true },
  { key: "audit", label: "操作审计", writable: false },
];

/** 这个功能有没有「编辑」这一档 */
export function isWritableFeature(key: FeatureKey): boolean {
  const feature = FEATURES.find((item) => item.key === key);
  return feature ? feature.writable !== false : true;
}

/**
 * 系统必需权限：给了这个角色就关不掉，后端也一样强制。
 * 开发者的「员工管理」管着所有权限，它自己不能被权限关掉。
 */
export const LOCKED_FEATURES_BY_ROLE: Record<string, FeatureKey[]> = {
  developer: ["admin", "config", "signals", "evaluation", "release", "integrations", "feedback"],
};

export function isLockedFeature(
  role: string | null | undefined,
  key: FeatureKey,
): boolean {
  if (!role) return false;
  return (LOCKED_FEATURES_BY_ROLE[role] ?? []).includes(key);
}


/** 权限配置按侧栏的工作空间分组，键和 ADMIN_NAV_SECTIONS 对齐。 */
export const FEATURE_GROUPS: { key: string; label: string; features: FeatureKey[] }[] = [
  { key: "monitor", label: "看板", features: ["overview"] },
  {
    key: "service",
    label: "客服工作空间",
    features: ["customer", "workbench", "knowledge", "orders", "observe", "diagnosis", "diagnosis_eval"],
  },
  { key: "manage", label: "管理工作空间", features: ["knowledge_admin", "admin"] },
  { key: "ops", label: "运营工作空间", features: ["sessions", "signals", "evaluation", "release", "integrations", "developer_tools", "feedback", "config", "audit"] },
];

export const FEATURE_LABELS = Object.fromEntries(
  FEATURES.map((item) => [item.key, item.label]),
) as Record<FeatureKey, string>;

/** 页面 → 它属于哪个功能。几个页面共用一个功能时，权限一起变。 */
export const PAGE_PATHS = {
  overview: ["/admin/dashboard", "/admin/overview"],
  integrations: ["/admin/integrations"],
  customer: ["/admin/customer"],
  workbench: ["/admin/workbench"],
  sessions: ["/admin/sessions"],
  orders: ["/admin/orders"],
  knowledge: ["/admin/knowledge"],
  knowledgeAdmin: ["/admin/knowledge-admin"],
  permissions: ["/admin/permissions"],
  evalset: ["/admin/evalset"],
  eval: ["/admin/eval"],
  evaluators: ["/admin/evaluators"],
  feedback: ["/admin/developer/feedback"],
  developer: ["/admin/developer"],
  release: ["/admin/release"],
  observe: ["/admin/observe"],
  diagnosis: ["/admin/diagnosis"],
  duty: ["/admin/duty"],
  shiftSchedule: ["/admin/shift-schedule"],
  configLlm: ["/admin/config/llm", "/admin/model", "/admin/run-config"],
  configModels: ["/admin/config/models"],
  configResources: [
    "/admin/config/resources",
    "/admin/config/tools",
    "/admin/config/skills",
    "/admin/config/kb",
    "/admin/config/connectors",
  ],
  signalRules: ["/admin/config/signal-rules"],
  audit: ["/admin/audit"],
  accounts: ["/admin/accounts"],
} as const;

export type PageKey = keyof typeof PAGE_PATHS;

export const FEATURE_OF_PAGE: Record<PageKey, FeatureKey> = {
  overview: "overview",
  integrations: "integrations",
  customer: "customer",
  workbench: "workbench",
  sessions: "sessions",
  orders: "orders",
  knowledge: "knowledge",
  knowledgeAdmin: "knowledge_admin",
  permissions: "admin",
  evalset: "evaluation",
  eval: "evaluation",
  evaluators: "evaluation",
  feedback: "feedback",
  developer: "developer_tools",
  release: "release",
  observe: "observe",
  diagnosis: "diagnosis",
  duty: "workbench",
  shiftSchedule: "admin",
  configLlm: "config",
  configModels: "config",
  configResources: "config",
  signalRules: "signals",
  audit: "audit",
  accounts: "admin",
};

/** 功能的默认落地页 */
export const HOME_OF_FEATURE: Record<FeatureKey, string> = {
  overview: "/admin/dashboard",
  customer: "/admin/customer",
  workbench: "/admin/workbench",
  sessions: "/admin/sessions",
  orders: "/admin/orders",
  knowledge: "/admin/knowledge",
  knowledge_admin: "/admin/knowledge-admin",
  observe: "/admin/observe",
  diagnosis: "/admin/diagnosis",
  signals: "/admin/config/signal-rules",
  diagnosis_eval: "/admin/diagnosis",
  evaluation: "/admin/developer/evalset",
  release: "/admin/developer/release",
  integrations: "/admin/integrations",
  developer_tools: "/admin/developer/skills",
  feedback: "/admin/developer/feedback",
  config: "/admin/config/models",
  admin: "/admin/accounts",
  audit: "/admin/audit",
};

function hit(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

/** 当前地址落在哪一页；不认识就返回 null */
export function pageKeyOf(pathname: string): PageKey | null {
  for (const [key, paths] of Object.entries(PAGE_PATHS) as [PageKey, readonly string[]][]) {
    if (paths.some((prefix) => hit(pathname, prefix))) return key;
  }
  return null;
}

/** 当前地址属于哪个功能 */
export function featureOfPath(pathname: string): FeatureKey | null {
  const page = pageKeyOf(pathname);
  return page ? FEATURE_OF_PAGE[page] : null;
}

type Permissions = Record<string, string> | undefined | null;

export function levelOf(user: Pick<User, "permissions"> | null | undefined, feature: FeatureKey): string | null {
  const perms = (user?.permissions ?? null) as Permissions;
  return perms?.[feature] ?? null;
}

/** 这一页能不能看（view 或 edit 都算能看） */
export function canSeePath(user: Pick<User, "permissions"> | null | undefined, pathname: string): boolean {
  // 问题反馈是开发者专属页，不能被下面「开发分区放行」的发布/评测权限带进去。
  if (pathname === "/admin/developer/feedback" || pathname.startsWith("/admin/developer/feedback/")) {
    return levelOf(user, "feedback") !== null;
  }
  // 开发分区里除了常规开发工具，还有发布、评测两条线：只给其中一条权限的人也要能进来。
  if (
    pathname.startsWith("/admin/developer") &&
    (levelOf(user, "release") !== null || levelOf(user, "evaluation") !== null)
  ) {
    return true;
  }
  const feature = featureOfPath(pathname);
  if (!feature) return true;
  return levelOf(user, feature) !== null;
}

/** 这一页能不能改 */
export function canEditPath(user: Pick<User, "permissions"> | null | undefined, pathname: string): boolean {
  const feature = featureOfPath(pathname);
  if (!feature) return false;
  return levelOf(user, feature) === "edit";
}

/** 登录后的落点：有看板权限的（开发者）回看板这个首页，其余按功能顺序找第一个能进的 */
export function homeFor(user: Pick<User, "permissions"> | null | undefined): string {
  if (!user) return "/login";
  const order: FeatureKey[] = [
    "overview",
    "workbench",
    "customer",
    "sessions",
    "orders",
    "knowledge",
    "knowledge_admin",
    "observe",
    "diagnosis",
    "signals",
    "evaluation",
    "release",
    "developer_tools",
    "feedback",
    "config",
    "admin",
    "audit",
  ];
  const first = order.find((key) => levelOf(user, key) !== null);
  return first ? HOME_OF_FEATURE[first] : "/login";
}

/** 兼容旧调用：有编辑权的人才显示保存、删除这类按钮 */
export function isWritableRole(role?: string | null): boolean {
  return role === "developer" || role === "supervisor";
}

