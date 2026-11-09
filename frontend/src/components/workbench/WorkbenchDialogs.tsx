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

/** 手动关闭与静默超时自动关闭同口径：都记 customer_silent，不另立原因。 */
const CLOSE_REASON = "customer_silent";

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
  const [conclusion, setConclusion] = useState("");
  const needConclusion = tickets.some((ticket) => OPEN_TICKET_STATUSES.includes(ticket.status));
  useEscape(open, busy, onCancel);
  useEffect(() => {
    if (open) {
      setConclusion("");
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
        {needConclusion ? (
          <>
            <label htmlFor="wb-close-conclusion">处理结论（有未结申请时必填）</label>
            <textarea
              id="wb-close-conclusion"
              value={conclusion}
              onChange={(event) => setConclusion(event.target.value)}
              rows={3}
              placeholder="例如：已与顾客确认退款方案，等待供应商打款"
              autoFocus
            />
          </>
        ) : null}
        <p className="wb-modal-note">关闭后顾客再发消息会重新开始 AI 接待；工单不会被自动关闭。</p>
        {error ? <p className="wb-error">{error}</p> : null}
        <div className="actions">
          <button
            type="button"
            className="wb-btn"
            onClick={onCancel}
            disabled={busy}
            autoFocus={!needConclusion}
          >
            取消
          </button>
          <button
            type="button"
            className="wb-btn primary"
            onClick={() => onConfirm(CLOSE_REASON, conclusion.trim())}
            disabled={busy || (needConclusion && !conclusion.trim())}
          >
            {busy ? "关闭中…" : "确认关闭"}
          </button>
        </div>
      </div>
    </div>
  );
}

interface HandbackDialogProps {
  open: boolean;
  busy: boolean;
  error: string;
  onCancel: () => void;
  onConfirm: (reason: string, commitments: string[]) => void;
}

export function HandbackDialog({
  open,
  busy,
  error,
  onCancel,
  onConfirm,
}: HandbackDialogProps) {
  const [reason, setReason] = useState("");
  const [commitments, setCommitments] = useState("");
  useEscape(open, busy, onCancel);
  useEffect(() => {
    if (open) {
      setReason("");
      setCommitments("");
    }
  }, [open]);
  if (!open) return null;
  const items = commitments
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean);
  return (
    <div
      className="wb-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div className="wb-modal" role="dialog" aria-modal="true" aria-label="交还 AI">
        <h3>交还 AI</h3>
        <label htmlFor="wb-handback-reason">交还原因</label>
        <textarea
          id="wb-handback-reason"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          rows={2}
          placeholder="例如：已核对订单，后续由 AI 跟进确认"
          autoFocus
        />
        <label htmlFor="wb-handback-commitments">已承诺事项（每行一条）</label>
        <textarea
          id="wb-handback-commitments"
          value={commitments}
          onChange={(event) => setCommitments(event.target.value)}
          rows={3}
          placeholder="例如：明天下午给答复"
        />
        <p className="wb-modal-note">
          承诺事项会写入账本，AI 恢复接待后按已发生事实处理，不会重新追问。
        </p>
        {error ? <p className="wb-error">{error}</p> : null}
        <div className="actions">
          <button type="button" className="wb-btn" onClick={onCancel} disabled={busy}>
            取消
          </button>
          <button
            type="button"
            className="wb-btn primary"
            onClick={() => onConfirm(reason.trim(), items)}
            disabled={busy || !reason.trim()}
          >
            {busy ? "交还中…" : "确认交还"}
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
  const online = selectable.filter((agent) => agent.status === "online");
  const current = ownerId ?? online[0]?.id ?? selectable[0]?.id ?? null;
  return (
    <div
      className="wb-overlay"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !busy) onCancel();
      }}
    >
      <div className="wb-modal" role="dialog" aria-modal="true" aria-label="改派会话">
        <h3>改派会话</h3>
        {selectable.length === 0 ? (
          <p className="wb-modal-note">暂无其他客服可改派。</p>
        ) : (
          <>
            <label htmlFor="wb-reassign-owner">改派给</label>
            <select
              id="wb-reassign-owner"
              value={current ?? ""}
              onChange={(event) => setOwnerId(Number(event.target.value))}
              autoFocus
            >
              {selectable.map((agent) => (
                <option key={agent.id} value={agent.id} disabled={agent.status !== "online"}>
                  {agent.name} · {agent.status === "online" ? "在线" : "不在线"} · 未结{" "}
                  {agent.open_conversations}
                </option>
              ))}
            </select>
            <p className="wb-modal-note">只有在线客服会被分配新会话；未结工单会随会话 owner 同步。</p>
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
            {busy ? "改派中…" : "确认改派"}
          </button>
        </div>
      </div>
    </div>
  );
}
