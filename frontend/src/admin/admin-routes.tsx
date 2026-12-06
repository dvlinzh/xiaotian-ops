import { lazy } from "react";
import type { ReactElement } from "react";

import type { SkeletonPreset } from "../components/ui/Skeleton";
import AdminCustomer from "./pages/AdminCustomer";
import AdminAccounts from "./pages/Accounts";

const AdminDashboard = lazy(() => import("./pages/Dashboard"));
const AdminIntegrations = lazy(() => import("./pages/Integrations"));
const AdminWorkbench = lazy(() => import("./pages/AdminWorkbench"));
const AdminOrders = lazy(() => import("./pages/Orders"));
const AdminKnowledge = lazy(() => import("./pages/Knowledge"));
const AdminKnowledgeAdmin = lazy(() => import("./pages/KnowledgeAdmin"));
const AdminDeveloperConsole = lazy(() => import("./pages/DeveloperConsole"));
const AdminAudit = lazy(() => import("./pages/PermissionAudit"));
const AdminPermissions = lazy(() => import("./pages/Permissions"));
const AdminObserve = lazy(() => import("./pages/Observe"));
const AdminProblemDiagnosis = lazy(() => import("./pages/ProblemDiagnosis"));
const AdminFeedback = lazy(() => import("./pages/Feedback"));
const AdminMyDuty = lazy(() => import("./pages/MyDuty"));
const AdminShiftSchedule = lazy(() => import("./pages/ShiftSchedule"));
const AdminSignalRules = lazy(() => import("./pages/SignalRules"));
const AdminSessions = lazy(() => import("./pages/Sessions"));
const AdminConfigModels = lazy(() => import("./pages/ConfigModels"));

export type AdminPageRoute = {
  path: string;
  element: ReactElement;
  /** 铺满型页面：自己管滚动，外壳不加内边距 */
  fill?: boolean;
  /** 首次进入 / 懒加载兜底用哪套骨架；页面内数据加载也按这一张表取 */
  skeleton: SkeletonPreset;
};

/** 后台每一页只在这里登记一次：标签页按这张表渲染，切走再切回来组件不卸载 */
export const ADMIN_PAGE_ROUTES: AdminPageRoute[] = [
  { path: "/admin/dashboard", element: <AdminDashboard />, skeleton: "cards" },
  { path: "/admin/workbench", element: <AdminWorkbench />, fill: true, skeleton: "workbench" },
  { path: "/admin/customer", element: <AdminCustomer />, fill: true, skeleton: "workbench" },
  { path: "/admin/orders", element: <AdminOrders />, skeleton: "table" },
  { path: "/admin/duty", element: <AdminMyDuty />, skeleton: "cards" },
  { path: "/admin/shift-schedule", element: <AdminShiftSchedule />, skeleton: "cards" },
  { path: "/admin/diagnosis", element: <AdminProblemDiagnosis />, skeleton: "table" },
  { path: "/admin/observe", element: <AdminObserve />, skeleton: "table" },
  { path: "/admin/knowledge", element: <AdminKnowledge />, skeleton: "books" },
  { path: "/admin/knowledge-admin", element: <AdminKnowledgeAdmin />, skeleton: "cards" },
  { path: "/admin/accounts", element: <AdminAccounts />, skeleton: "table" },
  { path: "/admin/permissions", element: <AdminPermissions />, skeleton: "detail" },
  { path: "/admin/audit", element: <AdminAudit />, skeleton: "table" },
  { path: "/admin/sessions", element: <AdminSessions />, skeleton: "table" },
  { path: "/admin/config/models", element: <AdminConfigModels />, skeleton: "detail" },
  { path: "/admin/config/signal-rules", element: <AdminSignalRules />, skeleton: "table" },
  { path: "/admin/integrations", element: <AdminIntegrations />, skeleton: "table" },
  { path: "/admin/integrations/:channel", element: <AdminIntegrations />, skeleton: "table" },
  { path: "/admin/developer", element: <AdminDeveloperConsole />, skeleton: "detail" },
  { path: "/admin/developer/feedback", element: <AdminFeedback />, skeleton: "table" },
  { path: "/admin/developer/:tab", element: <AdminDeveloperConsole />, skeleton: "detail" },
];

export const ADMIN_ROUTE_OBJECTS = ADMIN_PAGE_ROUTES.map(({ path, element }) => ({ path, element }));

/** 铺满型页面（工作台、顾客端）：内容面不留内边距、自己滚动 */
export const FILL_PATHS = new Set(ADMIN_PAGE_ROUTES.filter((route) => route.fill).map((route) => route.path));

/** 开发者 8 个页签各自的骨架：路由兜底和页面内加载共用这一份。 */
const DEVELOPER_TAB_SKELETON: Record<string, SkeletonPreset> = {
  skills: "cards",
  release: "detail",
  retrieval: "form",
  chunks: "table",
  prompts: "detail",
  model: "form",
  copilot: "detail",
  evalset: "cards",
  runs: "table",
};

/** 地址 → 骨架预设：新增页面只改 ADMIN_PAGE_ROUTES 这一张表。 */
export function skeletonForPath(pathname: string): SkeletonPreset {
  if (pathname.startsWith("/admin/integrations/")) return "table";
  const exact = ADMIN_PAGE_ROUTES.find((route) => route.path === pathname);
  if (exact) return exact.skeleton;
  const devTab = pathname.match(/^\/admin\/developer\/([^/]+)$/);
  if (devTab) return DEVELOPER_TAB_SKELETON[devTab[1]] ?? "detail";
  return "detail";
}
