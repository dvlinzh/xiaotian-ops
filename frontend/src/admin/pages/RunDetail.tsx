// 评测体系 · 一次运行的完整明细：多轮汇总、失败判据、逐轮卡片（对话 / trace / 评判结果）、基线对比。
// 从 ExampleCard 的 Run 区搬出，Dataset 页 Runs 页签的行展开用；用例卡片里只留运行记录。
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type {
  EvalCheck,
  EvalEvaluatorSnapshot,
  EvalFeedback,
  EvalNodePromptVersion,
  EvalRun,
  EvalRunCompareResponse,
  EvalRunRepetition,
} from "../../types";
import "./evalset.css";

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

export const RUN_STATUS_LABEL: Record<string, string> = {
  running: "运行中",
  done: "完成",
  failed: "失败",
};

/** 四态语义色：通过绿、不通过橙、不确定蓝、错误红 */
const FEEDBACK_TONE: Record<string, "pass" | "fail" | "unsure" | "error"> = {
  通过: "pass",
  不通过: "fail",
  不确定: "unsure",
  错误: "error",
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

/** 一轮对话：每一句都是气泡，顾客在左、客服在右，本轮输入/回复带标注，始终展示 */
function DialogBlock({ rep }: { rep: EvalRunRepetition }) {
  const history = (rep.input?.history ?? []).filter((turn) => turn.text.trim());
  const message = (rep.input?.message ?? "").trim();
  const reply = (rep.reply ?? "").trim();
  const turns = [
    ...history.map((turn) => ({ role: turn.role, text: turn.text, meta: "" })),
    ...(message ? [{ role: "customer", text: message, meta: " · 本轮输入" }] : []),
    ...(reply ? [{ role: "agent", text: reply, meta: " · 本轮回复" }] : []),
  ];
  if (turns.length === 0) return <p className="evc-muted">没有对话记录。</p>;
  return (
    <div className="evc-dialog">
      {turns.map((turn, index) => {
        const byAgent = turn.role !== "customer" && turn.role !== "user";
        return (
          <div className={`msg ${byAgent ? "msg--ai" : "msg--guest"}`} key={`${turn.role}-${index}`}>
            {turn.text}
            <span className="msg__meta">
              {byAgent ? "客服" : "顾客"}
              {turn.meta}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/** 多轮汇总：只给测试层指标，不给单一整体判定、不给分数；单轮只有逐项判断，不出统计 */
function SummaryBlock({ run }: { run: EvalRun }) {
  const summary = run.summary;
  if (!summary || run.repetitions <= 1) return null;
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

/** 一条判据：结果 + 判据文字一行内聚，注释与证据在下 */
function CritRow({ check }: { check: EvalCheck }) {
  return (
    <li className="evc-crit">
      <div className="evc-crit__row">
        <span className="evc-crit__result" data-tone={CHECK_TONE[check.result] ?? "warn"}>
          {CHECK_LABEL[check.result] ?? check.result}
        </span>
        <span className="evc-crit__text">{check.criterion}</span>
        <span className="evc-crit__tags">
          <span className="evc-tag">{check.level === "assert" ? "判定" : "记录"}</span>
          {check.critical ? <span className="evc-tag evc-tag--critical">关键</span> : null}
          {check.class ? <code className="evc-code">{check.class}</code> : null}
        </span>
      </div>
      {check.note ? <span className="evc-crit__note">{check.note}</span> : null}
      {check.evidence != null ? (
        <span className="evc-crit__evidence">证据：{fmtEvidence(check.evidence)}</span>
      ) : null}
    </li>
  );
}

/** 一个评估器一条判决：问题行暖底在前、通过行绿底在后；默认折叠，有问题的默认展开。 */
function FeedbackRow({
  feedback,
  evaluator,
  onCorrected,
}: {
  feedback: EvalFeedback;
  evaluator?: EvalEvaluatorSnapshot;
  /** 纠正提交成功后（已落 human 反馈并攒进用例参考示例），交回父级刷新 */
  onCorrected: () => Promise<void> | void;
}) {
  const [open, setOpen] = useState(feedback.value !== "通过");
  const [passOpen, setPassOpen] = useState(false);
  const [correctOpen, setCorrectOpen] = useState(false);
  const [correctValue, setCorrectValue] = useState<"通过" | "不通过" | "不确定">("不通过");
  const [correctReason, setCorrectReason] = useState("");
  const [correctBusy, setCorrectBusy] = useState(false);
  const [correctError, setCorrectError] = useState("");
  const isRule = evaluator?.type === "code";
  const failed = feedback.checks.filter((check) => check.result !== "pass");
  const passed = feedback.checks.filter((check) => check.result === "pass");
  const peek =
    failed[0]?.criterion ||
    feedback.comment ||
    (feedback.checks.length > 0 ? `${feedback.checks.length} 条判据通过` : "无判据");

  const submitCorrection = async () => {
    if (!correctReason.trim()) {
      setCorrectError("请写一句纠正理由");
      return;
    }
    setCorrectBusy(true);
    setCorrectError("");
    try {
      await api.correctEvalFeedback(feedback.id, {
        value: correctValue,
        explanation: correctReason.trim(),
      });
      setCorrectOpen(false);
      setCorrectReason("");
      await onCorrected();
    } catch (err) {
      setCorrectError(err instanceof Error ? err.message : "纠正失败");
    } finally {
      setCorrectBusy(false);
    }
  };
  return (
    <article
      className={`evc-fb is-${FEEDBACK_TONE[feedback.value] ?? "muted"}${open ? " is-open" : ""}`}
    >
      <button type="button" className="evc-fb__head" onClick={() => setOpen((prev) => !prev)} aria-expanded={open}>
        <StateChip value={feedback.value} />
        <span className="evc-fb__name">{evaluator?.name ?? feedback.feedback_key}</span>
        <span className="evc-fb__type">{isRule ? "规则" : evaluator ? "模型" : "评估器"}</span>
        {feedback.critical_hit ? <span className="evc-flag">红线</span> : null}
        {feedback.rescore_of != null ? <span className="evc-chip">重判</span> : null}
        <span className="evc-fb__peek" title={peek}>{peek}</span>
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
            <ul className="evc-crits">
              {failed.map((check, index) => (
                <CritRow check={check} key={`${check.criterion}-${index}`} />
              ))}
            </ul>
          ) : null}
          {passed.length > 0 ? (
            <>
              <button type="button" className="evc-linkbtn" onClick={() => setPassOpen((prev) => !prev)}>
                {passOpen ? "收起通过的判据" : `${passed.length} 条判据通过`}
              </button>
              {passOpen ? (
                <ul className="evc-crits">
                  {passed.map((check, index) => (
                    <CritRow check={check} key={`${check.criterion}-${index}`} />
                  ))}
                </ul>
              ) : null}
            </>
          ) : null}
          <div className="evc-fb__foot">
            <span className="evc-muted">
              {feedback.feedback_key} · 批次 {feedback.batch}
            </span>
            <span className="evc-spacer" />
            {feedback.source === "human" ? (
              <span className="evc-chip" title={feedback.reviewer ? `纠正人 ${feedback.reviewer}` : undefined}>
                人工纠正
              </span>
            ) : (
              <button
                type="button"
                className="evc-linkbtn evc-fb__correct"
                onClick={() => setCorrectOpen((prev) => !prev)}
              >
                纠错
              </button>
            )}
          </div>
          {correctOpen ? (
            <div className="evc-correct">
              <select
                className="adm-input"
                value={correctValue}
                onChange={(event) => setCorrectValue(event.target.value as typeof correctValue)}
              >
                <option value="通过">通过</option>
                <option value="不通过">不通过</option>
                <option value="不确定">不确定</option>
              </select>
              <input
                className="adm-input"
                value={correctReason}
                placeholder="纠正理由（会攒进用例参考示例）"
                onChange={(event) => setCorrectReason(event.target.value)}
              />
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--primary"
                disabled={correctBusy}
                onClick={() => void submitCorrection()}
              >
                {correctBusy ? "提交中…" : "提交"}
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--sm adm-btn--ghost"
                onClick={() => {
                  setCorrectOpen(false);
                  setCorrectError("");
                }}
              >
                取消
              </button>
              {correctError ? <span className="evc-error">{correctError}</span> : null}
            </div>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}

/** 运行信息：总耗时、节点耗时、token、首次响应，一条紧凑带 */
function RunInfo({ rep }: { rep: EvalRunRepetition }) {
  const cells: { key: string; label: string; value: string }[] = [
    {
      key: "total",
      label: "总耗时",
      value: fmtMs((rep.agent_ms || 0) + (rep.judge_ms || 0)),
    },
    {
      key: "nodes",
      label: "节点耗时",
      value: rep.nodes.map((node) => `${node.name} ${fmtMs(node.ms ?? 0)}`).join(" · "),
    },
    {
      key: "tokens",
      label: "token",
      value: `输入 ${rep.prompt_tokens} · 输出 ${rep.completion_tokens}`,
    },
    { key: "first", label: "首次响应时间", value: fmtMs(rep.agent_ms || 0) },
  ];
  return (
    <div className="evc-metrics">
      {cells
        .filter((cell) => cell.value.trim())
        .map((cell) => (
          <div className="evc-metrics__cell" key={cell.key}>
            <span className="evc-metrics__k">{cell.label}</span>
            <span className="evc-metrics__v">{cell.value}</span>
          </div>
        ))}
    </div>
  );
}

/** 配置信息：4 个节点当时的模型配置与提示词版本，提示词正文展开占整行 */
function NodeConfigs({ run }: { run: EvalRun }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const [promptStore, setPromptStore] = useState<Record<string, EvalNodePromptVersion[]>>({});
  const snapshot = run.config_snapshot;
  const nodeConfigs = snapshot?.node_configs ?? {};

  // 正文按版本从配置接口取；找那次运行用的版本，找不到再回落快照留档
  useEffect(() => {
    let cancelled = false;
    api
      .getEvalRunConfig(run.case_id)
      .then((resp) => {
        if (!cancelled) {
          setPromptStore(
            Object.fromEntries((resp.nodes ?? []).map((node) => [node.node_id, node.prompts ?? []])),
          );
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [run.case_id]);

  const nodes = ["safety", "route", "think", "respond"].map((id) => {
    const cfg = nodeConfigs[id];
    const version = cfg?.prompt_version || snapshot?.prompt_versions?.[id] || "";
    const body =
      cfg?.prompt_body ||
      (promptStore[id] ?? []).find((item) => item.version === version)?.body ||
      "";
    return {
      id,
      label: NODE_LABELS[id] ?? id,
      modelLine: cfg
        ? `${cfg.model || "未配置"} · 温度 ${cfg.temperature} · 上限 ${cfg.max_tokens} · 超时 ${cfg.timeout_s}s`
        : snapshot?.model
          ? `${snapshot.model} · 温度 ${snapshot.temperature ?? "节点默认"}`
          : "",
      version,
      body,
    };
  });
  const open = nodes.find((node) => node.id === openId) ?? null;
  return (
    <>
      <div className="evc-basedata">
        {nodes.map((node) =>
          node.modelLine || node.version ? (
            <div className="evc-basedata__item" key={node.id}>
              <span className="evc-basedata__k">{node.label}</span>
              {node.modelLine ? <span className="evc-basedata__v">{node.modelLine}</span> : null}
              <span className="evc-basedata__v">
                提示词 {node.version || "—"}
                <button
                  type="button"
                  className="evc-linkbtn"
                  onClick={() => setOpenId((prev) => (prev === node.id ? null : node.id))}
                >
                  {openId === node.id ? "收起正文" : "查看正文"}
                </button>
              </span>
            </div>
          ) : null,
        )}
      </div>
      {open ? (
        <div className="evc-promptbox">
          <p className="evc-basedata__k">
            {open.label} · 提示词 {open.version || "—"}
          </p>
          <div className="evc-prompt">
            {open.body || "这个版本的正文没有留存，去配置 · LLM 节点页看当前版本。"}
          </div>
        </div>
      ) : null}
    </>
  );
}

/** 一轮结果：上半原始对话 / trace / 基础数据，下半裁判评判（失败在前默认展开，通过在后默认折叠）。 */
function RoundCard({
  rep,
  run,
  total,
  evaluatorMap,
  onRescored,
  onRefresh,
}: {
  rep: EvalRunRepetition;
  run: EvalRun;
  total: number;
  evaluatorMap: Map<string, EvalEvaluatorSnapshot>;
  onRescored: (rep: EvalRunRepetition) => void;
  /** 人工纠错后重新拉轮次明细 */
  onRefresh: () => Promise<void> | void;
}) {
  const [batch, setBatch] = useState<number | null>(null);
  const [rescoreOpen, setRescoreOpen] = useState(false);
  const [rescoreIds, setRescoreIds] = useState<string[]>([]);
  const [rescoring, setRescoring] = useState(false);
  const [error, setError] = useState("");
  const [flash, setFlash] = useState("");
  // 判决分两页看：不通过（含不确定/错误）在前，通过在后
  const [judgeTab, setJudgeTab] = useState<"bad" | "ok">("bad");
  // 单轮直接展开逐个看；多轮时失败的展开、通过的收起，一眼扫完
  const [open, setOpen] = useState(
    total <= 1 || rep.verdict === "不通过" || rep.verdict === "错误",
  );

  const info = batchInfoOf(rep);
  const activeBatch = batch ?? info.latest;
  const feedbacks = rep.feedbacks
    .filter((item) => item.batch === activeBatch)
    .sort((a, b) => (JUDGE_RANK[a.value] ?? 9) - (JUDGE_RANK[b.value] ?? 9));
  const okCount = feedbacks.filter((item) => item.value === "通过").length;
  const problemCount = feedbacks.length - okCount;
  const shown = feedbacks.filter((item) =>
    judgeTab === "ok" ? item.value === "通过" : item.value !== "通过",
  );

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
        <span className="evc-spacer" />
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
        {/* 左：原始对话 + 基础数据 */}
        <div className="evc-rcard__top">
          <div className="evc-rcard__labelrow">
            <span className="evc-rcard__label">原始对话</span>
          </div>
          <DialogBlock rep={rep} />
          <div className="evc-rcard__labelrow evc-rcard__labelrow--section">
            <span className="evc-rcard__label">运行信息</span>
          </div>
          <RunInfo rep={rep} />
          <div className="evc-rcard__labelrow evc-rcard__labelrow--section">
            <span className="evc-rcard__label">配置信息</span>
          </div>
          <NodeConfigs run={run} />
        </div>

        {/* 右：裁判判决，不通过 / 通过 分页切换 */}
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
            <span className="evc-spacer" />
            <span className="evc-batchbar">
              <button
                type="button"
                className={`evc-batch${judgeTab === "bad" ? " is-active" : ""}`}
                onClick={() => setJudgeTab("bad")}
              >
                不通过 {problemCount}
              </button>
              <button
                type="button"
                className={`evc-batch${judgeTab === "ok" ? " is-active" : ""}`}
                onClick={() => setJudgeTab("ok")}
              >
                通过 {okCount}
              </button>
            </span>
          </div>

          <div className="evc-fbs">
            {flash ? <p className="evc-flash">{flash}</p> : null}
            {shown.length > 0 ? (
              shown.map((item) => (
                <FeedbackRow
                  key={item.id}
                  feedback={item}
                  evaluator={evaluatorMap.get(item.evaluator_id)}
                  onCorrected={async () => {
                    await onRefresh();
                    setFlash("已攒进用例参考示例");
                  }}
                />
              ))
            ) : (
              <p className="evc-muted">没有{judgeTab === "ok" ? "通过" : "不通过"}的判决。</p>
            )}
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
              <div>
                <span className="evc-compare__side">基线</span>
                <div className="evc-compare__reply evc-compare__reply--base">{round.base_reply || "（空）"}</div>
              </div>
              <div>
                <span className="evc-compare__side">本次</span>
                <div className="evc-compare__reply evc-compare__reply--target">
                  {round.target_reply || "（空）"}
                </div>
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

      {run.repetitions > 1 ? <SummaryBlock run={run} /> : null}

      {/* 单轮逐条看判决就行；按轮次统计的失败判据只在多轮时有意义 */}
      {run.repetitions > 1 && run.summary && run.summary.failure_top.length > 0 ? (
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
              onRefresh={() => loadReps(run.id)}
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
