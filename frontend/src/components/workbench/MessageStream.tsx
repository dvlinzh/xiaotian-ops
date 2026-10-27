import { useEffect, useRef, useState } from "react";

import type { ConversationDetail } from "../../types";
import LinkedText from "../LinkedText";
import { serverDate } from "./listUtils";
import QuickReplyPicker from "./QuickReplyPicker";
import type { FailedMessage } from "./useConversations";

interface Props {
  detail: ConversationDetail;
  readOnly: boolean;
  busy: boolean;
  failed: FailedMessage[];
  onTakeover: () => Promise<boolean>;
  onHandback: () => void;
  onSend: (content: string) => Promise<boolean>;
  onRetry: (failedId: number) => Promise<boolean>;
}

function timeOf(iso: string): string {
  const date = serverDate(iso);
  if (!date) return "";
  return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

export default function MessageStream({
  detail,
  readOnly,
  busy,
  failed,
  onTakeover,
  onHandback,
  onSend,
  onRetry,
}: Props) {
  const [draft, setDraft] = useState("");
  const [stepsOpen, setStepsOpen] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const mode = detail.handling_mode;
  const sessionFailed =
    mode === "human" && !readOnly
      ? failed.filter(
          (item) =>
            item.sessionId === detail.session_id &&
            !detail.messages.some(
              (message) => message.client_message_id === item.clientMessageId,
            ),
        )
      : [];

  useEffect(() => {
    setStepsOpen(false);
  }, [detail.session_id]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: "end" });
  }, [detail.messages.length, sessionFailed.length]);

  const retryFailed = async (item: FailedMessage) => {
    const ok = await onRetry(item.id);
    if (ok && draft.trim() === item.content) setDraft("");
  };

  const send = async () => {
    const text = draft.trim();
    if (!text || busy) return;
    const ok = await onSend(text);
    if (ok) setDraft("");
  };

  return (
    <main className="wb-chat">
      {detail.steps.length > 0 ? (
        <section className={`wb-steps ${stepsOpen ? "open" : ""}`} aria-label="AI 处理步骤">
          <button
            type="button"
            className="wb-steps-head"
            aria-expanded={stepsOpen}
            aria-controls="wb-steps-body"
            onClick={() => setStepsOpen((value) => !value)}
          >
            <span className="wb-steps-title">AI 处理步骤</span>
            <span className="wb-steps-count">{detail.steps.length} 步</span>
            <span className="wb-steps-chevron" aria-hidden>
              {stepsOpen ? "−" : "+"}
            </span>
          </button>
          {stepsOpen ? (
            <div className="wb-steps-body" id="wb-steps-body">
              {detail.steps.map((step) => (
                <div className={`wb-step ${step.state}`} key={step.key}>
                  <span className="wb-step-dot" aria-hidden />
                  <span className="wb-step-label">{step.label}</span>
                  {step.detail ? <span className="wb-step-detail">{step.detail}</span> : null}
                </div>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}
      <div className="wb-messages" role="log" aria-live="polite">
        {detail.messages.length === 0 && sessionFailed.length === 0 ? (
          <div className="wb-chat-empty">暂无消息</div>
        ) : null}
        {detail.messages.map((message) => {
          const isCustomer = message.role === "user";
          const isAgent = message.role === "agent";
          return (
            <div
              key={message.id ?? `${message.created_at}-${message.content}`}
              className={`wb-msg ${isCustomer ? "customer" : isAgent ? "agent" : "bot"} ${
                isCustomer ? "" : "service"
              }`}
            >
              <div className="wb-msg-who">
                {isCustomer
                  ? detail.customer_name ?? "顾客"
                  : isAgent
                    ? `${message.actor_name ?? detail.owner?.name ?? "人工"} · 人工`
                    : "AI"}
              </div>
              <div className="wb-bubble">
                <LinkedText text={message.content} />
              </div>
              <div className="wb-msg-time">{timeOf(message.created_at)}</div>
            </div>
          );
        })}
        {sessionFailed.map((item) => (
          <div className="wb-msg agent service failed" key={`failed-${item.id}`}>
            <div className="wb-msg-who">{detail.owner?.name ?? "人工"} · 人工</div>
            <div className="wb-bubble">{item.content}</div>
            <div className="wb-msg-fail">
              <span title={item.error}>发送失败</span>
              <button
                type="button"
                className="wb-retry"
                aria-label="重发这条消息"
                title={item.error ? `重发这条消息：${item.error}` : "重发这条消息"}
                disabled={busy}
                onClick={() => void retryFailed(item)}
              >
                <svg
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                  <polyline points="21 3 21 9 15 9" />
                </svg>
              </button>
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      {mode === "closed" ? <div className="wb-closed-note">会话已关闭，仅可查看</div> : null}
      {mode !== "closed" && readOnly ? (
        <div className="wb-closed-note">只读查看 · 接管后可回复</div>
      ) : null}
      {mode !== "closed" && !readOnly && mode === "human" ? (
        <div className="wb-composer">
          <QuickReplyPicker onPick={setDraft} />
          <div className="wb-sender">
            <input
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  if (event.nativeEvent.isComposing) return;
                  event.preventDefault();
                  void send();
                }
              }}
              placeholder={`回复${detail.customer_name ?? "顾客"}…`}
              disabled={busy}
            />
            <button
              type="button"
              className="wb-send"
              aria-label="发送"
              title="发送"
              disabled={!draft.trim() || busy}
              onClick={() => void send()}
            >
              ↑
            </button>
          </div>
          <div className="wb-composer-row">
            <button type="button" className="wb-link" onClick={onHandback}>
              交还 AI
            </button>
          </div>
        </div>
      ) : null}
      {mode !== "closed" && !readOnly && mode !== "human" ? (
        <div className={`wb-ai-hold ${mode === "waiting_human" ? "wait" : ""}`}>
          <span className="wb-dot" />
          <b>{mode === "waiting_human" ? "待接管" : "AI 接管中"}</b>
          <span className="wb-grow" />
          <button type="button" className="wb-btn primary" onClick={() => void onTakeover()} disabled={busy}>
            人工接管
          </button>
        </div>
      ) : null}
    </main>
  );
}
