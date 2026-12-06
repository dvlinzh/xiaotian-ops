import { useEffect, useMemo, useState } from "react";

import Drawer from "../../admin/components/Drawer";
import { api } from "../../api";
import type { ConversationDetail, FeedbackContext, User } from "../../types";
import "../../styles/feedback.css";

type Props = {
  open: boolean;
  onClose: () => void;
  source: "workbench" | "app";
  user: User;
  /** 工作台：当前会话；应用内：不传 */
  detail?: ConversationDetail | null;
  pagePath?: string;
  pageLabel?: string;
};

const WORKBENCH_CATEGORIES = ["答非所问", "信息有误", "流程不对", "语气不当", "建议", "其他"];
const APP_CATEGORIES = ["功能异常", "数据不对", "界面问题", "建议", "其他"];

const ROLE_LABEL: Record<string, string> = {
  user: "顾客",
  agent: "人工",
  bot: "AI",
  assistant: "AI",
};

function roleLabel(role: string): string {
  return ROLE_LABEL[role] ?? role ?? "消息";
}

export default function FeedbackSubmitDrawer({
  open,
  onClose,
  source,
  user,
  detail,
  pagePath = "",
  pageLabel = "",
}: Props) {
  const categories = source === "workbench" ? WORKBENCH_CATEGORIES : APP_CATEGORIES;
  const [category, setCategory] = useState(categories[0]);
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  useEffect(() => {
    if (!open) return;
    setCategory(categories[0]);
    setDescription("");
    setBusy(false);
    setError("");
    setDone(false);
    // 每次打开都是一张新反馈，不保留上一次的草稿。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, source]);

  const messages = detail?.messages ?? [];
  const contextLabel = useMemo(() => {
    if (source === "workbench" && detail) {
      return [
        detail.conversation_no || "当前会话",
        detail.customer_name || "",
        detail.order_no ? `订单 ${detail.order_no}` : "",
        `${messages.length} 条消息`,
      ]
        .filter(Boolean)
        .join(" · ");
    }
    return pageLabel ? `当前页面：${pageLabel}` : "当前页面";
  }, [detail, messages.length, pageLabel, source]);

  const submit = async () => {
    const text = description.trim();
    if (!text) {
      setError("请先写下问题");
      return;
    }
    setBusy(true);
    setError("");
    const context: FeedbackContext = {
      customer_name: detail?.customer_name ?? "",
      order_no: detail?.order_no ?? "",
      product_name: detail?.product_name ?? "",
      handling_mode: detail?.handling_mode ?? "",
      conversation_no: detail?.conversation_no ?? "",
      page_path: pagePath,
      page_label: pageLabel,
      messages: detail
        ? messages.map((message) => ({
            role: message.role,
            content: message.content,
            actor_name: message.actor_name ?? "",
            created_at: message.created_at,
          }))
        : [],
    };
    try {
      await api.submitFeedback({
        source,
        category,
        description: text,
        session_id: detail?.session_id,
        conversation_no: detail?.conversation_no,
        page_path: pagePath,
        page_label: pageLabel,
        context,
      });
      setDone(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "提交失败，请稍后再试");
    } finally {
      setBusy(false);
    }
  };

  const title = source === "workbench" ? "报告问题" : "问题反馈";
  const eyebrow = source === "workbench" ? "AI 客服 · 本次会话" : "系统与 Agent";

  return open ? (
    <Drawer
      onClose={onClose}
      eyebrow={eyebrow}
      title={title}
      sub={
        source === "workbench"
          ? "已自动带上本次会话的全部上下文，不需要再选轮次。"
          : "写下你遇到的问题或建议，提交后由开发者统一处理。"
      }
      footer={
        done ? (
          <button type="button" className="fb-btn fb-btn--primary" onClick={onClose}>
            关闭
          </button>
        ) : (
          <>
            <button type="button" className="fb-btn" onClick={onClose} disabled={busy}>
              取消
            </button>
            <span className="fb-grow" />
            <button
              type="button"
              className="fb-btn fb-btn--primary"
              onClick={() => void submit()}
              disabled={busy || !description.trim()}
            >
              {busy ? "提交中…" : "提交反馈"}
            </button>
          </>
        )
      }
    >
      {done ? (
        <div className="fb-success">
          <span className="fb-success__mark">✓</span>
          <h3>已提交</h3>
          <p>开发者会统一查看和处理这条反馈。</p>
        </div>
      ) : (
        <div className="fb-submit">
          <div className="fb-context-card">
            <div className="fb-context-card__head">
              <span className="fb-context-card__title">
                {source === "workbench" ? "本次会话" : "提交位置"}
              </span>
              <span className="fb-context-card__meta">{contextLabel}</span>
            </div>
            {source === "workbench" && messages.length > 0 ? (
              <details className="fb-context-details">
                <summary>查看完整对话（{messages.length} 条）</summary>
                <div className="fb-context-thread">
                  {messages.map((message, index) => (
                    <div className="fb-context-msg" key={`${message.id ?? index}-${message.created_at}`}>
                      <span className="fb-context-msg__who">{roleLabel(message.role)}</span>
                      <span className="fb-context-msg__text">{message.content || "（图片消息）"}</span>
                    </div>
                  ))}
                </div>
              </details>
            ) : source === "app" ? (
              <p className="fb-context-card__note">
                会自动带上当前页面、账号和提交时间，不需要你填写。
              </p>
            ) : (
              <p className="fb-context-card__note">这条会话暂时没有可附带的消息。</p>
            )}
          </div>

          <section className="fb-field">
            <span className="fb-field__label">问题类型</span>
            <div className="fb-pills" role="group" aria-label="问题类型">
              {categories.map((item) => (
                <button
                  type="button"
                  key={item}
                  className={`fb-pill${category === item ? " is-on" : ""}`}
                  aria-pressed={category === item}
                  onClick={() => setCategory(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </section>

          <section className="fb-field">
            <label className="fb-field__label" htmlFor="fb-description">
              {source === "workbench" ? "问题" : "问题或建议"}
            </label>
            <textarea
              id="fb-description"
              className="fb-textarea"
              value={description}
              maxLength={2000}
              placeholder={
                source === "workbench"
                  ? "AI 哪一步不对？它说了什么、实际应该怎么做？"
                  : "例如：哪个页面、点了什么、看到了什么异常，或你希望增加什么。"
              }
              onChange={(event) => setDescription(event.target.value)}
            />
            <span className="fb-field__hint">{description.length} / 2000</span>
          </section>

          {error ? <p className="fb-error">{error}</p> : null}
          <p className="fb-submit__note">
            提交人：{user.name} · {source === "workbench" ? "工作台" : pageLabel || "后台"}
          </p>
        </div>
      )}
    </Drawer>
  ) : null;
}
