// 评测体系 · 一次运行的完整明细：多轮汇总、失败判据、逐轮卡片（输出 / trace / 裁判判决）、基线对比。
// 从 ExampleCard 的 Run 区搬出，Dataset 页 Runs 页签的行展开用；用例卡片里只留运行记录。
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type {
  EvalEvaluatorSnapshot,
  EvalFeedback,
  EvalRun,
  EvalRunCompareResponse,
  EvalRunRepetition,
  EvalRunTraceResponse,
} from "../../types";
import "./evalset.css";

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

export const RUN_STATUS_LABEL: Record<string, string> = {
  running: "运行中",
  done: "完成",
  failed: "失败",
};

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

/** 判决排序：不通过的在前，通过的在后 */
const JUDGE_RANK: Record<string, number> = {
  不通过: 0,
  错误: 1,
  不确定: 2,
  通过: 3,
};

const CHECK_LABEL: Record<string, string> = {
  pass: "通过",
  fail: "不通过",
  unsure: "不确定",
};

const NODE_LABELS: Record<string, string> = {
  safety: "安全",
  route: "分流",
  think: "思考",
  respond: "回复",
  output: "输出",
};

/** 评估器集合从哪来：请求显式指定 / 默认评估器 */
const EVALUATOR_SOURCE_LABEL: Record<string, string> = {
  explicit: "手动指定",
  default: "默认评估器",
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

function StateChip({ value }: { value: string }) {
  if (!value) return <span className="evc-muted">—</span>;
  return (
    <span className={`adm-state adm-state--${FEEDBACK_TONE[value] ?? "muted"}`}>
      <i className="adm-state__dot" />
      {value}
    </span>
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

/** 一个评估器一条判决：通过的默认折叠，不通过的默认展开；两种都能手动收起。 */
function FeedbackRow({
  feedback,
  evaluator,
}: {
  feedback: EvalFeedback;
  evaluator?: EvalEvaluatorSnapshot;
}) {
  const [open, setOpen] = useState(feedback.value === "不通过" || feedback.value === "错误");
  const [passOpen, setPassOpen] = useState(false);
  const isRule = evaluator?.type === "code";
  const failed = feedback.checks.filter((check) => check.result !== "pass");
  const passed = feedback.checks.filter((check) => check.result === "pass");
  const peek = failed[0]?.criterion || feedback.comment || `${feedback.checks.length} 条判据通过`;
  return (
    <article className={`evc-fb${open ? " is-open" : ""}`}>
      <button type="button" className="evc-fb__head" onClick={() => setOpen((prev) => !prev)} aria-expanded={open}>
        <span className="evc-fb__name">{evaluator?.name ?? feedback.feedback_key}</span>
        <span className="evc-fb__type">{isRule ? "规则" : evaluator ? "模型" : "评估器"}</span>
        <StateChip value={feedback.value} />
        {feedback.critical_hit ? <span className="evc-flag">红线</span> : null}
        {feedback.rescore_of != null ? <span className="evc-chip">重判</span> : null}
        <span className="evc-fb__peek">{peek}</span>
        <span className="evc-spacer" />
        <span className="evc-fb__toggle">{open ? "收起 ▴" : "展开 ▾"}</span>
      </button>
      {open ? (
        <div className="evc-fb__body">
          {/* comment 与失败判据同源，失败时不再重复一遍 */}
          {failed.length === 0 && feedback.comment ? (
            <p className="evc-fb__comment">{feedback.comment}</p>
          ) : null}
          {failed.length > 0 ? (
            <ul className="evc-checks">
              {failed.map((check, index) => (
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
          {passed.length > 0 ? (
            <>
              <button type="button" className="evc-linkbtn" onClick={() => setPassOpen((prev) => !prev)}>
                {passOpen ? "收起通过的判据" : `${passed.length} 条判据通过`}
              </button>
              {passOpen ? (
                <ul className="evc-checks">
                  {passed.map((check, index) => (
                    <li className="evc-check" key={`${check.criterion}-${index}`}>
                      <div className="evc-check__row">
                        <span className="evc-check__result" data-tone="ok">
                          通过
                        </span>
                        <span className="evc-check__text">{check.criterion}</span>
                        <span className="evc-check__tags">
                          <span className="evc-tag">{check.level === "assert" ? "判定" : "记录"}</span>
                          {check.critical ? <span className="evc-tag evc-tag--critical">关键</span> : null}
                        </span>
                      </div>
                      {check.note ? <span className="evc-check__note">{check.note}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          ) : null}
          <span className="evc-muted">
            {feedback.dimension || feedback.feedback_key} · 批次 {feedback.batch}
          </span>
        </div>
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
        <span className="evc-basedata__k">规则判分耗时</span>
        <span className="evc-basedata__v">{fmtMs(rep.rules_ms ?? 0)}</span>
      </div>
      <div className="evc-basedata__item">
        <span className="evc-basedata__k">模型判分耗时</span>
        <span className="evc-basedata__v">{fmtMs(rep.judges_ms ?? 0)}</span>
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

/** 一轮结果：左边输出与 trace，右边各裁判判决（不通过在上、通过在下）。 */
function RoundCard({
  rep,
  run,
  total,
  evaluatorMap,
  onRescored,
}: {
  rep: EvalRunRepetition;
  run: EvalRun;
  total: number;
  evaluatorMap: Map<string, EvalEvaluatorSnapshot>;
  onRescored: (rep: EvalRunRepetition) => void;
}) {
  const [traceOpen, setTraceOpen] = useState(false);
  const [trace, setTrace] = useState<{
    loading: boolean;
    error: string;
    data: EvalRunTraceResponse | null;
  }>({ loading: false, error: "", data: null });
  const [batch, setBatch] = useState<number | null>(null);
  const [rescoreOpen, setRescoreOpen] = useState(false);
  const [rescoreIds, setRescoreIds] = useState<string[]>([]);
  const [rescoring, setRescoring] = useState(false);
  const [error, setError] = useState("");
  const [baseOpen, setBaseOpen] = useState(false);
  // 不通过的轮默认展开，通过的轮收起；轮次多时一眼扫完
  const [open, setOpen] = useState(rep.verdict === "不通过" || rep.verdict === "错误");

  const info = batchInfoOf(rep);
  const activeBatch = batch ?? info.latest;
  const feedbacks = rep.feedbacks
    .filter((item) => item.batch === activeBatch)
    .sort((a, b) => (JUDGE_RANK[a.value] ?? 9) - (JUDGE_RANK[b.value] ?? 9));

  // 打开 trace 时按轮取；收起就不再请求
  useEffect(() => {
    if (!traceOpen) return;
    let cancelled = false;
    setTrace({ loading: true, error: "", data: null });
    api
      .getEvalRunTrace(run.id, rep.repetition)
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
  }, [traceOpen, run.id, rep.repetition]);

  const submitRescore = async () => {
    if (rescoreIds.length === 0) return;
    setRescoring(true);
    setError("");
    try {
      const resp = await api.rescoreRepetition(rep.id, rescoreIds);
      onRescored(resp.repetition);
      setBatch(null);
      setRescoreOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "重判失败");
    } finally {
      setRescoring(false);
    }
  };

  return (
    <section className={`evc-rcard${open ? " is-open" : ""}`}>
      <header className="evc-rcard__head">
        <button
          type="button"
          className="evc-rcard__no"
          onClick={() => setOpen((prev) => !prev)}
          aria-expanded={open}
        >
          <span className="evc-rcard__caret">{open ? "▾" : "▸"}</span>
          第 {rep.repetition} 轮
        </button>
        <span className="evc-muted" title="本次运行一共跑了几遍用例">
          共 {total} 轮
        </span>
        <StateChip value={rep.verdict} />
        {rep.critical_hit ? <span className="evc-flag">命中红线</span> : null}
        <span className="evc-rcard__peek">{rep.reply || "（没有回复）"}</span>
        <span className="evc-spacer" />
        <span className="evc-muted">
          {fmtMs((rep.agent_ms || 0) + (rep.judge_ms || 0))} · token{" "}
          {rep.prompt_tokens}+{rep.completion_tokens}
        </span>
        <button
          type="button"
          className="evc-linkbtn"
          onClick={() => {
            setRescoreOpen((prev) => !prev);
            setRescoreIds((prev) =>
              prev.length > 0 ? prev : run.evaluators.map((item) => item.id),
            );
          }}
        >
          重判本轮
        </button>
      </header>

      {rep.error ? <p className="evc-error">本轮执行错误：{rep.error}</p> : null}
      {error ? <p className="evc-error">{error}</p> : null}

      {open ? (
      <div className="evc-rcard__body">
        {/* 左：输出与 trace */}
        <div className="evc-rcard__out">
          <div className="evc-rcard__labelrow">
            <span className="evc-rcard__label">输出</span>
            <span className="evc-spacer" />
            <button
              type="button"
              className="evc-linkbtn"
              onClick={() => setTraceOpen((prev) => !prev)}
            >
              {traceOpen ? "收起 trace" : "查看 trace"}
            </button>
          </div>
          <p className="evc-reply">{rep.reply || "（没有回复）"}</p>
          {traceOpen ? (
            trace.loading ? (
              <p className="evc-muted">读取 trace…</p>
            ) : trace.error ? (
              <p className="evc-error">{trace.error}</p>
            ) : (
              <TracePanel trace={trace} toolEvents={rep.tool_events} />
            )
          ) : null}
          <button
            type="button"
            className="evc-linkbtn"
            onClick={() => setBaseOpen((prev) => !prev)}
          >
            {baseOpen ? "收起基础数据" : "基础数据"}
          </button>
          {baseOpen ? <BaseData run={run} rep={rep} /> : null}
        </div>

        {/* 右：各裁判判决 */}
        <div className="evc-rcard__judges">
          <div className="evc-rcard__labelrow">
            <span className="evc-rcard__label">裁判判决</span>
            {info.batches.length > 1 ? (
              <span className="evc-batchbar">
                {info.batches.map((item) => (
                  <button
                    type="button"
                    key={item}
                    className={`evc-batch${activeBatch === item ? " is-active" : ""}`}
                    onClick={() => setBatch(item)}
                  >
                    批次 {item}
                  </button>
                ))}
                {activeBatch === info.latest ? <span className="evc-chip">最新</span> : null}
              </span>
            ) : null}
          </div>

          {rescoreOpen ? (
            <div className="evc-rescore">
              <span className="evc-rescore__label">选择要重判的评估器</span>
              <div className="evc-picks">
                {run.evaluators.map((item) => {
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
                  onClick={() => void submitRescore()}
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
            {feedbacks.length > 0 ? (
              feedbacks.map((item) => (
                <FeedbackRow
                  key={item.id}
                  feedback={item}
                  evaluator={evaluatorMap.get(item.evaluator_id)}
                />
              ))
            ) : (
              <p className="evc-muted">这一批没有反馈。</p>
            )}
          </div>
        </div>
      </div>
      ) : null}
    </section>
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

type Props = {
  run: EvalRun;
  /** 同用例当前的基线运行 id，可为空 */
  baselineId: number | null;
  /** 标基线后把更新过的 run 交回父组件刷新列表行 */
  onRunChanged: (run: EvalRun) => void;
};

/** 一次运行的完整明细：头部动作 + 多轮汇总 + 失败判据 + 逐轮卡片 + 基线对比。 */
export default function RunDetail({ run, baselineId, onRunChanged }: Props) {
  const [reps, setReps] = useState<EvalRunRepetition[] | null>(null);
  const [error, setError] = useState("");
  const [baselineBusy, setBaselineBusy] = useState(false);
  const [compare, setCompare] = useState<{
    loading: boolean;
    error: string;
    data: EvalRunCompareResponse | null;
  }>({ loading: false, error: "", data: null });

  const loadReps = useCallback(async (runId: number) => {
    try {
      const resp = await api.getEvalRunRepetitions(runId);
      setReps(resp.repetitions ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取轮次明细失败");
      setReps([]);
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

  useEffect(() => {
    if (run.status === "running") return;
    void loadReps(run.id);
    // 已记录对比对象的，展开就直接带上 diff
    const base = run.baseline_of ?? run.compared_to_run_id;
    if (run.status === "done" && base && base !== run.id) void loadCompare(base, run.id);
  }, [run.id, run.status, run.baseline_of, run.compared_to_run_id, loadReps, loadCompare]);

  const markBaseline = async () => {
    setBaselineBusy(true);
    setError("");
    try {
      const resp = await api.setEvalRunBaseline(run.id);
      onRunChanged(resp.run ?? run);
    } catch (err) {
      setError(err instanceof Error ? err.message : "标基线失败");
    } finally {
      setBaselineBusy(false);
    }
  };

  const evaluatorMap = new Map((run.evaluators ?? []).map((item) => [item.id, item]));
  const feedbackNameMap = new Map((run.evaluators ?? []).map((item) => [item.feedback_key, item.name]));

  return (
    <div className="evc-report">
      <div className="evc-report__head">
        <span className="evc-mono">#{run.id}</span>
        <span className={`adm-state adm-state--${run.status === "failed" ? "bad" : "ok"}`}>
          <i className="adm-state__dot" />
          {RUN_STATUS_LABEL[run.status] ?? run.status}
        </span>
        <span
          className="evc-muted"
          title="一轮 = 用例跑一遍，每轮独立跑 agent 并由所有裁判各判一次"
        >
          {fmtTime(run.ran_at)} · {run.repetitions} 轮
        </span>
        <span className="evc-spacer" />
        {baselineId === run.id ? (
          <span className="evc-chip">基线</span>
        ) : (
          <button
            type="button"
            className="evc-linkbtn"
            onClick={() => void markBaseline()}
            disabled={baselineBusy}
          >
            标为基线
          </button>
        )}
        {baselineId && baselineId !== run.id ? (
          <button
            type="button"
            className="evc-linkbtn"
            onClick={() => void loadCompare(baselineId, run.id)}
            disabled={compare.loading}
          >
            与基线对比
          </button>
        ) : null}
      </div>

      {error ? <p className="evc-error">{error}</p> : null}
      {run.status === "failed" ? (
        <div className="evc-runfail">
          <b>运行失败 · #{run.id}</b>
          <span>{run.error || "后端没有返回失败原因。"}</span>
        </div>
      ) : null}

      <SummaryBlock run={run} />

      {run.summary && run.summary.failure_top.length > 0 ? (
        <div className="evc-failtop">
          <div className="evc-failtop__head">
            <span className="evc-sec__label">失败判据</span>
            <span className="evc-muted">按失败轮次排序 · 右边是失败轮数</span>
          </div>
          {run.summary.failure_top.map((item, index) => (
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

      {run.status === "running" ? (
        <p className="evc-muted">运行中，跑完后刷新看明细。</p>
      ) : reps === null ? (
        <p className="evc-muted">读取轮次明细…</p>
      ) : reps.length === 0 ? (
        <p className="evc-muted">这次运行没有轮次记录。</p>
      ) : (
        <div className="evc-reps">
          {reps.map((rep) => (
            <RoundCard
              key={rep.id}
              rep={rep}
              run={run}
              total={run.repetitions}
              evaluatorMap={evaluatorMap}
              onRescored={(next) =>
                setReps((prev) => (prev ?? []).map((item) => (item.id === next.id ? next : item)))
              }
            />
          ))}
        </div>
      )}

      {compare.loading ? <p className="evc-muted">读取基线对比…</p> : null}
      {compare.error ? <p className="evc-error">{compare.error}</p> : null}
      {compare.data ? <CompareBlock data={compare.data} /> : null}
    </div>
  );
}
