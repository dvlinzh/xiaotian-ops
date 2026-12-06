import type { FeatureKey } from "./page-roles";

export type AdminNavItem = {
  label: string;
  to: string;
  /** 命中这些路径前缀时高亮该项 */
  match?: string[];
  /** 只认完全相同的地址（父页面用它，免得子页面也把它点亮） */
  exact?: boolean;
  /** 需要这个人对这个功能有权限（view 或 edit）才显示 */
  feature: FeatureKey;
};

/** 侧栏按「东西是什么」分区，不按谁来用分区。
    一级只给图标，二级才是页面名；区块里没东西给这个人看就整块不渲染。 */
export type AdminNavSection = {
  key: string;
  label: string;
  /** 一级功能条上的图标（见 AdminShell 的 ICONS 表） */
  icon: string;
  items: AdminNavItem[];
};

export const ADMIN_NAV_SECTIONS: AdminNavSection[] = [
  {
    // 看板是「打开就知道先干什么」的一页：只有一个页面，因此没有二级导航。
    key: "board",
    label: "看板",
    icon: "board",
    items: [{ label: "看板", to: "/admin/dashboard", feature: "overview" }],
  },
  {
    key: "chat",
    label: "会话",
    icon: "chat",
    items: [
      { label: "工作台", to: "/admin/workbench", feature: "workbench" },
      { label: "订单", to: "/admin/orders", feature: "orders" },
      { label: "值班安排", to: "/admin/duty", match: ["/admin/duty"], feature: "workbench" },
      { label: "历史会话", to: "/admin/observe", match: ["/admin/observe"], feature: "observe" },
      {
        label: "会话诊断",
        to: "/admin/diagnosis",
        match: ["/admin/diagnosis"],
        feature: "diagnosis",
      },
    ],
  },
  {
    key: "customer",
    label: "顾客",
    icon: "phone",
    items: [{ label: "顾客端", to: "/admin/customer", feature: "customer" }],
  },
  {
    key: "knowledge",
    label: "知识",
    icon: "book",
    items: [
      { label: "知识库", to: "/admin/knowledge", feature: "knowledge" },
      {
        label: "知识库管理",
        to: "/admin/knowledge-admin",
        match: ["/admin/knowledge-admin"],
        feature: "knowledge_admin",
      },
    ],
  },
  {
    key: "team",
    label: "团队",
    icon: "users",
    items: [
      {
        label: "员工管理",
        to: "/admin/accounts",
        match: ["/admin/accounts"],
        feature: "admin",
      },
      {
        label: "排班管理",
        to: "/admin/shift-schedule",
        match: ["/admin/shift-schedule"],
        feature: "admin",
      },
      {
        label: "权限管理",
        to: "/admin/permissions",
        match: ["/admin/permissions"],
        feature: "admin",
      },
    ],
  },
  {
    key: "system",
    label: "系统",
    icon: "gear",
    items: [
      { label: "模型配置", to: "/admin/config/models", match: ["/admin/config/models"], feature: "config" },
      { label: "会话规则管理", to: "/admin/sessions", match: ["/admin/sessions"], feature: "sessions" },
      { label: "信号管理", to: "/admin/config/signal-rules", match: ["/admin/config/signal-rules"], feature: "signals" },
      { label: "操作审计", to: "/admin/audit", match: ["/admin/audit"], feature: "audit" },
    ],
  },
  {
    key: "integration",
    label: "接口",
    icon: "plug",
    items: [
      {
        label: "总览",
        to: "/admin/integrations",
        exact: true,
        feature: "integrations",
      },
      { label: "飞书", to: "/admin/integrations/feishu", feature: "integrations" },
      { label: "企业微信", to: "/admin/integrations/wecom", feature: "integrations" },
    ],
  },
  {
    key: "dev",
    label: "开发",
    icon: "code",
    items: [
      { label: "Skill 管理", to: "/admin/developer/skills", feature: "developer_tools" },
      { label: "问题反馈", to: "/admin/developer/feedback", feature: "feedback" },
      { label: "发布管理", to: "/admin/developer/release", feature: "release" },
      { label: "检索策略", to: "/admin/developer/retrieval", feature: "developer_tools" },
      { label: "切片管理", to: "/admin/developer/chunks", feature: "developer_tools" },
      { label: "提示词配置", to: "/admin/developer/prompts", feature: "developer_tools" },
      { label: "Copilot 配置", to: "/admin/developer/copilot", feature: "developer_tools" },
      { label: "模型配置", to: "/admin/developer/model", feature: "developer_tools" },
      { label: "评测集", to: "/admin/developer/evalset", feature: "evaluation" },
      { label: "运行记录", to: "/admin/developer/runs", feature: "evaluation" },
    ],
  },
];

/** 扁平后的全部导航项，供路径匹配用 */
export const ADMIN_NAV: AdminNavItem[] = ADMIN_NAV_SECTIONS.flatMap((section) => section.items);
