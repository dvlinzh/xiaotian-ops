// 管理后台演示数据（独立模块，便于后续替换为真实接口）。
// 口径来源：docs/后台原型/演示数据口径.md；与 docs/后台原型/src/pages/*.html 原型一致。

export const TODAY = { y: 2026, m: 11, d: 30 };

/** 2026 年 12 个月会话量合计（与年历一致，合计 98,445） */
export const MONTH_TOTALS_2026 = [
  8040, 8000, 8050, 8120, 8060, 8030, 8180, 8220, 8080, 8110, 9315, 8240,
];

/** 2026 年 11 月逐日会话量（合计 9,315，与 MONTH_TOTALS_2026[10] 一致） */
export const NOV_2026_DAYS = [
  422, 287, 296, 264, 305, 318, 396, 446, 304, 274, 261, 248, 236, 392, 423,
  281, 266, 252, 247, 236, 383, 414, 278, 262, 251, 244, 228, 371, 402, 328,
];

export const YEAR_TOTAL = MONTH_TOTALS_2026.reduce((a, b) => a + b, 0);
export const MONTH_AVG = Math.round(YEAR_TOTAL / 12);

/** 星期系数（周日…周六），用于生成非 11 月的逐日分布 */
export const DOW_WEIGHTS = [1.34, 0.92, 0.95, 0.85, 0.97, 1.02, 1.27];

/** 分时分布形状（0–23 点），按当日总量缩放 */
export const HOURLY_SHAPE = [
  1, 1, 1, 1, 1, 1, 2, 5, 11, 19, 24, 22, 15, 20, 24, 23, 21, 18, 27, 30, 28,
  22, 11, 4,
];

/** 日历热力色阶阈值与填充色 */
export const LEVEL_MAX = [240, 270, 300, 340];
export const LEVEL_FILL = ["#eef3f8", "#d9e5f1", "#bcd2e6", "#8fb0cd", "#2f5c8f"];

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function daysInMonth(y: number, m: number) {
  return new Date(y, m, 0).getDate();
}

/** 某年某月的会话量合计（当年用固定值，其它年份按比例缩放） */
export function monthTotal(y: number, m: number) {
  const base = MONTH_TOTALS_2026[m - 1];
  if (y === 2026) return base;
  const factor = y > 2026 ? 1 + 0.06 * (y - 2026) : 1 - 0.05 * (2026 - y);
  return Math.round(base * factor);
}

/** 某年某月逐日会话量：11 月用真实演示值，其它月份按星期系数生成并补平到月合计 */
export function dayValues(y: number, m: number) {
  const days = daysInMonth(y, m);
  if (y === TODAY.y && m === TODAY.m) return NOV_2026_DAYS.slice();
  const total = monthTotal(y, m);
  const r = mulberry32(y * 1009 + m * 131 + 7);
  const vals: number[] = [];
  for (let i = 0; i < days; i += 1) {
    const w = new Date(y, m - 1, i + 1).getDay();
    const base = (total / days) * DOW_WEIGHTS[w];
    vals.push(Math.max(1, Math.round(base * (0.94 + r() * 0.12))));
  }
  let diff = total - vals.reduce((a, b) => a + b, 0);
  let k = 0;
  while (diff !== 0 && k < 100000) {
    const idx = k % days;
    const step = diff > 0 ? 1 : -1;
    if (vals[idx] + step > 1) {
      vals[idx] += step;
      diff -= step;
    }
    k += 1;
  }
  return vals;
}

/** 色阶档位 0–4 */
export function level(v: number) {
  for (let i = 0; i < LEVEL_MAX.length; i += 1) if (v <= LEVEL_MAX[i]) return i;
  return 4;
}

/** 分时形状的总和，用于把缩放后的误差补回峰值桶 */
const HOURLY_SHAPE_SUM = HOURLY_SHAPE.reduce((a, b) => a + b, 0);

/** 某日分时分布（按当日会话总量缩放，合计等于当日总量） */
export function hourly(total: number) {
  const scaled = HOURLY_SHAPE.map((v) => (v * total) / HOURLY_SHAPE_SUM);
  const rounded = scaled.map((v) => Math.round(v));
  let peak = 0;
  for (let i = 1; i < rounded.length; i += 1) if (rounded[i] > rounded[peak]) peak = i;
  // 取整误差分散到其它桶，峰值时段与峰值数值保持不变
  let diff = total - rounded.reduce((a, b) => a + b, 0);
  while (diff !== 0) {
    const step = diff > 0 ? 1 : -1;
    let target = -1;
    for (let i = 0; i < rounded.length; i += 1) {
      if (i === peak) continue;
      if (rounded[i] + step < 0) continue;
      if (target < 0 || rounded[i] > rounded[target]) target = i;
    }
    if (target < 0) break;
    rounded[target] += step;
    diff -= step;
  }
  return rounded;
}

/** 某日会话量与人工接管、自助解决占比 */
export function dayStats(y: number, m: number, d: number) {
  const v = dayValues(y, m)[d - 1];
  if (y === TODAY.y && m === TODAY.m && d === TODAY.d) {
    return { v, handoff: 41, ai: 87.5 };
  }
  const r = mulberry32(y * 37 + m * 13 + d * 7 + 3);
  const handoff = Math.max(0, Math.round(v * (0.1 + r() * 0.05)));
  const ai = v ? Math.round(((v - handoff) / v) * 1000) / 10 : 0;
  return { v, handoff, ai };
}

/** 相对今天的说法 */
export function relLabel(y: number, m: number, d: number) {
  if (y !== TODAY.y || m !== TODAY.m) return "";
  if (d === TODAY.d) return "今天";
  if (d === TODAY.d - 1) return "昨天";
  if (d === TODAY.d + 1) return "明天";
  return "";
}

/** 总览顶部指标带（八项）：每项只有标题 + 数值 */
export const SUMMARY_METRICS = [
  { label: "今日会话", value: "328", unit: "通" },
  { label: "AI 自助解决", value: "87.5", unit: "%" },
  { label: "转人工", value: "41", unit: "通" },
  { label: "平均首响", value: "8.2", unit: "秒" },
  { label: "在线客服", value: "6", unit: "/ 7" },
  { label: "今日成交额", value: "¥48,260", unit: "" },
  { label: "退款", value: "9", unit: "单" },
  { label: "模型成本", value: "¥3.86", unit: "" },
];

/** 指标带下方的细项：每格一个标题 + 一个数值，不再塞进上面的卡片 */
export const SUMMARY_DETAILS = [
  { label: "转人工等待", value: "1 分 12 秒" },
  { label: "AI 目标", value: "75%" },
  { label: "忙碌客服", value: "1 人" },
  { label: "离开客服", value: "1 人" },
  { label: "成交单量", value: "216 单" },
  { label: "客单价", value: "¥223" },
  { label: "退款金额", value: "¥1,842" },
  { label: "退款率", value: "1.8%" },
  { label: "平均响应", value: "2.4 秒" },
];

/** 客服工作情况 */
export const AGENT_STATS = [
  { name: "阿昆", sessions: 68, first: "6.8s", flag: "" },
  { name: "小周", sessions: 63, first: "7.4s", flag: "" },
  { name: "张敏", sessions: 57, first: "8.2s", flag: "" },
  { name: "王倩", sessions: 52, first: "8.8s", flag: "" },
  { name: "李萌", sessions: 48, first: "9.4s", flag: "" },
  { name: "小陈", sessions: 40, first: "9.9s", flag: "忙碌" },
  { name: "赵悦", sessions: 0, first: "", flag: "离开" },
];

/** 客服问题分布 */
export const CUSTOMER_ISSUES = {
  total: 235,
  groups: [
    {
      name: "售后",
      total: 119,
      items: [
        { name: "退款到账时间", count: 54 },
        { name: "退款被拒", count: 38 },
        { name: "改期 · 退旧买新", count: 27 },
      ],
    },
    {
      name: "售前",
      total: 116,
      items: [
        { name: "海洋馆亲子票", count: 46 },
        { name: "温泉一日游", count: 39 },
        { name: "博物馆特展票", count: 31 },
      ],
    },
  ],
};

/** 订单问题分布 */
export const ORDER_ISSUES = {
  total: 93,
  share: "28.4%",
  items: [
    { name: "订单查询", count: 41 },
    { name: "退款进度", count: 24 },
    { name: "发票", count: 16 },
    { name: "其他", count: 12 },
  ],
};

/** 模型运行横条：每格一个标题 + 一个数值 */
export const MODEL_RUNTIME = {
  model: "deepseek-chat",
  temp: "0.3",
  calls: "4,281 次",
  tokens: "1.24M",
  cost: "¥3.86",
  response: "2.4 秒",
  p95: "6.8 秒",
  selfServe: "87.5%",
  toolSuccess: "99.2%",
};

export const TODAY_SESSIONS = 328;
export const TODAY_HANDOFF = 41;
export const TODAY_AI_RATE = 87.5;
export const TODAY_FIRST_RESPONSE = 8.2;