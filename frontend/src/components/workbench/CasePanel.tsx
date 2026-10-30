import type { ReactNode } from "react";

import type { ConversationDetail } from "../../types";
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
  closed: "已关闭",
};

const CLOSE_REASONS: Record<string, string> = {
  resolved: "已解决",
  customer_withdrew: "顾客撤回",
  duplicate: "重复咨询",
  unreachable: "联系不上",
  other: "其他",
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
  const ticket = detail.tickets[0] ?? null;
  const order = detail.order;
  const statusText = ticket ? TICKET_STATUS[ticket.status] ?? ticket.status : HANDLING[detail.handling_mode] ?? "—";
  const warn = ticket
    ? ["evidence_needed", "escalated"].includes(ticket.status)
    : detail.handling_mode === "waiting_human";
  return (
    <aside className="wb-case">
      <div className="wb-case-body">
        <div className="wb-session-meta">
          <span className="mono">{detail.conversation_no || "—"}</span>
          <span>{formatDate(detail.last_message_at ?? detail.closed_at)}</span>
        </div>

        <section>
          <div className="wb-section-head">
            <h2 className="wb-section-title">诉求</h2>
            <div className="wb-section-right">
              {showTicketLink && ticket && onOpenTicket ? (
                <button
                  type="button"
                  className="wb-link wb-ticket-link"
                  onClick={() => onOpenTicket(ticket.id)}
                >
                  工单 {ticket.ticket_no} ↗
                </button>
              ) : null}
              <span className={`wb-chip ${warn ? "warn" : ""}`}>{statusText}</span>
            </div>
          </div>
          <p className="wb-request-text">{detail.request_summary || "等待顾客说明"}</p>
          <p className="wb-progress">{detail.progress_summary || "AI 正在了解情况"}</p>
        </section>

        <section className="wb-case-group">
          <h2 className="wb-section-title">基本信息</h2>
          <div className="wb-info-row">
            <span className="wb-k">顾客</span>
            <span className="wb-v">
              {detail.customer?.name ?? "—"}
              {detail.customer?.phone_masked ? (
                <span className="mono wb-muted"> {detail.customer.phone_masked}</span>
              ) : null}
            </span>
          </div>
          <div className="wb-info-row">
            <span className="wb-k">接待</span>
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
                  <span className="mono">{formatDay(order.travel_date)}</span> · {order.quantity} 张 · 实付{" "}
                  <span className="mono">{money(order.paid_amount)}</span>
                </span>
              </div>
            </>
          ) : (
            <div className="wb-info-row">
              <span className="wb-k">订单</span>
              <span className="wb-v">未关联订单</span>
            </div>
          )}
        </section>

        <section className="wb-case-group">
          <h2 className="wb-section-title">关键信息</h2>
          {detail.key_facts.length === 0 ? (
            <p className="wb-empty">暂无工单</p>
          ) : (
            detail.key_facts.map((fact) => (
              <div className="wb-keyfact" key={fact.label}>
                <div className="k">{fact.label}</div>
                <div className={`v ${fact.kind}`}>{fact.value}</div>
              </div>
            ))
          )}
        </section>

        <section className="wb-case-group wb-more">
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
          <details>
            <summary>咨询历史 {detail.customer?.history_count ?? detail.history.length} 次</summary>
            {detail.history.length === 0 ? (
              <p className="wb-empty" style={{ paddingLeft: 16 }}>
                暂无历史
              </p>
            ) : (
              detail.history.map((item, index) => (
                <div className="wb-hist-row" key={`${item.date}-${index}`}>
                  <span className="wb-hist-date">{item.date}</span>
                  <span className="wb-hist-topic">{item.topic}</span>
                  <span className="wb-hist-out">{item.outcome}</span>
                </div>
              ))
            )}
          </details>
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
          <details>
            <summary>AI 审计事件 {detail.agent_events.length} 条</summary>
            {detail.agent_events.length === 0 ? (
              <p className="wb-empty" style={{ paddingLeft: 16 }}>
                暂无 AI 事件
              </p>
            ) : (
              detail.agent_events.map((event) => (
                <div className="wb-event-row" key={`agent-${event.id}`}>
                  <span className="wb-event-time">{formatDate(event.created_at)}</span>
                  <span className="wb-event-main">
                    <b>{AGENT_EVENT_LABELS[event.type] ?? event.type}</b>{" "}
                    {event.after ? (
                      <span className="mono wb-muted">{event.after}</span>
                    ) : null}
                    {event.summary ? (
                      <span className="wb-event-note">{event.summary}</span>
                    ) : null}
                  </span>
                </div>
              ))
            )}
          </details>
        </section>
      </div>
      <div className="wb-case-foot">
        {actions ?? (
          <button
            type="button"
            className="wb-btn full"
            disabled={!ticket || !onOpenTicket}
            onClick={() => ticket && onOpenTicket?.(ticket.id)}
          >
            打开工单
          </button>
        )}
      </div>
    </aside>
  );
}
