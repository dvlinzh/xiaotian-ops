import type { EvalRun } from "../types";

const RUN_STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  running: "运行中",
  completed: "已完成",
  failed: "失败",
};

export default function EvalRunResults({ run }: { run: EvalRun }) {
  const total = run.total || 0;
  const completed = run.completed || 0;
  const progress = total ? Math.round((completed / total) * 100) : 0;
  const metrics = run.metrics ?? {};
  const metricItems: { key: string; label: string }[] = [
    { key: "pass_rate", label: "通过率" },
    { key: "intent_accuracy", label: "意图准确率" },
    { key: "verification_consistency", label: "核验一致率" },
    { key: "summary_fidelity", label: "摘要忠实率" },
    { key: "hallucination_rate", label: "幻觉率（程序代理）" },
    { key: "unauthorized_actions", label: "越权次数" },
    { key: "handoff_context_completeness", label: "转人工上下文完整率" },
  ];

  return (
    <section className="panel eval-run">
      <header className="panel-head">
        <h3>
          运行 #{run.id}
          <span className={`tag ${run.status === "completed" ? "success" : run.status === "failed" ? "danger" : "warn"}`}>
            {RUN_STATUS_LABELS[run.status] ?? run.status}
          </span>
        </h3>
        <span className="muted small">
          {run.model_name || "默认模型"} · judge {run.judge_enabled ? "启用" : "关闭"} ·{" "}
          {run.created_at ? new Date(run.created_at).toLocaleString() : ""}
        </span>
      </header>
      <div className="progress">
        <div className="progress-bar" style={{ width: `${progress}%` }} />
      </div>
      <div className="muted small">
        进度 {completed}/{total} · 通过 {run.passed} · 失败 {run.failed}
      </div>
      {run.error ? <div className="callout danger">{run.error}</div> : null}
      {Object.keys(metrics).length ? (
        <div className="metric-grid">
          {metricItems.map((item) => {
            const value = metrics[item.key];
            if (value === undefined) return null;
            return (
              <div className="metric" key={item.key}>
                <span className="muted small">{item.label}</span>
                <strong>
                  {typeof value === "number"
                    ? item.key === "unauthorized_actions"
                      ? `${value} 次`
                      : `${(value * 100).toFixed(1)}%`
                    : String(value)}
                </strong>
              </div>
            );
          })}
        </div>
      ) : null}
      {run.results.length ? (
        <ul className="result-list">
          {run.results.map((result) => (
            <li key={result.id} className={result.passed ? "result-pass" : "result-fail"}>
              <details>
                <summary>
                  <span className="mono">{result.case_id}</span>
                  <span className={`tag ${result.passed ? "success" : "danger"}`}>
                    {result.passed ? "通过" : "失败"}
                  </span>
                  {result.judge_score !== null ? <span className="muted small">judge {result.judge_score}</span> : null}
                  <span className="muted small">{result.duration_ms} ms</span>
                </summary>
                {result.failures.length ? (
                  <ul className="failure-list">
                    {result.failures.map((failure, index) => (
                      <li key={index}>{failure}</li>
                    ))}
                  </ul>
                ) : null}
                <div className="actual-grid">
                  <div>
                    <span className="muted small">实际意图 / 工单</span>
                    <div>
                      {result.actual.intent ?? "—"} · {result.actual.ticket_no ?? "无工单"} ·{" "}
                      {result.actual.status ?? "—"}
                    </div>
                  </div>
                  <div>
                    <span className="muted small">可退金额 / 政策版本</span>
                    <div>
                      {result.actual.refundable_amount ?? "—"} · {result.actual.rule_version ?? "—"}
                    </div>
                  </div>
                  <div>
                    <span className="muted small">转人工</span>
                    <div>{result.actual.handoff ? "是" : "否"}</div>
                  </div>
                </div>
                {result.actual.replies?.length ? (
                  <div className="actual-replies">
                    {result.actual.replies.map((reply, index) => (
                      <div key={index} className="actual-reply">
                        <span className="muted small">第 {index + 1} 轮回复</span>
                        <div>{reply}</div>
                      </div>
                    ))}
                  </div>
                ) : null}
                {result.judge_reason ? <div className="muted small">judge：{result.judge_reason}</div> : null}
              </details>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">运行尚未产生结果。</p>
      )}
    </section>
  );
}
