// 历史会话详情抽屉：右侧滑出，内容复用 SessionTrace；底部放上一条 / 下一条。
// 漏网会话可以在这里手动补进问题诊断，或直接转成评测用例加入评测集。
import { useEffect, useState } from "react";

import { api } from "../../api";
import type { ObserveSessionDetail } from "../../types";
import SessionEvalDialog from "./SessionEvalDialog";
import SessionTrace from "./SessionTrace";
import Drawer from "./Drawer";

type Flash = { text: string; tone: "ok" | "bad" } | null;

const STATUS_TEXT: Record<string, string> = {
  pending: "待处理",
  done: "已处理",
  dismissed: "无需处理",
};

export default function SessionDrawer({
  detail,
  detailError,
  focusMessageId,
  canDiagnose = false,
  canPromote = false,
  onClose,
  index,
  total,
  onPrev,
  onNext,
  onChanged,
}: {
  detail: ObserveSessionDetail | null;
  detailError: string;
  /** 检索命中的消息：滚到这句并高亮 */
  focusMessageId?: number | null;
  /** 能否把会话补进问题诊断 */
  canDiagnose?: boolean;
  /** 能否把会话转成评测用例 */
  canPromote?: boolean;
  onClose: () => void;
  index: number;
  total: number;
  onPrev: () => void;
  onNext: () => void;
  /** 工单 / 用例写完后刷新详情与列表 */
  onChanged?: () => void;
}) {
  const [ticketBusy, setTicketBusy] = useState(false);
  const [evalOpen, setEvalOpen] = useState(false);
  const [flash, setFlash] = useState<Flash>(null);

  const addTicket = async () => {
    if (!detail) return;
    setTicketBusy(true);
    setFlash(null);
    try {
      const res = await api.createDiagnosisTicket(detail.session.session_id);
      setFlash({
        text: res.created
          ? `已加入问题诊断：${res.ticket.ticket_no}，去「会话问题诊断」处理。`
          : `这条会话已经在问题诊断里：${res.ticket.ticket_no}。`,
        tone: "ok",
      });
      onChanged?.();
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "加入问题诊断失败", tone: "bad" });
    } finally {
      setTicketBusy(false);
    }
  };

  const ticket = detail?.ticket ?? null;
  const examples = detail?.eval_examples ?? [];

  // 抽屉打开时，上下方向键 / W S 也能翻会话；输入框和弹窗里不抢键盘。
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (evalOpen || event.isComposing || event.defaultPrevented) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (target.isContentEditable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
          return;
        }
      }
      const key = event.key.toLowerCase();
      if (key === "arrowup" || key === "w") {
        event.preventDefault();
        if (index > 0) onPrev();
      } else if (key === "arrowdown" || key === "s") {
        event.preventDefault();
        if (index >= 0 && index < total - 1) onNext();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [evalOpen, index, total, onPrev, onNext]);

  return (
    <>
    <Drawer
      onClose={onClose}
      width="wide"
      headless
      flush
      className="ops-drawer"
      ariaLabel="历史会话详情"
      footer={
        <div className="ops-history-foot">
          {flash ? (
            <p className={`ops-flash${flash.tone === "ok" ? " is-ok" : " is-bad"}`}>
              {flash.text}
            </p>
          ) : null}

          <div className="ops-history-bar">
            {canDiagnose || canPromote ? (
              <div className="ops-history-actions">
                {canDiagnose ? (
                  ticket ? (
                    <button type="button" className="ops-btn is-added" disabled>
                      已加入问题诊断
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="ops-btn ops-btn--primary"
                      disabled={!detail || ticketBusy}
                      onClick={() => void addTicket()}
                    >
                      {ticketBusy ? "加入中…" : "加入问题诊断"}
                    </button>
                  )
                ) : null}
                {canPromote ? (
                  <button
                    type="button"
                    className={`ops-btn${ticket ? " ops-btn--primary" : ""}`}
                    disabled={!detail}
                    onClick={() => {
                      setFlash(null);
                      setEvalOpen(true);
                    }}
                  >
                    加入评测题
                  </button>
                ) : null}
              </div>
            ) : null}

            <div className="ops-history-meta">
              <span
                className={`ops-history-chip${ticket ? ` is-ticket is-${ticket.status}` : " is-empty"}`}
                aria-label={
                  ticket
                    ? `已在问题诊断 ${ticket.ticket_no}，状态 ${STATUS_TEXT[ticket.status] ?? ticket.status}`
                    : "未加入诊断"
                }
              >
                <i className="ops-history-chip__dot" aria-hidden="true" />
                {ticket
                  ? `${ticket.ticket_no} · ${STATUS_TEXT[ticket.status] ?? ticket.status}`
                  : "未加入诊断"}
              </span>
              {examples.length ? (
                <span
                  className="ops-history-chip is-muted"
                  aria-label={`已加入 ${examples.length} 题，所属评测集 ${examples
                    .map((item) => item.dataset_name)
                    .join("、")}`}
                >
                  已加入 {examples.length} 题
                </span>
              ) : null}
            </div>

            <div className="ops-history-pager">
              <button
                type="button"
                className="ops-btn ops-btn--icon"
                disabled={index <= 0}
                onClick={onPrev}
                title="上一条（↑ / W）"
                aria-label="上一条"
                aria-keyshortcuts="ArrowUp W"
              >
                ↑
              </button>
              <span className="ops-list__page">
                {index >= 0 ? index + 1 : "—"} / {total}
              </span>
              <button
                type="button"
                className="ops-btn ops-btn--icon"
                disabled={index < 0 || index >= total - 1}
                onClick={onNext}
                title="下一条（↓ / S）"
                aria-label="下一条"
                aria-keyshortcuts="ArrowDown S"
              >
                ↓
              </button>
            </div>
          </div>
        </div>
      }
    >
      <SessionTrace
        detail={detail}
        detailError={detailError}
        focusMessageId={focusMessageId}
        actions={
          <button type="button" className="adm-drawer__close" aria-label="关闭" onClick={onClose}>
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
            >
              <path d="m6 6 12 12M18 6 6 18" />
            </svg>
          </button>
        }
      />
    </Drawer>

      {detail && evalOpen ? (
        <SessionEvalDialog
          detail={detail}
          onClose={() => setEvalOpen(false)}
          onSaved={(example) => {
            setEvalOpen(false);
            setFlash({ text: `已加入评测题，评测集：${example.dataset_name}。`, tone: "ok" });
            onChanged?.();
          }}
        />
      ) : null}
    </>
  );
}
