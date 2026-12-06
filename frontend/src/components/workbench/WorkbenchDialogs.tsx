import { useEffect, useState } from "react";

import type { Agent, ConversationTicketBrief } from "../../types";

/** 与后端 OPEN_STATUSES 对齐：会话还有未结申请时，关闭前必须填处理结论。 */
const OPEN_TICKET_STATUSES = [
  "new",
  "in_review",
  "evidence_needed",
  "escalated",
  "refund_pending",
];

/** 手动关闭的原因口径与后端 CONVERSATION_CLOSE_REASONS 一致 */
const CLOSE_REASON_OPTIONS = [
  { value: "resolved", label: "已解决" },
  { value: "customer_done", label: "顾客确认完成" },
  { value: "customer_withdrew", label: "顾客撤回" },
  { value: "unreachable", label: "联系不上" },
  { value: "duplicate", label: "重复咨询" },
  { value: "customer_silent", label: "顾客沉默超时" },
  { value: "other", label: "其他" },
];

/** 主动关闭要写清原因，少于 5 个字不算说清。 */
const MIN_REASON = 5;

function reasonLength(text: string): number {
  return Array.from(text.trim()).length;
}

function useEscape(open: boolean, busy: boolean, onCancel: () => void) {
  useEffect(() => {
    if (!open) return;
    const handler = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape" && !busy) onCancel();
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, busy, onCancel]);
}

interface CloseDialogProps {
  open: boolean;
  busy: boolean;
  error: string;
  /** 会话关联的工单；还有未结申请时才要填处理结论 */
  tickets: ConversationTicketBrief[];
  onCancel: () => void;
  onConfirm: (reason: string, conclusion: string) => void;
}

export function CloseDialog({
  open,
  busy,
  error,
  tickets,
  onCancel,
  onConfirm,
}: CloseDialogProps) {
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const needConclusion = tickets.some((ticket) => OPEN_TICKET_STATUSES.includes(ticket.status));
  const filled = reasonLength(note);
  const ready = Boolean(reason) && filled >= MIN_REASON;
  useEscape(open, busy, onCancel);
  useEffect(() => {
    if (open) {
      setReason("");
      setNote("");
    }
  }, [open]);
  if (!open) return null;
  return (
    <div
      className="wb-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div className="wb-modal" role="dialog" aria-modal="true" aria-label="关闭会话">
        <h3>关闭会话</h3>
        <label htmlFor="wb-close-reason">关闭原因</label>
        <select
          id="wb-close-reason"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          autoFocus
        >
          <option value="" disabled>
            请选择原因
          </option>
          {CLOSE_REASON_OPTIONS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
        <label htmlFor="wb-close-note">原因说明（不少于 {MIN_REASON} 个字）</label>
        <textarea
          id="wb-close-note"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          rows={3}
          placeholder="例如：顾客已确认退款到账，无需继续跟进"
        />
        <p className="wb-modal-note">
          {needConclusion
            ? "有未结申请，这段说明会作为处理结论一起留档。"
            : "关闭后顾客再发消息会重新开始 AI 接待；工单不会被自动关闭。"}
          {ready
            ? ""
            : !reason
              ? " 请选择关闭原因。"
              : ` 还差 ${Math.max(MIN_REASON - filled, 0)} 个字。`}
        </p>
        {error ? <p className="wb-error">{error}</p> : null}
        <div className="actions">
          <button type="button" className="wb-btn" onClick={onCancel} disabled={busy}>
            取消
          </button>
          <button
            type="button"
            className="wb-btn primary"
            onClick={() => onConfirm(reason, note.trim())}
            disabled={busy || !ready}
          >
            {busy ? "关闭中…" : "确认关闭"}
          </button>
        </div>
      </div>
    </div>
  );
}

interface ReassignDialogProps {
  open: boolean;
  busy: boolean;
  error: string;
  agents: Agent[];
  currentOwnerId: number | null;
  onCancel: () => void;
  onConfirm: (ownerId: number) => void;
}

export function ReassignDialog({
  open,
  busy,
  error,
  agents,
  currentOwnerId,
  onCancel,
  onConfirm,
}: ReassignDialogProps) {
  const [ownerId, setOwnerId] = useState<number | null>(null);
  useEscape(open, busy, onCancel);
  useEffect(() => {
    if (!open) return;
    const candidates = agents.filter((agent) => agent.id !== currentOwnerId);
    const first = candidates.find((agent) => agent.status === "online") ?? candidates[0];
    setOwnerId(first?.id ?? null);
  }, [open, agents, currentOwnerId]);
  if (!open) return null;
  const selectable = agents.filter((agent) => agent.id !== currentOwnerId);
  const online = selectable.filter(
    (agent) => agent.role === "supervisor" || agent.status === "online",
  );
  const current = ownerId ?? online[0]?.id ?? selectable[0]?.id ?? null;
  return (
    <div
      className="wb-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div className="wb-modal" role="dialog" aria-modal="true" aria-label="转接会话">
        <h3>转接会话</h3>
        {selectable.length === 0 ? (
          <p className="wb-modal-note">暂无其他客服可转接。</p>
        ) : (
          <>
            <label htmlFor="wb-reassign-owner">转接给</label>
            <select
              id="wb-reassign-owner"
              value={current ?? ""}
              onChange={(event) => setOwnerId(Number(event.target.value))}
              autoFocus
            >
              {selectable.map((agent) => (
                <option
                  key={agent.id}
                  value={agent.id}
                  disabled={agent.role !== "supervisor" && agent.status !== "online"}
                >
                  {agent.name}
                  {agent.role === "supervisor" ? "（主管）" : ""} ·{" "}
                  {agent.status === "online" ? "在线" : agent.status === "away" ? "暂离" : "不在线"} ·
                  未结 {agent.open_conversations}
                </option>
              ))}
            </select>
            <p className="wb-modal-note">
              在线客服可接新会话，主管不受在线状态限制；未结工单会随会话 owner 同步。
            </p>
          </>
        )}
        {error ? <p className="wb-error">{error}</p> : null}
        <div className="actions">
          <button type="button" className="wb-btn" onClick={onCancel} disabled={busy}>
            取消
          </button>
          <button
            type="button"
            className="wb-btn primary"
            onClick={() => current != null && onConfirm(current)}
            disabled={busy || current == null || online.length === 0}
          >
            {busy ? "转接中…" : "确认转接"}
          </button>
        </div>
      </div>
    </div>
  );
}
