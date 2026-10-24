import type { Ticket } from "../types";
import { formatTime, maskName, serverDate } from "../format";
import StatusBadge, { statusLabel } from "./StatusBadge";

const FILTERS: { value: string; label: string }[] = [
  { value: "", label: "全部" },
  { value: "new", label: statusLabel("new") },
  { value: "in_review", label: statusLabel("in_review") },
  { value: "evidence_needed", label: statusLabel("evidence_needed") },
  { value: "escalated", label: statusLabel("escalated") },
  { value: "refund_pending", label: statusLabel("refund_pending") },
  { value: "closed", label: statusLabel("closed") },
];

function waitingText(createdAt: string): string {
  const created = serverDate(createdAt);
  const minutes = created
    ? Math.max(0, Math.floor((Date.now() - created.getTime()) / 60000))
    : 0;
  if (minutes < 60) return `等待 ${minutes} 分钟`;
  return `等待 ${Math.floor(minutes / 60)} 小时 ${minutes % 60} 分`;
}

interface Props {
  tickets: Ticket[];
  filter: string;
  selectedId: number | null;
  loading: boolean;
  onFilter: (value: string) => void;
  onSelect: (id: number) => void;
}

export default function TicketQueue({ tickets, filter, selectedId, loading, onFilter, onSelect }: Props) {
  return (
    <aside className="queue">
      <div className="queue-head">
        <h2>工单队列</h2>
        <span className="muted">{tickets.length} 张</span>
      </div>
      <div className="filter-row">
        {FILTERS.map((item) => (
          <button
            key={item.value}
            type="button"
            className={`filter-chip ${filter === item.value ? "active" : ""}`}
            onClick={() => onFilter(item.value)}
          >
            {item.label}
          </button>
        ))}
      </div>
      <div className="queue-list">
        {loading && tickets.length === 0 ? <p className="muted">加载中…</p> : null}
        {!loading && tickets.length === 0 ? <p className="muted">当前筛选下没有工单。</p> : null}
        {tickets.map((ticket) => (
          <button
            key={ticket.id}
            type="button"
            className={`queue-item ${selectedId === ticket.id ? "selected" : ""}`}
            onClick={() => onSelect(ticket.id)}
          >
            <div className="queue-item-top">
              <span className="mono">{ticket.ticket_no}</span>
              <StatusBadge status={ticket.status} />
            </div>
            <div className="queue-item-title">
              {ticket.product_name} · {maskName(ticket.customer_name)}
            </div>
            <div className="queue-item-meta">
              <span className="mono">{ticket.order_no}</span>
              <span>¥{ticket.refundable_amount.toFixed(2)}</span>
              <span>{ticket.assignee_name ?? "未分配"}</span>
            </div>
            <div className="queue-item-meta">
              <span>{waitingText(ticket.created_at)}</span>
              {ticket.assigned_at ? <span>分配 {formatTime(ticket.assigned_at)}</span> : null}
              {ticket.blocked ? <span className="text-danger">证据未通过</span> : null}
              {ticket.priority !== "normal" ? <span className="text-warn">优先</span> : null}
              {ticket.overdue ? <span className="text-danger">已超时</span> : null}
            </div>
          </button>
        ))}
      </div>
    </aside>
  );
}
