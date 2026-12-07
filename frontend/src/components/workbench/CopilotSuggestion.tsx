import { useEffect, useMemo, useState } from "react";

import type { ConversationDetail } from "../../types";
import { buildCopilotSuggestion } from "./copilot-suggest";
import "./copilot.css";

interface Props {
  detail: ConversationDetail;
  enabled: boolean;
  suggestionLimit: number;
  showEvidenceLink: boolean;
  /** 返回 false 表示客服取消了替换，卡片不要标记「已采用」 */
  onAdopt: (text: string) => boolean;
}

type Phase = "generating" | "ready";

export default function CopilotSuggestion({
  detail,
  enabled,
  suggestionLimit,
  showEvidenceLink,
  onAdopt,
}: Props) {
  const [phase, setPhase] = useState<Phase>("generating");
  const [variant, setVariant] = useState(0);
  const [ignored, setIgnored] = useState(false);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [adopted, setAdopted] = useState(false);
  const suggestion = useMemo(() => buildCopilotSuggestion(detail), [detail]);
  const replies = useMemo(
    () => suggestion.replies.slice(0, Math.max(1, Math.min(3, suggestionLimit))),
    [suggestion.replies, suggestionLimit],
  );
  const lastMessage = detail.messages[detail.messages.length - 1];
  const lastMessageKey = lastMessage?.id ?? lastMessage?.created_at ?? "";

  useEffect(() => {
    setPhase("generating");
    setIgnored(false);
    setVariant(0);
    setAdopted(false);
    const timer = window.setTimeout(() => setPhase("ready"), 700);
    return () => window.clearTimeout(timer);
  }, [detail.session_id, detail.messages.length, lastMessageKey]);

  useEffect(() => {
    if (!adopted) return;
    const timer = window.setTimeout(() => setAdopted(false), 2400);
    return () => window.clearTimeout(timer);
  }, [adopted]);

  if (!enabled || ignored) return null;

  const reply = replies[variant % replies.length] ?? "";

  const adopt = () => {
    if (!reply) return;
    if (onAdopt(reply)) setAdopted(true);
  };

  return (
    <section className="wb-copilot" aria-label="Copilot 接管建议">
      <header className="wb-copilot-head">
        <span className="wb-copilot-mark" aria-hidden>
          C
        </span>
        <div className="wb-copilot-heading">
          <div className="wb-copilot-title">
            Copilot <span>接管建议</span>
          </div>
          <div className="wb-copilot-sub">
            {phase === "generating" ? "正在读取订单与规则…" : "基于当前会话、订单与规则"}
          </div>
        </div>
        <span className="wb-copilot-grow" />
        {phase === "ready" && showEvidenceLink ? (
          <button
            type="button"
            className={`wb-copilot-evidence-btn${evidenceOpen ? " is-open" : ""}`}
            aria-expanded={evidenceOpen}
            onClick={() => setEvidenceOpen((value) => !value)}
          >
            依据 {suggestion.evidence.length}
          </button>
        ) : null}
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
            <span className="wb-copilot-skel-line w-88" />
            <span className="wb-copilot-skel-line w-64" />
          </div>
          <div className="wb-copilot-skel-row">
            <span className="wb-copilot-skel-label" />
            <span className="wb-copilot-skel-line w-92" />
            <span className="wb-copilot-skel-line w-72" />
          </div>
        </div>
      ) : (
        <>
          <div className="wb-copilot-block is-action">
            <div className="wb-copilot-label">
              <span className="wb-copilot-dot" aria-hidden />
              建议动作
            </div>
            <p className="wb-copilot-text">{suggestion.action}</p>
          </div>

          <div className="wb-copilot-block is-reply">
            <div className="wb-copilot-label">
              <span className="wb-copilot-dot is-reply" aria-hidden />
              建议回复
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
            <span>依据 {suggestion.evidence.length} 条 · 发送前请确认</span>
            <span className="wb-copilot-grow" />
            {replies.length > 1 ? (
              <button
                type="button"
                className="wb-copilot-swap"
                onClick={() => setVariant((value) => (value + 1) % replies.length)}
              >
                换一组
              </button>
            ) : null}
          </footer>

          {showEvidenceLink && evidenceOpen ? (
            <div className="wb-copilot-evidence" aria-label="Copilot 建议依据">
              {suggestion.evidence.length === 0 ? (
                <p className="wb-copilot-evidence-empty">当前会话没有可引用的原文。</p>
              ) : (
                suggestion.evidence.map((item, index) => (
                  <div className="wb-copilot-evidence-item" key={`${item.title}-${index}`}>
                    <div className="wb-copilot-evidence-meta">
                      <b>{item.title}</b>
                      <span>{item.source}</span>
                    </div>
                    <p>{item.quote}</p>
                  </div>
                ))
              )}
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
