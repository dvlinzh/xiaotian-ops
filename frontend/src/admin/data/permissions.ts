// 权限页演示数据：成员与能力口径同 docs/后台原型/演示数据口径.md，
// 三态值（可改 / 只读 / 无权限）直接复用原型文案，页面不再翻译。

export type PermissionLevel = "可改" | "只读" | "无权限";
export type PermissionAbility =
  | "总览"
  | "顾客端"
  | "工作台"
  | "订单"
  | "配置·话术"
  | "配置·模型"
  | "权限"
  | "评测";

/** 列顺序与原型矩阵一致；页面渲染表头直接用它，避免两处顺序走偏。 */
export const PERMISSION_ABILITIES: readonly PermissionAbility[] = [
  "总览",
  "顾客端",
  "工作台",
  "订单",
  "配置·话术",
  "配置·模型",
  "权限",
  "评测",
];

export type PermissionRole = "主管" | "客服";

export interface PermissionRow {
  name: string;
  role: PermissionRole;
  levels: Record<PermissionAbility, PermissionLevel>;
}

const AGENT_LEVELS: Record<PermissionAbility, PermissionLevel> = {
  总览: "可改",
  顾客端: "可改",
  工作台: "可改",
  订单: "只读",
  "配置·话术": "可改",
  "配置·模型": "无权限",
  权限: "无权限",
  "评测": "无权限",
};

const SUPERVISOR_LEVELS: Record<PermissionAbility, PermissionLevel> = {
  总览: "可改",
  顾客端: "可改",
  工作台: "可改",
  订单: "可改",
  "配置·话术": "可改",
  "配置·模型": "可改",
  权限: "可改",
  "评测": "可改",
};

export const PERMISSION_MATRIX: PermissionRow[] = [
  { name: "林", role: "主管", levels: { ...SUPERVISOR_LEVELS } },
  { name: "阿昆", role: "客服", levels: { ...AGENT_LEVELS } },
  { name: "小周", role: "客服", levels: { ...AGENT_LEVELS } },
  { name: "张敏", role: "客服", levels: { ...AGENT_LEVELS } },
  { name: "王倩", role: "客服", levels: { ...AGENT_LEVELS } },
  { name: "李萌", role: "客服", levels: { ...AGENT_LEVELS } },
];

export type MemberStatus = "在线" | "忙碌" | "离开" | "已停用";

export interface PermissionMember {
  name: string;
  email: string;
  role: PermissionRole;
  status: MemberStatus;
  lastActive: string;
}

export const PERMISSION_MEMBERS: PermissionMember[] = [
  { name: "林主管", email: "lin@ttzm.com", role: "主管", status: "在线", lastActive: "今天 14:38" },
  { name: "阿昆", email: "kun@ttzm.com", role: "客服", status: "在线", lastActive: "今天 14:12" },
  { name: "小周", email: "zhou@ttzm.com", role: "客服", status: "在线", lastActive: "今天 13:47" },
  { name: "张敏", email: "zhang@ttzm.com", role: "客服", status: "忙碌", lastActive: "今天 11:20" },
  { name: "王倩", email: "wang@ttzm.com", role: "客服", status: "在线", lastActive: "今天 09:58" },
  { name: "李萌", email: "li@ttzm.com", role: "客服", status: "离开", lastActive: "昨天 17:30" },
];

export type AuditResult = "ok" | "fail";

export interface PermissionAuditEntry {
  time: string;
  operator: string;
  action: string;
  target: string;
  result: AuditResult;
  /** 失败原因只给失败项填，列表里跟失败标记一起显示。 */
  note?: string;
}

export const PERMISSION_AUDIT: PermissionAuditEntry[] = [
  { time: "今天 14:38", operator: "林主管", action: "改模型参数", target: "模型设置 · 温度 0.2 → 0.3", result: "ok" },
  { time: "今天 14:12", operator: "阿昆", action: "接管会话", target: "会话 C-1043", result: "ok" },
  { time: "今天 13:47", operator: "林主管", action: "批准退款", target: "工单 T-1041", result: "ok" },
  { time: "今天 13:40", operator: "林主管", action: "执行退款", target: "工单 T-1041 · SIM-20261130-03", result: "ok" },
  { time: "今天 13:05", operator: "林主管", action: "改成员权限", target: "成员 小周 · 订单 只读 → 可改", result: "ok" },
  { time: "今天 12:58", operator: "林主管", action: "改成员权限", target: "成员 李萌 · 评测 无 → 只读", result: "ok" },
  { time: "今天 12:31", operator: "小周", action: "转主管", target: "工单 T-1043", result: "ok" },
  { time: "今天 12:12", operator: "林主管", action: "激活话术版本", target: "话术库 · 退款说明 v4", result: "ok" },
  { time: "今天 11:56", operator: "张敏", action: "保存话术草稿", target: "话术库 · 退款说明 v4", result: "ok" },
  { time: "今天 11:20", operator: "阿昆", action: "改派会话", target: "会话 C-1045 → 小周", result: "ok" },
  { time: "今天 10:47", operator: "小周", action: "关闭会话", target: "会话 C-1042", result: "ok" },
  { time: "今天 10:35", operator: "王倩", action: "标记评测用例", target: "会话 C-1046", result: "ok" },
  { time: "今天 10:21", operator: "李萌", action: "导出订单", target: "订单列表 · 216 行", result: "fail", note: "无导出权限" },
  { time: "今天 10:05", operator: "小周", action: "导出订单", target: "订单列表 · 216 行", result: "ok" },
  { time: "今天 09:58", operator: "王倩", action: "拒绝退款", target: "工单 T-1040", result: "ok" },
  { time: "今天 09:46", operator: "阿昆", action: "标记评测用例", target: "会话 C-1038", result: "ok" },
  { time: "今天 09:30", operator: "王倩", action: "改模型参数", target: "模型设置 · 超时 120 → 150 秒", result: "fail", note: "仅主管可改" },
  { time: "今天 09:12", operator: "小周", action: "登录后台", target: "账号 小周", result: "ok" },
  { time: "今天 09:05", operator: "张敏", action: "登录后台", target: "账号 张敏", result: "ok" },
  { time: "昨天 18:20", operator: "林主管", action: "改成员权限", target: "成员 阿昆 · 评测 无 → 只读", result: "ok" },
  { time: "昨天 17:44", operator: "王倩", action: "转主管", target: "工单 T-1039", result: "ok" },
  { time: "昨天 16:40", operator: "林主管", action: "停用成员", target: "成员 实习账号", result: "ok" },
  { time: "昨天 16:02", operator: "阿昆", action: "改派会话", target: "会话 C-1037 → 张敏", result: "ok" },
  { time: "昨天 15:02", operator: "李萌", action: "导出订单", target: "订单列表", result: "fail", note: "无导出权限" },
];
