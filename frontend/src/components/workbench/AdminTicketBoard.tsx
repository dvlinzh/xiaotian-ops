// 工单管理：左侧工单列表、右侧工单详情，两张卡片并排；不弹抽屉。
import { useEffect, useMemo, useState } from "react";

import { api } from "../../api";
import type { Ticket } from "../../types";
import { serverDate } from "./listUtils";

const STATUS_LABEL: Record<string, string> = {
  new: "待处理",
  in_review: "处理中",
  evidence_needed: "待补材料",
  escalated: "已升级",
  refund_pending: "待退款",
  refunded: "已退款",
  rejected: "已拒绝",
  closed: "已关闭",
};

const STATUS_TONE: Record<string, string> = {
  new: "run",
  in_review: "run",
  evidence_needed: "warn",
  escalated: "warn",
  refund_pending: "run",
  refunded: "ok",
  rejected: "bad",
  closed: "muted",
};

const FILTERS = [
  { key: "", label: "全部" },
  { key: "new", label: "待处理" },
  { key: "in_review", label: "处理中" },
  { key: "evidence_needed", label: "待补材料" },
  { key: "refund_pending", label: "待退款" },
  { key: "refunded", label: "已退款" },
  { key: "rejected", label: "已拒绝" },
];

const AUDIT_LABEL: Record<string, string> = {
  create: "建单",
  assign: "接单",
  status_change: "状态变更",
  evidence_upload: "补材料",
  approve: "批准",
  reject: "拒绝",
  refund_execute: "执行退款",
  close: "关闭",
  bot_withdraw: "顾客撤回",
  note: "备注",
};

function money(value: number | null | undefined): string {
  if (value == null) return "—";
  return `¥${Number(value).toFixed(2)}`;
}

function stamp(value: string | null | undefined, withTime = false): string {
  const date = serverDate(value ?? null);
  if (!date) return "—";
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    ...(withTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  });
}

function statusChip(ticket: Ticket) {
  return (
    <span className={`adm-state adm-state--${STATUS_TONE[ticket.status] ?? "muted"}`}>
      <i className="adm-state__dot" />
      {STATUS_LABEL[ticket.status] ?? ticket.status}
    </span>
  );
}

export default function AdminTicketBoard() {
  const [tickets, setTickets] = useState<Ticket[] | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .tickets()
      .then((data) => {
        if (!cancelled) setTickets(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "工单加载失败");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const rows = useMemo(() => {
    const list = tickets ?? [];
    const filtered = filter ? list.filter((item) => item.status === filter) : list;
    return [...filtered].sort((a, b) => b.id - a.id);
  }, [tickets, filter]);

  const selected = useMemo(() => {
    if (rows.length === 0) return null;
    return rows.find((item) => item.id === selectedId) ?? rows[0];
  }, [rows, selectedId]);

  return (
    <section className="wb-ticket-board" aria-label="工单管理">
      <section className="wb-ticket-list-card" aria-label="工单列表">
        <div className="wb-ticket-list__head">
          <h2 className="wb-ticket-list__title">工单管理</h2>
          <span className="wb-ticket-list__hint">
            {tickets ? `共 ${tickets.length} 张 · 示例数据` : "加载中…"}
          </span>
        </div>
        <div className="wb-ticket-list__filters" role="group" aria-label="按状态筛选">
          {FILTERS.map((item) => (
            <button
              key={item.key}
              type="button"
              className={filter === item.key ? "wb-ticket-list__filter is-active" : "wb-ticket-list__filter"}
              onClick={() => setFilter(item.key)}
            >
              {item.label}
            </button>
          ))}
        </div>
        {error ? (
          <p className="wb-ticket-list__empty">{error}</p>
        ) : tickets == null ? (
          <p className="wb-ticket-list__empty">正在加载工单…</p>
        ) : rows.length === 0 ? (
          <p className="wb-ticket-list__empty">这个状态下没有工单</p>
        ) : (
          <div className="wb-ticket-list__scroll">
            {rows.map((ticket) => (
              <button
                key={ticket.id}
                type="button"
                className={
                  selected?.id === ticket.id ? "wb-ticket-item is-active" : "wb-ticket-item"
                }
                onClick={() => setSelectedId(ticket.id)}
              >
                <span className="wb-ticket-item__top">
                  <b className="mono">{ticket.ticket_no}</b>
                  {statusChip(ticket)}
                  <span className="wb-ticket-item__time">{stamp(ticket.created_at, true)}</span>
                </span>
                <span className="wb-ticket-item__line">
                  {ticket.customer_name} · {ticket.product_name}
                  <b className="mono wb-ticket-item__amount">{money(ticket.refundable_amount)}</b>
                </span>
                <span className="wb-ticket-item__req">{ticket.customer_request}</span>
              </button>
            ))}
          </div>
        )}
      </section>

      <section className="wb-ticket-detail-card" aria-label="工单详情">
        {selected ? (
          <>
            <div className="wb-ticket-detail__head">
              <div>
                <h2 className="wb-ticket-detail__title">工单 {selected.ticket_no}</h2>
                <p className="wb-ticket-detail__sub">
                  {selected.intent} · 建单 {stamp(selected.created_at, true)}
                </p>
              </div>
              {statusChip(selected)}
            </div>
            <div className="wb-ticket-detail__body">
              <p className="wb-ticket-detail__reason">{selected.customer_request}</p>
              <div className="wb-ticket-detail__kv">
                <div>
                  <span>顾客</span>
                  <b>{selected.customer_name}</b>
                </div>
                <div>
                  <span>手机</span>
                  <b className="mono">{selected.customer_phone}</b>
                </div>
                <div>
                  <span>订单</span>
                  <b className="mono">{selected.order_no}</b>
                </div>
                <div>
                  <span>产品</span>
                  <b>{selected.product_name}</b>
                </div>
                <div>
                  <span>出行</span>
                  <b>{stamp(selected.travel_time)}</b>
                </div>
                <div>
                  <span>可退金额</span>
                  <b className="mono wb-ticket-detail__amount">{money(selected.refundable_amount)}</b>
                </div>
              </div>
              <div className="wb-ticket-detail__sec">
                <div className="wb-ticket-detail__label">规则与材料</div>
                <p>
                  {selected.rule_id != null ? `#${selected.rule_id}` : "—"} · 证据
                  {selected.rule_evidence_required
                    ? `需 ${selected.rule_evidence_types.join("、") || "材料"}`
                    : "无需补材料"}
                  {selected.blocked && selected.blocked_reasons.length > 0
                    ? ` · 阻塞：${selected.blocked_reasons[0].reason ?? selected.blocked_reasons[0].fact ?? "待处理"}`
                    : ""}
                </p>
              </div>
              <div className="wb-ticket-detail__sec">
                <div className="wb-ticket-detail__label">最近审计</div>
                {selected.events.length === 0 ? (
                  <p>暂无审计记录</p>
                ) : (
                  selected.events.slice(-3).reverse().map((event) => (
                    <div className="wb-ticket-detail__audit" key={event.id}>
                      <span>{stamp(event.created_at, true)}</span>
                      <b>{AUDIT_LABEL[event.action] ?? event.action}</b>
                      <em>
                        {event.before}
                        {event.before && event.after ? " → " : ""}
                        {event.after}
                      </em>
                    </div>
                  ))
                )}
              </div>
            </div>
          </>
        ) : (
          <p className="wb-ticket-list__empty">从左侧选择一张工单</p>
        )}
      </section>
    </section>
  );
}
