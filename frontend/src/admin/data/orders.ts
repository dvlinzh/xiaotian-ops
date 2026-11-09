// 订单页演示数据：口径见 docs/后台原型/演示数据口径.md，
// 产品与价格取 backend/app/seed.py 的示例数据，不为贴原型另造字段。

export type OrderStatus = "待出行" | "退改中" | "已完成";
export type OrderChannel = "小程序" | "公众号" | "美团" | "抖音" | "人工登记";

export interface OrderRow {
  orderNo: string;
  product: string;
  unitPrice: number;
  travelDate: string;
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
}

// 广州 6 个真实产品 + 其余广州/深圳示例产品，价格来自 seed。
const PRODUCTS: ProductSpec[] = [
  { name: "广州塔观光票", price: 150 },
  { name: "长隆野生动物世界票", price: 260 },
  { name: "广东省博物馆门票", price: 30 },
  { name: "正佳极地海洋世界票", price: 180 },
  { name: "沙面建筑漫步游", price: 50 },
  { name: "珠江夜游船票", price: 130 },
  { name: "白云山缆车票", price: 70 },
  { name: "融创雪世界娱雪票", price: 280 },
  { name: "岭南印象园门票", price: 60 },
  { name: "广州动物园门票", price: 40 },
  { name: "广州海洋馆门票", price: 120 },
  { name: "广州塔旋转餐厅双人餐", price: 320 },
  { name: "市动物园成人票", price: 40 },
  { name: "博物馆特展票", price: 55 },
  { name: "温泉一日游", price: 70 },
  { name: "海洋馆亲子票", price: 85 },
  { name: "植物园门票", price: 100 },
  { name: "古镇夜游票", price: 115 },
  { name: "山地缆车票", price: 130 },
  { name: "儿童乐园通票", price: 145 },
  { name: "美术馆双人票", price: 160 },
  { name: "动物园年卡", price: 175 },
  { name: "水上乐园票", price: 190 },
  { name: "科技馆门票", price: 205 },
  { name: "森林公园门票", price: 220 },
  { name: "海洋馆夜场票", price: 235 },
  { name: "古镇民宿一晚", price: 250 },
  { name: "农家乐采摘票", price: 265 },
  { name: "亲子研学半日营", price: 280 },
  { name: "温泉夜场票", price: 295 },
  { name: "博物馆亲子票", price: 310 },
  { name: "景区联票", price: 325 },
];

const CHANNELS: OrderChannel[] = ["小程序", "公众号", "美团", "抖音", "人工登记"];

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** 出行日期从 2026-12-15 往回排，和原型“按出行日期倒序”一致。 */
function travelDateOf(i: number): string {
  const base = new Date(2026, 11, 15);
  base.setDate(base.getDate() - (i % 31));
  return `${base.getFullYear()}-${pad2(base.getMonth() + 1)}-${pad2(base.getDate())}`;
}

function statusOf(i: number): OrderStatus {
  if (i % 7 === 3) return "退改中";
  if (i % 7 === 6) return "已完成";
  return "待出行";
}

export const ORDER_ROWS: OrderRow[] = Array.from({ length: 42 }, (_, i) => {
  const product = PRODUCTS[i % PRODUCTS.length];
  const qty = 1 + (i % 3);
  // 下单日 4 天循环 + 序号递增，拼成原型同款 12 位订单号。
  const orderNo = `202611${pad2(30 - (i % 4))}${String(100 + i).padStart(4, "0")}`;
  return {
    orderNo,
    product: product.name,
    unitPrice: product.price,
    travelDate: travelDateOf(i),
    qty,
    amount: product.price * qty,
    status: statusOf(i),
    channel: CHANNELS[i % CHANNELS.length],
    phone: `138${String(88000000 + i * 137).padStart(8, "0")}`,
  };
});

export const ORDER_METRICS: OrderMetric[] = [
  { label: "今日订单", value: "216", sub: "较昨日 ↑18 单" },
  { label: "待出行", value: "148", sub: "占今日订单 68.5%" },
  { label: "退改中", value: "9", sub: "3 单待退款 · 退款率 1.8%" },
  { label: "已完成", value: "59", sub: "客单价 ¥223" },
];

// 字段与后端 Order 模型对齐；备注列当前不展示，接真实接口后补。
export const ORDER_CONTRACT_FIELDS: OrderContractField[] = [
  { field: "order_no", label: "订单号", note: "orders.order_no，演示数据为「下单日 + 序号」" },
  { field: "product", label: "产品", note: "产品名称；同行的单价见 unit_price" },
  { field: "travel_date", label: "出行日期", note: "本单的出行 / 使用日期" },
  { field: "qty", label: "数量", note: "购买张数" },
  { field: "amount", label: "金额", note: "实付金额 = 单价 × 数量" },
  { field: "status", label: "状态", note: "待出行 / 退改中 / 已完成" },
  { field: "channel", label: "渠道", note: "小程序 / 公众号 / 美团 / 抖音 / 人工登记" },
  { field: "remark", label: "备注", note: "refund_note，退款备注；列表暂不展示" },
];
