import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import type { ConversationDetail } from "../../types";
import LinkedText from "../LinkedText";
import AgentWatch from "./AgentWatch";
import CopilotSuggestion from "./CopilotSuggestion";
import { serverDate } from "./listUtils";
import QuickReplyPicker from "./QuickReplyPicker";
import type { CopilotOverview } from "./useCopilot";
import type { FailedMessage } from "./useConversations";

interface Props {
  detail: ConversationDetail;
  readOnly: boolean;
  busy: boolean;
  failed: FailedMessage[];
  onTakeover: () => Promise<boolean>;
  onHandback: () => void;
  onSend: (content: string, attachments?: string[]) => Promise<boolean>;
  onRetry: (failedId: number) => Promise<boolean>;
  /** 重试失败的那一轮：用最后一条顾客消息把 AI 重跑一次 */
  onRetryTurn: () => Promise<boolean>;
  /** 管理后台预览不展示 AI 处理步骤条 */
  hideSteps?: boolean;
  /** 管理后台预览在会话顶部显示顾客信息（头像 / 姓名 / 产品 · 会话号 · 等待） */
  showHead?: boolean;
  /** 顶部异常条：占一行，把消息区顶下去，不压住第一条消息 */
  status?: ReactNode;
  /** 工作台会话头：打开问题反馈抽屉 */
  onReport?: () => void;
  /** Copilot 是否生效、建议条数与依据入口，由工作台壳统一拉配置 */
  copilot?: CopilotOverview | null;
}

/** 图片先压到 1280 长边再转 data URL，直接塞进消息体，不走对象存储 */
async function fileToDataUrl(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file).catch(() => null);
  if (!bitmap) {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.readAsDataURL(file);
    });
  }
  const max = 1280;
  const scale = Math.min(1, max / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d");
  if (!ctx) return "";
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close?.();
  return canvas.toDataURL("image/jpeg", 0.82);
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
  onRetryTurn,
  hideSteps = false,
  showHead = false,
  status,
  onReport,
  copilot,
}: Props) {
  const [draft, setDraft] = useState("");
  const [stepsOpen, setStepsOpen] = useState(false);
  // 待发送的图片：先进预览区，带叉号，发出去才随消息一起走
  const [pending, setPending] = useState<{ key: string; url: string }[]>([]);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const lastSessionRef = useRef(detail.session_id);
  const lastCountRef = useRef(detail.messages.length);
  const mode = detail.handling_mode;
  const activity = detail.agent_activity ?? null;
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
    const sessionChanged = lastSessionRef.current !== detail.session_id;
    const grew = detail.messages.length > lastCountRef.current;
    lastSessionRef.current = detail.session_id;
    lastCountRef.current = detail.messages.length;
    if (sessionChanged) {
      // 切会话从最早一条读起，避免自动滚到底把第一条气泡裁在步骤卡下沿。
      const list = bottomRef.current?.parentElement;
      if (list) list.scrollTop = 0;
      return;
    }
    if (grew || sessionFailed.length > 0) bottomRef.current?.scrollIntoView({ block: "end" });
  }, [detail.session_id, detail.messages.length, sessionFailed.length]);

  const retryFailed = async (item: FailedMessage) => {
    const ok = await onRetry(item.id);
    if (ok && draft.trim() === item.content) setDraft("");
  };

  const addFiles = async (files: FileList | File[]) => {
    const images = Array.from(files).filter((file) => file.type.startsWith("image/"));
    if (images.length === 0) return;
    const slots = images.slice(0, Math.max(0, 4 - pending.length));
    const urls = await Promise.all(slots.map((file) => fileToDataUrl(file)));
    setPending((prev) => [
      ...prev,
      ...urls
        .filter(Boolean)
        .map((url) => ({ key: crypto.randomUUID(), url })),
    ]);
  };

  const send = async () => {
    const text = draft.trim();
    const images = pending.map((item) => item.url);
    if ((!text && images.length === 0) || busy) return;
    const ok = await onSend(text, images);
    if (ok) {
      setDraft("");
      setPending([]);
    }
  };

  const canReply = !readOnly && mode === "human";

  const adoptCopilot = (text: string): boolean => {
    if (draft.trim() && draft.trim() !== text.trim()) {
      const replace = window.confirm("输入框里已有内容，用这条建议替换吗？");
      if (!replace) return false;
    }
    setDraft(text);
    return true;
  };

  return (
    <main
      className={`wb-chat${dragging ? " is-dragging" : ""}`}
      onDragOver={(event) => {
        if (!canReply) return;
        if (!Array.from(event.dataTransfer.types).includes("Files")) return;
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={(event) => {
        if (event.currentTarget.contains(event.relatedTarget as Node)) return;
        setDragging(false);
      }}
      onDrop={(event) => {
        if (!canReply) return;
        if (event.dataTransfer.files.length > 0) {
          event.preventDefault();
          void addFiles(event.dataTransfer.files);
        }
        setDragging(false);
      }}
    >
      {showHead ? (
        <div className="wb-conv-head">
          <span className="wb-conv-avatar">{(detail.customer_name || "").trim().slice(0, 1) || "顾"}</span>
          <div className="wb-conv-who">
            <div className="wb-conv-name">
              {detail.customer_name || detail.conversation_no || "顾客"}
            </div>
          </div>
          <span className="wb-grow" />
          {onReport ? (
            <div className="wb-conv-actions">
              <button
                type="button"
                className="wb-btn"
                onClick={onReport}
                title="报告 AI 客服在这条会话里的问题"
              >
                报告问题
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
      {status}
      {!hideSteps && !activity && detail.steps.length > 0 ? (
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
              {stepsOpen ? "收起" : "展开"}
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
        {detail.messages.map((message, index) => {
          const isCustomer = message.role === "user";
          const isAgent = message.role === "agent";
          const prev = index > 0 ? detail.messages[index - 1] : null;
          // 连续同一方只标一次身份；5 分钟内的消息共用一个时间，别每条都写一遍
          const showWho = !prev || prev.role !== message.role;
          const gapMinutes = prev
            ? Math.abs(
                (serverDate(message.created_at)?.getTime() ?? 0) -
                  (serverDate(prev.created_at)?.getTime() ?? 0),
              ) / 60000
            : Infinity;
          const showTime = gapMinutes > 5;
          return (
            <div
              key={message.id ?? `${message.created_at}-${message.content}`}
              className={`wb-msg ${isCustomer ? "customer" : isAgent ? "agent" : "bot"} ${
                isCustomer ? "" : "service"
              }${showWho ? " is-first" : ""}`}
            >
              {showWho ? (
                <div className="wb-msg-who">
                  {isCustomer
                    ? detail.customer_name ?? "顾客"
                    : isAgent
                      ? `${message.actor_name ?? detail.owner?.name ?? "人工"} · 人工`
                      : "AI"}
                </div>
              ) : null}
              <div className={`wb-bubble${message.attachments?.length ? " has-media" : ""}`}>
                {message.attachments?.length ? (
                  <span className="wb-bubble-media">
                    {message.attachments.map((url, mediaIndex) => (
                      <img key={mediaIndex} src={url} alt="图片消息" loading="lazy" />
                    ))}
                  </span>
                ) : null}
                {message.content ? <LinkedText text={message.content} /> : null}
              </div>
              {showTime ? <div className="wb-msg-time">{timeOf(message.created_at)}</div> : null}
            </div>
          );
        })}
        {sessionFailed.map((item) => (
          <div className="wb-msg agent service failed" key={`failed-${item.id}`}>
            <div className="wb-msg-who">{detail.owner?.name ?? "人工"} · 人工</div>
            <div className={`wb-bubble${item.attachments?.length ? " has-media" : ""}`}>
              {item.attachments?.length ? (
                <span className="wb-bubble-media">
                  {item.attachments.map((url, mediaIndex) => (
                    <img key={mediaIndex} src={url} alt="图片消息" />
                  ))}
                </span>
              ) : null}
              {item.content ? item.content : null}
            </div>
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
        <div className="wb-closed-note">只读查看 · 不能接管或回复</div>
      ) : null}
      {mode !== "closed" && !readOnly && mode === "human" ? (
        <div className="wb-composer">
          {copilot?.enabled ? (
            <CopilotSuggestion
              detail={detail}
              enabled
              suggestionLimit={copilot.suggestionLimit}
              showEvidenceLink={copilot.showEvidenceLink}
              onAdopt={adoptCopilot}
            />
          ) : null}
          {pending.length > 0 ? (
            <div className="wb-attach-strip">
              {pending.map((item) => (
                <span className="wb-attach" key={item.key}>
                  <img src={item.url} alt="待发送图片" />
                  <button
                    type="button"
                    className="wb-attach-x"
                    aria-label="移除这张图"
                    title="移除"
                    onClick={() =>
                      setPending((prev) => prev.filter((entry) => entry.key !== item.key))
                    }
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          ) : null}
          <QuickReplyPicker onPick={setDraft} />
          <div className="wb-sendbar">
            <div className="wb-sender">
              <button
                type="button"
                className="wb-plus"
                aria-label="添加图片"
                title="添加图片"
                disabled={busy || pending.length >= 4}
                onClick={() => fileRef.current?.click()}
              >
                ＋
              </button>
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
                disabled={(!draft.trim() && pending.length === 0) || busy}
                onClick={() => void send()}
              >
                ↑
              </button>
            </div>
            <button
              type="button"
              className="wb-btn wb-hold-btn"
              onClick={onHandback}
              disabled={busy}
              title="把这段对话交回 AI 继续接待"
            >
              AI 托管
            </button>
          </div>
          <input
            ref={fileRef}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(event) => {
              if (event.target.files) void addFiles(event.target.files);
              event.target.value = "";
            }}
          />
        </div>
      ) : null}
      {/* 观察窗：主管 / 开发者只读时也要看得到，只把操作按钮收起来 */}
      {activity && mode !== "human" ? (
        <AgentWatch
          activity={activity}
          busy={busy}
          readOnly={readOnly || mode === "closed"}
          onTakeover={onTakeover}
          onRetryTurn={onRetryTurn}
        />
      ) : null}
      {!activity && mode !== "closed" && !readOnly && mode !== "human" ? (
        <div className={`wb-ai-hold ${mode === "waiting_human" ? "wait" : ""}`}>
          <span className="wb-dot" />
          <b>{mode === "waiting_human" ? "待处理" : "AI 托管中"}</b>
          <span className="wb-grow" />
          <button
            type="button"
            className="wb-btn primary"
            onClick={() => void onTakeover()}
            disabled={busy}
          >
            人工接管
          </button>
        </div>
      ) : null}
    </main>
  );
}
