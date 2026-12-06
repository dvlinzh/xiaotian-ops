import type { TicketEvent } from "../types";
import { formatTime } from "../format";

const ACTION_LABELS: Record<string, string> = {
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
  conversation_assign: "分配会话归属",
  conversation_takeover: "接管会话",
  conversation_handback: "交还会话",
  conversation_reassign: "改派会话",
  conversation_close: "关闭会话",
  conversation_reopen: "重开会话",
  conversation_message: "客服消息",
  conversation_handoff: "会话转人工",
};

function actorLabel(role: string): string {
  if (role === "agent") return "客服";
  if (role === "supervisor") return "管理员";
  if (role === "system") return "系统";
  return role;
}

export default function AuditTimeline({ events }: { events: TicketEvent[] }) {
  if (!events.length) return <p className="muted">暂无审计事件</p>;
  return (
    <ol className="timeline">
      {events.map((event) => (
        <li key={event.id}>
          <div className="timeline-dot" aria-hidden />
          <div className="timeline-body">
            <div className="timeline-head">
              <strong>{ACTION_LABELS[event.action] ?? event.action}</strong>
              <span className="muted">
                {actorLabel(event.actor_role)} · {formatTime(event.created_at)}
              </span>
            </div>
            {event.before || event.after ? (
              <div className="timeline-state">
                {event.before || "—"} → {event.after || "—"}
              </div>
            ) : null}
            {event.note ? <div className="timeline-note">{event.note}</div> : null}
          </div>
        </li>
      ))}
    </ol>
  );
}
