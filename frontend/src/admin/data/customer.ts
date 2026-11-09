// 顾客端预览的静态演示数据：节点职责、4 个演示场景的运行事件与对话。
// 全部照抄 docs/后台原型/src/pages/storefront.html（数字口径见 docs/后台原型/演示数据口径.md）。

export type CustomerNodeKey = "safety" | "route" | "think" | "act" | "verify" | "respond" | "handoff";

export interface CustomerNode {
  key: CustomerNodeKey;
  /** 中文名，单独用（如「本轮各模块」一行） */
  zh: string;
  /** 节点名旁的英文小字，仅作装饰标注 */
  en: string;
  /** 流程节点上的一行分支提示 */
  meta: string;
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
    meta: "放行 / 拦截 / 异常",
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
    meta: "固定完整处理",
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
    meta: "可追问 · 可转人工",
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
    meta: "循环：思考 ⇄ 执行工具，每轮最多 5 次",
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
    meta: "打回 → 思考",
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
    meta: "按核对结果写话术",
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
    meta: "思考、核对可转；安全筛查异常也走这里",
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

export interface CustomerEventLine {
  label: string;
  text: string;
}

export interface CustomerEvent {
  /** 这条事件归属的模块，用于点上方流程节点后过滤 */
  node: CustomerNodeKey;
  name: string;
  seconds: string;
  tokens: string;
  cost: string;
  desc: string;
  /** 「查看详细」展开后的补充行 */
  details: CustomerEventLine[];
}

export interface CustomerChatText {
  text: string;
  /** 产品以文字链接出现（顾客侧不弹卡片） */
  link?: boolean;
}

export interface CustomerChatMessage {
  from: "guest" | "ai" | "sys";
  parts: CustomerChatText[];
}

export interface CustomerScene {
  key: string;
  /** 演示菜单里的名称 */
  label: string;
  /** 演示菜单里的第二行小字 */
  sub: string;
  events: CustomerEvent[];
  sum: { seconds: string; tokens: string; cost: string };
  result: string;
  messages: CustomerChatMessage[];
  chips: string[];
}

export const CUSTOMER_SCENES: CustomerScene[] = [
  {
    key: "refund",
    label: "退款咨询",
    sub: "张女士 · 温泉一日游 · 病假例外",
    events: [
      {
        node: "route",
        name: "意图识别",
        seconds: "1.0 秒",
        tokens: "1,180",
        cost: "约 ¥0.0037",
        desc: "前两句归到「退款申请 · 病假例外」，最后一句里的周末推荐另按售前推荐处理；第一步先问手机号和订单号，没有直接答复能否退款。",
        details: [
          { label: "输入", text: "「孩子发烧了，明天的温泉一日游去不了，能退吗？」" },
          { label: "判定", text: "退款申请 · 病假例外；缺手机号、缺订单号，转为追问，不直接答复能否退款。" },
        ],
      },
      {
        node: "act",
        name: "查询数据",
        seconds: "2.7 秒",
        tokens: "6,240",
        cost: "约 ¥0.0194",
        desc: "拿到订单号后先查订单，查到订单 8821：温泉一日游 1 张，出行 12-01；顾客最后问周末推荐时，又查了产品，看了 2 个替代产品周末的余位。",
        details: [
          { label: "调用", text: "get_order(8821) → 温泉一日游 · 1 张 · 实付 ¥70 · 出行 2026-12-01" },
          { label: "调用", text: "list_products(周末 · 亲子) → 返回 2 个候选产品" },
        ],
      },
      {
        node: "act",
        name: "规则匹配",
        seconds: "1.6 秒",
        tokens: "3,380",
        cost: "约 ¥0.0105",
        desc: "匹配到温泉一日游的退款规则 #3（48 小时窗口）：出行前 48 小时内不可退；病假等例外需补就诊记录和就医付款凭证；退款审核通过后 1-3 个工作日原路退回。",
        details: [
          { label: "调用", text: "get_policy(温泉一日游) → 规则 #3 · 出行前 48 小时内不可退" },
          { label: "例外", text: "病假等例外需两份材料；与订单时间比对后落在窗口内，转为收集材料。" },
        ],
      },
      {
        node: "respond",
        name: "回复生成",
        seconds: "2.0 秒",
        tokens: "4,036",
        cost: "约 ¥0.0126",
        desc: "先安抚、说明要补的材料，把退款申请整理成工单 T-1042「待材料补充」；推荐产品以文字链接给出，顾客侧不弹卡片、不显示后台查询过程。",
        details: [
          { label: "输出", text: "4 条回复 · 2 个文字链接（市动物园成人票、海洋馆亲子票）" },
          { label: "建单", text: "T-1042 · 退款申请 · 待材料补充 · 规则 #3" },
        ],
      },
    ],
    sum: { seconds: "7.3 秒", tokens: "14,836", cost: "¥0.046" },
    result: "回复 4 条 · 推荐 2 个文字链接 · 生成退款申请 T-1042（待材料补充）· 未转人工",
    messages: [
      { from: "sys", parts: [{ text: "今天 14:26" }] },
      { from: "guest", parts: [{ text: "孩子发烧了，明天的温泉一日游去不了，能退吗？" }] },
      { from: "ai", parts: [{ text: "先别着急。麻烦把手机号和订单号发我一下，我帮您查这笔订单。" }] },
      { from: "guest", parts: [{ text: "13800008821，订单 8821" }] },
      {
        from: "ai",
        parts: [
          { text: "查到了，是" },
          { text: "温泉一日游（¥70 起）", link: true },
          { text: "，1 张，出行 12-01。出行前 48 小时内不可退；孩子生病属于例外情况，需要补就诊记录和就医付款凭证。" },
        ],
      },
      { from: "guest", parts: [{ text: "就诊记录我晚点拍给你，周末还能带孩子玩点什么吗？" }] },
      {
        from: "ai",
        parts: [
          { text: "好的，退款申请我先帮您整理好，材料补齐后交给客服确认，审核通过后 1-3 个工作日原路退回。周末要是孩子好些，可以看" },
          { text: "市动物园成人票（¥40 起）", link: true },
          { text: "，不用预约；" },
          { text: "海洋馆亲子票（¥85 起）", link: true },
          { text: "是一大一小，室内不怕下雨。" },
        ],
      },
      { from: "guest", parts: [{ text: "好的，谢谢，我拍好材料就发你。" }] },
      { from: "ai", parts: [{ text: "收到，材料齐了我就提交客服确认，有进展再跟您说。" }] },
    ],
    chips: ["门票能退吗", "退款多久到账", "就诊记录怎么发"],
  },
  {
    key: "reschedule",
    label: "改期",
    sub: "市动物园成人票改周日",
    events: [
      {
        node: "route",
        name: "意图识别",
        seconds: "1.1 秒",
        tokens: "1,240",
        cost: "约 ¥0.0039",
        desc: "顾客想把周六的动物园票改到周日，归到「改期 · 退旧买新」；先问手机号和订单号，没有直接承诺能改。",
        details: [
          { label: "输入", text: "「我买的市动物园成人票，能改到周日去吗？」" },
          { label: "判定", text: "改期 · 退旧买新；缺订单信息，转为追问，不承诺一定能改。" },
        ],
      },
      {
        node: "act",
        name: "查询数据",
        seconds: "2.2 秒",
        tokens: "5,080",
        cost: "约 ¥0.0158",
        desc: "先查订单，查到订单 9007：市动物园成人票 1 张，出行 12-06；同时看了 12-07（周日）的余位，确认还能买。",
        details: [
          { label: "调用", text: "get_order(9007) → 市动物园成人票 · 1 张 · 出行 2026-12-06" },
          { label: "调用", text: "check_availability(2026-12-07) → 有票，可购买" },
        ],
      },
      {
        node: "respond",
        name: "回复生成",
        seconds: "1.6 秒",
        tokens: "3,120",
        cost: "约 ¥0.0097",
        desc: "按改期规则给出「退旧买新」路径：出行前 48 小时外可退，退款到账后再买周日的票；给出产品文字链接，不建改期工单。",
        details: [
          { label: "输出", text: "2 条回复 · 1 个文字链接（市动物园成人票）" },
          { label: "建单", text: "不建改期工单：改期按「退旧买新」引导" },
        ],
      },
    ],
    sum: { seconds: "4.9 秒", tokens: "9,440", cost: "¥0.0294" },
    result: "回复 2 条 · 引导退旧买新（不建改期工单）· 未转人工",
    messages: [
      { from: "sys", parts: [{ text: "今天 15:02" }] },
      { from: "guest", parts: [{ text: "我买的市动物园成人票，能改到周日去吗？" }] },
      {
        from: "ai",
        parts: [{ text: "可以走退旧买新：先把周六的票退掉，再买周日的票。麻烦把手机号和订单号发我，我查一下这张订单能不能退。" }],
      },
      { from: "guest", parts: [{ text: "13800008821，订单 9007" }] },
      {
        from: "ai",
        parts: [
          { text: "查到订单 9007：市动物园成人票 1 张，出行 12-06。出行前 48 小时外可以退，退款到账后再买周日的票就行；周日的票在" },
          { text: "市动物园成人票（¥40 起）", link: true },
          { text: "里选日期。" },
        ],
      },
    ],
    chips: ["改期收手续费吗", "周日还有票吗", "退款多久到账"],
  },
  {
    key: "presale",
    label: "售前推荐",
    sub: "两大一小买什么划算",
    events: [
      {
        node: "route",
        name: "意图识别",
        seconds: "0.9 秒",
        tokens: "1,020",
        cost: "约 ¥0.0032",
        desc: "顾客问两大一小周末怎么买划算，归到「售前推荐」；这类问题不转人工，按产品与余位推荐。",
        details: [
          { label: "输入", text: "「两大一小周末去深圳，买什么票划算？」" },
          { label: "判定", text: "售前推荐；按人数与周末余位给组合，不转人工。" },
        ],
      },
      {
        node: "act",
        name: "查询数据",
        seconds: "1.8 秒",
        tokens: "4,260",
        cost: "约 ¥0.0133",
        desc: "查了产品，挑出两个适合亲子的：市动物园成人票（周末余位充足）、海洋馆亲子票（一大一小）；价格与周末规则一并取回。",
        details: [
          { label: "调用", text: "list_products(周末 · 亲子) → 返回 6 个产品" },
          { label: "选中", text: "市动物园成人票（¥40 起）、海洋馆亲子票（¥85 起）" },
        ],
      },
      {
        node: "respond",
        name: "回复生成",
        seconds: "1.4 秒",
        tokens: "2,760",
        cost: "约 ¥0.0086",
        desc: "给出组合建议：动物园成人票 2 张 + 海洋馆亲子票 1 张，合计约 ¥165；说明亲子票固定一大一小，不承诺现场一定能买到。",
        details: [
          { label: "输出", text: "2 条回复 · 2 个文字链接" },
          { label: "口径", text: "不承诺现场一定有票，不编造余位" },
        ],
      },
    ],
    sum: { seconds: "4.1 秒", tokens: "8,040", cost: "¥0.0251" },
    result: "回复 2 条 · 推荐 2 个文字链接 · 未转人工（售前，不建任务）",
    messages: [
      { from: "sys", parts: [{ text: "今天 15:18" }] },
      { from: "guest", parts: [{ text: "两大一小周末去深圳，买什么票划算？" }] },
      {
        from: "ai",
        parts: [
          { text: "两大一小可以这样配：" },
          { text: "市动物园成人票（¥40 起）", link: true },
          { text: "买 2 张，" },
          { text: "海洋馆亲子票（¥85 起）", link: true },
          { text: "是一大一小，两处加起来约 ¥165，周末不加价。" },
        ],
      },
      { from: "guest", parts: [{ text: "海洋馆亲子票能带两个大人吗？" }] },
      {
        from: "ai",
        parts: [{ text: "亲子票固定一大一小，多的一位大人要单独买成人票；两家都去的话按 ¥40×2 + ¥85 准备，约 ¥165。" }],
      },
    ],
    chips: ["亲子票怎么算", "周末加价吗", "门票能退吗"],
  },
  {
    key: "invoice",
    label: "查订单 / 发票",
    sub: "发票抬头重开",
    events: [
      {
        node: "route",
        name: "意图识别",
        seconds: "0.8 秒",
        tokens: "960",
        cost: "约 ¥0.0030",
        desc: "顾客要改发票抬头，属于办理类事项；先核对订单，不直接承诺能重开。",
        details: [
          { label: "输入", text: "「上次的订单发票抬头开错了，能重开吗？」" },
          { label: "判定", text: "发票重开 · 人工办理；先查订单核对，不直接承诺能重开。" },
        ],
      },
      {
        node: "act",
        name: "查询数据",
        seconds: "1.5 秒",
        tokens: "3,720",
        cost: "约 ¥0.0116",
        desc: "先查订单 9007 与出行日期；把新的发票抬头信息记进交接内容。",
        details: [
          { label: "调用", text: "get_order(9007) → 核对订单与出行日期 2026-12-06" },
          { label: "记录", text: "新抬头「公司名称」写入交接内容，随对话转人工" },
        ],
      },
      {
        node: "handoff",
        name: "转人工",
        seconds: "0.4 秒",
        tokens: "0",
        cost: "¥0",
        desc: "办理类不走自助：把对话、订单信息和要办的事整理好交客服；这一步不调模型。",
        details: [
          { label: "交接", text: "对话上下文 + 订单 9007 + 新抬头，一并交客服处理" },
          { label: "说明", text: "顾客侧只说「已整理给客服」，不提内部角色" },
        ],
      },
    ],
    sum: { seconds: "2.7 秒", tokens: "4,680", cost: "¥0.0146" },
    result: "回复 2 条 · 转人工交接（发票重开）· 未生成工单",
    messages: [
      { from: "sys", parts: [{ text: "今天 15:31" }] },
      { from: "guest", parts: [{ text: "上次的订单发票抬头开错了，能重开吗？" }] },
      {
        from: "ai",
        parts: [{ text: "可以重开，属于人工办理的事项。麻烦把手机号和订单号发我，我先核对订单，再把信息整理给客服。" }],
      },
      { from: "guest", parts: [{ text: "13800008821，订单 9007，抬头改成公司名称" }] },
      {
        from: "ai",
        parts: [{ text: "订单 9007 已核对：市动物园成人票 1 张，出行 12-06。发票重开已整理成事项交给客服，客服会按您提供的新抬头跟您确认，请稍等。" }],
      },
    ],
    chips: ["发票怎么重开", "抬头写错了怎么办", "多久能开好"],
  },
];
