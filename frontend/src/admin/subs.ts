// 配置拆两页：LLM 节点（safety/route/think/respond）与资源与工具（Tools/Skills/知识库/连接器），
// 两页各带一条分段条，互不混在一起。

export type AdminSub = {
  key: string;
  label: string;
  path: string;
  /** 该块下包含的路由，用于高亮判断 */
  routes: string[];
  /** 二级页签 */
  tabs?: { key: string; label: string; path: string }[];
};

export const ADMIN_SUBS: AdminSub[] = [
  {
    key: "config-llm",
    label: "LLM 节点",
    path: "/admin/config/llm/safety",
    routes: ["/admin/config/llm"],
    tabs: [
      { key: "safety", label: "safety 安全筛查", path: "/admin/config/llm/safety" },
      { key: "route", label: "route 分流", path: "/admin/config/llm/route" },
      { key: "think", label: "think 思考", path: "/admin/config/llm/think" },
      { key: "respond", label: "respond 回复", path: "/admin/config/llm/respond" },
    ],
  },
  {
    key: "config-res",
    label: "资源与工具",
    path: "/admin/config/resources/tools",
    routes: ["/admin/config/resources"],
    tabs: [
      { key: "tools", label: "Tools 工具", path: "/admin/config/resources/tools" },
      { key: "skills", label: "Skills 技能", path: "/admin/config/resources/skills" },
      { key: "kb", label: "知识库", path: "/admin/config/resources/kb" },
      { key: "connectors", label: "连接器", path: "/admin/config/resources/connectors" },
    ],
  },
  {
    key: "eval",
    label: "评测中心",
    path: "/admin/eval",
    routes: ["/admin/eval"],
  },
  {
    key: "evalset",
    label: "评测集",
    path: "/admin/evalset",
    routes: ["/admin/evalset"],
  },
  {
    key: "run-config",
    label: "运行配置",
    path: "/admin/run-config",
    routes: ["/admin/run-config"],
  },
  {
    key: "release",
    label: "版本与发布",
    path: "/admin/release",
    routes: ["/admin/release"],
  },
];
