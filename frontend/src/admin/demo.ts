/**
 * 演示版的集中开关。
 *
 * 页面功能按真实产品做，数据先走前端样例；接后端时只换数据层，
 * 不要把“演示”写死进页面组件。
 */
export const DEMO_MODE = true;

export const DEMO_LABEL = "演示数据";

export const DEMO_NOTE = "数据为演示数据，功能可用；接口位置已预留，接后端后替换。";

/** 预留接口：页面先按这个路径留位置，接后端时不改页面结构。 */
export const DEMO_ENDPOINTS = {
  orders: "/api/orders",
  audit: "/api/audit",
  resources: "/api/admin/resources",
  shifts: "/api/admin/shifts",
} as const;
