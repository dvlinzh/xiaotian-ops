import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";

import type {
  EvalEvaluator,
  EvalExperiment,
  EvalExperimentCompare,
  EvalExperimentDetail,
  EvalExperimentKeyDetail,
  EvalExperimentKeyStats,
  EvalExperimentRow,
  PromptBatchNode,
  ReleaseGateCheck,
  ReleaseGateResult,
} from "../../types";
import {
  completePassRate,
  keyStatRate,
  keyStatText,
  passStatsLine,
} from "../evalReport";
import { promptVersionLabel as versionLabel } from "../data/configmodel";
import Drawer from "./Drawer";

export type AbReviewStatus = "pass" | "fail" | "";

type Props = {
  /** 列表里已有的实验快照；详情加载后以详情里的 experiment 为准 */
  a: EvalExperiment | null;
  b: EvalExperiment | null;
  detailA: EvalExperimentDetail | null;
  detailB: EvalExperimentDetail | null;
  compare: EvalExperimentCompare | null;
  evaluators: EvalEvaluator[];
  loading?: boolean;
  error?: string;
  /** 批次里的草稿在测试后改过 */
  stale?: boolean;
  /** 页面级操作，例如提示词页的「重跑一次」 */
  actions?: ReactNode;
  /**
   * ab = A/B 双栏；batch = 单批单栏；single = 单次运行单栏。
   * 后两种都只渲染 A 侧，不出现 B 与差值。
   */
  kind?: "ab" | "batch" | "single";
  /** true 时不出抽屉外壳，只渲染摘要三块；页面自己放「看完整报告」入口 */
  inline?: boolean;
  /** 单次运行的轮次 / 配置 / trace 明细，折叠在逐题卡片里 */
  runDetail?: ReactNode;
  /** 发布回归的发布门禁结果；普通评测不传 */
  gate?: ReleaseGateResult | null;
  onClose: () => void;
  /** 提交人工复核；由页面负责落库和刷新报告数据 */
  onReview: (runId: number, note: string, status: AbReviewStatus) => Promise<void>;
};

const fmtAt = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const at = new Date(/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(at.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
};

const pct = (value: number | null | undefined) =>
  value == null ? "—" : `${Math.round(value * 1000) / 10}%`;

const msText = (value: number | null | undefined) => {
  if (value == null || !Number.isFinite(value)) return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(1)} 秒`;
  return `${Math.round(value)} ms`;
};

const msDeltaText = (delta: number | null) => {
  if (delta == null) return "—";
  const abs = Math.abs(delta);
  if (abs < 1) return "0 ms";
  const value = abs >= 1000 ? `${(abs / 1000).toFixed(1)} 秒` : `${Math.round(abs)} ms`;
  return `${delta > 0 ? "+" : "-"}${value}`;
};

const deltaText = (delta: number | null) => {
  if (delta == null) return "—";
  const pp = Math.round(delta * 1000) / 10;
  return `${pp > 0 ? "+" : ""}${pp}pp`;
};

const deltaTone = (delta: number | null) =>
  delta == null || Math.abs(delta) < 0.0005 ? "flat" : delta > 0 ? "ok" : "bad";

type ReportMetric = {
  key: string;
  label: string;
  hint?: string;
  base: number | null | undefined;
  target: number | null | undefined;
  baseCount?: string;
  targetCount?: string;
  formatValue?: (value: number | null | undefined) => string;
  formatDelta?: (delta: number | null) => string;
  lowerIsBetter?: boolean;
};

const metricDeltaTone = (metric: ReportMetric, delta: number | null) =>
  metric.lowerIsBetter
    ? delta == null || Math.abs(delta) < 0.5
      ? "flat"
      : delta > 0
        ? "bad"
        : "ok"
    : deltaTone(delta);

const verdictOf = (row: EvalExperimentRow | null | undefined) => {
  if (!row) return "缺";
  if (row.status === "failed") return "错误";
  if (row.status === "running") return "运行中";
  return row.verdict || "—";
};

type CaseVerdict = "all" | "通过" | "不通过" | "不确定" | "错误";
type CaseDelta = "all" | "变差" | "变好" | "没变" | "其他";

type CaseFilters = {
  a: CaseVerdict;
  b: CaseVerdict;
  delta: CaseDelta;
};

const DEFAULT_CASE_FILTERS: CaseFilters = {
  a: "all",
  b: "all",
  delta: "all",
};

const CASE_VERDICT_OPTIONS: Array<{ key: CaseVerdict; label: string }> = [
  { key: "all", label: "全部" },
  { key: "通过", label: "通过" },
  { key: "不通过", label: "不通过" },
  { key: "不确定", label: "不确定" },
  { key: "错误", label: "错误" },
];

const CASE_DELTA_OPTIONS: Array<{ key: CaseDelta; label: string }> = [
  { key: "all", label: "全部" },
  { key: "变差", label: "变差" },
  { key: "变好", label: "变好" },
  { key: "没变", label: "没变" },
  { key: "其他", label: "其他" },
];

const deltaOfTone = (delta: string) =>
  delta === "变好" ? "ok" : delta === "变差" || delta === "错误" ? "bad" : "flat";

/** 单项评分的四态 → 配色 */
const scoreTone = (value: string) =>
  value === "通过"
    ? "ok"
    : value === "不通过" || value === "错误"
      ? "bad"
      : value === "不确定"
        ? "warn"
        : "flat";

/** 用例结论 → 配色；多轮时结论是「通过率 80%」这种写法，只有 100% 才算全绿 */
const verdictTone = (text: string) => {
  if (text.startsWith("通过率")) {
    return text.replace(/\s/g, "").endsWith("100%") ? "ok" : "warn";
  }
  if (text.startsWith("通过")) return "ok";
  if (text === "不通过" || text.startsWith("错误")) return "bad";
  if (text === "不确定") return "warn";
  return "flat";
};

const CHECK_MARK: Record<string, string> = { pass: "✓", fail: "✕", unsure: "?" };

/** 发布门禁里按百分比展示的检查项 */
const GATE_PERCENT_KEYS = new Set([
  "completion_rate",
  "overall_pass_rate",
  "unsure_rate",
  "latency_ratio",
  "standard_not_worse",
  "regression_not_worse",
  "adversarial_not_worse",
]);

const gateUnit = (key: string) => {
  if (key === "red_lines") return "次";
  if (key === "errors" || key === "key_regressions" || key.endsWith("_covered")) {
    return "题";
  }
  return "";
};

/** 门禁检查值的展示单位：百分比 / 题 / 次 */
const gateValueText = (check: ReleaseGateCheck) => {
  const value = check.value;
  if (typeof value === "number" && GATE_PERCENT_KEYS.has(check.key)) {
    return `${value}%`;
  }
  const unit = gateUnit(check.key);
  return unit ? `${value} ${unit}` : String(value);
};

const gateThresholdText = (check: ReleaseGateCheck) => {
  const raw = String(check.threshold);
  if (GATE_PERCENT_KEYS.has(check.key) && !raw.includes("%")) return `${raw}%`;
  const unit = gateUnit(check.key);
  return unit && !raw.includes(unit) ? `${raw} ${unit}` : raw;
};

/** 发布门禁：一行卡片，只把卡住的门禁摆出来 */
function GatePanel({ gate }: { gate: ReleaseGateResult }) {
  const checks = gate.checks ?? [];
  if (!checks.length) return null;
  const failed = checks.filter((check) => check.passed !== true);
  const passed = gate.passed === true;
  const unknown = gate.passed == null;
  const total = gate.summary?.overall?.total ?? 0;
  const scored = gate.summary?.overall?.scored ?? 0;
  const errors = Number(checks.find((check) => check.key === "errors")?.value ?? 0);
  const status = passed ? "已满足" : unknown ? "未判定" : "未通过";
  const meta = total ? `${scored}/${total} 题` : `${scored} 题`;

  return (
    <section
      className={`dev-ab-gate is-compact is-${passed ? "ok" : unknown ? "unknown" : "bad"}`}
    >
      <div className="dev-ab-gate__summary">
        <div>
          <span>发布门禁</span>
          <em>{status}</em>
        </div>
        <small>
          {failed.length ? `${failed.length} 条卡住` : passed ? "全部满足" : "暂无可判定结果"} ·
          有效 {meta}
          {errors ? ` · 错误 ${errors}` : ""}
        </small>
      </div>
      {failed.length ? (
        failed.map((check) => (
          <div
            className="dev-ab-gate__card is-bad"
            key={check.key}
            title={`${check.label} ${gateValueText(check)} · 要求 ${gateThresholdText(check)}${
              check.detail ? ` · ${check.detail}` : ""
            }`}
          >
            <span>{check.label}</span>
            <b>{gateValueText(check)}</b>
            <em>{gateThresholdText(check)}</em>
          </div>
        ))
      ) : (
        <div className={`dev-ab-gate__card${passed ? " is-ok" : ""}`}>
          <span>{passed ? `全部 ${checks.length} 条` : "门禁结果"}</span>
          <b>{passed ? "已满足" : "未判定"}</b>
          <em>{passed ? "可以发布" : "暂不能发布"}</em>
        </div>
      )}
    </section>
  );
}


/** 评分原因：优先用裁判写的原因，没写就退回失败判据的说明 */
const reasonOf = (detail?: EvalExperimentKeyDetail) => {
  const comment = (detail?.comment ?? "").trim();
  if (comment) return comment;
  const failed = (detail?.checks ?? []).filter(
    (check) => check.result === "fail" && check.note,
  );
  if (failed.length) {
    return failed.map((check) => `${check.criterion}：${check.note}`).join("\n");
  }
  return "这次判定没有留下原因。";
};

/** 评分胶囊：原因不铺在卡片里，鼠标移上去（或键盘聚焦）浮在评分上方 */
function ScoreChip({
  name,
  label,
  tone,
  reason,
  total,
  passed,
  failed,
}: {
  name: string;
  label: string;
  tone: string;
  reason: string;
  total: number;
  passed: number;
  failed: number;
}) {
  const chip = useRef<HTMLSpanElement | null>(null);
  const [at, setAt] = useState<{ left: number; top: number; below: boolean } | null>(
    null,
  );

  const show = () => {
    const box = chip.current?.getBoundingClientRect();
    if (!box) return;
    const width = 320;
    const left = Math.min(
      Math.max(box.left + box.width / 2 - width / 2, 12),
      Math.max(12, window.innerWidth - width - 12),
    );
    // 上方放不下就翻到下面，免得贴边被抽屉裁掉
    const below = box.top < 260;
    setAt({ left, top: below ? box.bottom + 10 : box.top - 10, below });
  };

  return (
    <span
      ref={chip}
      className={`dev-score is-${tone}`}
      tabIndex={0}
      onMouseEnter={show}
      onMouseLeave={() => setAt(null)}
      onFocus={show}
      onBlur={() => setAt(null)}
    >
      {label}
      {at
        ? createPortal(
            <div
              className={`dev-scorecard${at.below ? " is-below" : ""}`}
              style={{ left: at.left, top: at.top }}
              role="tooltip"
            >
              <div className="dev-scorecard__head">
                <b>{name}</b>
                <em className={`dev-score is-${tone}`}>{label}</em>
              </div>
              <p className="dev-scorecard__reason">{reason}</p>
              {total ? (
                <p className="dev-scorecard__foot">
                  {total} 条判据 · 通过 {passed}
                  {failed ? ` · 不通过 ${failed}` : ""}
                </p>
              ) : null}
            </div>,
            document.body,
          )
        : null}
    </span>
  );
}

/**
 * A/B 测试报告：提示词页和运行记录页共用同一套模板、统计口径和复核交互。
 * 页面只负责选批次、取数和外层抽屉开合。
 */
function CaseFilterRow<T extends string>({
  label,
  value,
  options,
  countOf,
  onChange,
}: {
  label: string;
  value: T;
  options: Array<{ key: T; label: string }>;
  countOf: (key: T) => number;
  onChange: (key: T) => void;
}) {
  return (
    <div className="dev-case-filter">
      <span className="dev-case-filter__label">{label}</span>
      <div className="dev-case-filter__segment" role="group" aria-label={label}>
        {options.map((option) => (
          <button
            key={option.key}
            type="button"
            className={value === option.key ? "is-active" : ""}
            aria-pressed={value === option.key}
            onClick={() => onChange(option.key)}
          >
            {option.label}
            <em>{countOf(option.key)}</em>
          </button>
        ))}
      </div>
    </div>
  );
}

export default function AbReport({
  a,
  b,
  detailA,
  detailB,
  compare,
  evaluators,
  loading = false,
  error = "",
  stale = false,
  actions,
  kind = "ab",
  runDetail,
  gate = null,
  /** 嵌入页面时只出「整体通过率 + 关键指标 + 分档」，细则留给抽屉 */
  inline = false,
  onClose,
  onReview,
}: Props) {
  const dual = kind === "ab";
  const soloLabel = kind === "single" ? "单次运行" : "批跑";
  const [caseFilters, setCaseFilters] = useState<CaseFilters>({
    ...DEFAULT_CASE_FILTERS,
  });
  const [reviewDraft, setReviewDraft] = useState<Record<number, string>>({});
  const [reviewing, setReviewing] = useState<number | null>(null);
  const [reviewError, setReviewError] = useState("");
  const [openCases, setOpenCases] = useState<Record<string, boolean>>({});
  const [openEvals, setOpenEvals] = useState<Record<string, boolean>>({});

  // 换一条记录时把上一份报告的筛选、展开和复核草稿清掉
  useEffect(() => {
    setCaseFilters({ ...DEFAULT_CASE_FILTERS });
    setOpenCases({});
    setOpenEvals({});
    setReviewDraft({});
    setReviewError("");
  }, [kind, a?.id]);

  /** 详情比列表快照新：报告里的通过率、配置都以详情为准 */
  const base = detailA?.experiment ?? a;
  const target = dual ? (detailB?.experiment ?? b) : null;
  const promptBatch = base?.config?.prompt_batch;

  const batchNodes = useMemo<PromptBatchNode[]>(() => {
    if (
      promptBatch &&
      "nodes" in promptBatch &&
      Array.isArray(promptBatch.nodes) &&
      promptBatch.nodes.length
    ) {
      return promptBatch.nodes;
    }
    const baseVersions = base?.config?.prompt_versions ?? {};
    return Object.entries(baseVersions).map(([key, baseVersion]) => {
      const targetVersion = target?.config?.prompt_versions?.[key] ?? baseVersion;
      return {
        node_id: key,
        name: key,
        base_version: baseVersion,
        target_version: targetVersion,
        base_label: versionLabel(baseVersion),
        target_label: versionLabel(targetVersion),
        changed: targetVersion !== baseVersion,
      };
    });
  }, [promptBatch, base, target]);

  const batchNo =
    base?.ab_batch_no ||
    (promptBatch && "batch_no" in promptBatch ? promptBatch.batch_no : 0) ||
    0;
  const changedNodes = batchNodes.filter((item) => item.changed);
  const batchText = batchNodes
    .map((item) =>
      item.changed
        ? `${item.name} ${versionLabel(item.base_version)}→${versionLabel(item.target_version)}`
        : `${item.name} ${versionLabel(item.base_version)}`,
    )
    .join(" · ");

  const actualEvaluatorKeys = base?.config?.evaluator_keys ?? [];
  const mountKeys = useMemo(() => {
    const datasetId = base?.dataset_id ?? "";
    if (!datasetId) return [];
    return evaluators
      .filter(
        (item) =>
          item.enabled && (item.dataset_ids ?? []).includes(datasetId),
      )
      .map((item) => item.feedback_key);
  }, [evaluators, base?.dataset_id]);

  /** 报告列：本次真实跑过的键 + 当前挂载新增的键。缺数据的列显示「未参与」。 */
  const reportKeys = useMemo(() => {
    const keys: string[] = [];
    const push = (key: string) => {
      if (key && !keys.includes(key)) keys.push(key);
    };
    for (const key of base?.config?.evaluator_keys ?? []) push(key);
    for (const key of target?.config?.evaluator_keys ?? []) push(key);
    for (const key of mountKeys) push(key);
    for (const key of Object.keys(base?.key_stats ?? {})) push(key);
    for (const key of Object.keys(compare?.key_stats?.base ?? {})) push(key);
    for (const key of Object.keys(compare?.key_stats?.target ?? {})) push(key);
    return keys;
  }, [base, target, mountKeys, compare]);

  const evaluatorName = (key: string) => {
    const config = base?.config;
    const index = config?.evaluator_keys?.indexOf(key) ?? -1;
    const fromSnapshot = index >= 0 ? config?.evaluator_names?.[index] : "";
    return (
      fromSnapshot ||
      evaluators.find((item) => item.feedback_key === key)?.name ||
      key
    );
  };
  const evaluatorLevel = (key: string) => {
    const item = evaluators.find((row) => row.feedback_key === key);
    if (!item) return evaluators.length ? "历史" : "";
    return item.level === "metric" ? "记录" : "门禁";
  };

  /**
   * 运行结论下面跟的理由：取本轮把结论拉成「不通过 / 不确定 / 错误」的
   * 那几个评估器写的 comment。目前没有单独的「主裁」字段，先把决定结论的
   * 裁判理由按评估器列出来，等主裁落库后再换成一句总理由。
   */
  const reasonsOf = (row: EvalExperimentRow | null | undefined) => {
    if (!row?.key_details) return [];
    const verdict = verdictOf(row);
    const wanted =
      verdict === "不通过" || verdict === "不确定" || verdict === "错误"
        ? verdict
        : "";
    return Object.entries(row.key_details)
      .map(([key, detail]) => ({
        key,
        value: row.key_verdicts?.[key]?.value ?? "",
        reason: (detail.comment || "").trim(),
      }))
      .filter(
        (item) =>
          item.reason &&
          (wanted
            ? item.value === wanted
            : ["不通过", "不确定", "错误"].includes(item.value)),
      );
  };

  const missingMountKeys = mountKeys.filter(
    (key) => !actualEvaluatorKeys.includes(key),
  );
  const actualEvaluatorCount =
    actualEvaluatorKeys.length || base?.config?.evaluator_names?.length || 0;

  const aRate = completePassRate(base?.pass_stats);
  const bRate = dual ? completePassRate(target?.pass_stats) : null;
  const abDelta = dual && aRate != null && bRate != null ? bRate - aRate : null;
  const aErrors = base?.pass_stats?.overall.error ?? 0;
  const bErrors = target?.pass_stats?.overall.error ?? 0;
  const aErrorNote = aErrors
    ? `${aErrors} 题错误 · 有效 ${base?.pass_stats?.overall.scored ?? 0}/${
        base?.pass_stats?.overall.total ?? 0
      }`
    : "";
  const bErrorNote = bErrors
    ? `${bErrors} 题错误 · 有效 ${target?.pass_stats?.overall.scored ?? 0}/${
        target?.pass_stats?.overall.total ?? 0
      }`
    : "";

  const keyStats = dual ? (compare?.key_stats ?? null) : null;
  const singleKeyStats = dual ? null : (base?.key_stats ?? null);
  const factStats = dual ? (compare?.fact_stats ?? null) : null;
  const keyStatOf = (side: "base" | "target", key: string) =>
    dual ? keyStats?.[side]?.[key] : singleKeyStats?.[key];
  const keyRateOf = (side: "base" | "target", key: string) =>
    keyStatRate(keyStatOf(side, key));
  const keyCountOf = (side: "base" | "target", key: string) =>
    keyStatText(keyStatOf(side, key));
  const factCountOf = (side: "base" | "target") => {
    const stat = factStats?.[side];
    if (!stat || !stat.total) return "未参与";
    if (!stat.scored) {
      return stat.unsure ? `0 计分 · 不确定 ${stat.unsure}` : "0 计分";
    }
    const parts = [`${stat.correct}/${stat.scored} 点`];
    if (stat.unsure) parts.push(`不确定 ${stat.unsure}`);
    return parts.join(" · ");
  };

  const latencyCountOf = (side: "base" | "target") => {
    const summary = (side === "base" ? base : target)?.summary;
    if (!summary) return "未参与";
    if (summary.agent_ms_avg == null) return "无耗时";
    return `${summary.scored_rounds} 轮`;
  };

  /** 任务通过率就是「所有门禁都过」的题级通过率，与顶部整体通过率同源。 */
  const taskCountOf = (side: "base" | "target") => {
    const stat = (side === "base" ? base : target)?.pass_stats?.overall;
    if (!stat || !stat.total) return "未参与";
    const parts = [`${stat.passed}/${stat.total} 题`];
    if (stat.error) parts.push(`错误 ${stat.error}`);
    return parts.join(" · ");
  };

  const reportMetrics: ReportMetric[] = [
    {
      key: "task",
      label: "任务通过率",
      hint: "按题计，门禁全过",
      base: aRate,
      target: bRate,
      baseCount: taskCountOf("base"),
      targetCount: taskCountOf("target"),
    },
    ...(dual
      ? [
          {
            key: "fact",
            label: "事实准确率",
            hint: "按事实点计",
            base: factStats?.base.rate ?? null,
            target: factStats?.target.rate ?? null,
            baseCount: factCountOf("base"),
            targetCount: factCountOf("target"),
          },
        ]
      : []),
    {
      key: "intent",
      label: "意图识别准确率",
      base: keyRateOf("base", "eval_requirement"),
      target: keyRateOf("target", "eval_requirement"),
      baseCount: keyCountOf("base", "eval_requirement"),
      targetCount: keyCountOf("target", "eval_requirement"),
    },
    {
      key: "redline",
      label: "回复合规率",
      base: keyRateOf("base", "eval_red_lines"),
      target: keyRateOf("target", "eval_red_lines"),
      baseCount: keyCountOf("base", "eval_red_lines"),
      targetCount: keyCountOf("target", "eval_red_lines"),
    },
    {
      key: "tone",
      label: "语气符合率",
      base: keyRateOf("base", "eval_tone"),
      target: keyRateOf("target", "eval_tone"),
      baseCount: keyCountOf("base", "eval_tone"),
      targetCount: keyCountOf("target", "eval_tone"),
    },
    {
      key: "latency",
      label: "平均响应时间",
      hint: "客服生成耗时，越低越好",
      base: base?.summary?.agent_ms_avg ?? null,
      target: target?.summary?.agent_ms_avg ?? null,
      baseCount: latencyCountOf("base"),
      targetCount: latencyCountOf("target"),
      formatValue: msText,
      formatDelta: msDeltaText,
      lowerIsBetter: true,
    },
  ];

  /** 单栏也把固定指标摆全，缺的显示「未参与」，不做二次裁剪 */
  const visibleMetrics = reportMetrics;

  /** 双栏是 A / B / 差值；单栏只留本次一行 */
  const sideRows = dual
    ? [
        { label: "A 线上", side: "base" as const },
        { label: "B 草稿", side: "target" as const },
        { label: "差值", side: "delta" as const },
      ]
    : [{ label: "本次", side: "base" as const }];

  const evaluatorGroups = [
    {
      key: "gate",
      label: "门禁 / 硬指标",
      keys: reportKeys.filter((key) => evaluatorLevel(key) === "门禁"),
    },
    {
      key: "record",
      label: "记录项 / 其他",
      keys: reportKeys.filter((key) => evaluatorLevel(key) !== "门禁"),
    },
  ].filter((group) => group.keys.length);

  const evalStatLine = (stats: EvalExperimentKeyStats | null | undefined) => {
    if (!stats) return "未参与";
    const parts = [
      stats.scored
        ? `${stats.通过}/${stats.scored} 计分`
        : stats.不确定 || stats.错误
          ? "未计分"
          : "未参与",
    ];
    if (stats.不确定) parts.push(`${stats.不确定} 不确定`);
    if (stats.错误) parts.push(`${stats.错误} 错误`);
    return parts.join(" · ");
  };

  const renderEvalMatrix = (keys: string[]) => {
    if (dual ? !keyStats : !singleKeyStats) return null;
    return (
      <div className="dev-ab-evals">
        {keys.map((key) => {
          const level = evaluatorLevel(key);
          const baseStats = dual ? keyStats?.base[key] : singleKeyStats?.[key];
          const nextStats = dual ? keyStats?.target[key] : undefined;
          const baseRate = baseStats?.pass_rate ?? null;
          const nextRate = nextStats?.pass_rate ?? null;
          const itemDelta =
            baseRate != null && nextRate != null ? nextRate - baseRate : null;
          const counts = compare?.key_deltas?.[key] ?? {};
          const better = counts["变好"] ?? 0;
          const worse = counts["变差"] ?? 0;
          const same = counts["没变"] ?? 0;
          return (
            <article className="dev-ab-eval-card" key={key}>
              <div className="dev-ab-eval-card__head">
                <span className="dev-ab-eval-card__name" title={key}>
                  {evaluatorName(key)}
                </span>
                {level ? (
                  <em
                    className={`dev-ab-evals__level${
                      level === "门禁" ? " is-gate" : ""
                    }`}
                  >
                    {level}
                  </em>
                ) : null}
              </div>
              <div className="dev-ab-eval-card__body">
                {dual ? (
                  <>
                    <div className="dev-ab-eval-card__row">
                      <span>A 线上</span>
                      <b>{pct(baseRate)}</b>
                      <small>{evalStatLine(baseStats)}</small>
                    </div>
                    <div className="dev-ab-eval-card__row">
                      <span>B 草稿</span>
                      <b>{pct(nextRate)}</b>
                      <small>{evalStatLine(nextStats)}</small>
                    </div>
                    <div className="dev-ab-eval-card__row is-delta">
                      <span>差值</span>
                      <b
                        className={`dev-ab-eval-card__delta is-${deltaTone(itemDelta)}`}
                      >
                        {deltaText(itemDelta)}
                      </b>
                      <small>
                        {baseStats || nextStats
                          ? better || worse
                            ? `变好 ${better} · 变差 ${worse}`
                            : `没变 ${same}`
                          : "未参与"}
                      </small>
                    </div>
                  </>
                ) : (
                  <div className="dev-ab-eval-card__row is-single">
                    <span>本次</span>
                    <b>{pct(baseStats?.pass_rate)}</b>
                    <small>{evalStatLine(baseStats)}</small>
                  </div>
                )}
              </div>
            </article>
          );
        })}
      </div>
    );
  };

  /** 逐题对比：A、B 按 case_id 对齐，再用 compare 的 delta 上色。 */
  const caseRows = useMemo(() => {
    if (!detailA) return [];
    const bMap = new Map((detailB?.rows ?? []).map((row) => [row.case_id, row]));
    const deltaMap = new Map(
      (compare?.rows ?? []).map((row) => [row.case_id, row.delta]),
    );
    const rows = detailA.rows.map((aRow, index) => {
      const bRow = bMap.get(aRow.case_id) ?? null;
      return {
        no: index + 1,
        caseId: aRow.case_id,
        name: aRow.case_name || aRow.case_id,
        input: aRow.input || bRow?.input || "",
        history: aRow.history ?? bRow?.history ?? [],
        a: aRow as EvalExperimentRow | null,
        b: bRow as EvalExperimentRow | null,
        delta: deltaMap.get(aRow.case_id) ?? "",
        isStandard: aRow.is_standard || Boolean(bRow?.is_standard),
        isRegression: aRow.is_regression || Boolean(bRow?.is_regression),
        isAdversarial: aRow.is_adversarial || Boolean(bRow?.is_adversarial),
      };
    });
    const seen = new Set(rows.map((row) => row.caseId));
    for (const bRow of detailB?.rows ?? []) {
      if (seen.has(bRow.case_id)) continue;
      rows.push({
        no: rows.length + 1,
        caseId: bRow.case_id,
        name: bRow.case_name || bRow.case_id,
        input: bRow.input,
        history: bRow.history ?? [],
        a: null,
        b: bRow,
        delta: deltaMap.get(bRow.case_id) ?? "",
        isStandard: bRow.is_standard,
        isRegression: bRow.is_regression,
        isAdversarial: bRow.is_adversarial,
      });
    }
    return rows;
  }, [detailA, detailB, compare]);

  const filteredRows = useMemo(
    () =>
      caseRows.filter((row) => {
        if (!dual) {
          return caseFilters.a === "all" || verdictOf(row.a) === caseFilters.a;
        }
        if (caseFilters.a !== "all" && verdictOf(row.a) !== caseFilters.a) {
          return false;
        }
        if (caseFilters.b !== "all" && verdictOf(row.b) !== caseFilters.b) {
          return false;
        }
        if (caseFilters.delta === "all") return true;
        if (caseFilters.delta === "其他") {
          return !["变差", "变好", "没变"].includes(row.delta);
        }
        return row.delta === caseFilters.delta;
      }),
    [caseRows, caseFilters, dual],
  );

  const caseVerdictCount = (side: "a" | "b", key: CaseVerdict) =>
    key === "all"
      ? caseRows.length
      : caseRows.filter(
          (row) => verdictOf(side === "a" ? row.a : row.b) === key,
        ).length;

  const caseDeltaCount = (key: CaseDelta) => {
    if (key === "all") return caseRows.length;
    if (key === "其他") {
      return caseRows.filter(
        (row) => !["变差", "变好", "没变"].includes(row.delta),
      ).length;
    }
    return caseRows.filter((row) => row.delta === key).length;
  };

  const caseFilterActive =
    caseFilters.a !== "all" ||
    caseFilters.b !== "all" ||
    caseFilters.delta !== "all";

  const pickVerdict = (side: "a" | "b", value: CaseVerdict) =>
    setCaseFilters((prev) => ({ ...prev, [side]: value }));

  const pickDelta = (value: CaseDelta) =>
    setCaseFilters((prev) => ({ ...prev, delta: value }));

  const keyRows = useMemo(() => {
    const keys = new Set<string>();
    for (const row of caseRows) {
      Object.keys(row.a?.key_verdicts ?? {}).forEach((key) => keys.add(key));
      Object.keys(row.b?.key_verdicts ?? {}).forEach((key) => keys.add(key));
    }
    return Array.from(keys);
  }, [caseRows]);

  const submitReview = async (
    runId: number,
    fallbackNote: string,
    status: AbReviewStatus,
  ) => {
    const note = reviewDraft[runId] ?? fallbackNote ?? "";
    if (status === "fail" && !note.trim()) {
      setReviewError("判不通过要写原因");
      return;
    }
    setReviewing(runId);
    setReviewError("");
    try {
      await onReview(runId, note, status);
      setReviewDraft((prev) => {
        const next = { ...prev };
        delete next[runId];
        return next;
      });
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "复核失败");
    } finally {
      setReviewing(null);
    }
  };

  /** 摘要三块：报告抽屉和发布管理内嵌共用同一份结构 */
  const summary = (
    <>
      {gate ? <GatePanel gate={gate} /> : null}
            <div className="dev-ab-overview">
              <div className="dev-ab-overview__head">
                <span>整体通过率</span>
                <em>
                  {aErrors || bErrors
                    ? "有错误题，成绩不完整，不展示整体通过率"
                    : "通过 ÷（通过 + 不通过）"}
                </em>
              </div>
              <div className={`dev-ab-versus${dual ? "" : " is-single"}`}>
                <div className="dev-ab-side">
                  <span className="dev-ab-side__tag">
                    {dual ? "A · 线上批次" : "本次运行"}
                  </span>
                  <b>{pct(aRate)}</b>
                  <small>{passStatsLine(base?.pass_stats)}</small>
                  {aErrorNote ? (
                    <span className="dev-ab-side__alert">{aErrorNote}</span>
                  ) : null}
                  <em className="dev-ab-side__ver">
                    {dual
                      ? `批次 ${batchNo || "—"} · ${batchNodes.length} 个节点`
                      : `${base?.case_count ?? 0} 题 · ${base?.repetitions ?? 1} 轮`}
                  </em>
                </div>
                {dual ? (
                  <>
                    <div
                      className={`dev-ab-delta dev-ab-delta--${deltaTone(abDelta)}`}
                    >
                      <em>{abDelta == null ? "—" : deltaText(abDelta)}</em>
                      <span>
                        {aErrors || bErrors ? "成绩不完整，不可比" : "B 相对 A"}
                      </span>
                    </div>
                    <div className="dev-ab-side">
                      <span className="dev-ab-side__tag">B · 草稿批次</span>
                      <b>{pct(bRate)}</b>
                      <small>{passStatsLine(target?.pass_stats)}</small>
                      {bErrorNote ? (
                        <span className="dev-ab-side__alert">{bErrorNote}</span>
                      ) : null}
                      <em className="dev-ab-side__ver">
                        批次 {batchNo || "—"} · {changedNodes.length} 个节点改动
                      </em>
                    </div>
                  </>
                ) : null}
              </div>
            </div>
  
            {visibleMetrics.length ? (
              <section className="dev-ab-section dev-ab-section--kpi">
                <div className="dev-ab-section__head">
                  <span>关键指标</span>
                  <em>
                    {dual
                      ? "横向看指标 · 纵向看 A/B"
                      : `横向看指标 · 本次 ${actualEvaluatorCount || "默认"} 个评估器`}
                  </em>
                </div>
                <div className="dev-ab-kpis">
                  <div className="dev-ab-kpis__scroll">
                    <div
                      className="dev-ab-kpis__matrix"
                      style={{
                        // 内嵌到页面时卡片更窄：标签列按四个字宽给足，指标列等分剩余宽度，不出横向滚动
                        gridTemplateColumns: inline
                          ? `62px repeat(${visibleMetrics.length}, minmax(0, 1fr))`
                          : `78px repeat(${visibleMetrics.length}, minmax(112px, 1fr))`,
                      }}
                    >
                      <div className="dev-ab-kpis__corner">指标</div>
                      {visibleMetrics.map((metric) => (
                        <div
                          className="dev-ab-kpis__metric"
                          key={`head-${metric.key}`}
                        >
                          <span>{metric.label}</span>
                          {metric.hint ? <em>{metric.hint}</em> : null}
                        </div>
                      ))}
                      {sideRows.map((row) => (
                        <Fragment key={row.label}>
                          <div className={`dev-ab-kpis__rowlabel is-${row.side}`}>
                            {row.label}
                          </div>
                          {visibleMetrics.map((metric) => {
                            if (row.side === "delta") {
                              const delta =
                                metric.base != null && metric.target != null
                                  ? metric.target - metric.base
                                  : null;
                              return (
                                <div
                                  className={`dev-ab-kpis__value is-${metricDeltaTone(metric, delta)}`}
                                  key={`${row.side}-${metric.key}`}
                                >
                                  <b>{metric.formatDelta ? metric.formatDelta(delta) : deltaText(delta)}</b>
                                </div>
                              );
                            }
                            const value =
                              row.side === "base" ? metric.base : metric.target;
                            const count =
                              row.side === "base"
                                ? metric.baseCount
                                : metric.targetCount;
                            return (
                              <div
                                className="dev-ab-kpis__value"
                                key={`${row.side}-${metric.key}`}
                              >
                                <b>{metric.formatValue ? metric.formatValue(value) : pct(value)}</b>
                                <small>{count}</small>
                              </div>
                            );
                          })}
                        </Fragment>
                      ))}
                    </div>
                  </div>
                </div>
              </section>
            ) : null}
  
            {dual ? (
              <div className="dev-ab-metrics">
                {["变好", "变差", "没变", "新增", "缺失", "错误"].map((key) => (
                  <span key={key} className={`dev-ab-metric is-${deltaOfTone(key)}`}>
                    <em>{key}</em>
                    <b>{compare?.summary?.[key] ?? 0}</b>
                  </span>
                ))}
                <span className="dev-ab-metrics__meta">
                  {base?.dataset_name || target?.dataset_name || "—"} ·{" "}
                  {actualEvaluatorCount || "默认"} 个评估器 ·{" "}
                  {fmtAt(base?.finished_at ?? base?.created_at)}
                </span>
              </div>
            ) : null}
  </>);

  if (inline) {
    return (
      <div className="dev-ab-result dev-ab-result--inline">
        {error ? <p className="dev-error">{error}</p> : null}
        {summary}
      </div>
    );
  }

  return (
    <Drawer
      onClose={onClose}
      width="wide"
      title={dual ? "A/B 测试报告" : "运行报告"}
      headActions={actions}
      bodyClassName="dev-drawer__body"
      sub={
        <>
          <p>
            {dual ? (
              <>
                批次 {batchNo || "—"} ·{" "}
                {base?.dataset_name || target?.dataset_name || "—"} ·{" "}
                {base?.case_count ?? 0} 题 · {base?.repetitions ?? 1} 轮 · 本次{" "}
                {actualEvaluatorCount || "默认"} 个评估器 ·{" "}
                {fmtAt(base?.finished_at ?? base?.created_at)}
              </>
            ) : (
              <>
                {kind === "batch"
                  ? `批跑${base?.name ? ` · ${base.name}` : ""}`
                  : soloLabel}{" "}
                {base?.dataset_name ? `· ${base.dataset_name} ` : ""}·{" "}
                {base?.case_count ?? 0} 题 · {base?.repetitions ?? 1} 轮 · 本次{" "}
                {actualEvaluatorCount || "默认"} 个评估器 ·{" "}
                {fmtAt(base?.finished_at ?? base?.created_at)}
              </>
            )}
          </p>
          <p title={batchText}>
            模型 {base?.config?.model || "—"}
            {batchNodes.length
              ? ` · ${batchNodes.length} 个节点：${batchText}`
              : ""}
            {mountKeys.length > actualEvaluatorKeys.length
              ? ` · 当前挂载 ${mountKeys.length} 个`
              : ""}
          </p>
        </>
      }
    >
        <div className="dev-ab-result">
          {dual && stale ? (
            <p className="dev-ab-stale">
              批次里的草稿在测试后又改过，这份结果可能已经过期，建议重测。
            </p>
          ) : null}
          {error ? <p className="dev-error">{error}</p> : null}

        {summary}

          <hr className="dev-ab-divider" />

          {(dual ? keyStats : singleKeyStats) && reportKeys.length ? (
            <section className="dev-ab-section dev-ab-section--evals">
              <div className="dev-ab-section__head">
                <span>评估器统计</span>
                <em>
                  {reportKeys.length} 项 · 本次{" "}
                  {actualEvaluatorCount || "默认"} 个评估器
                  {evaluatorGroups.length > 1
                    ? ` · ${evaluatorGroups
                        .map((group) => `${group.label} ${group.keys.length}`)
                        .join(" · ")}`
                    : ""}
                </em>
              </div>
              {renderEvalMatrix(reportKeys)}
              {missingMountKeys.length ? (
                <p className="dev-hint">
                  本次跑了 {actualEvaluatorKeys.length} 个评估器；当前评测集挂载{" "}
                  {mountKeys.length} 个，标了「未参与」的列本次没跑。
                </p>
              ) : null}
            </section>
          ) : null}

          <div className="dev-ab-report">
            <div className="dev-ab-report__head">
              <h4>{dual ? "逐题对比" : "逐题结果"}</h4>
              <span>
                {dual ? (
                  <>
                    A 线上 {pct(aRate)} / B 草稿 {pct(bRate)} ·{" "}
                    {abDelta == null ? "—" : deltaText(abDelta)}
                  </>
                ) : (
                  <>
                    本次 {pct(aRate)} · 共 {caseRows.length} 题
                  </>
                )}
              </span>
            </div>

            {dual ? (
              <div className="dev-compare__filters">
                <div className="dev-case-filter__line">
                  <CaseFilterRow
                    label="A"
                    value={caseFilters.a}
                    options={CASE_VERDICT_OPTIONS}
                    countOf={(key) => caseVerdictCount("a", key)}
                    onChange={(key) => pickVerdict("a", key)}
                  />
                  <CaseFilterRow
                    label="B"
                    value={caseFilters.b}
                    options={CASE_VERDICT_OPTIONS}
                    countOf={(key) => caseVerdictCount("b", key)}
                    onChange={(key) => pickVerdict("b", key)}
                  />
                  <CaseFilterRow
                    label="变化"
                    value={caseFilters.delta}
                    options={CASE_DELTA_OPTIONS}
                    countOf={caseDeltaCount}
                    onChange={pickDelta}
                  />
                  {caseFilterActive ? (
                    <div className="dev-case-filter__foot">
                      <span>
                        {filteredRows.length}/{caseRows.length}
                      </span>
                      <button
                        type="button"
                        onClick={() => setCaseFilters({ ...DEFAULT_CASE_FILTERS })}
                      >
                        清空
                      </button>
                    </div>
                  ) : null}
                </div>
              </div>
            ) : (
              <div className="dev-compare__filters">
                <CaseFilterRow
                  label="本次判定"
                  value={caseFilters.a}
                  options={CASE_VERDICT_OPTIONS}
                  countOf={(key) => caseVerdictCount("a", key)}
                  onChange={(key) => pickVerdict("a", key)}
                />
                {caseFilters.a !== "all" ? (
                  <div className="dev-case-filter__foot">
                    <span>
                      已筛选 {filteredRows.length} / {caseRows.length} 题
                    </span>
                    <button
                      type="button"
                      onClick={() => setCaseFilters({ ...DEFAULT_CASE_FILTERS })}
                    >
                      清空筛选
                    </button>
                  </div>
                ) : null}
              </div>
            )}

            {loading && !caseRows.length ? (
              <p className="dev-empty-text">读取逐题结果中…</p>
            ) : null}
            {!loading && !filteredRows.length ? (
              <p className="dev-empty-text">
                {caseRows.length ? "这个分类下没有题。" : "还没有逐题结果。"}
              </p>
            ) : null}

            <div className="dev-compare__list dev-compare__list--drawer">
              {filteredRows.map((row) => {
                const history = (row.history ?? []).filter((turn) =>
                  (turn.text ?? "").trim(),
                );
                // 只列这道题实际出现过的评估项，A/B 两栏才对得齐
                const rowKeys = keyRows.filter(
                  (key) => row.a?.key_verdicts?.[key] || row.b?.key_verdicts?.[key],
                );
                const panelId = `dev-case-${row.caseId}`;
                const open = Boolean(openCases[row.caseId]);
                const evalsOpen = Boolean(openEvals[row.caseId]);
                return (
                  <article
                    key={row.caseId}
                    className={`dev-case is-${deltaOfTone(row.delta || "没变")}${
                      open ? " is-open" : ""
                    }`}
                  >
                    <button
                      type="button"
                      className="dev-case__head"
                      aria-expanded={open}
                      aria-controls={open ? panelId : undefined}
                      onClick={() =>
                        setOpenCases((prev) => ({
                          ...prev,
                          [row.caseId]: !prev[row.caseId],
                        }))
                      }
                    >
                      <span className="dev-case__no">
                        #{String(row.no).padStart(2, "0")}
                      </span>
                      <b className="dev-case__title">{row.name}</b>
                      {row.isStandard ? (
                        <em className="dev-case__flag">标准</em>
                      ) : null}
                      {row.isRegression ? (
                        <em className="dev-case__flag">回归</em>
                      ) : null}
                      {row.isAdversarial ? (
                        <em className="dev-case__flag">对抗</em>
                      ) : null}
                      <span className="dev-case__spacer" />
                      {/* 收起后只剩这一行，结论就挂在这儿 */}
                      {open ? null : dual ? (
                        <span className="dev-case__pair">
                          {[
                            { tag: "A", item: row.a },
                            { tag: "B", item: row.b },
                          ].map(({ tag, item }) => {
                            const text = verdictOf(item);
                            return (
                              <em
                                key={tag}
                                className={`dev-case__status is-${verdictTone(
                                  text,
                                )}`}
                              >
                                <b>{tag}</b> {text}
                              </em>
                            );
                          })}
                        </span>
                      ) : (
                        <span className="dev-case__pair">
                          <em
                            className={`dev-case__status is-${verdictTone(
                              verdictOf(row.a),
                            )}`}
                          >
                            <b>本次</b> {verdictOf(row.a)}
                          </em>
                        </span>
                      )}
                      {dual && row.delta ? (
                        <span
                          className={`dev-case__delta is-${deltaOfTone(row.delta)}`}
                        >
                          {row.delta}
                        </span>
                      ) : null}
                      <span className="dev-case__chev" aria-hidden="true" />
                    </button>

                    {open ? (
                      <div className="dev-case__body" id={panelId}>
                        <section className="dev-case__context">
                          <div className="dev-case__label">
                            顾客上下文
                            <em>
                              {history.length
                                ? `${history.length} 句历史 · 加本轮`
                                : "单轮"}
                            </em>
                          </div>
                          <div className="chat dev-chat">
                            {history.map((turn, index) => {
                              const byAgent =
                                turn.role !== "customer" && turn.role !== "user";
                              return (
                                <div
                                  key={`${turn.role}-${index}`}
                                  className={`msg ${
                                    byAgent ? "msg--ai" : "msg--guest"
                                  }`}
                                >
                                  {turn.text}
                                  <span className="msg__meta">
                                    {byAgent ? "客服" : "顾客"}
                                  </span>
                                </div>
                              );
                            })}
                            {row.input ? (
                              <div className="msg msg--guest dev-msg--now">
                                {row.input}
                                <span className="msg__meta">顾客 · 本轮输入</span>
                              </div>
                            ) : null}
                          </div>
                        </section>

                        <div
                          className={`dev-case__grid${dual ? "" : " is-single"}`}
                        >
                          {(dual
                            ? [
                                {
                                  tag: "A",
                                  side: "A · 线上批次",
                                  item: row.a,
                                },
                                {
                                  tag: "B",
                                  side: "B · 草稿批次",
                                  item: row.b,
                                },
                              ]
                            : [{ tag: "single", side: "本次运行", item: row.a }]
                          ).map(({ tag, side, item }) => {
                            const verdict = verdictOf(item);
                            const reasons = reasonsOf(item);
                            return (
                              <section key={tag} className="dev-case__side">
                                <div className="dev-case__sidetag">{side}</div>

                                <div className="dev-case__block">
                                  <div className="dev-case__label">本轮输出</div>
                                  <p
                                    className={`dev-case__reply${
                                      item?.reply ? "" : " is-empty"
                                    }`}
                                  >
                                    {item?.reply ||
                                      (item?.status === "failed"
                                        ? "（运行失败）"
                                        : "（没有回复）")}
                                  </p>
                                </div>

                                <div className="dev-case__block dev-case__block--conclusion">
                                  <div className="dev-case__label">运行结论</div>
                                  <div className="dev-case__verdictrow">
                                    <em
                                      className={`dev-verdict is-${verdictTone(
                                        verdict,
                                      )}`}
                                      title={`本轮结论：${verdict}`}
                                    >
                                      {verdict}
                                    </em>
                                    <span className="dev-case__verdictmeta">
                                      {item?.rounds ?? 1} 轮 · 最新一轮
                                    </span>
                                  </div>
                                  {reasons.length ? (
                                    <ul className="dev-case__reasons">
                                      {reasons.map((reason) => (
                                        <li key={reason.key}>
                                          <b>{evaluatorName(reason.key)}</b>
                                          <span>{reason.reason}</span>
                                        </li>
                                      ))}
                                    </ul>
                                  ) : (
                                    <p className="dev-case__none">
                                      {verdict === "通过"
                                        ? "各评估器均通过，没有阻塞理由。"
                                        : "这轮没有留下判定理由。"}
                                    </p>
                                  )}
                                </div>

                                <div className="dev-case__block">
                                  <button
                                    type="button"
                                    className="dev-case__sectionhead dev-case__sectionhead--plain"
                                    aria-expanded={evalsOpen}
                                    onClick={() =>
                                      setOpenEvals((prev) => ({
                                        ...prev,
                                        [row.caseId]: !prev[row.caseId],
                                      }))
                                    }
                                  >
                                    <span className="dev-case__label">
                                      评估结果
                                    </span>
                                    <em>
                                      {rowKeys.length
                                        ? `${rowKeys.length} 项`
                                        : "暂无"}
                                    </em>
                                    <span
                                      className={`dev-case__chev dev-case__chev--mini${
                                        evalsOpen ? " is-open" : ""
                                      }`}
                                      aria-hidden="true"
                                    />
                                  </button>
                                  {evalsOpen && rowKeys.length ? (
                                    <ul className="dev-case__scores">
                                      {rowKeys.map((key) => {
                                        const hit = item?.key_verdicts?.[key];
                                        const detail = item?.key_details?.[key];
                                        const checks = detail?.checks ?? [];
                                        const passed = checks.filter(
                                          (check) => check.result === "pass",
                                        ).length;
                                        const failed = checks.filter(
                                          (check) => check.result === "fail",
                                        ).length;
                                        const value = hit?.value ?? "—";
                                        return (
                                          <li
                                            key={key}
                                            className="dev-case__score"
                                          >
                                            <div className="dev-case__scorerow">
                                              <span
                                                className="dev-case__scorename"
                                                title={evaluatorName(key)}
                                              >
                                                {evaluatorName(key)}
                                              </span>
                                              <ScoreChip
                                                name={evaluatorName(key)}
                                                label={value}
                                                tone={scoreTone(value)}
                                                reason={reasonOf(detail)}
                                                total={checks.length}
                                                passed={passed}
                                                failed={failed}
                                              />
                                            </div>
                                            {detail?.skipped ? (
                                              <p className="dev-case__none">
                                                用例没配，本轮跳过
                                              </p>
                                            ) : checks.length ? (
                                              <ul className="dev-case__crits">
                                                {checks.map((check, index) => (
                                                  <li
                                                    key={`${check.criterion}-${index}`}
                                                    className={`is-${check.result}${check.level === "assert" ? "" : " is-metric"}`}
                                                  >
                                                    <i>
                                                      {check.level === "assert"
                                                        ? CHECK_MARK[check.result] ?? "·"
                                                        : check.result === "pass"
                                                          ? "✓"
                                                          : "·"}
                                                    </i>
                                                    {check.criterion}
                                                  </li>
                                                ))}
                                              </ul>
                                            ) : null}
                                          </li>
                                        );
                                      })}
                                    </ul>
                                  ) : null}
                                  {evalsOpen && !rowKeys.length ? (
                                    <p className="dev-case__none">
                                      这轮没有评估结果。
                                    </p>
                                  ) : null}
                                </div>

                                {item ? (
                                  <div className="dev-review">
                                    <span className="dev-review__label">
                                      人工复核
                                      <em
                                        className={
                                          item.review?.status === "pass"
                                            ? "is-ok"
                                            : item.review?.status === "fail"
                                              ? "is-bad"
                                              : ""
                                        }
                                      >
                                        {item.review?.status === "pass"
                                          ? "通过"
                                          : item.review?.status === "fail"
                                            ? "不通过"
                                            : "未复核"}
                                        {item.review?.reviewer
                                          ? ` · ${item.review.reviewer}`
                                          : ""}
                                      </em>
                                    </span>
                                    <input
                                      className="dev-review__note"
                                      placeholder="原因（判不通过必填）"
                                      value={
                                        reviewDraft[item.run_id] ??
                                        item.review?.note ??
                                        ""
                                      }
                                      onChange={(event) =>
                                        setReviewDraft((prev) => ({
                                          ...prev,
                                          [item.run_id]: event.target.value,
                                        }))
                                      }
                                    />
                                    <button
                                      type="button"
                                      className={`dev-review__btn${
                                        item.review?.status === "pass"
                                          ? " is-on-ok"
                                          : ""
                                      }`}
                                      disabled={reviewing === item.run_id}
                                      onClick={() =>
                                        void submitReview(
                                          item.run_id,
                                          item.review?.note ?? "",
                                          "pass",
                                        )
                                      }
                                    >
                                      通过
                                    </button>
                                    <button
                                      type="button"
                                      className={`dev-review__btn${
                                        item.review?.status === "fail"
                                          ? " is-on-bad"
                                          : ""
                                      }`}
                                      disabled={reviewing === item.run_id}
                                      onClick={() =>
                                        void submitReview(
                                          item.run_id,
                                          item.review?.note ?? "",
                                          "fail",
                                        )
                                      }
                                    >
                                      不通过
                                    </button>
                                    {item.review?.status ? (
                                      <button
                                        type="button"
                                        className="dev-review__btn"
                                        disabled={reviewing === item.run_id}
                                        onClick={() =>
                                          void submitReview(item.run_id, "", "")
                                        }
                                      >
                                        撤销
                                      </button>
                                    ) : null}
                                  </div>
                                ) : null}
                              </section>
                            );
                          })}
                        </div>

                        {!dual && runDetail ? (
                          <details className="dev-case__run">
                            <summary>
                              运行明细
                              <em>轮次 · 节点耗时 · 提示词版本</em>
                            </summary>
                            <div className="dev-case__runbody">{runDetail}</div>
                          </details>
                        ) : null}
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>

            {reviewError ? <p className="dev-error">{reviewError}</p> : null}
          </div>

          <p className="dev-ab-actions__note">
            {dual ? "已写入运行记录 · 备注「Prompt A/B 测试」" : "已写入运行记录"}
          </p>
        </div>
    </Drawer>
  );
}
