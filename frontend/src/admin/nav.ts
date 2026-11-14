export type AdminNavItem = {
  label: string;
  to: string;
  /** 命中这些路径前缀时高亮该项 */
  match?: string[];
};

/** 后台导航按用途分组；分组标题只用于导航区，不进路由。 */
export type AdminNavGroup = {
  key: string;
  label: string;
  items: AdminNavItem[];
};

export const ADMIN_NAV_GROUPS: AdminNavGroup[] = [
  {
    key: "overview",
    label: "总览",
    items: [{ label: "数据看板", to: "/admin/overview" }],
  },
  {
    key: "service",
    label: "客服作业",
    items: [
      { label: "顾客端", to: "/admin/customer" },
      { label: "工作台", to: "/admin/workbench" },
      { label: "工单管理", to: "/admin/tickets", match: ["/admin/tickets"] },
      { label: "会话管理", to: "/admin/sessions", match: ["/admin/sessions"] },
      { label: "订单", to: "/admin/orders" },
      { label: "权限", to: "/admin/permissions" },
    ],
  },
  {
    key: "eval",
    label: "评测体系",
    items: [
      { label: "Dataset", to: "/admin/evalset", match: ["/admin/evalset"] },
      { label: "Studio", to: "/admin/eval", match: ["/admin/eval"] },
      { label: "Evaluator", to: "/admin/evaluators", match: ["/admin/evaluators"] },
      { label: "Observe", to: "/admin/observe", match: ["/admin/observe"] },
      { label: "Review", to: "/admin/review", match: ["/admin/review"] },
    ],
  },
  {
    key: "config",
    label: "配置",
    items: [
      { label: "LLM 节点", to: "/admin/config/llm/safety", match: ["/admin/config/llm"] },
      { label: "资源与工具", to: "/admin/config/resources/tools", match: ["/admin/config/resources"] },
      { label: "信号规则", to: "/admin/config/signal-rules", match: ["/admin/config/signal-rules"] },
    ],
  },
  {
    key: "system",
    label: "系统",
    items: [{ label: "操作审计", to: "/admin/audit", match: ["/admin/audit"] }],
  },
];

/** 扁平后的全部导航项，供路径匹配用 */
export const ADMIN_NAV: AdminNavItem[] = ADMIN_NAV_GROUPS.flatMap((group) => group.items);
