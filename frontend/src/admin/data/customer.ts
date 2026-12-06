// 顾客端预览的流程节点说明：节点职责、出口与状态文案。
// 演示对话由 /api/showcase/scenarios 的录制回放提供，不再在这里维护静态台词。

export type CustomerNodeKey = "safety" | "route" | "think" | "act" | "verify" | "respond" | "handoff";

export interface CustomerNode {
  key: CustomerNodeKey;
  /** 中文名，单独用（如「本轮各模块」一行） */
  zh: string;
  /** 节点名旁的英文小字，仅作装饰标注 */
  en: string;
  /** 选中节点后「本轮事件」上方说明块的职责（原型脚本文案，较短） */
  role: string;
  /** 该说明块的出口（原型脚本文案，较短） */
  exit: string;
  /** 流程卡里选中节点后面板的职责（原型面板文案，较长） */
  panelRole: string;
  /** 面板的出口（原型面板文案） */
  panelExit: string;
  /** 说明块右上角的状态 */
  status: string;
  tone: "ok" | "muted";
  /** 该模块本轮没有事件时的说明 */
  note: string;
}

/** 图的阅读顺序，也是「本轮各模块」的展示顺序 */
export const CUSTOMER_NODE_ORDER: CustomerNodeKey[] = [
  "safety",
  "route",
  "think",
  "act",
  "verify",
  "respond",
  "handoff",
];

export const CUSTOMER_NODES: Record<CustomerNodeKey, CustomerNode> = {
  safety: {
    key: "safety",
    zh: "安全筛查",
    en: "safety",
    role: "先判断这句话有没有风险或越权，只输出放行 / 拦截 / 异常，不做业务判断",
    exit: "放行 → 分流；拦截 → 组织回复（固定话术）；异常 → 转人工",
    panelRole: "先判断这句话有没有风险或越权，只输出 放行 / 拦截 / 异常 三种结果；不做业务判断，也不写回复。",
    panelExit: "出口：放行 → 分流；拦截 → 组织回复（固定话术）；异常 → 转人工",
    status: "放行",
    tone: "ok",
    note: "本轮未命中风险规则，已放行，没有拦截记录。",
  },
  route: {
    key: "route",
    zh: "分流",
    en: "route",
    role: "只判断这轮走快速处理还是完整处理，不选业务类型、不排步骤、不查后台",
    exit: "完整处理 → 思考",
    panelRole: "只判断这轮走快速处理还是完整处理，本阶段固定走完整处理，直接进思考；不选业务类型、不排步骤、不查后台。",
    panelExit: "出口：完整处理 → 思考",
    status: "完整处理",
    tone: "ok",
    note: "本轮走完整处理路径。",
  },
  think: {
    key: "think",
    zh: "思考",
    en: "think",
    role: "理解顾客意图和目标，决定调工具、追问、回复还是转人工",
    exit: "调工具 → 执行工具；追问 → 组织回复（跳过核对）；转人工 → 转人工",
    panelRole: "先理解顾客意图和目标，再决定调工具、追问、回复还是转人工；记录计划与已查到的事实。",
    panelExit: "分支：调工具 → 执行工具；追问 → 组织回复（跳过核对）；转人工 → 转人工",
    status: "已记录计划",
    tone: "ok",
    note: "本轮没有独立事件：判断与计划已记入会话。",
  },
  act: {
    key: "act",
    zh: "执行工具",
    en: "act",
    role: "每轮只执行一步查询，查到的结果交回思考，最多 5 次",
    exit: "结果 → 思考",
    panelRole: "每次只执行一步查询（查订单、查产品、查退款规则），把查到的结果记录下来交回思考；不生成话术、不改计划。",
    panelExit: "循环：结果回到思考，看过已有结果再决定下一步；每轮最多 5 次",
    status: "只读查询",
    tone: "ok",
    note: "本轮只有只读查询，没有写操作。",
  },
  verify: {
    key: "verify",
    zh: "核对",
    en: "verify",
    role: "发最终回复前核对清楚事实，不通过就带着原因回思考",
    exit: "通过 → 组织回复；打回 → 思考（同轮最多 2 次）",
    panelRole: "发最终回复前核对清楚事实：通过就把核对好的事实交给回复节点，不通过就带着原因回思考；不调模型、不重查数据。",
    panelExit: "分支：通过 → 组织回复；打回 → 思考（同轮最多 2 次，超限转人工）",
    status: "通过",
    tone: "ok",
    note: "核对通过：金额、订单号与规则版本和后台一致，没有打回。",
  },
  respond: {
    key: "respond",
    zh: "组织回复",
    en: "respond",
    role: "按核对好的事实或追问要点组织对客话术",
    exit: "发出（拦截时走固定话术）",
    panelRole: "按核对好的事实或追问要点组织对客话术，只说顾客能看懂的话；不查后台数据、不核对事实、不编造事实。",
    panelExit: "出口：发出（拦截时走固定话术）",
    status: "已回复",
    tone: "ok",
    note: "按核对好的事实写了对客话术。",
  },
  handoff: {
    key: "handoff",
    zh: "转人工",
    en: "handoff",
    role: "把当前对话、已查到的信息和卡住的地方整理好交给人工",
    exit: "客服处理（不向顾客说明内部角色）",
    panelRole: "把当前对话、已查到的信息和卡住的地方整理好交给人工，不向顾客说明内部角色。",
    panelExit: "来源：思考、核对可转；安全筛查异常、核对打回超过 2 次也走这里",
    status: "未触发",
    tone: "muted",
    note: "本轮未转人工。",
  },
};

/** 主行五个节点（发出是流程终点，不是节点） */
export const CUSTOMER_MAIN_NODES: CustomerNodeKey[] = ["safety", "route", "think", "verify", "respond"];
