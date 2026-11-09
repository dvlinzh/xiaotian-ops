import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

import type { User } from "../../types";
import CasePanel from "./CasePanel";
import MessageStream from "./MessageStream";
import Rail from "./Rail";
import SharedHeader from "./SharedHeader";
import StatusBar from "./StatusBar";
import TicketDrawer from "./TicketDrawer";
import { CloseDialog, HandbackDialog } from "./WorkbenchDialogs";
import { matchesFilter, sortConversations } from "./listUtils";
import { categoryOf, DEFAULT_CATEGORIES, queueRank } from "./queueCategories";
import { useConversations } from "./useConversations";

interface Props {
  user: User;
  onLogout: () => void;
  onStatus: (status: string) => void;
  /** 队列范围：客服看自己的（mine），管理后台看全部（all） */
  scope?: "mine" | "all";
}

export default function AgentWorkbench({ user, onLogout, onStatus, scope = "mine" }: Props) {
  const {
    items,
    detail,
    selectedId,
    loading,
    detailLoading,
    error,
    connectionLost,
    busy,
    agents,
    summary,
    select,
    refresh,
    clearError,
    takeover,
    handback,
    send,
    failed,
    retry,
    close,
  } = useConversations(scope, scope === "all");
  const [segment, setSegment] = useState("default");
  const [filter, setFilter] = useState("");
  const [ticketId, setTicketId] = useState<number | null>(null);
  const [closeOpen, setCloseOpen] = useState(false);
  const [handbackOpen, setHandbackOpen] = useState(false);
  const segmentRef = useRef(segment);

  useEffect(() => {
    setTicketId(null);
  }, [detail?.session_id]);

  const visible = useMemo(() => {
    const scoped = items
      .filter((item) =>
        segment === "default"
          ? DEFAULT_CATEGORIES.includes(categoryOf(item))
          : categoryOf(item) === segment,
      )
      .filter((item) => matchesFilter(item, filter));
    // 先按列表原有紧急度排序，再按分段归位（稳定排序）：待接管 > 接待中 > AI > 历史。
    return sortConversations(scoped).sort((a, b) => queueRank(a) - queueRank(b));
  }, [items, segment, filter]);

  useEffect(() => {
    if (loading) return;
    const segmentChanged = segmentRef.current !== segment;
    segmentRef.current = segment;
    const selectedExists =
      selectedId != null && items.some((item) => item.session_id === selectedId);
    if (!selectedExists) {
      if (visible.length > 0) select(visible[0].session_id);
      else if (selectedId) select(null);
      return;
    }
    // 切分段时跟随新分段；动作导致会话换段时保留当前详情。
    if (segmentChanged) {
      select(visible.length > 0 ? visible[0].session_id : null);
    }
  }, [items, visible, selectedId, segment, loading, select]);

  const confirmClose = async (reason: string, conclusion: string) => {
    const ok = await close(reason, conclusion);
    if (ok) setCloseOpen(false);
  };

  const confirmHandback = async (reason: string, commitments: string[]) => {
    const ok = await handback(reason, commitments);
    if (ok) setHandbackOpen(false);
  };

  const statusMessage = connectionLost ? "连接中断，正在重试" : error;
  const aiCount = items.filter((item) => categoryOf(item) === "ai").length;
  const [previewStatus, setPreviewStatus] = useState(user.status);
  return (
    <div className="wb-app wb-app-cards">
      {scope === "all" ? (
        <header className="wb-page-title">
          <h1>工作台</h1>
          <span>主管视角 · 全部会话</span>
        </header>
      ) : (
        <SharedHeader detail={detail} supervisor={false} items={items} agents={agents} summary={summary} />
      )}
      <Rail
        user={user}
        items={items}
        visible={visible}
        selectedId={selectedId}
        onSelect={select}
        filter={filter}
        onFilter={setFilter}
        segment={segment}
        onSegment={setSegment}
        supervisor={false}
        groupBy="status"
        onGroupBy={() => undefined}
        onStatus={(next) => {
          setPreviewStatus(next);
          onStatus(next);
        }}
        status={previewStatus}
        onLogout={onLogout}
        loading={loading}
      />
      <div className="wb-workspace">
        <StatusBar message={statusMessage} onRetry={() => void refresh()} />
        {detailLoading && !detail ? (
          <main className="wb-chat">
            <div className="wb-messages">
              <div className="wb-skel-msg" />
              <div className="wb-skel-msg short" />
              <div className="wb-skel-msg" />
            </div>
          </main>
        ) : detail ? (
          <MessageStream
            detail={detail}
            readOnly={false}
            busy={busy}
            failed={failed}
            hideSteps={scope === "all"}
            showHead={scope === "all"}
            onTakeover={takeover}
            onHandback={() => {
              clearError();
              setHandbackOpen(true);
            }}
            onClose={() => {
              clearError();
              setCloseOpen(true);
            }}
            onSend={send}
            onRetry={retry}
          />
        ) : (
          <main className="wb-chat">
            <div className="wb-chat-empty">
              {segment === "default" && aiCount > 0 ? (
                <>
                  <p>暂无待接管或接待中会话</p>
                  <p className="wb-empty-sub">AI 正在托管 {aiCount} 条会话</p>
                  <button
                    type="button"
                    className="wb-btn primary"
                    onClick={() => setSegment("ai")}
                  >
                    查看 AI 托管
                  </button>
                </>
              ) : (
                "选择一条会话开始"
              )}
            </div>
          </main>
        )}
        {detail ? (
          <CasePanel
            detail={detail}
            onOpenTicket={setTicketId}
            actions={
              <>
                <button
                  type="button"
                  className="wb-btn primary"
                  disabled={detail.tickets.length === 0}
                  onClick={() => detail.tickets[0] && setTicketId(detail.tickets[0].id)}
                >
                  打开工单
                </button>
                {detail.handling_mode !== "closed" ? (
                  <button
                    type="button"
                    className="wb-btn quiet"
                    onClick={() => {
                      clearError();
                      setCloseOpen(true);
                    }}
                  >
                    关闭会话
                  </button>
                ) : null}
              </>
            }
          />
        ) : (
          <aside className="wb-case">
            <div className="wb-case-body">
              <p className="wb-empty">暂无会话信息</p>
            </div>
          </aside>
        )}
      </div>
      <TicketDrawer
        ticketId={ticketId}
        detail={detail}
        canSupervise={false}
        onClose={() => setTicketId(null)}
        onChanged={() => void refresh()}
      />
      <CloseDialog
        open={closeOpen}
        busy={busy}
        error={error}
        tickets={detail?.tickets ?? []}
        onCancel={() => setCloseOpen(false)}
        onConfirm={(reason, conclusion) => void confirmClose(reason, conclusion)}
      />
      <HandbackDialog
        open={handbackOpen}
        busy={busy}
        error={error}
        onCancel={() => setHandbackOpen(false)}
        onConfirm={(reason, commitments) => void confirmHandback(reason, commitments)}
      />
    </div>
  );
}
