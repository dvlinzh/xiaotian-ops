import type { EvalExperiment, EvalExperimentKeyStats, EvalPassBucket } from "../types";

/** 一组用例的通过率写法：通过 / 计分；没有可计分轮次时显示 —。 */
export const passBucketText = (bucket?: EvalPassBucket): string => {
  const scored = bucket?.scored ?? bucket?.total ?? 0;
  return scored ? `${bucket?.passed ?? 0}/${scored}` : "—";
};

/** A/B 与历史报告共用的「整体通过率」一行；跳过不进分母，也不在这里显示数量。 */
export const passStatsLine = (stats?: EvalExperiment["pass_stats"]): string => {
  if (!stats) return "—";
  const parts = [`整体 ${passBucketText(stats.overall)}`];
  if (stats.standard.total) parts.push(`标准 ${passBucketText(stats.standard)}`);
  if (stats.regression.total) parts.push(`回归 ${passBucketText(stats.regression)}`);
  const extras: string[] = [];
  if (stats.overall.unsure) extras.push(`不确定 ${stats.overall.unsure}`);
  if (stats.overall.error) extras.push(`错误 ${stats.overall.error}`);
  return parts.join(" · ") + (extras.length ? ` · ${extras.join(" · ")}` : "");
};

/** 单个评估器的通过率数值；没有计分轮次时返回 null。 */
export const keyStatRate = (stat?: EvalExperimentKeyStats): number | null =>
  stat && stat.scored ? stat.通过 / stat.scored : null;

/**
 * 整体通过率只在成绩完整时展示。
 * 有「错误」题说明模型调用失败、没真正跑完，不能再拿剩余几题算出 100% 当整体成绩。
 */
export const completePassRate = (
  stats?: EvalExperiment["pass_stats"],
): number | null => {
  const overall = stats?.overall;
  if (!overall || !overall.scored || (overall.error ?? 0) > 0) return null;
  return overall.rate;
};

/** 单个评估器的通过率写法：通过 / 计分；没有计分轮次时显示 —。 */
export const keyStatRateText = (stat?: EvalExperimentKeyStats): string =>
  stat && stat.scored ? `${stat.通过}/${stat.scored}` : "—";

/** 单个评估器的明细文案：通过/计分、未参与，或 0 计分 + 不确定/错误数。 */
export const keyStatText = (stat?: EvalExperimentKeyStats): string => {
  if (!stat) return "未参与";
  if (stat.scored) return `${stat.通过}/${stat.scored} 题`;
  const extras: string[] = [];
  if (stat.不确定) extras.push(`不确定 ${stat.不确定}`);
  if (stat.错误) extras.push(`错误 ${stat.错误}`);
  return extras.length ? `0 计分 · ${extras.join(" · ")}` : "未参与";
};
