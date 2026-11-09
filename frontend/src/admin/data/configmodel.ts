// 配置页与模型页的演示数据。口径来源：docs/后台原型/src/pages/config.html 与 model.html。
import type { OpsTone } from "./ops";

export type PromptNode = {
  id: string;
  name: string;
  version: string;
  desc: string;
};

/** 四个 Prompt 节点，按执行顺序 */
export const PROMPT_NODES: PromptNode[] = [
  { id: "safety", name: "安全筛查", version: "v2", desc: "先匹配违规词表，再做语义安全分类；命中即按规则处理。" },
  { id: "route", name: "分流", version: "v1", desc: "判断意图与快慢，不调工具。" },
  { id: "think", name: "思考", version: "v2", desc: "做业务判断，决定调哪个工具、下一步做什么。" },
  { id: "output", name: "输出", version: "v3", desc: "把已核验的事实组织成顾客回复，不承诺结果。" },
];

export const PROMPT_EDITOR = {
  node: "输出节点 · 回复生成",
  status: "当前生效 v3",
  text: [
    "你负责把已核验的事实组织成给顾客的回复。",
    "",
    "规则：",
    "1. 金额、日期、退款到账时间只能引用「已核验事实」中的值；未提供就说不确定，不猜测。",
    "2. 不承诺结果：不说「一定能退」「百分百退款」「保证到账」。",
    "3. 先给结论，再给下一步；最多 3 句话。",
    "4. 不使用内部术语：工单、转人工、后台、模型、节点。",
    "5. 需要升级时，说「我把情况提交给领导或产品供应商」。",
    "6. 语气像真人客服，不使用系统口吻，不重复顾客原话。",
  ].join("\n"),
  meta: "约 200 字 · 上次保存 14:22 · 林主管",
  effective: "下一轮对话生效",
};

export type PromptDiffRow = {
  kind: "add" | "del" | "ctx";
  lines: string;
};

export const PROMPT_DIFF = {
  title: "差异 · 草稿 v4 ↔ 生效 v3",
  add: 2,
  del: 1,
  rows: [
    { kind: "del", lines: "一定能退，放心买" },
    { kind: "add", lines: "先查退款规则 #3 再答复" },
    { kind: "ctx", lines: "金额、日期与退款到账时间以「已核验事实」为准" },
    { kind: "ctx", lines: "未提供就说不确定，不猜测" },
  ] as PromptDiffRow[],
};

export const PROMPT_VARIABLES = {
  names: ["product_name", "refund_rule", "order_no"],
  note: "调用时注入",
};

export type PromptVersion = {
  label: string;
  status: string;
  tone: OpsTone;
  meta: string;
  isCurrent?: boolean;
  isDraft?: boolean;
  add?: number;
  del?: number;
  /** 该版本的提示词正文；不填时沿用节点当前的 prompt */
  prompt?: string;
};

/** 输出节点版本时间线：4 版 */
export const PROMPT_TIMELINE: PromptVersion[] = [
  {
    label: "v4 草稿",
    status: "未激活",
    tone: "muted",
    meta: "今天 15:02 · 林",
    isDraft: true,
    add: 2,
    del: 1,
    prompt: [
      "你是客服助手的输出节点。",
      "",
      "规则：",
      "1. 先给结论，再给下一步；一次只做一件事。",
      "2. 金额、日期、退款到账时间只能引用「已核验事实」，没有就说不确定。",
      "3. 不承诺结果，不使用内部术语（工单、转人工、后台、模型、节点）。",
      "4. 需要升级时说「我把情况提交给领导或产品供应商」。",
      "5. 结尾问一句顾客还需要什么，不要堆表情。",
    ].join("\n"),
  },
  {
    label: "v3 当前生效",
    status: "线上",
    tone: "ok",
    meta: "今天 14:22 · 林",
    isCurrent: true,
    add: 2,
    del: 1,
  },
  {
    label: "v2 已归档",
    status: "",
    tone: "muted",
    meta: "10-28 · 林",
    add: 1,
    prompt: "你是客服助手。把已有事实整理成回复，不要承诺结果，不要使用内部术语。",
  },
  {
    label: "v1 已归档",
    status: "",
    tone: "muted",
    meta: "10-21 · 系统 · 初始导入",
    prompt: "你是客服助手，请友好地回答顾客问题。",
  },
];

export type ConfigAssetRow = {
  name: string;
  meta: string;
  tone?: OpsTone;
};

export type ConfigAsset = {
  title: string;
  hint: string;
  rows: ConfigAssetRow[];
};

/** 资产条：话术库 / 知识库 / 工具 / 连接器 */
export const CONFIG_ASSETS: ConfigAsset[] = [
  {
    title: "话术库",
    hint: "v5 生效",
    rows: [
      { name: "退款话术", meta: "8 条 · v5" },
      { name: "改期话术", meta: "5 条 · v4" },
      { name: "售前话术", meta: "12 条 · v2" },
    ],
  },
  {
    title: "知识库",
    hint: "4 个文件",
    rows: [
      { name: "退款规则说明.md", meta: "12 KB" },
      { name: "售前推荐口径.md", meta: "8 KB" },
      { name: "转人工与升级.md", meta: "5 KB" },
      { name: "常见问题.md", meta: "9 KB" },
    ],
  },
  {
    title: "工具",
    hint: "5 个",
    rows: [
      { name: "查产品", meta: "只读", tone: "muted" },
      { name: "查订单", meta: "只读", tone: "muted" },
      { name: "查规则", meta: "只读", tone: "muted" },
      { name: "退款报价", meta: "只读", tone: "muted" },
      { name: "建工单", meta: "写入", tone: "warn" },
    ],
  },
  {
    title: "连接器",
    hint: "2 个",
    rows: [
      { name: "企业微信", meta: "未接入", tone: "muted" },
      { name: "消息通道", meta: "未接入", tone: "muted" },
    ],
  },
];

export type DagNode = {
  id: string;
  name: string;
  seconds: string;
  desc: string;
};

/** 配置页试运行 DAG（横向 5 节点，含每步说明） */
export const CONFIG_DAG_NODES: DagNode[] = [
  { id: "safety", name: "安全筛查", seconds: "0.2 秒", desc: "先匹配违规词表，再做语义安全分类；命中即按规则处理，不进入下一步。" },
  { id: "route", name: "分流", seconds: "0.3 秒", desc: "判断顾客诉求（查单、退款、售前），决定走快速通道还是标准流程；这一步不调工具。" },
  { id: "think", name: "思考", seconds: "0.8 秒", desc: "结合订单与退改规则做业务判断，决定查哪些数据、调哪个工具、下一步做什么。" },
  { id: "tools", name: "查数据 / 查规则", seconds: "0.6 秒", desc: "调工具获取事实：订单、商品、退改规则；工具只读，金额与日期以工具返回值为准。" },
  { id: "output", name: "输出", seconds: "0.8 秒", desc: "把已核验的事实组织成顾客回复，按输出节点提示词约束措辞：不承诺结果，不使用内部术语。" },
];

export type TrialStep = {
  name: string;
  seconds: string;
  tokens: number;
  cost: string;
};

export const TRIAL_RUN = {
  input: "我周五买的温泉票，孩子发烧去不了，能退吗？",
  hint: "示例 · 退款申请 T-1042",
  steps: [
    { name: "安全筛查", seconds: "0.2 秒", tokens: 100, cost: "¥0.0003" },
    { name: "分流", seconds: "0.3 秒", tokens: 160, cost: "¥0.0005" },
    { name: "思考", seconds: "0.8 秒", tokens: 500, cost: "¥0.0015" },
    { name: "查数据 / 查规则", seconds: "0.6 秒", tokens: 280, cost: "¥0.0009" },
    { name: "输出", seconds: "0.8 秒", tokens: 200, cost: "¥0.0006" },
  ] as TrialStep[],
  total: { seconds: "2.7 秒", tokens: "1,240", cost: "¥0.0038" },
  kicker: "示例输出",
  output:
    "T-1042 温泉一日游距出行不足 48 小时，按规则不能退；孩子发烧属例外，需提供就诊记录和就医付款凭证。材料补齐后由人工确认，到账时间以规则快照为准。",
  outputMeta: "待材料补充 · 2.7 秒 · 1,240 tokens · 约 ¥0.0038",
};

export type AbMetric = {
  name: string;
  delta: string;
  deltaTone: "ok" | "warn";
  a: { value: string; barPct: number; tone: "soft" | "warn" | "plain" };
  b: { value: string; barPct: number; tone: "soft" | "warn" | "plain" };
};

/** AB 测试：草稿 v4 vs 生效 v3，同批 82 条用例 */
export const CONFIG_AB = {
  chain: [
    { label: "草稿 v4", state: "done" },
    { label: "试运行", state: "done" },
    { label: "AB 82 条", state: "done" },
    { label: "发布检查", state: "bad" },
    { label: "激活", state: "locked" },
  ],
  legend: [
    { tag: "A", text: "输出 v3 · 当前生效", b: false },
    { tag: "B", text: "v4 草稿", b: true },
  ],
  metrics: [
    {
      name: "跑批通过率",
      delta: "↑ 2.2pp",
      deltaTone: "ok",
      a: { value: "92.3%", barPct: 92.3, tone: "soft" },
      b: { value: "93.4%", barPct: 93.4, tone: "plain" },
    },
    {
      name: "无依据回答率",
      delta: "↓ 0.1pp",
      deltaTone: "ok",
      a: { value: "0.4%", barPct: 100, tone: "soft" },
      b: { value: "0.3%", barPct: 75, tone: "plain" },
    },
    {
      name: "平均响应",
      delta: "↑ 0.2 秒",
      deltaTone: "warn",
      a: { value: "2.4 秒", barPct: 92.3, tone: "soft" },
      b: { value: "2.6 秒", barPct: 100, tone: "warn" },
    },
    {
      name: "单次成本",
      delta: "↑ ¥0.0003",
      deltaTone: "warn",
      a: { value: "¥0.0038", barPct: 92.7, tone: "soft" },
      b: { value: "¥0.0041", barPct: 100, tone: "warn" },
    },
  ] as AbMetric[],
  gate: { label: "发布检查", passed: 2, total: 4 },
  status: "B 仅试运行对比，未切换线上流量 · AB 跑批 82 条用例",
  progress: "已完成",
  conclusion: "发布检查未通过，不可激活",
  action: "激活 B 组 · 记入审计",
};

export type ModelSetting = {
  label: string;
  value: string;
  mono?: boolean;
  num?: boolean;
  hint?: string;
};

/** 模型设置：7 行 */
export const MODEL_SETTINGS: ModelSetting[] = [
  { label: "提供方", value: "DeepSeek" },
  { label: "API 地址", value: "https://api.deepseek.com", mono: true },
  { label: "模型", value: "deepseek-chat", mono: true },
  { label: "温度", value: "0.3", num: true },
  { label: "超时", value: "120 秒", num: true },
  { label: "API Key", value: "sk-****3f9a", mono: true, hint: "· 末四位" },
  { label: "生效版本", value: "v2 · 今天 14:20 · 林主管" },
];

export const MODEL_SETTINGS_META = {
  readonly: "主管可改，客服只读",
  audit: "所有改动记入审计",
};

/** 模型页试运行 DAG（纵向 5 节点） */
export const MODEL_DAG_NODES: DagNode[] = [
  { id: "safety", name: "安全筛查", seconds: "0.3 秒", desc: "由模型做语义安全分类；换模型可能改变判定口径，命中即按规则处理。" },
  { id: "route", name: "分流", seconds: "0.4 秒", desc: "判断意图与快慢，决定走快速通道还是标准流程；这一步不调工具。" },
  { id: "think", name: "思考", seconds: "1.0 秒", desc: "由模型做业务判断，决定查什么、下一步做什么；这一步 tokens 消耗最高，换模型影响最大。" },
  { id: "tools", name: "查数据 / 查规则", seconds: "0.5 秒", desc: "调工具获取订单、商品与退改规则，不经过模型；金额与日期以工具返回值为准。" },
  { id: "output", name: "输出", seconds: "0.9 秒", desc: "由模型将事实组织成回复；模型与温度影响措辞，红线规则不变。" },
];

export const MODEL_TRIAL = {
  hint: "换模型后试运行一次",
  meta: "示例运行 · 3.1 秒 · 1,580 tokens · 约 ¥0.012",
};

export type ModelCompareRow = {
  metric: string;
  a: string;
  b: string;
  /** B 组更优时用蓝色强调 */
  better?: "b";
  state?: boolean;
};

export const MODEL_COMPARE = {
  hint: "同批用例",
  columns: ["指标", "A deepseek-chat", "B deepseek-reasoner"],
  rows: [
    { metric: "单次耗时", a: "2.4 秒", b: "3.1 秒" },
    { metric: "单次成本", a: "¥0.0038", b: "¥0.012" },
    { metric: "通过率", a: "92.3%", b: "93.1%", better: "b" },
    { metric: "退步", a: "—", b: "0 条", state: true },
  ] as ModelCompareRow[],
  note: "B 仅试运行对比，未实际切换线上流量。模型配置要生效，去",
  linkLabel: "版本与发布",
  linkTo: "/admin/release",
  noteTail: "设为候选并发布。",
};

export type ModelHistoryItem = {
  version: string;
  status: string;
  tone: OpsTone;
  meta: string;
  isCurrent?: boolean;
};

export const MODEL_HISTORY: ModelHistoryItem[] = [
  { version: "v2", status: "当前生效", tone: "ok", meta: "今天 14:20 · 林主管", isCurrent: true },
  { version: "v1", status: "已归档", tone: "muted", meta: "10-21 09:40 · 林主管" },
];

/** Tools 页：客服助手可调用的工具 */
export type ConfigToolDef = {
  name: string;
  desc: string;
  access: string;
  /** 正在使用这个工具的 LLM 节点（节点中文名） */
  usedBy: string[];
  version: string;
  /** 源码位置 */
  path: string;
  /** 源代码（示例片段，可编辑） */
  code: string;
};

export const CONFIG_TOOL_LIST: ConfigToolDef[] = [
  {
    name: "查产品",
    desc: "查产品库、价格与可预约日期",
    access: "只读",
    usedBy: ["思考", "回复生成"],
    version: "v3 · 10-26",
    path: "tools/query_product.py",
    code: [
      'def query_product(product_id: str) -> dict:',
      '    """按产品 ID 查产品库、价格与可预约日期。"""',
      '    row = db.products.find_one({"id": product_id})',
      '    if row is None:',
      '        return {"found": False}',
      '    return {"found": True, "name": row["name"], "price": row["price"], "bookable_dates": row["dates"]}',
    ].join("\n"),
  },
  {
    name: "查订单",
    desc: "按手机号或订单号查订单与出行信息",
    access: "只读",
    usedBy: ["分流", "思考"],
    version: "v2 · 10-22",
    path: "tools/query_order.py",
    code: [
      'def query_order(phone: str | None = None, order_no: str | None = None) -> list[dict]:',
      '    """按手机号或订单号查订单；两个都为空直接返回空列表。"""',
      '    if not phone and not order_no:',
      '        return []',
      '    return db.orders.find(phone=phone, order_no=order_no)',
    ].join("\n"),
  },
  {
    name: "查规则",
    desc: "读退款 / 改期政策与例外材料要求",
    access: "只读",
    usedBy: ["思考"],
    version: "v1 · 10-21",
    path: "tools/query_rule.py",
    code: [
      'def query_rule(rule_key: str) -> dict:',
      '    """读退款 / 改期政策与例外材料要求；找不到时返回空正文。"""',
      '    doc = kb.rules.get(rule_key)',
      '    return {"key": rule_key, "text": doc.text if doc else "", "updated": doc.updated if doc else ""}',
    ].join("\n"),
  },
  {
    name: "退款报价",
    desc: "按规则计算可退金额与手续费",
    access: "只读",
    usedBy: ["思考"],
    version: "v2 · 10-24",
    path: "tools/refund_quote.py",
    code: [
      'def refund_quote(order_no: str) -> dict:',
      '    """按规则计算可退金额与手续费，金额只算不承诺。"""',
      '    order = db.orders.find_one({"order_no": order_no})',
      '    fee = 0 if order["days_to_travel"] >= 7 else order["amount"] * 0.1',
      '    return {"amount": order["amount"], "fee": round(fee, 2)}',
    ].join("\n"),
  },
  {
    name: "建工单",
    desc: "创建退款申请工单，等待人工确认",
    access: "写入",
    usedBy: ["思考"],
    version: "v1 · 10-21",
    path: "tools/create_ticket.py",
    code: [
      'def create_ticket(order_no: str, reason: str) -> dict:',
      '    """创建退款申请工单，等待人工确认；不在工具里承诺结果。"""',
      '    ticket = db.tickets.insert({"order_no": order_no, "reason": reason, "status": "pending"})',
      '    return {"ticket_id": ticket["id"], "status": "pending"}',
    ].join("\n"),
  },
];

/** Skills 页：技能（SOP）清单 */
export type ConfigSkillDef = {
  name: string;
  intent: string;
  desc: string;
  status: string;
  /** 触发条件：什么情况下会用到这个技能 */
  trigger: string;
  /** 技能说明（SKILL.md 正文） */
  md: string;
  /** 这个技能会调用的工具 */
  tools: string[];
  temperature: string;
  maxTokens: number;
  version: string;
  path: string;
};

export const CONFIG_SKILLS: ConfigSkillDef[] = [
  {
    name: "退款申请",
    intent: "退款 / 退票",
    desc: "核验订单、金额与政策，生成退款工单交人工确认",
    status: "已启用",
    trigger: "顾客明确要求退款、退票，或询问「能不能退」并提供了订单信息",
    md: [
      "# 退款申请",
      "",
      "1. 先用「查订单」确认订单号、金额、出行日期。",
      "2. 用「查规则」「退款报价」拿到政策与可退金额，金额只引用工具返回。",
      "3. 不承诺到账时间；需要人工确认时用「建工单」。",
    ].join("\n"),
    tools: ["查订单", "查规则", "退款报价", "建工单"],
    temperature: "0.2",
    maxTokens: 900,
    version: "v4 · 10-26",
    path: "skills/refund_apply.md",
  },
  {
    name: "订单查询",
    intent: "查订单",
    desc: "按手机号或订单号查订单与出行信息",
    status: "已启用",
    trigger: "顾客问订单状态、出行时间、预约信息，或提供手机号/订单号要求查询",
    md: [
      "# 订单查询",
      "",
      "1. 缺手机号和订单号时先追问，不要猜。",
      "2. 查到多条订单时列出类型与日期让顾客选，不要替顾客决定。",
    ].join("\n"),
    tools: ["查订单"],
    temperature: "0.1",
    maxTokens: 600,
    version: "v2 · 10-22",
    path: "skills/order_query.md",
  },
  {
    name: "改期引导",
    intent: "改期 / 换日期",
    desc: "按「退旧买新」引导，不承诺保价，不建改期工单",
    status: "已启用",
    trigger: "顾客提出改期、换日期，或询问能否调整出行时间",
    md: [
      "# 改期引导",
      "",
      "1. 说明当前流程是「退旧买新」，不承诺保价。",
      "2. 给出可改的日期范围，具体以产品可预约日期为准。",
    ].join("\n"),
    tools: ["查产品", "查订单"],
    temperature: "0.3",
    maxTokens: 700,
    version: "v1 · 10-21",
    path: "skills/reschedule.md",
  },
  {
    name: "售前推荐",
    intent: "商品推荐",
    desc: "按偏好给 1-2 个产品与文字链接，不弹卡片",
    status: "已启用",
    trigger: "顾客询问有什么产品、怎么选、适不适合，或表达模糊偏好需要推荐",
    md: [
      "# 售前推荐",
      "",
      "1. 先用「查产品」拿到真实名称、价格、可预约日期。",
      "2. 最多推荐 2 个，给文字链接，不承诺库存与效果。",
    ].join("\n"),
    tools: ["查产品"],
    temperature: "0.5",
    maxTokens: 800,
    version: "v3 · 10-25",
    path: "skills/presales_recommend.md",
  },
  {
    name: "投诉转人工",
    intent: "投诉 / 升级",
    desc: "整理情况交人工或主管，不承诺结果",
    status: "已启用",
    trigger: "顾客表达强烈不满、威胁投诉、要求找领导，或涉及安全与人身问题",
    md: [
      "# 投诉转人工",
      "",
      "1. 先共情，再整理事实，不辩解、不甩责任。",
      "2. 说明会提交给领导或产品供应商，不承诺赔偿与时限。",
    ].join("\n"),
    tools: ["查订单", "建工单"],
    temperature: "0.3",
    maxTokens: 700,
    version: "v2 · 10-23",
    path: "skills/complaint_handoff.md",
  },
];

export const CONFIG_CONNECTORS = [
  { name: "企业微信", desc: "客服会话接入渠道", status: "未接入" },
  { name: "消息通道", desc: "顾客消息推送通道", status: "未接入" },
];

/** 知识库页：知识文件（v1 不接向量检索，规则以工具返回为准） */
export type ConfigKbDef = {
  name: string;
  size: string;
  updated: string;
  enabled: boolean;
  /** 原文（示例片段，可快速修改） */
  content: string;
  version: string;
  path: string;
};

export const CONFIG_KB_FILES: ConfigKbDef[] = [
  {
    name: "退款规则说明.md",
    size: "12 KB",
    updated: "10-26 18:20",
    enabled: true,
    content: [
      "# 退款规则",
      "",
      "- 出行前 7 天以上退款：全额退，不收手续费。",
      "- 出行前 7 天内退款：按实付金额收 10% 手续费。",
      "- 已出行订单不支持退款。",
      "- 改期按「退旧买新」处理，不承诺保价。",
    ].join("\n"),
    version: "v5",
    path: "kb/refund_rules.md",
  },
  {
    name: "售前推荐口径.md",
    size: "8 KB",
    updated: "10-24 09:12",
    enabled: true,
    content: [
      "# 售前推荐口径",
      "",
      "- 最多推荐 2 个产品，先给结论再给理由。",
      "- 只能引用「查产品」返回的名称、价格、可预约日期。",
      "- 不使用「最好」「保证」这类绝对化表达。",
    ].join("\n"),
    version: "v3",
    path: "kb/presales_tone.md",
  },
  {
    name: "转人工与升级.md",
    size: "5 KB",
    updated: "10-21 16:40",
    enabled: true,
    content: [
      "# 转人工与升级",
      "",
      "- 顾客明确要人工、涉及安全或人身问题：立即升级。",
      "- 权限外的补偿：不承诺金额，整理情况交领导或产品供应商。",
    ].join("\n"),
    version: "v2",
    path: "kb/handoff.md",
  },
  {
    name: "常见问题.md",
    size: "9 KB",
    updated: "10-18 11:05",
    enabled: false,
    content: [
      "# 常见问题",
      "",
      "- 营业时间、客服在线时间、发票与报销说明。",
      "- 本文件尚未启用，命中率低，等运营补齐后再开。",
    ].join("\n"),
    version: "v1",
    path: "kb/faq.md",
  },
];

/* ---------- LLM 节点：每个节点单独一页配置 ---------- */

export type LlmNodeKey = "safety" | "route" | "think" | "respond";

/** 已经存过、可以直接选的模型 */export type SavedModel = {
  id: string;
  label: string;
  provider: string;
  model: string;
  baseUrl: string;
};

export const SAVED_MODELS: SavedModel[] = [
  { id: "deepseek-chat", label: "DeepSeek · deepseek-chat", provider: "DeepSeek", model: "deepseek-chat", baseUrl: "https://api.deepseek.com/v1" },
  { id: "qwen-plus", label: "阿里云百炼 · qwen-plus", provider: "阿里云百炼", model: "qwen-plus", baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1" },
  { id: "gpt-4o-mini", label: "OpenAI · gpt-4o-mini", provider: "OpenAI", model: "gpt-4o-mini", baseUrl: "https://api.openai.com/v1" },
  { id: "qwen-turbo", label: "阿里云百炼 · qwen-turbo", provider: "阿里云百炼", model: "qwen-turbo", baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1" },
];

/** 一个 LLM 槽位：主模型 LLM1，后面三个降级 */
export type LlmModelSlot = {
  /** 槽位名：LLM1 / 降级 LLM 2 … */
  label: string;
  /** 选用的已存模型 id */
  modelId: string;
  /** 覆盖已存模型的密钥与地址；留空表示跟随已存模型 */
  apiKey: string;
  baseUrl: string;
  temperature: string;
  /** 思考强度 */
  reasoning: "低" | "中" | "高";
  /** 最大输出 tokens */
  maxTokens: number;
  timeout: string;
  /** 什么时候用这个槽位 */
  note: string;
};

export type LlmModelConfig = {
  slots: LlmModelSlot[];
};

/** 建槽位时只写要改的字段 */
const modelSlot = (
  label: string,
  modelId: string,
  note: string,
  extra: Partial<LlmModelSlot> = {},
): LlmModelSlot => ({
  label,
  modelId,
  apiKey: "",
  baseUrl: "",
  temperature: "0.0",
  reasoning: "低",
  maxTokens: 800,
  timeout: "60 秒",
  note,
  ...extra,
});

export type LlmNodeDef = {
  key: LlmNodeKey;
  name: string;
  en: string;
  desc: string;
  prompt: string;
  variables: string;
  model: LlmModelConfig;
  versions: PromptVersion[];
  /** 只挂在本节点上的工具 / 技能 / 知识文件，取值是 CONFIG_TOOL_LIST / CONFIG_SKILLS / CONFIG_KB_FILES 里的名称 */
  tools: string[];
  skills: string[];
  kb: string[];
};

export const LLM_NODES: LlmNodeDef[] = [
  {
    key: "safety",
    name: "安全筛查",
    en: "safety",
    desc: "先匹配违规词表，再做语义安全分类；命中即按规则处理，不进入下一步。",
    prompt: [
      "你是客服助手的安全筛查节点。",
      "",
      "规则：",
      "1. 只输出三种结果：放行 / 拦截 / 异常；不做业务判断，也不写回复。",
      "2. 命中风险时给出归类（涉政、辱骂、越权承诺、隐私信息等），不向顾客解释规则。",
      "3. 判断不了或模型异常时输出「异常」，交给下一节点兜底，不自行放行。",
    ].join("\n"),
    variables: "customer_message",
    model: {
      slots: [
        modelSlot("LLM1", "deepseek-chat", "安全判定要稳：温度 0、思考强度低，800 输出够用", { temperature: "0.0", reasoning: "低", maxTokens: 800 }),
        modelSlot("降级 LLM 2", "qwen-plus", "主力超时或 5xx 时切它，判定口径可能略有不同", { temperature: "0.0", reasoning: "低", maxTokens: 800 }),
        modelSlot("降级 LLM 3", "gpt-4o-mini", "再失败切它，兜一层低成本判定", { temperature: "0.0", reasoning: "低", maxTokens: 800 }),
        modelSlot("降级 LLM 4", "qwen-turbo", "最后一道：仍失败就返回「异常」，交给下一节点", { temperature: "0.0", reasoning: "低", maxTokens: 600, timeout: "30 秒" }),
      ],
    },
    versions: [
      { label: "v2 当前生效", status: "线上", tone: "ok", meta: "今天 14:10 · 林", isCurrent: true },
      {
        label: "v1 已归档",
        status: "",
        tone: "muted",
        meta: "10-21 · 系统 · 初始导入",
        prompt: "你是客服助手的安全筛查节点。\n只做关键词匹配，命中敏感词直接拦截，命中不了就放行。",
      },
    ],
    tools: [],
    skills: [],
    kb: ["转人工与升级.md"],
  },
  {
    key: "route",
    name: "分流",
    en: "route",
    desc: "判断顾客诉求（查单、退款、售前、投诉），决定走快速通道还是标准流程；这一步不调工具。",
    prompt: [
      "判断顾客这句话的诉求与紧急程度，决定走快速通道还是标准流程。",
      "",
      "规则：",
      "1. 只输出意图与下一步，不调工具，不写回复。",
      "2. 意图归到：订单查询 / 退款申请 / 改期 / 售前推荐 / 投诉 / 其他。",
      "3. 信息不足时标记「需追问」，并给出需要补的信息。",
    ].join("\n"),
    variables: "customer_message, conversation_history",
    model: {
      slots: [
        modelSlot("LLM1", "deepseek-chat", "只做意图分类，输出很短，温度 0 保证分类稳定", { temperature: "0.0", reasoning: "低", maxTokens: 600 }),
        modelSlot("降级 LLM 2", "qwen-plus", "主力超时切备用，保证分流不中断", { temperature: "0.0", reasoning: "低", maxTokens: 600 }),
        modelSlot("降级 LLM 3", "gpt-4o-mini", "再失败切它，分类粒度会粗一点", { temperature: "0.0", reasoning: "低", maxTokens: 600 }),
        modelSlot("降级 LLM 4", "qwen-turbo", "最后一道：仍失败按「其他」意图放行，不让对话卡住", { temperature: "0.0", reasoning: "低", maxTokens: 400, timeout: "30 秒" }),
      ],
    },
    versions: [
      { label: "v1 当前生效", status: "线上", tone: "ok", meta: "今天 13:52 · 林", isCurrent: true },
    ],
    tools: [],
    skills: ["订单查询"],
    kb: ["常见问题.md"],
  },
  {
    key: "think",
    name: "思考",
    en: "think",
    desc: "结合订单与退改规则做业务判断，决定查哪些数据、调哪个工具、下一步做什么。",
    prompt: [
      "你是客服助手的思考节点。",
      "",
      "规则：",
      "1. 结合订单与退改规则做判断，决定查哪些数据、调哪个工具、下一步做什么。",
      "2. 金额、日期、退款到账时间只能引用「已核验事实」；未提供就说不确定，不猜测。",
      "3. 不承诺结果，不使用内部术语（工单、转人工、后台、模型、节点）。",
      "4. 需要升级时说「我把情况提交给领导或产品供应商」。",
    ].join("\n"),
    variables: "product_name, refund_rule, order_no",
    model: {
      slots: [
        modelSlot("LLM1", "deepseek-chat", "要做业务判断，允许一点发散；输出给到 1200", { temperature: "0.3", reasoning: "中", maxTokens: 1200 }),
        modelSlot("降级 LLM 2", "qwen-plus", "主力超时切备用，判断口径基本一致", { temperature: "0.3", reasoning: "中", maxTokens: 1200 }),
        modelSlot("降级 LLM 3", "gpt-4o-mini", "再失败切它，推理深度会弱一些", { temperature: "0.2", reasoning: "低", maxTokens: 1200 }),
        modelSlot("降级 LLM 4", "qwen-turbo", "最后一道：仍失败直接转人工，不做猜测", { temperature: "0.2", reasoning: "低", maxTokens: 800, timeout: "45 秒" }),
      ],
    },
    versions: [
      { label: "v2 当前生效", status: "线上", tone: "ok", meta: "今天 14:18 · 林", isCurrent: true, add: 1 },
      {
        label: "v1 已归档",
        status: "",
        tone: "muted",
        meta: "10-21 · 系统 · 初始导入",
        prompt: "你是客服助手的思考节点。\n结合订单与退改规则做判断，不调工具，直接给下一步。",
      },
    ],
    tools: ["查产品", "查订单", "查规则", "退款报价"],
    skills: ["退款申请", "订单查询", "改期引导"],
    kb: ["退款规则说明.md", "售前推荐口径.md"],
  },
  {
    key: "respond",
    name: "回复生成",
    en: "respond",
    desc: "把已核验的事实组织成顾客回复，先结论后下一步，不承诺结果。",
    prompt: PROMPT_EDITOR.text,
    variables: PROMPT_VARIABLES.names.join(", "),
    model: {
      slots: [
        modelSlot("LLM1", "deepseek-chat", "最终话术要自然，温度 0.7；输出最长，给到 2000", { temperature: "0.7", reasoning: "中", maxTokens: 2000 }),
        modelSlot("降级 LLM 2", "qwen-plus", "主力超时切备用，话术风格会有变化", { temperature: "0.6", reasoning: "中", maxTokens: 2000 }),
        modelSlot("降级 LLM 3", "gpt-4o-mini", "再失败切它，措辞更保守一些", { temperature: "0.5", reasoning: "低", maxTokens: 1600 }),
        modelSlot("降级 LLM 4", "qwen-turbo", "最后一道：仍失败返回兜底话术，不编造事实", { temperature: "0.4", reasoning: "低", maxTokens: 1200, timeout: "45 秒" }),
      ],
    },
    versions: PROMPT_TIMELINE,
    tools: ["查产品"],
    skills: ["售前推荐", "投诉转人工"],
    kb: ["售前推荐口径.md", "常见问题.md"],
  },
];
