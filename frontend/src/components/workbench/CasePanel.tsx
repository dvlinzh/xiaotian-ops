import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { api } from "../../api";
import type { ConversationDetail, Ticket } from "../../types";
import { serverDate } from "./listUtils";

const CLOSE_REASONS: Record<string, string> = {
  resolved: "已解决",
  customer_withdrew: "顾客撤回",
  duplicate: "重复咨询",
  unreachable: "联系不上",
  other: "其他",
  customer_silent: "顾客沉默超时",
  customer_done: "顾客确认完成",
};

const INTENT_LABELS: Record<string, string> = {
  refund: "退款",
  reschedule: "改期",
  invoice: "开票",
  complaint: "投诉",
  order_query: "订单查询",
  inquiry: "咨询",
  presale: "售前咨询",
  after_sales_info: "售后咨询",
  multi: "多诉求",
  other: "咨询",
};

// 工单的五步进度条和工单入口都不在右栏出现：坐席要状态看订单卡，
// 要细节进工单抽屉，摘要卡只留“诉求”一句话。

const EVIDENCE_LABELS: Record<string, string> = {
  none: "无需材料",
  requested: "材料待补",
  provided: "材料已提供",
  asked_once_not_provided: "追问一次仍未提供",
  suspected_fabrication: "疑似编造",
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

// 可退多少是规则算的、也是人要担的责任：右栏只给事实，不替人下结论。
// 规则算出来的金额仍会预填进退款表单，点“退款”就能看到已经填好的一版。

interface Props {
  detail: ConversationDetail;
  onOpenTicket?: (ticketId: number) => void;
  onOpenOrder?: (orderNo: string) => void;
  /** 右栏底部动作（转接、关闭会话），由页面按权限传入 */
  actions?: ReactNode;
}

export default function CasePanel({
  detail,
  onOpenOrder,
  actions,
}: Props) {
  const brief = detail.tickets[0] ?? null;
  const [ticket, setTicket] = useState<Ticket | null>(null);

  // 会话详情里只有工单摘要；右栏要展示阻塞原因/规则/材料，按需拉一次完整工单，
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

  // 工单动作：右栏只受理/升级，退款与拒绝在工单详情和订单抽屉里做。
  const [acting, setActing] = useState(false);
  const [actError, setActError] = useState("");

  const runAction = async (action: string) => {
    if (!ticket) return;
    setActing(true);
    setActError("");
    try {
      const updated = await api.act(
        ticket.id,
        { action },
        detail.session_id ?? undefined,
      );
      setTicket(updated);
    } catch (err) {
      setActError(err instanceof Error ? err.message : "工单操作失败");
    } finally {
      setActing(false);
    }
  };

  const orders = detail.orders?.length
    ? detail.orders
    : detail.order
      ? [detail.order]
      : [];
  const primaryOrder = orders[0] ?? null;
  const customerName = detail.customer?.name || primaryOrder?.customer_name || "";
  const phoneMasked = detail.customer?.phone_masked || primaryOrder?.phone_masked || "";
  const orderLine =
    orders.length > 1
      ? `${primaryOrder?.no ?? "—"} 等 ${orders.length} 笔`
      : primaryOrder?.no ?? "未识别";
  const intentLabel = INTENT_LABELS[detail.intent] ?? detail.intent ?? "咨询";
  const blocked = ticket?.blocked_reasons?.[0] ?? null;
  const requestText = (ticket?.customer_request || ticket?.summary || detail.request_summary || "").trim();
  const ruleVersion = ticket?.rule_version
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

  // 退款/拒绝退款统一走订单抽屉与工单详情，右栏只保留受理与升级动作。
  const ticketActions: { action: string; label: string }[] = [];
  if (ticket) {
    const status = ticket.status;
    if (status === "new") ticketActions.push({ action: "open", label: "受理工单" });
    if (status === "in_review" || status === "evidence_needed") {
      ticketActions.push({ action: "escalate", label: "转主管" });
    }
  }

  return (
    <aside className={brief ? "wb-case wb-case--ticket" : "wb-case wb-case--plain"}>
      <div className="wb-case-body">
        <section className="wb-case-block wb-case-block--ticket wb-summary">
          <div className="wb-case-head">
            <div className="wb-case-head-main">
              <h2 className="wb-case-title">会话摘要</h2>
            </div>
            <div className="wb-summary-tags">
              {/* 默认意图就是“咨询”，挂在每张工单上等于没信息，只有非默认值才出现 */}
              {intentLabel !== "咨询" ? <span className="wb-intent-chip">{intentLabel}</span> : null}
            </div>
          </div>

          <div className="wb-case-request">
            <span className="wb-case-request-k">诉求</span>
            <p>{requestText || "等待顾客说明"}</p>
          </div>

          {/* 进展那行是机器话（“AI 正在了解情况”），对坐席没增量，撤掉 */}

          {detail.handling_mode === "closed" ? (
            <div className="wb-case-note">
              <span>已关闭</span>
              <p>
                {formatDate(detail.closed_at) || "—"} ·{" "}
                {CLOSE_REASONS[detail.close_reason ?? ""] ?? detail.close_reason ?? "未记录原因"}
              </p>
            </div>
          ) : null}
        </section>

        <section className="wb-case-block wb-case-block--orders">
          <div className="wb-case-head">
            <div className="wb-case-head-main">
              <h2 className="wb-case-title">关联订单</h2>
            </div>
            {orders.length > 1 ? <span className="wb-case-count">{orders.length} 笔</span> : null}
          </div>

          {orders.length > 0 ? (
            <div className="wb-order-list">
              {orders.map((item) => (
                <button
                  key={item.no}
                  type="button"
                  className="wb-order-card"
                  onClick={() => onOpenOrder?.(item.no)}
                >
                  <span className="wb-order-head">
                    <span className="wb-order-name">{item.product_name}</span>
                    {orders.length > 1 && item.mentioned ? (
                      <span className="wb-order-flag">本次咨询</span>
                    ) : null}
                  </span>
                  <span className="wb-order-meta">
                    <span className="mono">{item.no}</span>
                    <span className="mono">{formatDay(item.travel_date)}</span>
                    <span>{item.quantity} 张</span>
                    <span className="mono">{money(item.paid_amount)}</span>
                  </span>
                  <span className="wb-order-card-foot">
                    <span className="wb-order-open">详情 →</span>
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <p className="wb-case-empty">
              还没识别到订单
              <span>顾客提供订单号或手机号后会自动关联</span>
            </p>
          )}
        </section>

        {detail.history.length > 0 ? (
          <section className="wb-case-block wb-cust-history">
            <div className="wb-case-head">
              <div className="wb-case-head-main">
                <h2 className="wb-case-title">咨询历史</h2>
              </div>
            </div>
            {detail.history.map((item, index) => (
              <div className="wb-hist-row" key={`${item.date}-${index}`}>
                <span className="wb-hist-date">{item.date}</span>
                <span className="wb-hist-topic">{item.topic}</span>
                <span className="wb-hist-out">{item.outcome}</span>
              </div>
            ))}
          </section>
        ) : null}
      </div>
      {ticketActions.length > 0 || actions || actError ? (
        <div className="wb-case-foot">
          {actError ? <span className="wb-ticket-action-error">{actError}</span> : null}
          {ticketActions.map((item) => (
            <button
              key={item.action}
              type="button"
              className="wb-btn"
              disabled={acting}
              onClick={() => void runAction(item.action)}
            >
              {item.label}
            </button>
          ))}
          {actions}
        </div>
      ) : null}
    </aside>
  );
}
