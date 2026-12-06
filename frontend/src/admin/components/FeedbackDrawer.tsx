import { useEffect, useState } from "react";

import Drawer from "./Drawer";
import { api } from "../../api";
import { SkeletonForm } from "../../components/ui/Skeleton";
import type { FeedbackTicket } from "../../types";
import { fmtWhen } from "./SessionRow";
import "../../styles/feedback.css";

type Props = {
  ticket: FeedbackTicket;
  loading?: boolean;
  error?: string;
  onClose: () => void;
  onChanged: (ticket: FeedbackTicket) => void;
};

const STATUS_CLASS: Record<string, string> = {
  pending: "is-pending",
  in_progress: "is-progress",
  resolved: "is-resolved",
  closed: "is-closed",
};

const ROLE_LABEL: Record<string, string> = {
  user: "顾客",
  agent: "人工",
  bot: "AI",
  assistant: "AI",
};

function roleLabel(role: string): string {
  return ROLE_LABEL[role] ?? role ?? "消息";
}

export default function FeedbackDrawer({
  ticket,
  loading = false,
  error = "",
  onClose,
  onChanged,
}: Props) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    setNote("");
    setActionError("");
    setBusy(false);
  }, [ticket.id]);

  const act = async (action: "start" | "resolve" | "close" | "reopen") => {
    const text = note.trim();
    if ((action === "resolve" || action === "close") && !text) {
      setActionError("处理完成或关闭前，请先写下处理说明");
      return;
    }
    setBusy(true);
    setActionError("");
    try {
      const res = await api.patchFeedbackTicket(ticket.id, { action, note: text });
      setNote("");
      onChanged(res.ticket);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const messages = ticket.context.messages ?? [];
  const sourceLabel = ticket.source_label || (ticket.source === "workbench" ? "工作台会话" : "应用内");
  const meta = [
    ["来源", sourceLabel],
    ["类型", ticket.category],
    ["提交人", ticket.submitter?.name || "—"],
    ["提交时间", fmtWhen(ticket.created_at)],
    [
      "关联位置",
      ticket.source === "workbench"
        ? ticket.conversation_no || ticket.session_id || "—"
        : ticket.page_label || ticket.page_path || "—",
    ],
    ["处理人", ticket.handler?.name || "未开始"],
  ];

  const footer = (
    <>
      <button type="button" className="fb-btn" onClick={onClose} disabled={busy}>
        返回
      </button>
      <span className="fb-grow" />
      {ticket.status === "pending" ? (
        <button
          type="button"
          className="fb-btn fb-btn--primary"
          onClick={() => void act("start")}
          disabled={busy || loading}
        >
          开始处理
        </button>
      ) : null}
      {ticket.status === "pending" || ticket.status === "in_progress" ? (
        <>
          <button
            type="button"
            className="fb-btn fb-btn--ok"
            onClick={() => void act("resolve")}
            disabled={busy || loading}
          >
            标记已解决
          </button>
          <button
            type="button"
            className="fb-btn fb-btn--quiet"
            onClick={() => void act("close")}
            disabled={busy || loading}
          >
            关闭反馈
          </button>
        </>
      ) : null}
      {ticket.status === "resolved" || ticket.status === "closed" ? (
        <button
          type="button"
          className="fb-btn"
          onClick={() => void act("reopen")}
          disabled={busy || loading}
        >
          重新打开
        </button>
      ) : null}
    </>
  );

  return (
    <Drawer
      onClose={onClose}
      eyebrow={`反馈单 ${ticket.feedback_no}`}
      title="问题反馈"
      titleExtra={
        <span className={`fb-status ${STATUS_CLASS[ticket.status] ?? ""}`}>
          {ticket.status_label || ticket.status}
        </span>
      }
      sub="系统和 Agent 的问题、建议，统一由开发者处理。"
      footer={footer}
    >
      {error ? <p className="fb-error">{error}</p> : null}
      {loading ? <SkeletonForm rows={6} label="加载中" /> : null}
      {!loading ? (
        <div className="fb-detail">
          <section className="fb-meta">
            {meta.map(([label, value]) => (
              <div className="fb-meta__item" key={label}>
                <span className="fb-meta__key">{label}</span>
                <span className="fb-meta__value" title={String(value)}>
                  {value}
                </span>
              </div>
            ))}
          </section>

          <section className="fb-section">
            <h3 className="fb-section__title">问题</h3>
            <p className="fb-description">{ticket.description}</p>
          </section>

          {ticket.source === "workbench" ? (
            <section className="fb-section">
              <h3 className="fb-section__title">
                会话上下文
                <span className="fb-section__count">
                  {messages.length || ticket.context.message_count || 0} 条消息
                </span>
              </h3>
              {messages.length ? (
                <div className="fb-thread">
                  {messages.map((message, index) => (
                    <div className="fb-thread__row" key={`${index}-${message.created_at}`}>
                      <span className={`fb-thread__who is-${message.role}`}>
                        {roleLabel(message.role)}
                      </span>
                      <div className="fb-thread__body">
                        <p className="fb-thread__text">{message.content || "（图片消息）"}</p>
                        <span className="fb-thread__time">{fmtWhen(message.created_at ?? null)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="fb-empty">提交时没有附带消息。</p>
              )}
            </section>
          ) : (
            <section className="fb-section">
              <h3 className="fb-section__title">提交位置</h3>
              <p className="fb-description">
                {ticket.page_label || "后台"}
                {ticket.page_path ? <span className="fb-path">{ticket.page_path}</span> : null}
              </p>
            </section>
          )}

          <section className="fb-section">
            <h3 className="fb-section__title">处理</h3>
            <textarea
              className="fb-textarea"
              value={note}
              maxLength={2000}
              placeholder={
                ticket.status === "resolved" || ticket.status === "closed"
                  ? "这张反馈已经结束；重新打开后可继续处理。"
                  : "写下原因、结论或修复说明。标记已解决 / 关闭时需要填写。"
              }
              disabled={busy || ticket.status === "resolved" || ticket.status === "closed"}
              onChange={(event) => setNote(event.target.value)}
            />
            {ticket.resolution ? (
              <p className="fb-resolution">
                处理说明：{ticket.resolution}
              </p>
            ) : null}
            {actionError ? <p className="fb-error">{actionError}</p> : null}
          </section>

          <section className="fb-section">
            <h3 className="fb-section__title">处理记录</h3>
            <ol className="fb-timeline">
              {(ticket.events ?? []).map((event, index) => (
                <li className="fb-timeline__item" key={`${event.at}-${index}`}>
                  <span className="fb-timeline__dot" aria-hidden />
                  <div className="fb-timeline__body">
                    <div className="fb-timeline__head">
                      <b>{event.action}</b>
                      <span>{event.actor}</span>
                      <time>{fmtWhen(event.at)}</time>
                    </div>
                    {event.note ? <p>{event.note}</p> : null}
                  </div>
                </li>
              ))}
            </ol>
          </section>
        </div>
      ) : null}
    </Drawer>
  );
}
