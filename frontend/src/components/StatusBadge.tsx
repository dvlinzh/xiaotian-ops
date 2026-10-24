const STATUS_LABELS: Record<string, string> = {
  new: "待处理",
  in_review: "核对中",
  evidence_needed: "材料待补",
  escalated: "已转主管",
  refund_pending: "待退款",
  refunded: "已退款",
  rejected: "已拒绝",
  closed: "已关闭",
};

const STATUS_TONE: Record<string, string> = {
  new: "blue",
  in_review: "indigo",
  evidence_needed: "amber",
  escalated: "red",
  refund_pending: "violet",
  refunded: "green",
  rejected: "slate",
  closed: "slate",
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

export default function StatusBadge({ status }: { status: string }) {
  return <span className={`badge tone-${STATUS_TONE[status] ?? "slate"}`}>{statusLabel(status)}</span>;
}
