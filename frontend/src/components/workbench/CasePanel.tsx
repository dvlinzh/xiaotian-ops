import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { api } from "../../api";
import type { ConversationDetail, Ticket } from "../../types";
import { serverDate } from "./listUtils";

const TICKET_STATUS: Record<string, string> = {
  new: "待处理",
  in_review: "处理中",
  evidence_needed: "待补材料",
  escalated: "已升级",
  refund_pending: "待退款",
  refunded: "已退款",
  rejected: "已拒绝",
  closed: "已关闭",
};

const HANDLING: Record<string, string> = {
  ai: "AI 接待中",
  waiting_human: "待接管",
  human: "人工接待中",
  silent: "静默",
  closed: "已关闭",
};

const CLOSE_REASONS: Record<string, string> = {
  resolved: "已解决",
  customer_withdrew: "顾客撤回",
  duplicate: "重复咨询",
  unreachable: "联系不上",
  other: "其他",
  customer_silent: "顾客沉默超时",
  customer_done: "顾客确认完成",
};

const EVENT_ACTIONS: Record<string, string> = {
  assign: "分配",
  takeover: "接管",
  handback: "交还 AI",
  reassign: "改派",
  close: "关闭",
  reopen: "重开",
  message: "人工回复",
};

const AGENT_EVENT_LABELS: Record<string, string> = {
  route_decision: "分流",
  think_decision: "决策",
  tool_call: "调用工具",
  tool_result: "工具结果",
  verify: "核对",
  respond: "生成回复",
  fact_overwrite: "事实覆盖",
  screening: "安全筛查",
  handoff: "转人工",
  pending_question_set: "追问",
  pending_question_answered: "顾客回答",
  pending_question_reasked: "再次追问",
  // 旧图事件保留映射，历史会话仍可读
  planner_decision: "计划",
  output_guard: "输出筛查",
  fact_correction: "事实更正",
  ticket_invalidated: "工单失效",
  ticket_needs_review: "工单复核",
};

// 工单状态 -> 五步进度条位置（-1 表示不落在任何一步上）
const STEP_LABELS = ["新建", "审核中", "待材料", "退款中", "已退款"];
const STEP_INDEX: Record<string, number> = {
  new: 0,
  in_review: 1,
  escalated: 1,
  evidence_needed: 2,
  refund_pending: 3,
  refunded: 4,
};

const EVIDENCE_LABELS: Record<string, string> = {
  none: "无需材料",
  requested: "材料待补",
  provided: "材料已提供",
  asked_once_not_provided: "追问一次仍未提供",
  suspected_fabrication: "疑似编造",
};

const TICKET_AUDIT_LABELS: Record<string, string> = {
  create: "创建工单",
  assign: "自动分配",
  open: "客服接单",
  request_evidence: "要求补材料",
  evidence_provided: "材料已补",
  escalate: "转主管",
  approve: "批准退款",
  reject: "拒绝",
  execute: "执行退款",
  close: "关闭工单",
  supplement: "顾客补充",
  conversation_assign: "分配归属",
  conversation_takeover: "接管会话",
  conversation_handback: "交还会话",
  conversation_reassign: "改派会话",
  conversation_close: "关闭会话",
  conversation_reopen: "重开会话",
  conversation_message: "客服消息",
  conversation_handoff: "转人工",
  conversation_reassure: "安抚回复",
  bot_withdraw: "顾客撤回",
  bot_escalate: "转主管",
  bot_request_evidence: "要求补材料",
  task_update: "任务更新",
  fact_overwrite: "事实覆盖",
};

function actorLabel(role: string): string {
  if (role === "agent") return "客服";
  if (role === "supervisor") return "主管";
  if (role === "system") return "系统";
  return role || "系统";
}

function formatDate(iso: string | null | undefined): string {
  const date = serverDate(iso);
  if (!date) return "";
  return `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")} ${String(
    date.getHours(),
  ).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

function formatDay(iso: string | null | undefined): string {
  const date = serverDate(iso);
  if (!date) return "—";
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

function money(value: number): string {
  return `¥${value.toFixed(2)}`;
}

interface Props {
  detail: ConversationDetail;
  onOpenTicket?: (ticketId: number) => void;
  actions?: ReactNode;
  showTicketLink?: boolean;
}

export default function CasePanel({ detail, onOpenTicket, actions, showTicketLink = false }: Props) {
  const brief = detail.tickets[0] ?? null;
  const order = detail.order;
  const [ticket, setTicket] = useState<Ticket | null>(null);

  // 会话详情里只有工单摘要；右栏要展示阻塞原因/规则/材料/审计，按需拉一次完整工单，
  // 只在工单 id 或状态变化时重取，避免跟着 2s 轮询重复请求。
  useEffect(() => {
    if (!brief) {
      setTicket(null);
      return;
    }
    let cancelled = false;
    api
      .ticket(brief.id, detail.session_id)
      .then((data) => {
        if (!cancelled) setTicket(data);
      })
      .catch(() => {
        if (!cancelled) setTicket(null);
      });
    return () => {
      cancelled = true;
    };
  }, [brief?.id, brief?.status, detail.session_id]);

  // 工单动作：按状态机只放出当前能做的按钮；approve 需要 rule_confirmed。
  const [acting, setActing] = useState(false);
  const [actError, setActError] = useState("");

  const runAction = async (action: string) => {
    if (!ticket) return;
    setActing(true);
    setActError("");
    try {
      const updated = await api.act(
        ticket.id,
        {
          action,
          rule_confirmed: action === "approve",
          refund_amount: action === "approve" ? ticket.refundable_amount : undefined,
        },
        detail.session_id ?? undefined,
      );
      setTicket(updated);
    } catch (err) {
      setActError(err instanceof Error ? err.message : "工单操作失败");
    } finally {
      setActing(false);
    }
  };

  const ticketNo = ticket?.ticket_no ?? brief?.ticket_no ?? null;
  const ticketStatus = ticket?.status ?? brief?.status ?? null;
  const refundable = ticket?.refundable_amount ?? brief?.refundable_amount ?? null;
  const stepIndex = ticketStatus ? (STEP_INDEX[ticketStatus] ?? -1) : -1;
  const statusText = ticketStatus
    ? (TICKET_STATUS[ticketStatus] ?? ticketStatus)
    : (HANDLING[detail.handling_mode] ?? null);
  const warn = ticketStatus
    ? ["evidence_needed", "escalated"].includes(ticketStatus)
    : detail.handling_mode === "waiting_human";
  const blocked = ticket?.blocked_reasons?.[0] ?? null;
  const recentAudit = ticket ? ticket.events.slice(-2).reverse() : [];  const ruleVersion = ticket?.rule_version
    ? /^v/i.test(ticket.rule_version)
      ? ticket.rule_version
      : `v${ticket.rule_version}`
    : "";
  const ruleText =
    ticket?.rule_id != null
      ? `#${ticket.rule_id}${ruleVersion ? ` · ${ruleVersion}` : ""}${
          ticket.rule_source ? ` · ${ticket.rule_source}` : ""
        }`
      : "—";
  const evidenceText = ticket
    ? `${EVIDENCE_LABELS[ticket.evidence_status] ?? ticket.evidence_status}${
        ticket.rule_evidence_required
          ? ` · 需${ticket.rule_evidence_types.length ? ticket.rule_evidence_types.join("、") : "材料"}`
          : ""
      }`
    : "—";

  // 按状态机决定可用操作：new 受理；处理中可提醒材料/转主管/确认或拒绝；待退款可执行退款
  const ticketActions: {
    action: string;
    label: string;
    tone?: "primary" | "danger";
    disabled?: boolean;
    title?: string;
  }[] = [];
  if (ticket) {
    const status = ticket.status;
    if (status === "new") ticketActions.push({ action: "open", label: "受理工单" });
    if (status === "in_review" || status === "evidence_needed") {
      ticketActions.push({ action: "escalate", label: "转主管" });
    }
    if (status === "in_review" || status === "escalated") {
      ticketActions.push({
        action: "approve",
        label: "确认退款",
        tone: "primary",
        disabled: ticket.blocked,
        title: ticket.blocked ? "证据绑定未通过，不能批准，请先补齐或转主管" : "确认规则与材料后批准退款",
      });
    }
    if (status === "in_review" || status === "escalated" || status === "refund_pending") {
      ticketActions.push({ action: "reject", label: "拒绝退款", tone: "danger" });
    }
    if (status === "refund_pending") {
      ticketActions.push({ action: "execute", label: "执行退款", tone: "primary" });
    }
  }

  return (
    <aside className={brief ? "wb-case wb-case--ticket" : "wb-case wb-case--plain"}>
      <div className="wb-case-body">
        <section className="wb-case-block wb-case-block--ticket">
          <div className="wb-case-head">
            <div className="wb-case-head-main">
              <h2 className="wb-case-title">{ticketNo ? `工单 ${ticketNo}` : "工单"}</h2>
              {ticketNo ? (
                <div className="wb-case-meta">
                  <p className="wb-case-reason">
                    <span className="wb-case-meta-k">原因</span>
                    {ticket?.customer_request || ticket?.summary || "退款申请"}
                  </p>
                  <p className="wb-case-figures">
                    <span className="wb-case-figure">
                      订单 <span className="mono">{ticket?.order_no ?? order?.no ?? "—"}</span>
                    </span>
                    <span className="wb-case-figure">
                      可退 <span className="mono amount">{refundable != null ? money(refundable) : "—"}</span>
                    </span>
                  </p>
                </div>
              ) : (
                <p className="wb-case-hint">
                  {detail.conversation_no ? `会话 ${detail.conversation_no}` : "会话资料"}
                </p>
              )}
            </div>
            <div className="wb-case-head-right">
              {statusText ? (
                <span className={`wb-chip ${warn ? "warn" : ""}`}>{statusText}</span>
              ) : null}
              {showTicketLink && brief && onOpenTicket ? (
                <button
                  type="button"
                  className="wb-link wb-ticket-link"
                  onClick={() => onOpenTicket(brief.id)}
                >
                  打开 ↗
                </button>
              ) : null}
            </div>
          </div>

          {brief ? (
            <ol className="wb-ticket-steps" aria-label="工单进度">
              {STEP_LABELS.map((label, index) => (
                <li
                  key={label}
                  className={`wb-ticket-step ${
                    index < stepIndex ? "done" : index === stepIndex ? "now" : ""
                  }`}
                >
                  <i className="wb-ticket-step-dot" />
                  {label}
                </li>
              ))}
            </ol>
          ) : null}

          <p className="wb-case-request">{detail.request_summary || "等待顾客说明"}</p>
          {detail.progress_summary ? <p className="wb-progress">{detail.progress_summary}</p> : null}

          {brief ? (
            <div className="wb-case-kv2">
              <div className="wb-kv2-row">
                <span className="wb-kv2-k">阻塞原因</span>
                <span className="wb-kv2-v">
                  {blocked?.reason || blocked?.fact || (ticket ? "无阻塞" : "—")}
                </span>
              </div>
              <div className="wb-kv2-row">
                <span className="wb-kv2-k">建单时规则</span>
                <span className="wb-kv2-v">{ruleText}</span>
              </div>
              <div className="wb-kv2-row">
                <span className="wb-kv2-k">材料状态</span>
                <span className="wb-kv2-v">{evidenceText}</span>
              </div>
            </div>
          ) : null}

          {ticketActions.length > 0 ? (
            <div className="wb-ticket-actions">
              {ticketActions.map((item) => (
                <button
                  key={item.action}
                  type="button"
                  className={
                    item.tone === "primary"
                      ? "wb-btn primary"
                      : item.tone === "danger"
                        ? "wb-btn danger"
                        : "wb-btn"
                  }
                  disabled={acting || item.disabled}
                  title={item.title}
                  onClick={() => void runAction(item.action)}
                >
                  {item.label}
                </button>
              ))}
              {actError ? <span className="wb-ticket-action-error">{actError}</span> : null}
            </div>
          ) : null}
        </section>

        <div className="wb-case-divider" />

        <section className="wb-case-block wb-case-block--customer wb-cust">
          <div className="wb-case-head">
            <div className="wb-case-head-main">
              <h2 className="wb-case-title">顾客情况</h2>
              <p className="wb-case-hint">
                {detail.conversation_no ? `会话 ${detail.conversation_no}` : "会话资料"}
              </p>
            </div>
          </div>
          <div className="wb-info-row">
            <span className="wb-k">顾客</span>
            <span className="wb-v">{detail.customer?.name ?? "—"}</span>
          </div>
          <div className="wb-info-row">
            <span className="wb-k">手机</span>
            <span className="wb-v mono">{detail.customer?.phone_masked ?? "—"}</span>
          </div>
          <div className="wb-info-row">
            <span className="wb-k">接待人</span>
            <span className="wb-v">{detail.owner?.name ?? "未分配"}</span>
          </div>
          {detail.handling_mode === "closed" ? (
            <div className="wb-info-row">
              <span className="wb-k">关闭</span>
              <span className="wb-v">
                {formatDate(detail.closed_at)} ·{" "}
                {CLOSE_REASONS[detail.close_reason ?? ""] ?? detail.close_reason ?? "—"}
              </span>
            </div>
          ) : null}

          {detail.key_facts.length > 0 ? (
            <div className="wb-case-keyfacts">
              <div className="wb-cust-subhead">关键信息</div>
              {detail.key_facts.map((fact) => (
                <div className="wb-keyfact" key={fact.label}>
                  <div className="k">{fact.label}</div>
                  <div className={`v ${fact.kind}`}>{fact.value}</div>
                </div>
              ))}
            </div>
          ) : null}
        </section>

        <div className="wb-case-block wb-case-block--records">
          <div className="wb-case-head">
            <div className="wb-case-head-main">
              <h2 className="wb-case-title">订单与记录</h2>
            </div>
          </div>
          <section className="wb-case-block wb-case-block--history wb-cust-history">
            <div className="wb-case-section-title">咨询历史</div>
            {detail.history.length === 0 ? (
              <p className="wb-empty">暂无历史</p>
            ) : (
              detail.history.map((item, index) => (
                <div className="wb-hist-row" key={`${item.date}-${index}`}>
                  <span className="wb-hist-date">{item.date}</span>
                  <span className="wb-hist-topic">{item.topic}</span>
                  <span className="wb-hist-out">{item.outcome}</span>
                </div>
              ))
            )}
          </section>

          <section className="wb-case-block wb-case-block--order wb-more">
            <div className="wb-case-section-title">订单</div>
            {order ? (
              <>
                <div className="wb-info-row">
                  <span className="wb-k">订单</span>
                  <span className="wb-v">
                    <span className="mono">{order.no}</span> · {order.product_name}
                    {order.product_url && !/example\.com/i.test(order.product_url) ? (
                      <a
                        className="wb-product-link"
                        href={order.product_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        商品原页
                      </a>
                    ) : null}
                  </span>
                </div>
                <div className="wb-info-row">
                  <span className="wb-k">出行</span>
                  <span className="wb-v">
                    <span className="mono">{formatDay(order.travel_date)}</span> · {order.quantity} 张
                  </span>
                </div>
              </>
            ) : (
              <div className="wb-info-row">
                <span className="wb-k">订单</span>
                <span className="wb-v">未关联订单</span>
              </div>
            )}
            {ticketNo ? null : (
              <div className="wb-info-row">
                <span className="wb-k">可退金额</span>
                <span className="wb-v mono">{refundable != null ? money(refundable) : "—"}</span>
              </div>
            )}
            {order ? (
              <details>
                <summary>订单详情</summary>
                <div className="wb-more-row">
                  <span>下单</span>
                  <span className="mono">{formatDate(order.ordered_at)}</span>
                </div>
                <div className="wb-more-row">
                  <span>支付</span>
                  <span>{order.payment_method || "—"}</span>
                </div>
                <div className="wb-more-row">
                  <span>状态</span>
                  <span>{order.status || "—"}</span>
                </div>
              </details>
            ) : null}
          </section>

          <section className="wb-case-block wb-case-block--audit wb-case-group wb-more">
            <div className="wb-case-section-title">更多记录</div>
            <details>
            <summary>会话记录 {detail.events.length} 条</summary>
            {detail.events.length === 0 ? (
              <p className="wb-empty" style={{ paddingLeft: 16 }}>
                暂无记录
              </p>
            ) : (
              detail.events.map((event) => (
                <div className="wb-event-row" key={event.id}>
                  <span className="wb-event-time">{formatDate(event.created_at)}</span>
                  <span className="wb-event-main">
                    <b>{event.actor_name ?? "系统"}</b>{" "}
                    {EVENT_ACTIONS[event.action] ?? event.action}
                    {event.before || event.after ? (
                      <span className="mono wb-muted">
                        {" "}
                        {event.before || "—"} → {event.after || "—"}
                      </span>
                    ) : null}
                    {event.note ? <span className="wb-event-note">{event.note}</span> : null}
                  </span>
                </div>
              ))
            )}
          </details>
          </section>
        </div>
      </div>
      <div className="wb-case-foot">
        {actions ?? (
          <button
            type="button"
            className="wb-btn primary full"
            disabled={!brief || !onOpenTicket}
            onClick={() => brief && onOpenTicket?.(brief.id)}
          >
            打开工单
          </button>
        )}
      </div>
    </aside>
  );
}
