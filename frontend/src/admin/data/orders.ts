// 订单页演示数据：产品与价格取自 backend/app/seed.py，
// 供应商、客户与时间字段用于把查询条件跑通，接真实接口时以后端为准。

export type OrderStatus = "待出行" | "退改中" | "已完成";
export type OrderChannel = "小程序" | "公众号" | "美团" | "抖音" | "人工登记";

export interface OrderRow {
  orderNo: string;
  product: string;
  supplier: string;
  customerName: string;
  unitPrice: number;
  travelDate: string;
  createdAt: string;
  qty: number;
  amount: number;
  status: OrderStatus;
  channel: OrderChannel;
  /** 手机号只用于筛选，列表不展示；对应后端 orders.customer_phone。 */
  phone: string;
}

export interface OrderMetric {
  label: string;
  value: string;
  sub: string;
}

export interface OrderContractField {
  field: string;
  label: string;
  note: string;
}

interface ProductSpec {
  name: string;
  price: number;
  supplier: string;
}

// 广州 6 个真实产品 + 其余广州/深圳示例产品，价格来自 seed。
const PRODUCTS: ProductSpec[] = [
  { name: "广州塔观光票", price: 150, supplier: "广州塔直签" },
  { name: "长隆野生动物世界票", price: 260, supplier: "长隆直签" },
  { name: "广东省博物馆门票", price: 30, supplier: "省博直签" },
  { name: "正佳极地海洋世界票", price: 180, supplier: "正佳直签" },
  { name: "沙面建筑漫步游", price: 50, supplier: "岭南直签" },
  { name: "珠江夜游船票", price: 130, supplier: "广州塔直签" },
  { name: "白云山缆车票", price: 70, supplier: "白云山直签" },
  { name: "融创雪世界娱雪票", price: 280, supplier: "融创直签" },
  { name: "岭南印象园门票", price: 60, supplier: "岭南直签" },
  { name: "广州动物园门票", price: 40, supplier: "广州动物园直签" },
  { name: "广州海洋馆门票", price: 120, supplier: "正佳直签" },
  { name: "广州塔旋转餐厅双人餐", price: 320, supplier: "广州塔直签" },
  { name: "市动物园成人票", price: 40, supplier: "广州动物园直签" },
  { name: "博物馆特展票", price: 55, supplier: "省博直签" },
  { name: "温泉一日游", price: 70, supplier: "从化温泉直签" },
  { name: "海洋馆亲子票", price: 85, supplier: "正佳直签" },
  { name: "植物园门票", price: 100, supplier: "白云山直签" },
  { name: "古镇夜游票", price: 115, supplier: "岭南直签" },
  { name: "山地缆车票", price: 130, supplier: "白云山直签" },
  { name: "儿童乐园通票", price: 145, supplier: "广州动物园直签" },
  { name: "美术馆双人票", price: 160, supplier: "省博直签" },
  { name: "动物园年卡", price: 175, supplier: "广州动物园直签" },
  { name: "水上乐园票", price: 190, supplier: "长隆直签" },
  { name: "科技馆门票", price: 205, supplier: "省博直签" },
  { name: "森林公园门票", price: 220, supplier: "白云山直签" },
  { name: "海洋馆夜场票", price: 235, supplier: "正佳直签" },
  { name: "古镇民宿一晚", price: 250, supplier: "岭南直签" },
  { name: "农家乐采摘票", price: 265, supplier: "从化温泉直签" },
  { name: "亲子研学半日营", price: 280, supplier: "本地宝自营" },
  { name: "温泉夜场票", price: 295, supplier: "从化温泉直签" },
  { name: "博物馆亲子票", price: 310, supplier: "省博直签" },
  { name: "景区联票", price: 325, supplier: "本地宝自营" },
];

const CHANNELS: OrderChannel[] = ["小程序", "公众号", "美团", "抖音", "人工登记"];
const CUSTOMER_NAMES = [
  "陈女士", "李先生", "王女士", "张先生", "刘女士", "黄先生",
  "周女士", "吴先生", "郑女士", "梁先生", "何女士", "罗先生",
];

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function formatDate(date: Date): string {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
}

/** 演示基准日：12 月 1 日。出行日期早于它的订单视为已完成。 */
const SHOWCASE_TODAY = new Date(2026, 11, 1);
const ORDER_START = new Date(2026, 10, 1);

/** 下单日期从 11 月 1 日起排，覆盖近 30 天，方便试日期区间。 */
function createdDateOf(i: number): Date {
  const date = new Date(ORDER_START);
  date.setDate(date.getDate() + (i % 30));
  return date;
}

/** 出行日期比下单日晚 7–27 天，避免出现“先出行、后下单”的假数据。 */
function travelDateOf(created: Date, i: number): Date {
  const date = new Date(created);
  date.setDate(date.getDate() + 7 + (i % 21));
  return date;
}

function statusOf(travel: Date, i: number): OrderStatus {
  if (travel.getTime() < SHOWCASE_TODAY.getTime()) {
    return i % 9 === 0 ? "退改中" : "已完成";
  }
  if (i % 7 === 3) return "退改中";
  return "待出行";
}

export const ORDER_ROWS: OrderRow[] = Array.from({ length: 42 }, (_, i) => {
  const product = PRODUCTS[i % PRODUCTS.length];
  const created = createdDateOf(i);
  const travel = travelDateOf(created, i);
  const qty = 1 + (i % 3);
  const orderNo = `${created.getFullYear()}${pad2(created.getMonth() + 1)}${pad2(created.getDate())}${String(100 + i).padStart(4, "0")}`;
  return {
    orderNo,
    product: product.name,
    supplier: product.supplier,
    customerName: CUSTOMER_NAMES[i % CUSTOMER_NAMES.length],
    unitPrice: product.price,
    travelDate: formatDate(travel),
    createdAt: formatDate(created),
    qty,
    amount: product.price * qty,
    status: statusOf(travel, i),
    channel: CHANNELS[i % CHANNELS.length],
    phone: `138${String(88000000 + i * 137).padStart(8, "0")}`,
  };
});

export const ORDER_SUPPLIERS = Array.from(
  new Set(PRODUCTS.map((item) => item.supplier)),
).sort((a, b) => a.localeCompare(b, "zh-CN"));

export const ORDER_PRODUCTS = PRODUCTS.map((item) => item.name);

export const ORDER_METRICS: OrderMetric[] = [
  { label: "今日订单", value: "216", sub: "较昨日 ↑18 单" },
  { label: "待出行", value: "148", sub: "占今日订单 68.5%" },
  { label: "退改中", value: "9", sub: "3 单待退款 · 退款率 1.8%" },
  { label: "已完成", value: "59", sub: "客单价 ¥223" },
];

// 字段与后端 Order 模型对齐；供应商当前由演示数据按产品映射，接真实接口后补。
export const ORDER_CONTRACT_FIELDS: OrderContractField[] = [
  { field: "order_no", label: "订单号", note: "orders.order_no，演示数据为「下单日 + 序号」" },
  { field: "customer_name", label: "客户", note: "orders.customer_name，列表与详情只展示姓氏与脱敏手机" },
  { field: "product", label: "产品", note: "产品名称；同行的单价见 unit_price" },
  { field: "supplier", label: "供应商", note: "商品所属供应商；演示数据按产品映射，接真实接口后由商品/供应商表提供" },
  { field: "travel_date", label: "出行日期", note: "本单的出行 / 使用日期" },
  { field: "created_at", label: "下单时间", note: "orders.created_at，用于下单日期区间筛选" },
  { field: "qty", label: "数量", note: "购买张数" },
  { field: "amount", label: "金额", note: "实付金额 = 单价 × 数量" },
  { field: "status", label: "状态", note: "待出行 / 退改中 / 已完成" },
  { field: "channel", label: "渠道", note: "小程序 / 公众号 / 美团 / 抖音 / 人工登记" },
  { field: "remark", label: "备注", note: "refund_note，退款备注；列表暂不展示" },
];
