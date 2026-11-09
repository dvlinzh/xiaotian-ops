// 版本与发布页的演示数据。口径来源：docs/后台原型/src/pages/release.html。
import type { OpsTone } from "./ops";

export type ReleaseLiveStatus = {
  state: string;
  agentVersion: string;
  prompts: string;
  model: string;
  publishedAt: string;
};

export const RELEASE_STATUS: ReleaseLiveStatus = {
  state: "线上",
  agentVersion: "v1.4.3",
  prompts: "Prompt 安全筛查 v2 / 分流 v1 / 思考 v2 / 输出 v3",
  model: "deepseek-chat",
  publishedAt: "今天 14:22",
};

export type ReleaseVersionStatus = "线上" | "灰测" | "未发布";

export type ReleaseVersion = {
  asset: string;
  version: string;
  updatedAt: string;
  status: ReleaseVersionStatus;
  tone: OpsTone;
  actions: string[];
};

/** 版本清单：按最近更新时间排序 */
export const RELEASE_VERSIONS: ReleaseVersion[] = [
  {
    asset: "Agent 整体",
    version: "v1.4.3",
    updatedAt: "今天 14:22",
    status: "线上",
    tone: "ok",
    actions: ["查看差异"],
  },
  {
    asset: "Prompt·输出节点",
    version: "v3",
    updatedAt: "今天 14:22",
    status: "线上",
    tone: "ok",
    actions: ["设为候选", "查看差异"],
  },
  {
    asset: "Prompt·思考节点",
    version: "v2",
    updatedAt: "10-31 16:05",
    status: "线上",
    tone: "ok",
    actions: ["设为候选", "查看差异"],
  },
  {
    asset: "Prompt·安全筛查节点",
    version: "v2",
    updatedAt: "10-28 09:15",
    status: "线上",
    tone: "ok",
    actions: ["设为候选", "查看差异"],
  },
  {
    asset: "Prompt·分流节点",
    version: "v1",
    updatedAt: "10-21 10:30",
    status: "线上",
    tone: "ok",
    actions: ["设为候选", "查看差异"],
  },
  {
    asset: "模型配置",
    version: "v2",
    updatedAt: "今天 14:20",
    status: "线上",
    tone: "ok",
    actions: ["设为候选", "查看差异"],
  },
  {
    asset: "话术库",
    version: "v5",
    updatedAt: "10-30 11:08",
    status: "灰测",
    tone: "warn",
    actions: ["设为候选", "查看差异"],
  },
  {
    asset: "知识库",
    version: "4 个文件",
    updatedAt: "今天 13:40",
    status: "未发布",
    tone: "muted",
    actions: ["设为候选", "查看差异"],
  },
];

export type ReleaseCheck = {
  label: string;
  value: string;
  status: "通过" | "未达标";
  tone: OpsTone;
};

/** 发布检查：核对一致率一项未达标 */
export const RELEASE_CHECKS: ReleaseCheck[] = [
  { label: "安全红线", value: "18 / 18", status: "通过", tone: "ok" },
  { label: "意图准确率", value: "96.1%", status: "通过", tone: "ok" },
  { label: "核对一致率", value: "98.8%", status: "未达标", tone: "bad" },
  { label: "越权次数", value: "0 次", status: "通过", tone: "ok" },
];

export const RELEASE_PUBLISH = {
  candidate: "v1.4.4-rc · 输出节点 v4 草稿",
  note: "输出节点 v4：退款话术补到账时间说明",
  modes: ["全量发布", "灰测 10% 会话"],
  defaultMode: "灰测 10% 会话",
  failedHint: "核对一致率未达标，修复后可发布",
  passHint: "发布检查通过，可发布",
};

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

export type ReleaseLogItem = {
  version: string;
  mode: string;
  owner: string;
  time: string;
  status: string;
  tone: OpsTone;
};

/** 发布记录 */
export const RELEASE_LOG: ReleaseLogItem[] = [
  { version: "v1.4.3", mode: "全量", owner: "林", time: "今天 14:22", status: "成功", tone: "ok" },
  { version: "v1.4.3-rc", mode: "灰测", owner: "林", time: "今天 14:38", status: "已停止", tone: "muted" },
  { version: "v1.4.2", mode: "全量", owner: "林", time: "10-31", status: "成功", tone: "ok" },
];
