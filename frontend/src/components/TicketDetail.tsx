import { useState } from "react";

import { dueText, formatTime, maskName, maskPhone } from "../format";
import type { Message, Ticket } from "../types";
import AuditTimeline from "./AuditTimeline";
import EvidenceBindingPanel from "./EvidenceBindingPanel";
import StatusBadge from "./StatusBadge";

const CLOSE_REASONS: { value: string; label: string }[] = [
  { value: "refunded", label: "已退款" },
  { value: "rejected", label: "已拒绝" },
  { value: "customer_withdrew", label: "顾客撤回" },
  { value: "duplicate", label: "重复工单" },
  { value: "unreachable", label: "联系不上" },
  { value: "other", label: "其他" },
];

const CLOSE_REASON_LABELS: Record<string, string> = Object.fromEntries(
  CLOSE_REASONS.map((item) => [item.value, item.label]),
);

const EVIDENCE_LABELS: Record<string, string> = {
  none: "无需材料",
  requested: "材料待补",
  provided: "材料已提供",
  asked_once_not_provided: "追问一次仍未提供",
  suspected_fabrication: "疑似编造",
};

function zeroRefundConclusion(status: string): string {
  if (["new", "in_review", "evidence_needed"].includes(status)) {
    return "按规则暂不可退，例外待人工核对";
  }
  if (status === "escalated") return "按规则暂不可退，已转主管";
  if (status === "refund_pending") return "按规则暂不可退，已批准待人工处理";
  if (status === "refunded") return "按规则暂不可退，退款流程已完成";
  if (status === "rejected") return "按规则暂不可退，申请已拒绝";
  if (status === "closed") return "按规则暂不可退，工单已关闭";
  return "按规则暂不可退";
}

export interface ActionPayload {
  action: string;
  note?: string;
  close_reason?: string;
  rule_confirmed?: boolean;
}

interface Props {
  ticket: Ticket;
  conversation: Message[];
  canSupervise: boolean;
  busy: boolean;
  error: string;
  onAction: (payload: ActionPayload) => void;
  onDownload: (fileId: string, filename: string) => void;
}

export default function TicketDetail({
  ticket,
  conversation,
  canSupervise,
  busy,
  error,
  onAction,
  onDownload,
}: Props) {
  const [note, setNote] = useState("");
  const [closeReason, setCloseReason] = useState("other");
  const [showConversation, setShowConversation] = useState(false);
  const [ruleConfirmed, setRuleConfirmed] = useState(false);
  const closeReasons =
    ticket.status === "refunded"
      ? CLOSE_REASONS
      : CLOSE_REASONS.filter((item) => item.value !== "refunded");
  // 顾客撤回/关闭后展示关闭原因：优先工单字段，其次审计事件。
  const closedEvent = [...(ticket.events || [])]
    .reverse()
    .find(
      (event) =>
        event.action === "close" ||
        event.action === "bot_withdraw" ||
        event.after === "closed",
    );
  const closeReasonText =
    CLOSE_REASON_LABELS[ticket.close_reason ?? ""] ??
    CLOSE_REASON_LABELS[closedEvent?.note ?? ""] ??
    (closedEvent?.action === "bot_withdraw"
      ? closedEvent.note?.trim()
        ? `顾客撤回 · ${closedEvent.note.trim()}`
        : "顾客撤回"
      : closedEvent?.note || "");

  const submit = (action: string) => {
    onAction({
      action,
      note,
      close_reason: action === "close" ? closeReason : undefined,
      rule_confirmed: action === "approve" ? ruleConfirmed : undefined,
    });
    setNote("");
  };

  const actions: { action: string; label: string; tone: string; disabled?: boolean; title?: string }[] = [];
  if (ticket.status === "new") actions.push({ action: "open", label: "接单并开始核对", tone: "primary" });
  if (ticket.status === "in_review") {
    actions.push({
      action: "approve",
      label: "批准退款",
      tone: "primary",
      disabled: ticket.blocked || !ruleConfirmed,
      title: ticket.blocked
        ? "证据绑定未通过，服务端会拒绝批准"
        : !ruleConfirmed
          ? "请先勾选「已核对规则与政策版本」"
          : "",
    });
    actions.push({ action: "request_evidence", label: "要求补材料", tone: "ghost" });
    actions.push({ action: "escalate", label: "转主管", tone: "ghost" });
    actions.push({ action: "reject", label: "拒绝", tone: "danger" });
  }
  if (ticket.status === "evidence_needed") {
    actions.push({ action: "evidence_provided", label: "材料已补齐", tone: "primary" });
    actions.push({ action: "escalate", label: "转主管", tone: "ghost" });
  }
  if (ticket.status === "escalated") {
    if (canSupervise) {
      actions.push({
        action: "approve",
        label: "主管批准",
        tone: "primary",
        disabled: ticket.blocked || !ruleConfirmed,
        title: ticket.blocked
          ? "证据绑定未通过，服务端会拒绝批准"
          : !ruleConfirmed
            ? "请先勾选「已核对规则与政策版本」"
            : "",
      });
      actions.push({ action: "reject", label: "主管拒绝", tone: "danger" });
    } else {
      actions.push({ action: "escalate", label: "等待主管处理", tone: "ghost", disabled: true });
    }
  }
  if (ticket.status === "refund_pending") {
    actions.push({ action: "execute", label: "确认已手动退款", tone: "primary" });
  }
  if (ticket.status !== "closed") {
    actions.push({ action: "close", label: "关闭工单", tone: "ghost" });
  }

  return (
    <section className="detail">
      <header className="detail-head">
        <div>
          <div className="detail-title">
            <span className="mono ticket-no">{ticket.ticket_no}</span>
            <StatusBadge status={ticket.status} />
            {ticket.priority !== "normal" ? <span className="tag warn">优先</span> : null}
          </div>
          <div className="muted small">
            创建 {formatTime(ticket.created_at)} · 负责人 {ticket.assignee_name ?? "未分配"} ·
            工单来源 {ticket.source === "wecom" ? "企业微信" : ticket.source === "phone" ? "电话" : ticket.session_id ? "bot 会话" : "人工建单"} ·
            意图 {ticket.intent}
            {ticket.overdue ? <span className="text-danger"> · 已超时</span> : null}
          </div>
        </div>
        <div className="detail-amount">
          <span className="muted small">可退金额</span>
          <strong>¥{ticket.refundable_amount.toFixed(2)}</strong>
          {ticket.refundable_amount <= 0 && ticket.rule_evidence_required ? (
            <span className="muted small">{zeroRefundConclusion(ticket.status)}</span>
          ) : null}
        </div>
      </header>

      {error ? <div className="callout danger">{error}</div> : null}

      {ticket.status === "closed" ? (
        <div className="callout">
          <strong>工单已关闭</strong>
          {closeReasonText ? ` · ${closeReasonText}` : ""}
          {ticket.closed_at ? ` · ${formatTime(ticket.closed_at)}` : ""}
          <div className="muted small">订单未受影响，如需办理可重新提交退款申请。</div>
        </div>
      ) : null}

      <div className="sla-strip">
        <span>
          首响截止 {formatTime(ticket.first_response_due_at)} · {dueText(ticket.first_response_due_at).text}
        </span>
        <span>
          处理截止 {formatTime(ticket.resolve_due_at)} ·{" "}
          <span className={dueText(ticket.resolve_due_at).overdue ? "text-danger" : ""}>
            {dueText(ticket.resolve_due_at).text}
          </span>
        </span>
        <span>接单 {formatTime(ticket.assigned_at)}</span>
      </div>

      <div className="detail-grid">
        <section className="panel">
          <h3>客户与订单</h3>
          <dl className="kv">
            <dt>顾客</dt>
            <dd>{maskName(ticket.customer_name)}</dd>
            <dt>手机号</dt>
            <dd className="mono">{maskPhone(ticket.customer_phone)}</dd>
            <dt>订单号</dt>
            <dd className="mono">{ticket.order_no}</dd>
            <dt>产品</dt>
            <dd>{ticket.product_name}</dd>
            <dt>出行时间</dt>
            <dd>{formatTime(ticket.travel_time)}</dd>
            <dt>实付</dt>
            <dd>¥{ticket.paid_amount.toFixed(2)}</dd>
            <dt>顾客原话</dt>
            <dd>{ticket.customer_request}</dd>
            <dt>规范诉求</dt>
            <dd>{ticket.normalized_request || "—"}</dd>
            {ticket.uncertainty_flags.length ? (
              <>
                <dt>AI 不确定点</dt>
                <dd className="text-warn">{ticket.uncertainty_flags.join("；")}</dd>
              </>
            ) : null}
          </dl>
        </section>

        <section className="panel">
          <h3>规则与政策</h3>
          <dl className="kv">
            <dt>规则编号</dt>
            <dd className="mono">{ticket.rule_id ?? "—"}</dd>
            <dt>规则来源</dt>
            <dd>{ticket.rule_source || "工单规则快照"}</dd>
            <dt>快照时间</dt>
            <dd>{formatTime(ticket.created_at)}</dd>
            <dt>规则原文</dt>
            <dd>{ticket.policy_text || "—"}</dd>
            <dt>材料要求</dt>
            <dd>
              {ticket.rule_evidence_required
                ? `需要（${(ticket.rule_evidence_types || []).join("、") || "见条款"}）`
                : "无需"}
            </dd>
          </dl>
        </section>
      </div>

      <EvidenceBindingPanel ticket={ticket} />

      <section className="panel">
        <h3>AI 摘要</h3>
        <p>{ticket.summary || "暂无摘要"}</p>
        {ticket.handoff_summary ? (
          <div className="callout">
            <strong>转人工情况摘要</strong>
            <pre className="pre-wrap">{ticket.handoff_summary}</pre>
          </div>
        ) : null}
        <div className="muted small">
          材料状态：{EVIDENCE_LABELS[ticket.evidence_status] ?? ticket.evidence_status}
        </div>
      </section>

      {ticket.supplements.length ? (
        <section className="panel">
          <h3>工单补充</h3>
          <ul className="supplement-list">
            {ticket.supplements.map((item) => (
              <li key={item.id}>
                <div className="supplement-head">
                  <span className="mono">{item.supplement_no}</span>
                  <span className="muted small">
                    {item.source === "customer" ? "顾客" : item.source} · {formatTime(item.created_at)}
                  </span>
                </div>
                <div>{item.content}</div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="panel">
        <h3>证明材料</h3>
        {ticket.evidence_notes ? (
          <div className="callout">
            <strong>提取文字 / 顾客补充</strong>
            <pre className="pre-wrap">{ticket.evidence_notes}</pre>
          </div>
        ) : null}
        {ticket.evidence_items.length === 0 ? (
          <p className="muted">暂无材料</p>
        ) : (
          <ul className="evidence-list">
            {ticket.evidence_items.map((item, index) => (
              <li key={item.file_id ?? index}>
                <span>
                  {item.file_name ?? item.note ?? "材料"}
                  {item.note && item.file_name ? `（${item.note}）` : ""}
                </span>
                {item.file_id ? (
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => onDownload(item.file_id as string, item.file_name ?? "材料")}
                  >
                    下载
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel">
        <div className="panel-head">
          <h3>完整对话</h3>
          <button type="button" className="link-button" onClick={() => setShowConversation((v) => !v)}>
            {showConversation ? "收起" : "查看完整对话"}
          </button>
        </div>
        {showConversation ? (
          conversation.length ? (
            <ul className="conversation-log">
              {conversation.map((message, index) => (
                <li key={index} className={message.role === "user" ? "user" : "bot"}>
                  <span className="muted small">
                    {message.role === "user" ? "顾客" : message.role === "agent" ? "人工" : "bot"} ·{" "}
                    {formatTime(message.created_at)}
                  </span>
                  <div>{message.content}</div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">没有关联的对话记录（人工建单）。</p>
          )
        ) : null}
      </section>

      <section className="panel">
        <h3>审计时间线</h3>
        <AuditTimeline events={ticket.events} />
      </section>

      <section className="panel actions-panel">
        <h3>操作</h3>
        <textarea
          value={note}
          rows={2}
          placeholder="备注（批准/拒绝/转主管时写入审计）"
          onChange={(event) => setNote(event.target.value)}
        />
        {actions.some((item) => item.action === "close") ? (
          <label className="inline-field">
            关闭原因
            <select value={closeReason} onChange={(event) => setCloseReason(event.target.value)}>
              {closeReasons.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        {actions.some((item) => item.action === "approve") ? (
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={ruleConfirmed}
              onChange={(event) => setRuleConfirmed(event.target.checked)}
            />
            已核对订单、可退金额与政策版本（批准前必选）
          </label>
        ) : null}
        <div className="action-row">
          {actions.map((item) => (
            <button
              key={item.action}
              type="button"
              className={`${item.tone}-button`}
              disabled={busy || item.disabled}
              title={item.title}
              onClick={() => submit(item.action)}
            >
              {item.label}
            </button>
          ))}
        </div>
        {ticket.blocked ? (
          <div className="callout danger">证据绑定未通过：批准按钮不可用，服务端也会拒绝批准。请补齐来源或转主管。</div>
        ) : null}
      </section>
    </section>
  );
}
