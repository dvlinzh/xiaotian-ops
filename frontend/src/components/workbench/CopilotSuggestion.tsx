import { useEffect, useMemo, useState } from "react";

import type { ConversationDetail } from "../../types";
import { buildCopilotSuggestion } from "./copilot-suggest";
import "./copilot.css";

interface Props {
  detail: ConversationDetail;
  enabled: boolean;
  suggestionLimit: number;
  /** 返回 false 表示客服取消了替换，卡片不要标记「已采用」 */
  onAdopt: (text: string) => boolean;
}

type Phase = "generating" | "ready" | "error";

const MODE_LABELS = {
  normal: "建议回复",
  refund_pending: "退款处理中",
  post_refund: "退款后快捷回复",
} as const;

function normalizeReply(value: string): string {
  return value.replace(/\s+/g, "");
}

export default function CopilotSuggestion({
  detail,
  enabled,
  suggestionLimit,
  onAdopt,
}: Props) {
  const [phase, setPhase] = useState<Phase>("generating");
  const [variant, setVariant] = useState(0);
  const [ignored, setIgnored] = useState(false);
  const [adopted, setAdopted] = useState(false);
  const [retryKey, setRetryKey] = useState(0);
  const suggestion = useMemo(() => {
    try {
      return buildCopilotSuggestion(detail);
    } catch {
      return null;
    }
  }, [detail, retryKey]);
  const replies = useMemo(
    () => (suggestion?.replies ?? []).slice(0, Math.max(1, Math.min(3, suggestionLimit))),
    [suggestion, suggestionLimit],
  );
  // 只比较“最近一轮顾客消息之后”客服已经发出去的话：
  // 采纳后发送的那条会从候选里剔除；如果没有别的候选，整张卡直接收起。
  const sentReplies = useMemo(() => {
    const messages = detail.messages ?? [];
    let start = 0;
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      if (messages[index].role === "user") {
        start = index + 1;
        break;
      }
    }
    return new Set(
      messages
        .slice(start)
        .filter((message) => message.role === "agent")
        .map((message) => normalizeReply(message.content)),
    );
  }, [detail.messages]);
  const uniqueReplies = useMemo(
    () => replies.filter((item) => !sentReplies.has(normalizeReply(item))),
    [replies, sentReplies],
  );
  // 详情每 2 秒轮询一次，suggestion 每次都会是新对象；用内容签名做依赖，
  // 避免每次轮询都把生成态重置，导致骨架屏一直闪。
  const suggestionSignature = useMemo(
    () => (suggestion ? `${suggestion.mode}\u0001${suggestion.replies.join("\u0001")}` : ""),
    [suggestion],
  );
  const hasSuggestion = Boolean(suggestion);
  const lastMessage = detail.messages[detail.messages.length - 1];
  const lastMessageKey = lastMessage?.id ?? lastMessage?.created_at ?? "";

  useEffect(() => {
    setPhase("generating");
    setIgnored(false);
    setVariant(0);
    setAdopted(false);
    if (!hasSuggestion) {
      setPhase("error");
      return;
    }
    const timer = window.setTimeout(() => setPhase("ready"), 650);
    return () => window.clearTimeout(timer);
  }, [
    detail.session_id,
    detail.messages.length,
    lastMessageKey,
    retryKey,
    suggestionSignature,
    hasSuggestion,
  ]);

  useEffect(() => {
    if (!adopted) return;
    const timer = window.setTimeout(() => setAdopted(false), 2400);
    return () => window.clearTimeout(timer);
  }, [adopted]);

  if (!enabled || ignored) return null;
  // 同一条回复已经发出去了，又没有新的候选：不重复打扰。
  if (suggestion && uniqueReplies.length === 0) return null;

  const reply = uniqueReplies.length ? uniqueReplies[variant % uniqueReplies.length] : "";

  const adopt = () => {
    if (!reply) return;
    if (onAdopt(reply)) setAdopted(true);
  };

  return (
    <section className="wb-copilot" aria-label="小天建议">
      <header className="wb-copilot-head">
        <span className="wb-copilot-mark" aria-hidden>
          天
        </span>
        <div className="wb-copilot-heading">
          <div className="wb-copilot-title">小天建议</div>
          {phase !== "ready" ? (
            <div className="wb-copilot-sub">
              {phase === "generating" ? "正在读取订单与制度…" : "生成失败，可直接回复"}
            </div>
          ) : null}
        </div>
        <span className="wb-copilot-grow" />
        <button
          type="button"
          className="wb-copilot-close"
          title="忽略这条建议"
          aria-label="忽略这条建议"
          onClick={() => setIgnored(true)}
        >
          ×
        </button>
      </header>

      {phase === "generating" ? (
        <div className="wb-copilot-skeleton" aria-label="正在生成建议">
          <div className="wb-copilot-skel-row">
            <span className="wb-copilot-skel-label" />
            <span className="wb-copilot-skel-line w-92" />
            <span className="wb-copilot-skel-line w-72" />
          </div>
        </div>
      ) : phase === "error" ? (
        <div className="wb-copilot-error">
          <div className="wb-copilot-error-title">这次没生成出来</div>
          <p>建议生成失败，人工可以直接回复，或者重试一次。</p>
          <button
            type="button"
            className="wb-btn"
            onClick={() => setRetryKey((value) => value + 1)}
          >
            重试
          </button>
        </div>
      ) : (
        <>
          <div className="wb-copilot-block is-reply">
            <div className="wb-copilot-label">
              <span className="wb-copilot-dot is-reply" aria-hidden />
              {suggestion ? MODE_LABELS[suggestion.mode] : "建议回复"}
            </div>
            <p className="wb-copilot-text">{reply}</p>
            <div className="wb-copilot-reply-foot">
              <button
                type="button"
                className={`wb-btn primary wb-copilot-adopt${adopted ? " is-adopted" : ""}`}
                onClick={adopt}
              >
                {adopted ? "已填入输入框" : "采用回复"}
              </button>
              <span className="wb-copilot-hint">只填入输入框，不会自动发送</span>
            </div>
          </div>

          <footer className="wb-copilot-foot">
            <span>发送前请确认</span>
            <span className="wb-copilot-grow" />
            {uniqueReplies.length > 1 ? (
              <button
                type="button"
                className="wb-copilot-swap"
                onClick={() => setVariant((value) => (value + 1) % replies.length)}
              >
                换一组
              </button>
            ) : null}
          </footer>
        </>
      )}
    </section>
  );
}
