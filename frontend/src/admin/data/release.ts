// 版本与发布页的演示数据。口径来源：docs/后台原型/src/pages/release.html。
// 版本清单、发布、回滚已接真实接口（/api/admin/releases），这里只剩「对比数据」是演示的。
import type { OpsTone } from "./ops";

export type ReleaseCompareRow = {
  name: string;
  gray: { label: string; value: string; barPct: number };
  live: { label: string; value: string; barPct: number };
  delta: string;
  tone: "good" | "warn" | "muted";
};

/** 对比数据：灰测组 vs 线上组，同批 82 条用例 */
export const RELEASE_COMPARE: ReleaseCompareRow[] = [
  {
    name: "通过率",
    gray: { label: "灰测", value: "93.4%", barPct: 100 },
    live: { label: "线上", value: "92.3%", barPct: 98.8 },
    delta: "+1.1 个百分点",
    tone: "good",
  },
  {
    name: "无依据回答率",
    gray: { label: "灰测", value: "0.3%", barPct: 75 },
    live: { label: "线上", value: "0.4%", barPct: 100 },
    delta: "−0.1 个百分点",
    tone: "good",
  },
  {
    name: "平均响应",
    gray: { label: "灰测", value: "2.6 秒", barPct: 100 },
    live: { label: "线上", value: "2.4 秒", barPct: 92.3 },
    delta: "+0.2 秒",
    tone: "warn",
  },
  {
    name: "人工接管率",
    gray: { label: "灰测", value: "12.5%", barPct: 95.4 },
    live: { label: "线上", value: "13.1%", barPct: 100 },
    delta: "−0.6 个百分点",
    tone: "muted",
  },
];

export const RELEASE_COMPARE_META = {
  hint: "灰测组与线上组 · 同批 82 条用例",
  conclusion: "灰测组通过率提升 1.1 个百分点，响应变慢 0.2 秒。",
};
