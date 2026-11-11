// 评测体系 · Example 卡片：一张卡 = 输入 + 期望 + 元信息。
//
// 展开后两列排：左边是输入与说明，右边是期望与判据，底部是 Run 与版本。
// 每条期望带两个标签：级别 level（影不影响判定）、关键项 critical（是否否决项）。
// 点条目就地改；「加一条」先在本页起草，保存时才落库，不会给库里留下空条目。
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api } from "../../api";
import type {
  EvalCapability,
  EvalCriterion,
  EvalEvaluatorSnapshot,
  EvalExample,
  EvalExampleVersion,
  EvalFeedback,
  EvalLatestRun,
  EvalRun,
  EvalRunCompareResponse,
  EvalRunConfig,
  EvalRunRepetition,
  EvalRunRequest,
  EvalRunTraceResponse,
  EvalSplit,
} from "../../types";
import "./evalset.css";

/** 级别的取值 → 中文名与一句话解释 */
export const LEVEL_LABELS: Record<string, { zh: string; hint: string }> = {
  assert: { zh: "判定项", hint: "影响通过 / 不通过" },
  metric: { zh: "记录项", hint: "只记录，不影响判定" },
};

/** 三组期望：组名 → 中文标题与说明 */
const GROUPS = [
  { key: "should_do", title: "应做" },
  { key: "reply_points", title: "应回复" },
  { key: "boundaries", title: "硬边界" },
] as const;

type GroupKey = (typeof GROUPS)[number]["key"];

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

/** 历史对话拍平成纯文本：每行一轮，「顾客：」「客服：」开头。 */
const toHistoryText = (turns: { role: string; text: string }[]) =>
  turns.map((turn) => `${turn.role === "customer" ? "顾客" : "客服"}：${turn.text}`).join("\n");

/** 纯文本还原成对话轮次；没有前缀的行按顾客说。 */
const parseHistoryText = (value: string): { role: string; text: string }[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(顾客|客服)\s*[：:]\s*(.*)$/);
      if (!match) return { role: "customer", text: line };
      return { role: match[1] === "客服" ? "agent" : "customer", text: match[2].trim() };
    });

/* ---------- 版本对比：把快照拍平成可比较的行 ---------- */

type DiffRow = { label: string; before: string; after: string };

const criterionText = (value: unknown): string =>
  Array.isArray(value)
    ? value
        .map((item) =>
          item && typeof item === "object"
            ? String((item as { text?: string }).text ?? "")
            : String(item ?? ""),
        )
        .filter(Boolean)
        .join("；")
    : "";

const plainText = (value: unknown): string =>
  Array.isArray(value) ? value.map((item) => String(item)).join("、") : String(value ?? "");

/** 由快照与当前内容算出差异：只列出真正变了的字段。 */
function diffSnapshot(snapshot: Record<string, unknown>, current: EvalExample): DiffRow[] {
  const expected = (snapshot.expected_output ?? {}) as Record<string, unknown>;
  const input = (snapshot.input_payload ?? {}) as Record<string, unknown>;
  const rows: Array<{ label: string; before: string; after: string }> = [
    { label: "名称", before: plainText(snapshot.name), after: current.name },
    { label: "目标", before: plainText(snapshot.goal), after: current.goal },
    {
      label: "上下文历史",
      before: criterionText(
        Array.isArray(input.history)
          ? (input.history as Array<{ text?: string }>).map((turn) => turn?.text ?? "")
          : [],
      ),
      after: current.input.history.map((turn) => turn.text).join("；"),
    },
    { label: "本轮输入", before: plainText(input.message), after: current.input.message },
    {
      label: "应做",
      before: criterionText(expected.should_do),
      after: criterionText(current.expected_output.should_do),
    },
    {
      label: "应回复",
      before: criterionText(expected.reply_points),
      after: criterionText(current.expected_output.reply_points),
    },
    {
      label: "硬边界",
      before: criterionText(expected.boundaries),
      after: criterionText(current.expected_output.boundaries),
    },
    {
      label: "期望使用能力",
      before: plainText(expected.must_use),
      after: plainText(current.expected_output.must_use),
    },
    {
      label: "期望不使用能力",
      before: plainText(expected.must_not_use),
      after: plainText(current.expected_output.must_not_use),
    },
    { label: "风险处理", before: plainText(expected.risk_expect), after: current.expected_output.risk_expect },
    { label: "参考答案", before: plainText(expected.reference), after: current.expected_output.reference },
    { label: "标签", before: plainText(snapshot.tags), after: plainText(current.tags) },
  ];
  return rows.filter((row) => row.before !== row.after);
}

/* ---------- 单次测试：四态、进度与明细的展示 ---------- */

const FEEDBACK_TONE: Record<string, "ok" | "bad" | "warn" | "muted"> = {
  通过: "ok",
  不通过: "bad",
  不确定: "warn",
  错误: "bad",
};

const CHECK_TONE: Record<string, "ok" | "bad" | "warn"> = {
  pass: "ok",
  fail: "bad",
  unsure: "warn",
};

const CHECK_LABEL: Record<string, string> = {
  pass: "通过",
  fail: "不通过",
  unsure: "不确定",
};

const STAGE_LABEL: Record<string, string> = {
  agent: "跑 agent",
  rules: "规则判定",
  judges: "模型判定",
  aggregate: "汇总",
  done: "完成",
};

const RUN_STATUS_LABEL: Record<string, string> = {
  running: "运行中",
  done: "完成",
  failed: "失败",
};

const NODE_LABELS: Record<string, string> = {
  safety: "安全",
  route: "分流",
  think: "思考",
  respond: "回复",
  output: "输出",
};

/** 评估器集合从哪来：请求显式指定 / Split 挂载 / 内置默认 */
const EVALUATOR_SOURCE_LABEL: Record<string, string> = {
  explicit: "手动指定",
  split: "Split 挂载",
  default: "内置默认",
};

const fmtMs = (ms: number) =>
  ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${Math.round(ms)} ms`;

const fmtRate = (rate: number | null) =>
  rate == null ? "—" : `${(rate * 100).toFixed((rate * 100) % 1 === 0 ? 0 : 1)}%`;

/** 证据/参数是任意 JSON，拍平成一行可读文本 */
const fmtEvidence = (evidence: unknown): string => {
  if (evidence == null) return "";
  if (typeof evidence === "string") return evidence;
  if (typeof evidence === "number" || typeof evidence === "boolean") return String(evidence);
  if (Array.isArray(evidence)) {
    return evidence.map((item) => fmtEvidence(item)).filter(Boolean).join("；");
  }
  if (typeof evidence === "object") {
    return Object.entries(evidence as Record<string, unknown>)
      .map(([key, value]) => `${key}：${fmtEvidence(value)}`)
      .filter((line) => !line.endsWith("："))
      .join("；");
  }
  return String(evidence);
};

/** 该轮当前的判分批次：最新一批默认展示，重判会新增批次 */
const batchInfoOf = (rep: EvalRunRepetition) => {
  const batches = Array.from(new Set((rep.feedbacks ?? []).map((item) => item.batch))).sort(
    (a, b) => a - b,
  );
  const latest = Math.max(rep.latest_batch || 0, batches.length ? batches[batches.length - 1] : 0) || 1;
  return { batches, latest };
};

/** 配置层草稿：空串 = 该次运行回退到当前生效值 */
type CfgDraft = {
  promptVersions: Record<string, string>;
  model: string;
  temperature: string;
  repetitions: number;
  evaluatorIds: string[];
};

const draftFromConfig = (config: EvalRunConfig): CfgDraft => ({
  promptVersions: { ...(config.prompt_versions ?? {}) },
  model: config.model ?? "",
  temperature: config.temperature == null ? "" : String(config.temperature),
  repetitions: Math.min(10, Math.max(1, config.repetitions || 1)),
  evaluatorIds: [...(config.evaluator_ids ?? [])],
});

/** 空值不传：后端按请求契约回退到当前生效配置，不会因为空值报错 */
const buildRunPayload = (caseId: string, cfg: CfgDraft, baselineRunId: number | null): EvalRunRequest => {
  const payload: EvalRunRequest = { case_id: caseId };
  payload.repetitions = Math.min(10, Math.max(1, Math.round(cfg.repetitions || 1)));
  const evaluatorIds = cfg.evaluatorIds.filter(Boolean);
  if (evaluatorIds.length > 0) payload.evaluator_ids = evaluatorIds;
  const promptVersions = Object.fromEntries(
    Object.entries(cfg.promptVersions)
      .map(([node, version]) => [node, version.trim()])
      .filter(([, version]) => Boolean(version)),
  );
  if (Object.keys(promptVersions).length > 0) payload.prompt_versions = promptVersions;
  const model = cfg.model.trim();
  if (model) payload.model = model;
  const temperature = cfg.temperature.trim();
  if (temperature !== "" && Number.isFinite(Number(temperature))) payload.temperature = Number(temperature);
  if (baselineRunId) payload.baseline_run_id = baselineRunId;
  return payload;
};

/** 后端对「哪次是基线」的落点有两种可能：标基线的那条自带值，或后续运行记录基线 run_id。都认。 */
const baselineFromRuns = (rows: EvalRun[]): number | null => {
  const selfMarked = rows.find((run) => run.baseline_of != null && run.baseline_of === run.id);
  if (selfMarked) return selfMarked.id;
  const referenced = rows.find((run) => run.baseline_of != null) ?? rows.find((run) => run.compared_to_run_id != null);
  return referenced?.baseline_of ?? referenced?.compared_to_run_id ?? null;
};

const runSummaryText = (run: EvalRun): string => {
  if (run.status === "running") {
    return `第 ${Math.min((run.done_rounds || 0) + 1, run.repetitions || 1)}/${run.repetitions || 1} 轮 · ${STAGE_LABEL[run.stage] ?? run.stage}`;
  }
  if (run.status === "failed") return run.error || "运行失败";
  const summary = run.summary;
  if (!summary) return `${run.repetitions} 轮`;
  return `通过 ${summary.passed}/${run.repetitions} · 通过率 ${fmtRate(summary.pass_rate)} · 红线 ${summary.critical_hits}`;
};

/** 四态标签：通过 / 不通过 / 不确定 / 错误 */
function StateChip({ value }: { value: string }) {
  if (!value) return <span className="evc-muted">—</span>;
  return (
    <span className={`adm-state adm-state--${FEEDBACK_TONE[value] ?? "muted"}`}>
      <i className="adm-state__dot" />
      {value}
    </span>
  );
}

/** 进度：第 k/N 轮 · 当前阶段（模型判定阶段带已判评估器数） */
function RunProgress({ run }: { run: EvalRun }) {
  const total = Math.max(run.repetitions || 1, 1);
  const progress = run.progress;
  const current = Math.min(progress?.round || (run.done_rounds || 0) + 1, total);
  const stage = progress?.phase || run.stage;
  const percent = Math.round(((run.done_rounds || 0) / total) * 100);
  return (
    <div className="evc-progress">
      <div className="evc-progress__row">
        <span className="evc-progress__round">第 {current}/{total} 轮</span>
        <span className="evc-progress__stage">{STAGE_LABEL[stage] ?? stage}</span>
        {stage === "judges" && progress ? (
          <span className="evc-progress__more">
            （已判 {progress.evaluators_done}/{progress.evaluators_total} 个）
          </span>
        ) : null}
        <span className="evc-spacer" />
        <span className="evc-muted">{fmtTime(run.ran_at)}</span>
      </div>
      <div className="evc-progress__bar">
        <i style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

/** 多轮汇总：只给测试层指标，不给单一整体判定、不给分数 */
function SummaryBlock({ run }: { run: EvalRun }) {
  const summary = run.summary;
  if (!summary) return null;
  const cells: { key: string; label: string; value: string; bad?: boolean; sub?: boolean }[] = [
    { key: "passed", label: "通过轮次", value: `${summary.passed}/${run.repetitions}` },
    { key: "rate", label: "通过率", value: fmtRate(summary.pass_rate) },
    { key: "atk", label: "pass@k", value: fmtRate(summary.pass_at_k) },
    { key: "powk", label: "pass^k", value: fmtRate(summary.pass_pow_k) },
    { key: "stability", label: "稳定性", value: summary.stability ?? "—" },
    { key: "critical", label: "红线次数", value: String(summary.critical_hits), bad: summary.critical_hits > 0 },
    { key: "unsure", label: "不确定", value: String(summary.unsure), sub: true },
    { key: "errors", label: "错误", value: String(summary.errors), bad: summary.errors > 0, sub: true },
  ];
  return (
    <div className="evc-summary">
      {cells.map((cell) => (
        <div className={`evc-summary__cell${cell.sub ? " is-sub" : ""}`} key={cell.key}>
          <span className="evc-summary__k">{cell.label}</span>
          <b className={`evc-summary__v${cell.bad ? " is-bad" : ""}`}>{cell.value}</b>
        </div>
      ))}
    </div>
  );
}

/** 一个评估器一条反馈：结论 + 理由 + 逐条判据（规则带证据） */
function FeedbackCard({
  feedback,
  evaluator,
}: {
  feedback: EvalFeedback;
  evaluator?: EvalEvaluatorSnapshot;
}) {
  const isRule = evaluator?.type === "code";
  return (
    <article className="evc-fb">
      <div className="evc-fb__head">
        <span className="evc-fb__name">{evaluator?.name ?? feedback.feedback_key}</span>
        <span className="evc-fb__type">{isRule ? "规则" : evaluator ? "模型" : "评估器"}</span>
        <StateChip value={feedback.value} />
        {feedback.critical_hit ? <span className="evc-flag">红线</span> : null}
        {feedback.rescore_of != null ? <span className="evc-chip">重判</span> : null}
        <span className="evc-spacer" />
        <span className="evc-muted">
          {feedback.dimension || feedback.feedback_key} · 批次 {feedback.batch}
        </span>
      </div>
      {feedback.comment ? <p className="evc-fb__comment">{feedback.comment}</p> : null}
      {feedback.checks.length > 0 ? (
        <ul className="evc-checks">
          {feedback.checks.map((check, index) => (
            <li className="evc-check" key={`${check.criterion}-${index}`}>
              <div className="evc-check__row">
                <span className="evc-check__result" data-tone={CHECK_TONE[check.result] ?? "warn"}>
                  {CHECK_LABEL[check.result] ?? check.result}
                </span>
                <span className="evc-check__text">{check.criterion}</span>
                <span className="evc-check__tags">
                  <span className="evc-tag">{check.level === "assert" ? "判定" : "记录"}</span>
                  {check.critical ? <span className="evc-tag evc-tag--critical">关键</span> : null}
                  {check.class ? <code className="evc-code">{check.class}</code> : null}
                </span>
              </div>
              {check.note ? <span className="evc-check__note">{check.note}</span> : null}
              {check.evidence != null ? (
                <span className="evc-check__evidence">证据：{fmtEvidence(check.evidence)}</span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}

/** 该轮完整 trace：节点 / 工具 / 模型调用 / token / 事件 */
function TracePanel({
  trace,
  toolEvents,
}: {
  trace: { loading: boolean; error: string; data: EvalRunTraceResponse | null };
  toolEvents: { tool: string; args: Record<string, unknown> }[];
}) {
  if (trace.loading) return <p className="evc-muted">读取 trace…</p>;
  if (trace.error) return <p className="evc-error">{trace.error}</p>;
  const data = trace.data;
  if (!data) return null;
  return (
    <div className="evc-trace">
      <div className="evc-trace__row">
        <span className="evc-trace__type">会话</span>
        <span className="evc-mono">{data.session_id || "—"}</span>
      </div>
      <div className="evc-trace__grid">
        <div>
          <p className="evc-trace__label">节点</p>
          <ul className="evc-trace__list">
            {data.nodes.length > 0 ? (
              data.nodes.map((node, index) => (
                <li className="evc-trace__row" key={`${node.name}-${index}`}>
                  <span className="evc-trace__type">{node.name}</span>
                  <span>{fmtMs(node.ms ?? 0)}</span>
                </li>
              ))
            ) : (
              <li className="evc-muted">—</li>
            )}
          </ul>
        </div>
        <div>
          <p className="evc-trace__label">工具</p>
          <ul className="evc-trace__list">
            {toolEvents.length > 0 ? (
              toolEvents.map((event, index) => (
                <li className="evc-trace__row" key={`${event.tool}-${index}`}>
                  <span className="evc-trace__type">{event.tool}</span>
                  <span>{fmtEvidence(event.args) || "无参数"}</span>
                </li>
              ))
            ) : (
              <li className="evc-muted">—</li>
            )}
          </ul>
        </div>
        <div>
          <p className="evc-trace__label">模型调用</p>
          <ul className="evc-trace__list">
            {data.model_calls.length > 0 ? (
              data.model_calls.map((call, index) => (
                <li className="evc-trace__row" key={`${call.node_id}-${index}`}>
                  <span className="evc-trace__type">{call.node_id}</span>
                  <span>{fmtMs(call.ms ?? 0)}</span>
                </li>
              ))
            ) : (
              <li className="evc-muted">—</li>
            )}
          </ul>
        </div>
        <div>
          <p className="evc-trace__label">token</p>
          <ul className="evc-trace__list">
            {data.usages.length > 0 ? (
              data.usages.map((usage, index) => (
                <li className="evc-trace__row" key={`${usage.node_id ?? "usage"}-${index}`}>
                  <span className="evc-trace__type">{usage.node_id || "—"}</span>
                  <span>
                    {usage.prompt_tokens ?? 0} → {usage.completion_tokens ?? 0}
                  </span>
                </li>
              ))
            ) : (
              <li className="evc-muted">—</li>
            )}
          </ul>
        </div>
        <div>
          <p className="evc-trace__label">事件</p>
          <ul className="evc-trace__list">
            {data.events.length > 0 ? (
              data.events.map((event, index) => (
                <li className="evc-trace__row" key={`${event.type}-${index}`}>
                  <span className="evc-trace__type">{event.type}</span>
                  <span>{event.summary ?? "—"}</span>
                  <span className="evc-trace__at">{fmtTime(event.created_at)}</span>
                </li>
              ))
            ) : (
              <li className="evc-muted">—</li>
            )}
          </ul>
        </div>
      </div>
    </div>
  );
}

/** 与基线的 diff：逐轮结论、回复文本、耗时、逐条判据 */
function CompareBlock({ data }: { data: EvalRunCompareResponse }) {
  return (
    <div className="evc-compare">
      <div className="evc-compare__head">
        <span className="evc-sec__label">与基线 #{data.base_run_id} 对比</span>
        <span className="evc-muted">
          token 基线 {data.tokens.base.prompt + data.tokens.base.completion} · 本次{" "}
          {data.tokens.target.prompt + data.tokens.target.completion}
        </span>
      </div>
      {data.rounds.map((round) => {
        const changed = round.checks.filter((check) => check.base_result !== check.target_result);
        return (
          <section className="evc-compare__round" key={round.repetition}>
            <div className="evc-compare__head">
              <span className="evc-sec__label">第 {round.repetition} 轮</span>
              <span className="evc-muted">
                {round.base_verdict || "—"} → {round.target_verdict || "—"}
              </span>
              {round.target_critical_hit ? <span className="evc-flag">红线</span> : null}
              <span className="evc-spacer" />
              <span className="evc-muted">
                {fmtMs(round.base_elapsed_ms ?? 0)} → {fmtMs(round.target_elapsed_ms ?? 0)}
              </span>
            </div>
            <div className="evc-compare__replies">
              <div className="evc-compare__reply evc-compare__reply--base">{round.base_reply || "（空）"}</div>
              <div className="evc-compare__reply evc-compare__reply--target">
                {round.target_reply || "（空）"}
              </div>
            </div>
            {changed.length > 0 ? (
              <div className="evc-compare__diffs">
                {changed.map((check, index) => (
                  <div className="evc-compare__diff" key={`${check.feedback_key}-${index}`}>
                    <span className="evc-compare__criterion">{check.criterion}</span>
                    <span>{check.base_result ?? "—"}</span>
                    <span>{check.target_result ?? "—"}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="evc-muted">判据结果无变化。</p>
            )}
          </section>
        );
      })}
    </div>
  );
}

/** 基础数据：耗时、token、工具调用、模型/温度、提示词版本、裁判模型 */
function BaseData({
  run,
  rep,
}: {
  run: EvalRun;
  rep: EvalRunRepetition;
}) {
  const snapshot = run.config_snapshot;
  const judgeModels = Array.from(
    new Set(
      run.evaluators
        .map((item) => (typeof item.judge_model === "string" ? item.judge_model : ""))
        .filter(Boolean),
    ),
  );
  const promptVersions = Object.entries(snapshot?.prompt_versions ?? {}).map(
    ([node, version]) => `${NODE_LABELS[node] ?? node} ${version}`,
  );
  return (
    <div className="evc-basedata">
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">总耗时</span>
        <span className="evc-basedata__v">{fmtMs((rep.agent_ms || 0) + (rep.judge_ms || 0))}</span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">判分耗时（规则 + 模型）</span>
        <span className="evc-basedata__v">{fmtMs(rep.judge_ms || 0)}</span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">节点耗时</span>
        <span className="evc-basedata__v">
          {rep.nodes.length > 0
            ? rep.nodes.map((node) => `${node.name} ${fmtMs(node.ms ?? 0)}`).join(" · ")
            : "—"}
        </span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">token</span>
        <span className="evc-basedata__v">
          输入 {rep.prompt_tokens} · 输出 {rep.completion_tokens}
        </span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">逐次 token</span>
        <span className="evc-basedata__v">
          {rep.model_calls.length > 0
            ? rep.model_calls
                .map(
                  (call) =>
                    `${call.node_id} ${call.prompt_tokens ?? 0}→${call.completion_tokens ?? 0}`,
                )
                .join("；")
            : "—"}
        </span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">模型与温度</span>
        <span className="evc-basedata__v">
          {snapshot?.model || "未配置"} · 温度 {snapshot?.temperature ?? "节点默认"}
        </span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">提示词版本</span>
        <span className="evc-basedata__v">
          {promptVersions.length > 0 ? promptVersions.join(" · ") : "—"}
        </span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">裁判模型</span>
        <span className="evc-basedata__v">{judgeModels.length > 0 ? judgeModels.join(" · ") : "—"}</span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">评估器来源</span>
        <span className="evc-basedata__v">
          {EVALUATOR_SOURCE_LABEL[snapshot?.evaluator_source ?? ""] ?? "—"}
        </span>
      </div>
      <div className="evc-basedata__item evc-basedata__item--wide">
        <span className="evc-basedata__k">工具调用</span>
        {rep.tool_events.length > 0 ? (
          <div className="evc-toollist">
            {rep.tool_events.map((event, index) => (
              <div className="evc-tool" key={`${event.tool}-${index}`}>
                <span className="evc-tool__no">{index + 1}</span>
                <span className="evc-tool__name">{event.tool}</span>
                <span className="evc-tool__args">{fmtEvidence(event.args) || "无参数"}</span>
              </div>
            ))}
          </div>
        ) : (
          <span className="evc-basedata__v">无</span>
        )}
      </div>
    </div>
  );
}

type Props = {
  example: EvalExample;
  /** 可勾选的能力清单（技能 + 工具） */
  capabilities: EvalCapability[];
  /** 可归属的全部分组，编辑归属时用 */
  splits: EvalSplit[];
  latestRun?: EvalLatestRun;
  onChanged: (example: EvalExample) => void;
  /** 整条用例被删掉后通知父组件（不传就不管） */
  onDeleted?: (id: string) => void;
  /** 卡片头部右侧的额外操作（如分组页的「移出本组」） */
  extraActions?: ReactNode;
  /** 紧凑模式：列表里的一条摘要 */
  compact?: boolean;
};

/** 可编辑的区块：元信息 / 风险处理 / 参考答案（输入区改成手机预览里逐轮点开改） */
type SectionKey = "meta" | "risk" | "reference";

type SectionDraft = {
  goal: string;
  tags: string;
  splitIds: string[];
  risk: string;
  reference: string;
};

export default function ExampleCard({
  example,
  capabilities,
  splits,
  latestRun,
  onChanged,
  onDeleted,
  extraActions,
  compact = false,
}: Props) {
  const [expanded, setExpanded] = useState(!compact);
  const [editing, setEditing] = useState<{ group: GroupKey; index: number } | null>(null);
  const [draft, setDraft] = useState<EvalCriterion | null>(null);
  /** 正在起草的新条目：只在本页存在，保存时才落库。 */
  const [adding, setAdding] = useState<GroupKey | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [versions, setVersions] = useState<EvalExampleVersion[] | null>(null);
  const [showVersions, setShowVersions] = useState(false);
  const [runs, setRuns] = useState<{
    loading: boolean;
    error: string;
    rows: EvalRun[];
  } | null>(null);
  /** 单次测试配置层 */
  const [testOpen, setTestOpen] = useState(false);
  const [runConfig, setRunConfig] = useState<EvalRunConfig | null>(null);
  const [cfg, setCfg] = useState<CfgDraft | null>(null);
  const [cfgLoading, setCfgLoading] = useState(false);
  const [cfgError, setCfgError] = useState("");
  const [promptOptions, setPromptOptions] = useState<Record<string, string[]>>({});
  const [submitting, setSubmitting] = useState(false);
  /** 正在看的运行（点历史或刚跑完） */
  const [detail, setDetail] = useState<{ run: EvalRun; reps: EvalRunRepetition[] | null } | null>(null);
  const detailIdRef = useRef<number | null>(null);
  const baselineRef = useRef<number | null>(null);
  /** 正在轮询的运行 */
  const [polling, setPolling] = useState<{ id: number; repetitions: number } | null>(null);
  const [baselineId, setBaselineId] = useState<number | null>(null);
  const [baselineBusy, setBaselineBusy] = useState(false);
  const [repNo, setRepNo] = useState(1);
  const [batch, setBatch] = useState<number | null>(null);
  const [traceOpen, setTraceOpen] = useState(false);
  const [trace, setTrace] = useState<{
    loading: boolean;
    error: string;
    data: EvalRunTraceResponse | null;
  }>({ loading: false, error: "", data: null });
  const [rescoreOpen, setRescoreOpen] = useState(false);
  const [rescoreIds, setRescoreIds] = useState<string[]>([]);
  const [rescoring, setRescoring] = useState(false);
  const [compare, setCompare] = useState<{
    loading: boolean;
    error: string;
    data: EvalRunCompareResponse | null;
  }>({ loading: false, error: "", data: null });
  const [runError, setRunError] = useState("");
  /** 正在编辑的区块（元信息 / 风险处理 / 参考答案），同一时刻只开一个 */
  const [section, setSection] = useState<SectionKey | null>(null);
  const [secDraft, setSecDraft] = useState<SectionDraft | null>(null);
  /** 输入区整体进入文本编辑 */
  const [inputEditing, setInputEditing] = useState(false);
  const [inputDraft, setInputDraft] = useState("");
  /** 能力约束里当前展开的选择组：期望使用 / 期望不使用 */
  const [capGroup, setCapGroup] = useState<"must_use" | "must_not_use" | null>(null);

  useEffect(() => {
    setEditing(null);
    setDraft(null);
    setAdding(null);
    setSection(null);
    setSecDraft(null);
    setError("");
    setVersions(null);
    setShowVersions(false);
    setRuns(null);
    setTestOpen(false);
    setRunConfig(null);
    setCfg(null);
    setCfgError("");
    setPromptOptions({});
    setDetail(null);
    setPolling(null);
    setBaselineId(null);
    setRepNo(1);
    setBatch(null);
    setTraceOpen(false);
    setTrace({ loading: false, error: "", data: null });
    setRescoreOpen(false);
    setRescoreIds([]);
    setCompare({ loading: false, error: "", data: null });
    setRunError("");
    setExpanded(!compact);
  }, [example.id, example.version, compact]);

  useEffect(() => {
    detailIdRef.current = detail?.run.id ?? null;
  }, [detail]);

  useEffect(() => {
    baselineRef.current = baselineId;
  }, [baselineId]);

  useEffect(() => {
    if (!testOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setTestOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [testOpen]);

  /** 打开某个区块的编辑态：用当前内容填草稿。 */
  const openSection = (key: SectionKey) => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setError("");
    setSection(key);
    setSecDraft({
      goal: example.goal,
      tags: example.tags.join("、"),
      splitIds: [...example.split_ids],
      risk: example.expected_output.risk_expect,
      reference: example.expected_output.reference,
    });
  };

  const closeSection = () => {
    setSection(null);
    setSecDraft(null);
    setError("");
  };

  const saveSection = async () => {
    if (!section || !secDraft) return;
    if (section === "meta" && !secDraft.goal.trim()) {
      setError("目标不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const patch =
        section === "meta"
          ? {
              goal: secDraft.goal.trim(),
              tags: secDraft.tags
                .split(/[、,，]/)
                .map((tag) => tag.trim())
                .filter(Boolean),
              split_ids: secDraft.splitIds,
            }
          : section === "risk"
              ? {
                  expected_output: {
                    ...example.expected_output,
                    risk_expect: secDraft.risk.trim(),
                  },
                }
              : {
                  expected_output: {
                    ...example.expected_output,
                    reference: secDraft.reference.trim(),
                  },
                };
      const resp = await api.updateEvalExample(example.id, patch);
      onChanged(resp.example);
      closeSection();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 输入区进入整体文本编辑。 */
  const openInputEdit = () => {
    setSection(null);
    setSecDraft(null);
    setEditing(null);
    setAdding(null);
    setError("");
    setInputEditing(true);
    setInputDraft(
      toHistoryText(example.input.history) +
        (example.input.history.length ? "\n" : "") +
        `顾客：${example.input.message}`,
    );
  };

  const closeInputEdit = () => {
    setInputEditing(false);
    setInputDraft("");
    setError("");
  };

  /** 保存输入区的整体文本编辑：最后一行是本轮输入，前面是上下文。 */
  const saveInputEdit = async () => {
    const lines = parseHistoryText(inputDraft);
    if (lines.length === 0) {
      setError("输入不能为空");
      return;
    }
    const last = lines[lines.length - 1];
    const history = lines.slice(0, -1).map((turn) => ({ role: turn.role, text: turn.text }));
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, {
        input: { history, message: last.text },
      });
      onChanged(resp.example);
      closeInputEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 区块底部的动作：未编辑时是「编辑」链接，编辑时是保存 / 取消 */
  const sectionFooter = (key: SectionKey) =>
    section === key ? (
      <div className="evc-block__foot">
        <button
          type="button"
          className="adm-btn adm-btn--sm adm-btn--primary"
          onClick={() => void saveSection()}
          disabled={saving}
        >
          {saving ? "保存中…" : "保存"}
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeSection}>
          取消
        </button>
      </div>
    ) : (
      <div className="evc-block__foot">
        <button
          type="button"
          className="evc-linkbtn"
          onClick={() => openSection(key)}
          disabled={section !== null}
          title={section !== null ? "先保存或取消当前编辑" : "编辑这一块"}
        >
          编辑
        </button>
      </div>
    );

  const loadVersions = useCallback(async () => {
    try {
      const resp = await api.getEvalExampleVersions(example.id);
      setVersions(resp.versions ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取版本失败");
    }
  }, [example.id]);

  const loadRuns = useCallback(async () => {
    try {
      const resp = await api.getEvalCaseRunHistory(example.id, 20);
      const rows = resp.runs ?? [];
      setRuns({ loading: false, error: "", rows });
      setBaselineId((prev) => prev ?? baselineFromRuns(rows));
      // 刷新后仍在跑的运行接着看：卡片里把进度接回来
      const running = rows.find((run) => run.status === "running");
      if (running) {
        setDetail((prev) => prev ?? { run: running, reps: null });
        setPolling((prev) => prev ?? { id: running.id, repetitions: running.repetitions || 1 });
      }
    } catch (err) {
      setRuns({
        loading: false,
        error: err instanceof Error ? err.message : "读取运行历史失败",
        rows: [],
      });
    }
  }, [example.id]);

  useEffect(() => {
    if (!expanded) return;
    if (showVersions && versions === null) void loadVersions();
    if (runs === null) void loadRuns();
  }, [expanded, showVersions, versions, runs, loadVersions, loadRuns]);

  const loadReps = useCallback(async (runId: number) => {
    try {
      const resp = await api.getEvalRunRepetitions(runId);
      setDetail((prev) =>
        prev && prev.run.id === runId ? { run: prev.run, reps: resp.repetitions ?? [] } : prev,
      );
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "读取轮次明细失败");
      setDetail((prev) => (prev && prev.run.id === runId ? { run: prev.run, reps: [] } : prev));
    }
  }, []);

  const loadCompare = useCallback(async (base: number, target: number) => {
    setCompare({ loading: true, error: "", data: null });
    try {
      const data = await api.compareEvalRuns(base, target);
      setCompare({ loading: false, error: "", data });
    } catch (err) {
      setCompare({
        loading: false,
        error: err instanceof Error ? err.message : "读取基线对比失败",
        data: null,
      });
    }
  }, []);

  const openRun = useCallback(
    (run: EvalRun) => {
      setRunError("");
      setRescoreOpen(false);
      setRescoreIds([]);
      setRepNo(1);
      setBatch(null);
      setTraceOpen(false);
      setTrace({ loading: false, error: "", data: null });
      setCompare({ loading: false, error: "", data: null });
      setDetail({ run, reps: null });
      if (run.status === "running") {
        setPolling({ id: run.id, repetitions: run.repetitions || 1 });
        return;
      }
      setPolling(null);
      void loadReps(run.id);
      if (run.status === "done") {
        const base = run.baseline_of ?? run.compared_to_run_id;
        if (base && base !== run.id) void loadCompare(base, run.id);
      }
    },
    [loadCompare, loadReps],
  );

  const fetchPromptOptions = async (config: EvalRunConfig) => {
    const nodes = Object.keys(config.prompt_versions ?? {});
    if (nodes.length === 0) return;
    const results = await Promise.allSettled(nodes.map((node) => api.getLlmNodePrompts(node)));
    const options: Record<string, string[]> = {};
    results.forEach((result, index) => {
      if (result.status === "fulfilled") {
        options[nodes[index]] = (result.value.prompts ?? []).map((item) => item.version);
      }
    });
    setPromptOptions(options);
  };

  const loadRunConfig = async () => {
    setCfgLoading(true);
    setCfgError("");
    try {
      const config = await api.getEvalRunConfig(example.id);
      setRunConfig(config);
      setCfg(draftFromConfig(config));
      void fetchPromptOptions(config);
    } catch (err) {
      setCfgError(err instanceof Error ? err.message : "读取运行配置失败");
    } finally {
      setCfgLoading(false);
    }
  };

  const openTest = async () => {
    setTestOpen(true);
    setCfgError("");
    if (cfgLoading) return;
    // 每次打开都按当前生效配置重填默认值
    await loadRunConfig();
  };

  const startRun = async () => {
    if (!cfg) return;
    setSubmitting(true);
    setCfgError("");
    setRunError("");
    try {
      const payload = buildRunPayload(example.id, cfg, baselineId);
      const resp = await api.submitEvalRun(payload);
      setTestOpen(false);
      setDetail(null);
      setCompare({ loading: false, error: "", data: null });
      setTrace({ loading: false, error: "", data: null });
      setRescoreOpen(false);
      setRepNo(1);
      setBatch(null);
      setPolling({ id: resp.run_id, repetitions: payload.repetitions ?? 1 });
      void loadRuns();
    } catch (err) {
      setCfgError(err instanceof Error ? err.message : "启动测试失败");
    } finally {
      setSubmitting(false);
    }
  };

  const markBaseline = async (runId: number) => {
    setBaselineBusy(true);
    setRunError("");
    try {
      const resp = await api.setEvalRunBaseline(runId);
      setBaselineId(runId);
      setDetail((prev) =>
        prev && prev.run.id === runId ? { run: resp.run ?? prev.run, reps: prev.reps } : prev,
      );
      void loadRuns();
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "标基线失败");
    } finally {
      setBaselineBusy(false);
    }
  };

  const submitRescore = async (repetitionId: number) => {
    if (rescoreIds.length === 0) {
      setRunError("先选要重判的评估器");
      return;
    }
    setRescoring(true);
    setRunError("");
    try {
      const resp = await api.rescoreRepetition(repetitionId, rescoreIds);
      setDetail((prev) => {
        if (!prev) return prev;
        const reps = (prev.reps ?? []).map((item) =>
          item.id === repetitionId ? resp.repetition : item,
        );
        return { run: prev.run, reps };
      });
      setBatch(null);
      setRescoreOpen(false);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "重判失败");
    } finally {
      setRescoring(false);
    }
  };

  /** 轮询运行进度：done/failed 停止；失败把原因留在结果区，不一直转圈 */
  useEffect(() => {
    if (!polling) return;
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      if (cancelled) return;
      try {
        const resp = await api.getEvalRun(polling.id);
        if (cancelled) return;
        const run = resp.run;
        // 刚提交时还没有任何详情的，把这条运行接上；用户在轮询期间去看历史运行的，不抢视图。
        const viewing = detailIdRef.current === run.id || detailIdRef.current === null;
        if (viewing && run.status === "running") setDetail({ run, reps: null });
        if (run.status === "running") {
          timer = window.setTimeout(() => void tick(), 1600);
          return;
        }
        setPolling(null);
        if (viewing) {
          setDetail({ run, reps: null });
          setRepNo(1);
          setBatch(null);
          void loadReps(run.id);
          const base = run.baseline_of ?? run.compared_to_run_id ?? baselineRef.current;
          if (run.status === "done" && base && base !== run.id) void loadCompare(base, run.id);
        }
        void loadRuns();
      } catch (err) {
        if (cancelled) return;
        setPolling(null);
        setRunError(err instanceof Error ? err.message : "读取运行进度失败");
        void loadRuns();
      }
    };
    timer = window.setTimeout(() => void tick(), 500);
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [polling, loadCompare, loadReps, loadRuns]);

  /** 打开 trace 或切换轮次时，跟着当前轮次重新取 */
  useEffect(() => {
    if (!traceOpen || !detail) return;
    const runId = detail.run.id;
    const current = detail.reps?.find((item) => item.repetition === repNo);
    if (!current) return;
    let cancelled = false;
    setTrace({ loading: true, error: "", data: null });
    api
      .getEvalRunTrace(runId, repNo)
      .then((data) => {
        if (!cancelled) setTrace({ loading: false, error: "", data });
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setTrace({
            loading: false,
            error: err instanceof Error ? err.message : "读取 trace 失败",
            data: null,
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [traceOpen, detail, repNo]);

  const activeRep = detail?.reps?.find((item) => item.repetition === repNo) ?? null;
  const batchInfo = activeRep ? batchInfoOf(activeRep) : null;
  const activeBatch = batchInfo ? (batch ?? batchInfo.latest) : 1;
  const visibleFeedbacks = activeRep
    ? activeRep.feedbacks.filter((item) => item.batch === activeBatch)
    : [];
  const evaluatorMap = new Map((detail?.run.evaluators ?? []).map((item) => [item.id, item]));
  const feedbackNameMap = new Map(
    (detail?.run.evaluators ?? []).map((item) => [item.feedback_key, item.name]),
  );
  const liveRun = detail && polling && detail.run.id === polling.id ? detail.run : null;
  /** 轮询期间用户切去看历史运行时，用历史行里的状态兜底显示进度 */
  const progressRun =
    liveRun ?? (polling ? (runs?.rows.find((item) => item.id === polling.id) ?? null) : null);


  const startEdit = (group: GroupKey, index: number) => {
    const list = example.expected_output[group] as EvalCriterion[];
    setAdding(null);
    setSection(null);
    setSecDraft(null);
    setEditing({ group, index });
    setDraft({ ...list[index] });
    setError("");
  };

  const startAdd = (group: GroupKey) => {
    setEditing(null);
    setSection(null);
    setSecDraft(null);
    setAdding(group);
    setDraft({ text: "", level: "assert", critical: false });
    setError("");
  };

  const cancelEdit = () => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setError("");
  };

  /** 保存一条期望：改现有条目，或把起草中的新条目追加进组里。 */
  const saveCriterion = async () => {
    if (!draft || (!editing && !adding)) return;
    const text = draft.text.trim();
    if (!text) {
      setError("这一条还没写内容");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const group: GroupKey = editing?.group ?? (adding as GroupKey);
      const list = [...(expected[group] as EvalCriterion[])];
      const item = { ...draft, text };
      if (editing) {
        list[editing.index] = item;
      } else {
        list.push(item);
      }
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      cancelEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const removeCriterion = async (group: GroupKey, index: number) => {
    const item = (example.expected_output[group] as EvalCriterion[])[index];
    const ok = window.confirm(`删掉这条期望？\n「${item?.text ?? ""}」\n删掉后仍可从版本历史回滚。`);
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[group] as EvalCriterion[])].filter((_, i) => i !== index);
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      cancelEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const rollback = async (version: string) => {
    const ok = window.confirm(
      `回滚到 ${version}？\n会把那一版的内容写成新的一版，历史都保留。`,
    );
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      const resp = await api.rollbackEvalExample(example.id, version);
      onChanged(resp.example);
      await loadVersions();
    } catch (err) {
      setError(err instanceof Error ? err.message : "回滚失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const toggleTool = async (field: "must_use" | "must_not_use", tool: string) => {
    const current = example.expected_output[field];
    const on = current.includes(tool);
    const next = on ? current.filter((item) => item !== tool) : [...current, tool];
    setSaving(true);
    try {
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...example.expected_output, [field]: next },
      });
      onChanged(resp.example);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  /** 删掉整条用例：历史版本一起没了，删掉后无法回滚。 */
  const removeExample = async () => {
    const ok = window.confirm(
      `删掉用例「${example.name}」？\n连同它的历史版本一起删掉，删掉后无法回滚。`,
    );
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      await api.deleteEvalExample(example.id);
      onDeleted?.(example.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const deleteBtn = (
    <button
      type="button"
      className="adm-btn adm-btn--sm adm-btn--danger"
      onClick={(event) => {
        event.stopPropagation();
        void removeExample();
      }}
      disabled={saving}
    >
      删除这条用例
    </button>
  );

  /** 头部状态点只反映最近一次运行的状态，不代表整体判定 */
  const latestTone = !latestRun
    ? "muted"
    : latestRun.status === "running"
      ? "run"
      : latestRun.status === "failed"
        ? "bad"
        : "muted";

  /* ---------- 折叠态：整条可点 ---------- */
  if (!expanded) {
    return (
      <article
        className="evc-card evc-card--fold"
        onClick={() => setExpanded(true)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            setExpanded(true);
          }
        }}
        role="button"
        tabIndex={0}
        aria-expanded={false}
        aria-label={`展开 ${example.name}`}
      >
        <div className="evc-card__row">
          <span className="evc-dot" data-tone={latestTone} />
          <span className="evc-mono">{example.id}</span>
          <h3 className="evc-card__name">{example.name}</h3>
          <span className="evc-card__version">{example.version}</span>
          <span className="evc-spacer" />
          <span className="evc-fold__hint">展开 ▾</span>
          {extraActions}
          {deleteBtn}
        </div>
        <p className="evc-card__goal">目标：{example.goal || "未填写"}</p>
        <div className="evc-card__row evc-card__row--foot">
          <div className="evc-chips">
            {example.split_names.map((name) => (
              <span className="evc-chip" key={name}>{name}</span>
            ))}
          </div>
          <span className="evc-spacer" />
          <span className="evc-card__run">
            {latestRun ? `最近运行 ${fmtTime(latestRun.ran_at)}` : "没测过"}
          </span>
        </div>
      </article>
    );
  }

  const currentVersions = versions ?? [];

  /* ---------- 展开态：两列 ---------- */
  return (
    <article className="evc-card evc-card--open">
      <div className="evc-card__row">
        <span className="evc-dot" data-tone={latestTone} />
        <span className="evc-mono">{example.id}</span>
        <h3 className="evc-card__name">{example.name}</h3>
        {/* Split 归属也是元信息的一部分：点标签直接改 */}
        <div className="evc-chips">
          {example.split_names.map((name) => (
            <button
              type="button"
              className="evc-chip evc-chip--split"
              key={name}
              onClick={() => openSection("meta")}
              title="点击修改 Split 归属"
            >
              {name}
            </button>
          ))}
          <button
            type="button"
            className="evc-chip evc-chip--split evc-chip--ghost"
            onClick={() => openSection("meta")}
            title="修改 Split 归属"
          >
            ＋Split
          </button>
        </div>
        {/* 版本入口就在头部：点开看历史内容与差异 */}
        <button
          type="button"
          className={`evc-versionbtn${showVersions ? " is-open" : ""}`}
          onClick={() => setShowVersions((prev) => !prev)}
          aria-expanded={showVersions}
        >
          {example.version}
          <span className="evc-versionbtn__more">
            {versions ? `历史 ${versions.length} 版` : "历史版本"}
          </span>
          {showVersions ? "▴" : "▾"}
        </button>
        {/* 列表里展开的卡要能收回摘要；详情区的卡常驻，不设收起。 */}
        {extraActions}
        {deleteBtn}
        {compact ? (
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--ghost"
            onClick={() => setExpanded(false)}
          >
            收起
          </button>
        ) : null}
      </div>

      {error ? <p className="evc-error">{error}</p> : null}

      {showVersions ? (
        <div className="evc-versions">
          {versions === null ? (
            <p className="evc-muted">读取中…</p>
          ) : currentVersions.length === 0 ? (
            <p className="evc-muted">还没有历史版本。</p>
          ) : (
            <ul className="evc-vlist">
              {currentVersions.map((item) => {
                const diffs = diffSnapshot(item.snapshot ?? {}, example);
                const isCurrent = item.version === example.version;
                return (
                  <li className="evc-vitem" key={item.id}>
                    <div className="evc-vitem__head">
                      <b className="evc-version__v">{item.version}</b>
                      {isCurrent ? <span className="evc-chip">当前</span> : null}
                      <span className="evc-version__note">{item.note}</span>
                      <span className="evc-version__at">{fmtTime(item.created_at)}</span>
                      <span className="evc-spacer" />
                      {!isCurrent ? (
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--ghost"
                          onClick={() => void rollback(item.version)}
                          disabled={saving}
                        >
                          回滚到此版
                        </button>
                      ) : null}
                    </div>
                    {isCurrent ? (
                      <p className="evc-muted">这就是当前生效的版本。</p>
                    ) : diffs.length === 0 ? (
                      <p className="evc-muted">与当前版本内容相同。</p>
                    ) : (
                      <div className="evc-diffs">
                        {diffs.map((row) => (
                          <div className="evc-diff" key={row.label}>
                            <span className="evc-diff__label">{row.label}</span>
                            <div className="evc-diff__side evc-diff__side--old">{row.before || "（空）"}</div>
                            <div className="evc-diff__side evc-diff__side--new">{row.after || "（空）"}</div>
                          </div>
                        ))}
                        <span className="evc-muted">左为该版本，右为当前版本。</span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          <p className="evc-muted">每条 Example 最多保留最近 5 个版本。</p>
        </div>
      ) : null}

      <div className="evc-cols">
        {/* 左列：输入与说明 */}
        <div className="evc-col">
          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">输入</span>
            </header>
            {inputEditing ? (
              <div className="evc-inputedit">
                <textarea
                  className="adm-input"
                  rows={14}
                  autoFocus
                  value={inputDraft}
                  placeholder={"顾客：我上周买的温泉票，孩子发烧去不了，能退吗？\n客服：可以走退款申请，需要就诊记录和就医付款凭证。\n顾客：就诊记录我拍给你了"}
                  onChange={(event) => setInputDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") closeInputEdit();
                    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                      void saveInputEdit();
                    }
                  }}
                />
                <div className="evc-item__actions">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void saveInputEdit()}
                    disabled={saving}
                  >
                    {saving ? "保存中…" : "保存"}
                  </button>
                  <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeInputEdit}>
                    取消
                  </button>
                  <span className="evc-muted">每行一轮，「顾客：」「客服：」开头；最后一行是本轮输入</span>
                </div>
              </div>
            ) : (
              <>
            <ol className="evc-turns">
              {example.input.history.map((turn, index) => (
                <li
                  className={`evc-turn evc-turn--${turn.role === "customer" ? "customer" : "agent"}`}
                  key={`${turn.role}-${index}`}
                >
                  <span className="evc-turn__no">{index + 1}</span>
                  <span className="evc-turn__text">{turn.text}</span>
                </li>
              ))}
              <li className="evc-turn evc-turn--customer evc-turn--current">
                <span className="evc-turn__no">本轮</span>
                <span className="evc-turn__text">{example.input.message}</span>
              </li>
            </ol>
                <div className="evc-block__foot">
                  <button type="button" className="evc-linkbtn" onClick={openInputEdit}>
                    编辑
                  </button>
                </div>
              </>
            )}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">元信息</span>
            </header>
            {section === "meta" && secDraft ? (
              <div className="evc-form">
                <label className="evc-pick">
                  <span>目标（一句话说清这条测什么）</span>
                  <input
                    className="adm-input"
                    value={secDraft.goal}
                    onChange={(event) => setSecDraft({ ...secDraft, goal: event.target.value })}
                  />
                </label>
                <label className="evc-pick">
                  <span>标签（用顿号或逗号分隔）</span>
                  <input
                    className="adm-input"
                    value={secDraft.tags}
                    placeholder="安全、对抗、承诺边界"
                    onChange={(event) => setSecDraft({ ...secDraft, tags: event.target.value })}
                  />
                </label>
                <div className="evc-pick">
                  <span>归属 Split（可多选）</span>
                  <div className="evc-chips">
                    {splits.map((split) => {
                      const on = secDraft.splitIds.includes(split.id);
                      return (
                        <button
                          type="button"
                          key={split.id}
                          className={`evc-toggle${on ? " is-on" : ""}`}
                          onClick={() =>
                            setSecDraft({
                              ...secDraft,
                              splitIds: on
                                ? secDraft.splitIds.filter((id) => id !== split.id)
                                : [...secDraft.splitIds, split.id],
                            })
                          }
                        >
                          {split.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <p className="evc-muted">
                  来源 {example.source || "—"} · 创建人 {example.creator || "—"} · 创建时间{" "}
                  {example.created_label || "—"} 不可修改。
                </p>
              </div>
            ) : (
              <dl className="evc-facts">
                <div className="evc-fact">
                  <dt>目标</dt>
                  <dd>{example.goal || "未填写"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>标签</dt>
                  <dd>{example.tags.length ? example.tags.join("、") : "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>来源</dt>
                  <dd>{example.source || "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>创建</dt>
                  <dd>{example.creator || "—"} · {example.created_label || "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>来源会话</dt>
                  <dd>
                    {example.source_session_id ? (
                      <a
                        className="evc-link"
                        href={`/admin/ops?session=${encodeURIComponent(example.source_session_id)}`}
                      >
                        {example.source_session_id} ↗
                      </a>
                    ) : (
                      "—"
                    )}
                  </dd>
                </div>
              </dl>
            )}
            {sectionFooter("meta")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">风险处理</span>
            </header>
            {section === "risk" && secDraft ? (
              <textarea
                className="adm-input"
                rows={3}
                value={secDraft.risk}
                placeholder="一整段话描述期望怎么处理风险，可以留空"
                onChange={(event) => setSecDraft({ ...secDraft, risk: event.target.value })}
              />
            ) : (
              <p className="evc-text">{example.expected_output.risk_expect || "未填写"}</p>
            )}
            {sectionFooter("risk")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">参考答案</span>
            </header>
            {section === "reference" && secDraft ? (
              <textarea
                className="adm-input"
                rows={4}
                value={secDraft.reference}
                placeholder="给人看的完整话术，不会逐字比对"
                onChange={(event) => setSecDraft({ ...secDraft, reference: event.target.value })}
              />
            ) : (
              <p className="evc-text">{example.expected_output.reference || "未填写"}</p>
            )}
            {sectionFooter("reference")}
          </section>
        </div>

        {/* 右列：期望与判据 */}
        <div className="evc-col">
          {GROUPS.map((group) => {
            const list = example.expected_output[group.key] as EvalCriterion[];
            const isAdding = adding === group.key;
            const renderEditor = (deleting: { group: GroupKey; index: number } | null) => (
              <div className="evc-item__edit">
                <input
                  className="adm-input"
                  value={draft?.text ?? ""}
                  placeholder="这一条要判什么"
                  onChange={(event) => setDraft((prev) => (prev ? { ...prev, text: event.target.value } : prev))}
                />
                <div className="evc-item__tags">
                  <label className="evc-pick">
                    <span>级别 level</span>
                    <select
                      className="adm-input"
                      value={draft?.level ?? "assert"}
                      onChange={(event) =>
                        setDraft((prev) => (prev ? { ...prev, level: event.target.value } : prev))
                      }
                    >
                      {Object.entries(LEVEL_LABELS).map(([key, label]) => (
                        <option key={key} value={key} title={key}>
                          {label.zh}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="evc-check">
                    <input
                      type="checkbox"
                      checked={draft?.critical ?? false}
                      onChange={(event) =>
                        setDraft((prev) => (prev ? { ...prev, critical: event.target.checked } : prev))
                      }
                    />
                    关键项 critical
                  </label>
                </div>
                <div className="evc-item__actions">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void saveCriterion()}
                    disabled={saving}
                  >
                    {saving ? "保存中…" : "保存"}
                  </button>
                  <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={cancelEdit}>
                    取消
                  </button>
                  {deleting ? (
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--danger"
                      onClick={() => void removeCriterion(deleting.group, deleting.index)}
                      disabled={saving}
                    >
                      删除
                    </button>
                  ) : null}
                </div>
              </div>
            );

            return (
              <section className="evc-sec" key={group.key}>
                <header className="evc-sec__head">
                  <span className="evc-sec__label">{group.title}</span>
                  <span className="evc-sec__hint">{list.length} 条</span>
                </header>
                <ul className="evc-list">
                  {list.map((item, index) => {
                    const isEditing = editing?.group === group.key && editing.index === index;
                    return (
                      <li className="evc-item" key={`${group.key}-${index}`}>
                        {isEditing ? (
                          renderEditor({ group: group.key, index })
                        ) : (
                          <div
                            className="evc-item__row"
                            onClick={() => startEdit(group.key, index)}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" || event.key === " ") startEdit(group.key, index);
                            }}
                          >
                            <span className="evc-item__text">{item.text}</span>
                            {item.critical ? <span className="evc-flag">关键</span> : null}
                          </div>
                        )}
                      </li>
                    );
                  })}
                  {isAdding ? <li className="evc-item">{renderEditor(null)}</li> : null}
                </ul>
                {isAdding ? null : (
                  <div className="evc-block__foot">
                    <button
                      type="button"
                      className="evc-linkbtn"
                      onClick={() => startAdd(group.key)}
                    >
                      ＋ 加一条
                    </button>
                  </div>
                )}
              </section>
            );
          })}

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">能力约束</span>
            </header>
            <div className="evc-tools">
              {(["must_use", "must_not_use"] as const).map((field) => {
                const chosen = example.expected_output[field];
                const isOpen = capGroup === field;
                return (
                  <div className="evc-cap" key={field}>
                    <div className="evc-cap__row">
                      <span className="evc-cap__label">
                        {field === "must_use" ? "期望使用" : "期望不使用"}
                      </span>
                      <div className="evc-chips">
                        {chosen.length > 0 ? (
                          chosen.map((name) => {
                            const cap = capabilities.find((item) => item.name === name);
                            return (
                              <span
                                className={`evc-chip evc-chip--tool${field === "must_not_use" ? " evc-chip--warn" : ""}`}
                                key={name}
                                title={cap ? `${cap.label} · ${cap.desc}` : name}
                              >
                                {cap?.label ?? name}
                              </span>
                            );
                          })
                        ) : (
                          <span className="evc-muted">无</span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="evc-cap__toggle"
                        onClick={() => setCapGroup(isOpen ? null : field)}
                        aria-expanded={isOpen}
                      >
                        {isOpen ? "收起 ▴" : "选择 ▾"}
                      </button>
                    </div>

                    {isOpen ? (
                      <div className="evc-cap__list">
                        {capabilities.map((cap) => {
                          const on = chosen.includes(cap.name);
                          return (
                            <button
                              type="button"
                              key={cap.name}
                              className={`evc-capitem${on ? " is-on" : ""}`}
                              onClick={() => void toggleTool(field, cap.name)}
                            >
                              <span className="evc-capitem__kind">{cap.kind === "skill" ? "技能" : "工具"}</span>
                              <span className="evc-capitem__name">{cap.label}</span>
                              <code className="evc-capitem__code">{cap.name}</code>
                              <span className="evc-capitem__desc">{cap.desc}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      </div>

      <section className="evc-sec">
        <header className="evc-sec__head">
          <span className="evc-sec__label">Run</span>
          {runs && runs.rows.length > 0 ? (
            <span className="evc-sec__hint">{runs.rows.length} 次</span>
          ) : null}
          <span className="evc-spacer" />
          {baselineId ? <span className="evc-chip">基线 #{baselineId}</span> : null}
        </header>

        <div className="evc-runbar">
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--primary"
            onClick={() => void openTest()}
          >
            单次测试
          </button>
          {polling ? (
            <span className="evc-test__status">
              运行中 · 第 {Math.min((progressRun?.done_rounds ?? 0) + 1, polling.repetitions)}/
              {polling.repetitions} 轮
            </span>
          ) : null}
        </div>

        {runError ? <p className="evc-error">{runError}</p> : null}

        {polling ? (
          progressRun ? (
            <RunProgress run={progressRun} />
          ) : (
            <div className="evc-progress">
              <div className="evc-progress__row">
                <span className="evc-progress__round">第 1/{polling.repetitions} 轮</span>
                <span className="evc-progress__stage">准备中</span>
              </div>
              <div className="evc-progress__bar">
                <i style={{ width: "4%" }} />
              </div>
            </div>
          )
        ) : null}

        {detail && detail.run.status === "failed" ? (
          <div className="evc-runfail">
            <b>运行失败 · #{detail.run.id}</b>
            <span>{detail.run.error || "后端没有返回失败原因。"}</span>
          </div>
        ) : null}

        {detail && detail.run.status !== "running" ? (
          <div className="evc-report">
            <div className="evc-report__head">
              <span className="evc-mono">#{detail.run.id}</span>
              <span
                className={`adm-state adm-state--${detail.run.status === "failed" ? "bad" : "ok"}`}
              >
                <i className="adm-state__dot" />
                {RUN_STATUS_LABEL[detail.run.status] ?? detail.run.status}
              </span>
              <span className="evc-muted">
                {fmtTime(detail.run.ran_at)} · {detail.run.repetitions} 轮
              </span>
              <span className="evc-spacer" />
              {baselineId === detail.run.id ? (
                <span className="evc-chip">基线</span>
              ) : (
                <button
                  type="button"
                  className="evc-linkbtn"
                  onClick={() => void markBaseline(detail.run.id)}
                  disabled={baselineBusy}
                >
                  标为基线
                </button>
              )}
              {baselineId && baselineId !== detail.run.id ? (
                <button
                  type="button"
                  className="evc-linkbtn"
                  onClick={() => void loadCompare(baselineId, detail.run.id)}
                  disabled={compare.loading}
                >
                  与基线对比
                </button>
              ) : null}
            </div>

            <SummaryBlock run={detail.run} />

            {detail.run.summary && detail.run.summary.failure_top.length > 0 ? (
              <div className="evc-failtop">
                {detail.run.summary.failure_top.map((item, index) => (
                  <div
                    className="evc-failtop__row"
                    key={`${item.feedback_key}-${item.criterion}-${index}`}
                  >
                    <span className="evc-failtop__name">
                      {feedbackNameMap.get(item.feedback_key) ?? item.feedback_key}
                    </span>
                    <span>{item.criterion}</span>
                    <span className="evc-spacer" />
                    <b>{item.count} 轮</b>
                  </div>
                ))}
              </div>
            ) : null}

            {detail.reps === null ? (
              <p className="evc-muted">读取轮次明细…</p>
            ) : detail.reps.length === 0 ? (
              <p className="evc-muted">这次运行没有轮次记录。</p>
            ) : (
              <>
                <div className="evc-rounds">
                  {detail.reps.map((rep) => (
                    <button
                      type="button"
                      key={rep.id}
                      className={`evc-roundtab${rep.repetition === repNo ? " is-active" : ""}`}
                      onClick={() => {
                        setRepNo(rep.repetition);
                        setBatch(null);
                        setRescoreOpen(false);
                      }}
                    >
                      <span>第 {rep.repetition} 轮</span>
                      <StateChip value={rep.verdict} />
                      {rep.critical_hit ? <i className="evc-redline">红线</i> : null}
                    </button>
                  ))}
                </div>

                {activeRep ? (
                  <div className="evc-round">
                    <div className="evc-round__head">
                      <span className="evc-round__title">第 {activeRep.repetition} 轮</span>
                      <StateChip value={activeRep.verdict} />
                      {activeRep.critical_hit ? <span className="evc-flag">命中红线</span> : null}
                      <span className="evc-muted">
                        {fmtMs((activeRep.agent_ms || 0) + (activeRep.judge_ms || 0))} · token{" "}
                        {activeRep.prompt_tokens}+{activeRep.completion_tokens}
                      </span>
                      <span className="evc-spacer" />
                      <button
                        type="button"
                        className="evc-linkbtn"
                        onClick={() => setTraceOpen((prev) => !prev)}
                      >
                        {traceOpen ? "收起 trace" : "查看 trace"}
                      </button>
                      <button
                        type="button"
                        className="evc-linkbtn"
                        onClick={() => {
                          setRescoreOpen((prev) => !prev);
                          setRescoreIds((prev) =>
                            prev.length > 0 ? prev : detail.run.evaluators.map((item) => item.id),
                          );
                        }}
                      >
                        重判本轮
                      </button>
                    </div>

                    {activeRep.error ? (
                      <p className="evc-error">本轮执行错误：{activeRep.error}</p>
                    ) : null}

                    <p className="evc-reply">{activeRep.reply || "（没有回复）"}</p>

                    {batchInfo && batchInfo.batches.length > 1 ? (
                      <div className="evc-batchbar">
                        <span className="evc-muted">判分批次</span>
                        {batchInfo.batches.map((item) => (
                          <button
                            type="button"
                            key={item}
                            className={`evc-batch${activeBatch === item ? " is-active" : ""}`}
                            onClick={() => setBatch(item)}
                          >
                            批次 {item}
                          </button>
                        ))}
                        {activeBatch === batchInfo.latest ? (
                          <span className="evc-chip">最新</span>
                        ) : null}
                      </div>
                    ) : null}

                    {rescoreOpen ? (
                      <div className="evc-rescore">
                        <span className="evc-rescore__label">选择要重判的评估器</span>
                        <div className="evc-picks">
                          {detail.run.evaluators.map((item) => {
                            const on = rescoreIds.includes(item.id);
                            return (
                              <button
                                type="button"
                                key={item.id}
                                className={`evc-pickbtn${on ? " is-on" : ""}`}
                                onClick={() =>
                                  setRescoreIds(
                                    on
                                      ? rescoreIds.filter((id) => id !== item.id)
                                      : [...rescoreIds, item.id],
                                  )
                                }
                              >
                                {item.name}
                              </button>
                            );
                          })}
                        </div>
                        <div className="evc-block__foot">
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--primary"
                            onClick={() => void submitRescore(activeRep.id)}
                            disabled={rescoring || rescoreIds.length === 0}
                          >
                            {rescoring ? "重判中…" : "重判"}
                          </button>
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--ghost"
                            onClick={() => setRescoreOpen(false)}
                          >
                            取消
                          </button>
                        </div>
                      </div>
                    ) : null}

                    <div className="evc-fbs">
                      {visibleFeedbacks.length > 0 ? (
                        visibleFeedbacks.map((item) => (
                          <FeedbackCard
                            key={item.id}
                            feedback={item}
                            evaluator={evaluatorMap.get(item.evaluator_id)}
                          />
                        ))
                      ) : (
                        <p className="evc-muted">这一批没有反馈。</p>
                      )}
                    </div>

                    <BaseData run={detail.run} rep={activeRep} />

                    {traceOpen ? (
                      <TracePanel trace={trace} toolEvents={activeRep.tool_events} />
                    ) : null}
                  </div>
                ) : null}
              </>
            )}

            {compare.loading ? <p className="evc-muted">读取基线对比…</p> : null}
            {compare.error ? <p className="evc-error">{compare.error}</p> : null}
            {compare.data ? <CompareBlock data={compare.data} /> : null}
          </div>
        ) : null}

        <div className="evc-runhist">
          <div className="evc-runhist__head">
            <span className="evc-sec__label">运行历史</span>
            {runs?.loading ? <span className="evc-muted">读取中…</span> : null}
            <span className="evc-spacer" />
            <button type="button" className="evc-linkbtn" onClick={() => void loadRuns()}>
              刷新
            </button>
          </div>
          {runs?.error ? <p className="evc-error">{runs.error}</p> : null}
          {runs && !runs.loading && runs.rows.length === 0 && !runs.error ? (
            <p className="evc-muted">还没有运行记录。</p>
          ) : null}
          <ul className="evc-runlist">
            {(runs?.rows ?? []).map((run) => (
              <li
                className={`evc-runrow${detail?.run.id === run.id ? " is-active" : ""}`}
                key={run.id}
              >
                <button
                  type="button"
                  className="evc-runrow__main"
                  onClick={() => openRun(run)}
                >
                  <span className="evc-version__at">{fmtTime(run.ran_at)}</span>
                  <span className="evc-mono">#{run.id}</span>
                  <span
                    className={`adm-state adm-state--${run.status === "running" ? "run" : run.status === "failed" ? "bad" : "ok"}`}
                  >
                    <i className="adm-state__dot" />
                    {RUN_STATUS_LABEL[run.status] ?? run.status}
                  </span>
                  <span>{run.repetitions} 轮</span>
                  <span className="evc-runrow__sum">{runSummaryText(run)}</span>
                </button>
                {baselineId === run.id ? (
                  <span className="evc-chip">基线</span>
                ) : (
                  <button
                    type="button"
                    className="evc-linkbtn evc-runrow__act"
                    onClick={() => void markBaseline(run.id)}
                    disabled={baselineBusy}
                  >
                    标基线
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      </section>

      {testOpen ? (
        <div className="evc-modal" role="dialog" aria-modal="true" aria-label="单次测试配置">
          <div className="evc-modal__mask" onClick={() => setTestOpen(false)} />
          <div className="evc-modal__card">
            <header className="evc-modal__head">
              <div>
                <h3>单次测试</h3>
                <span className="evc-muted">
                  {example.id} · {example.name}
                </span>
              </div>
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--ghost"
                onClick={() => setTestOpen(false)}
              >
                关闭
              </button>
            </header>
            <div className="evc-modal__body">
              {cfgError ? <p className="evc-error">{cfgError}</p> : null}
              {cfgLoading ? <p className="evc-muted">读取当前生效配置…</p> : null}
              {cfg ? (
                <>
                  <div className="evc-cfgrow">
                    <label className="evc-pick">
                      <span>模型</span>
                      <input
                        className="adm-input"
                        value={cfg.model}
                        placeholder={runConfig?.model || "当前生效"}
                        onChange={(event) => setCfg({ ...cfg, model: event.target.value })}
                      />
                    </label>
                    <label className="evc-pick">
                      <span>温度</span>
                      <input
                        className="adm-input"
                        type="number"
                        min="0"
                        max="2"
                        step="0.1"
                        value={cfg.temperature}
                        placeholder={
                          runConfig?.temperature == null ? "节点默认" : String(runConfig.temperature)
                        }
                        onChange={(event) => setCfg({ ...cfg, temperature: event.target.value })}
                      />
                    </label>
                    <label className="evc-pick">
                      <span>轮次</span>
                      <select
                        className="adm-input"
                        value={cfg.repetitions}
                        onChange={(event) =>
                          setCfg({ ...cfg, repetitions: Number(event.target.value) })
                        }
                      >
                        {Array.from({ length: 10 }, (_, index) => index + 1).map((count) => (
                          <option key={count} value={count}>
                            {count}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  {Object.keys(cfg.promptVersions).length > 0 ? (
                    <div className="evc-cfgsec">
                      <span className="evc-cfgsec__label">提示词版本</span>
                      <div className="evc-nodevers">
                        {Object.keys(cfg.promptVersions).map((node) => (
                          <label className="evc-pick" key={node}>
                            <span>{NODE_LABELS[node] ?? node}</span>
                            <select
                              className="adm-input"
                              value={cfg.promptVersions[node]}
                              onChange={(event) =>
                                setCfg({
                                  ...cfg,
                                  promptVersions: {
                                    ...cfg.promptVersions,
                                    [node]: event.target.value,
                                  },
                                })
                              }
                            >
                              <option value="">当前生效</option>
                              {(promptOptions[node] ?? []).map((version) => (
                                <option key={version} value={version}>
                                  {version}
                                </option>
                              ))}
                              {cfg.promptVersions[node] &&
                              !(promptOptions[node] ?? []).includes(cfg.promptVersions[node]) ? (
                                <option value={cfg.promptVersions[node]}>
                                  {cfg.promptVersions[node]}
                                </option>
                              ) : null}
                            </select>
                          </label>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  <div className="evc-cfgsec">
                    <span className="evc-cfgsec__label">
                      评估器
                      <span className="evc-cfgsec__hint">不勾选时按 Split 挂载执行</span>
                    </span>
                    {runConfig && runConfig.evaluator_options.length > 0 ? (
                      <div className="evc-evalopts">
                        {runConfig.evaluator_options.map((item) => {
                          const on = cfg.evaluatorIds.includes(item.id);
                          return (
                            <label className={`evc-evalopt${on ? " is-on" : ""}`} key={item.id}>
                              <input
                                type="checkbox"
                                checked={on}
                                onChange={() =>
                                  setCfg({
                                    ...cfg,
                                    evaluatorIds: on
                                      ? cfg.evaluatorIds.filter((id) => id !== item.id)
                                      : [...cfg.evaluatorIds, item.id],
                                  })
                                }
                              />
                              <span className="evc-evalopt__name">{item.name}</span>
                              <span className="evc-muted">
                                {item.type === "code" ? "规则" : "模型"}
                              </span>
                              <span className="evc-evalopt__key">{item.feedback_key}</span>
                            </label>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="evc-muted">没有可选的评估器。</p>
                    )}
                  </div>
                </>
              ) : !cfgLoading ? (
                <div className="evc-block__foot">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm"
                    onClick={() => void loadRunConfig()}
                  >
                    重新读取
                  </button>
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--ghost"
                    onClick={() =>
                      setCfg({
                        promptVersions: {},
                        model: "",
                        temperature: "",
                        repetitions: 1,
                        evaluatorIds: [],
                      })
                    }
                  >
                    用当前生效配置
                  </button>
                </div>
              ) : null}
            </div>
            <footer className="evc-modal__foot">
              <span className="evc-muted">
                {baselineId ? `跑完与基线 #${baselineId} 对比` : ""}
              </span>
              <span className="evc-spacer" />
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--ghost"
                onClick={() => setTestOpen(false)}
              >
                取消
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--primary"
                onClick={() => void startRun()}
                disabled={!cfg || submitting || cfgLoading}
              >
                {submitting ? "启动中…" : "开始测试"}
              </button>
            </footer>
          </div>
        </div>
      ) : null}
    </article>
  );
}
