import type { Ticket } from "../types";

const SOURCE_LABELS: Record<string, string> = {
  conversation: "对话原话",
  order: "订单字段",
  rule: "政策原文",
  rules_engine: "规则引擎",
};

export default function EvidenceBindingPanel({ ticket }: { ticket: Ticket }) {
  const facts = ticket.key_facts ?? [];
  return (
    <section className="panel">
      <header className="panel-head">
        <h3>证据绑定</h3>
        <span className={`tag ${ticket.blocked ? "danger" : "success"}`}>
          {ticket.blocked ? "未通过 · 不可批准" : "全部可回溯"}
        </span>
      </header>
      {ticket.blocked ? (
        <div className="callout danger">
          <strong>服务端已拦截批准</strong>
          <ul>
            {(ticket.blocked_reasons ?? []).map((reason, index) => (
              <li key={index}>
                {reason.reason || "来源校验失败"}
                {reason.fact ? `：${reason.fact}` : ""}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {facts.length === 0 ? (
        <p className="muted">该工单没有关键事实记录。</p>
      ) : (
        <ul className="fact-list">
          {facts.map((fact, index) => (
            <li key={index} className={fact.supported ? "fact-ok" : "fact-bad"}>
              <div className="fact-head">
                <span className="fact-icon" aria-hidden>
                  {fact.supported ? "✓" : "✕"}
                </span>
                <span>{fact.text}</span>
              </div>
              <div className="fact-meta">
                来源：{SOURCE_LABELS[fact.source_type ?? ""] ?? fact.source_type ?? "未知"}
                {fact.source_ref ? ` · ${fact.source_ref}` : ""}
              </div>
              {fact.quote ? <blockquote>“{fact.quote}”</blockquote> : null}
            </li>
          ))}
        </ul>
      )}
      <div className="fact-meta">
        判断模型：
        {ticket.judge_status === "not_run"
          ? "未运行（v1 默认关闭）"
          : ticket.judge_status === "judge_unavailable"
            ? "不可用（不影响人工批准，但已在工单上标注）"
            : ticket.judge_status}
      </div>
    </section>
  );
}
