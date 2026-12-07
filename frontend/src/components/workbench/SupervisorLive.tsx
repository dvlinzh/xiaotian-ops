import { useEffect, useMemo, useRef, useState } from "react";

import type { User } from "../../types";
import { Skeleton } from "../ui/Skeleton";
import FeedbackSubmitDrawer from "../feedback/FeedbackSubmitDrawer";
import CasePanel from "./CasePanel";
import MessageStream from "./MessageStream";
import OrderDrawer from "./OrderDrawer";
import OfflineGate from "./OfflineGate";
import Rail from "./Rail";
import SharedHeader from "./SharedHeader";
import StatusBar from "./StatusBar";
import TicketDrawer from "./TicketDrawer";
import { CloseDialog, ReassignDialog } from "./WorkbenchDialogs";
import { matchesFilter, sortConversations, sortUnassigned, timeValue } from "./listUtils";
import { closedToday } from "./queueCategories";
import { useConversations } from "./useConversations";
import { useCopilotOverview } from "./useCopilot";

interface Props {
  user: User;
  onLogout: () => void;
  onStatus: (status: string) => void;
}

export default function SupervisorLive({ user, onLogout, onStatus }: Props) {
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
    reassign,
    retryAgentTurn,
  } = useConversations("all", true);
  const copilot = useCopilotOverview();
  const [segment, setSegment] = useState("waiting");
  const [groupBy, setGroupBy] = useState<"status" | "agent">("agent");
  const [filter, setFilter] = useState("");
  const [ticketId, setTicketId] = useState<number | null>(null);
  const [orderNo, setOrderNo] = useState<string | null>(null);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [closeOpen, setCloseOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const segmentRef = useRef(segment);
  const lastSessionRef = useRef<string | null>(null);

  useEffect(() => {
    const sessionId = detail?.session_id ?? null;
    if (sessionId && sessionId !== lastSessionRef.current) {
      lastSessionRef.current = sessionId;
      setTicketId(null);
      setOrderNo(null);
    }
  }, [detail?.session_id]);

  const visible = useMemo(() => {
    const scoped = items
      .filter((item) => {
        if (segment === "active") return item.handling_mode !== "closed";
        if (segment === "waiting") return item.pending;
        if (segment === "overdue") return item.overdue;
        if (segment === "unassigned") return !item.owner && item.handling_mode !== "closed";
        // 历史只看今天关闭的，更早的去「会话历史」页翻。
        return closedToday(item);
      })
      .filter((item) => matchesFilter(item, filter));
    if (segment === "active") {
      return sortConversations(scoped);
    }
    if (segment === "waiting" || segment === "overdue") {
      return [...scoped].sort((a, b) => b.waiting_seconds - a.waiting_seconds);
    }
    if (segment === "closed") {
      return [...scoped].sort((a, b) => timeValue(b.closed_at) - timeValue(a.closed_at));
    }
    return sortUnassigned(scoped);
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
    if (segmentChanged) {
      select(visible.length > 0 ? visible[0].session_id : null);
    }
  }, [items, visible, selectedId, segment, loading, select]);

  const confirmClose = async (reason: string, conclusion: string) => {
    const ok = await close(reason, conclusion);
    if (ok) setCloseOpen(false);
  };

  const confirmReassign = async (ownerId: number) => {
    const ok = await reassign(ownerId);
    if (ok) setReassignOpen(false);
  };

  const statusMessage = connectionLost ? "" : error;
  const statusNode = statusMessage ? (
    <StatusBar message={statusMessage} tone="warn" onRetry={() => void refresh()} />
  ) : null;
  const canAct = detail != null && detail.handling_mode !== "closed";
  const readOnly = detail != null && detail.owner?.id !== user.id;
  const activeCount = items.filter((item) => item.handling_mode !== "closed").length;

  return (
    <div className="wb-app">
      <SharedHeader supervisor items={items} agents={agents} summary={summary} />
      <div className="wb-frame">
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
          supervisor
          groupBy={groupBy}
          onGroupBy={setGroupBy}
          onStatus={onStatus}
          onLogout={onLogout}
          loading={loading}
        />
        <div className="wb-workspace">
          {detailLoading && !detail ? (
            <main className="wb-chat">
              {statusNode}
              <div className="wb-messages">
                <Skeleton className="wb-skel-msg" h={54} />
                <Skeleton className="wb-skel-msg short" h={54} />
                <Skeleton className="wb-skel-msg" h={54} />
              </div>
            </main>
          ) : detail ? (
            <MessageStream
              detail={detail}
              readOnly={readOnly}
              busy={busy}
              failed={failed}
              showHead
              onTakeover={takeover}
              onHandback={() => {
                clearError();
                void handback();
              }}
              onSend={send}
              onRetry={retry}
              onRetryTurn={retryAgentTurn}
              status={statusNode}
              onReport={() => setFeedbackOpen(true)}
              copilot={copilot}
            />
          ) : (
            <main className="wb-chat">
              {statusNode}
              <div className="wb-chat-empty">
                {segment === "waiting" && activeCount > 0 ? (
                  <>
                    <p>暂无待处理</p>
                    <p className="wb-empty-sub">全部进行中 {activeCount} 条会话</p>
                    <button
                      type="button"
                      className="wb-btn primary"
                      onClick={() => setSegment("active")}
                    >
                      查看全部会话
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
              onOpenOrder={setOrderNo}
              showPolicyEvidence={copilot.enabled}
              actions={
                canAct ? (
                  <>
                    <button
                      type="button"
                      className="wb-btn primary"
                      disabled={busy}
                      onClick={() => void takeover()}
                    >
                      接管
                    </button>
                    <button
                      type="button"
                      className="wb-btn"
                      disabled={busy}
                      onClick={() => {
                        clearError();
                        setReassignOpen(true);
                      }}
                    >
                      转接
                    </button>
                    <button
                      type="button"
                      className="wb-btn danger"
                      disabled={busy}
                      onClick={() => {
                        clearError();
                        setCloseOpen(true);
                      }}
                    >
                      关闭
                    </button>
                  </>
                ) : undefined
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
      </div>
      <OfflineGate open={connectionLost} onRetry={() => void refresh()} />
      <TicketDrawer
        ticketId={ticketId}
        detail={detail}
        canSupervise
        onClose={() => setTicketId(null)}
        onChanged={() => void refresh()}
      />
      <OrderDrawer
        orderNo={orderNo}
        detail={detail}
        onClose={() => setOrderNo(null)}
        onChanged={() => void refresh()}
      />
      <FeedbackSubmitDrawer
        open={feedbackOpen}
        onClose={() => setFeedbackOpen(false)}
        source="workbench"
        user={user}
        detail={detail}
        pagePath="/workbench"
        pageLabel="工作台"
      />
      <CloseDialog
        open={closeOpen}
        busy={busy}
        error={error}
        tickets={detail?.tickets ?? []}
        onCancel={() => setCloseOpen(false)}
        onConfirm={(reason, conclusion) => void confirmClose(reason, conclusion)}
      />
      <ReassignDialog
        open={reassignOpen}
        busy={busy}
        error={error}
        agents={agents}
        currentOwnerId={detail?.owner?.id ?? null}
        onCancel={() => setReassignOpen(false)}
        onConfirm={(ownerId) => void confirmReassign(ownerId)}
      />
    </div>
  );
}
