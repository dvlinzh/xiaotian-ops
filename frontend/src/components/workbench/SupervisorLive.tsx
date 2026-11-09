import { useEffect, useMemo, useRef, useState } from "react";

import type { User } from "../../types";
import CasePanel from "./CasePanel";
import MessageStream from "./MessageStream";
import Rail from "./Rail";
import SharedHeader from "./SharedHeader";
import StatusBar from "./StatusBar";
import TicketDrawer from "./TicketDrawer";
import { CloseDialog, HandbackDialog, ReassignDialog } from "./WorkbenchDialogs";
import { matchesFilter, sortConversations, sortUnassigned, timeValue } from "./listUtils";
import { useConversations } from "./useConversations";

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
  } = useConversations("all", true);
  const [segment, setSegment] = useState("waiting");
  const [groupBy, setGroupBy] = useState<"status" | "agent">("agent");
  const [filter, setFilter] = useState("");
  const [ticketId, setTicketId] = useState<number | null>(null);
  const [closeOpen, setCloseOpen] = useState(false);
  const [handbackOpen, setHandbackOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const segmentRef = useRef(segment);

  useEffect(() => {
    setTicketId(null);
  }, [detail?.session_id]);

  const visible = useMemo(() => {
    const scoped = items
      .filter((item) => {
        if (segment === "active") return item.handling_mode !== "closed";
        if (segment === "waiting") return item.handling_mode === "waiting_human";
        if (segment === "overdue") return item.overdue;
        if (segment === "unassigned") return !item.owner && item.handling_mode !== "closed";
        return item.handling_mode === "closed";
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

  const confirmHandback = async (reason: string, commitments: string[]) => {
    const ok = await handback(reason, commitments);
    if (ok) setHandbackOpen(false);
  };

  const confirmReassign = async (ownerId: number) => {
    const ok = await reassign(ownerId);
    if (ok) setReassignOpen(false);
  };

  const statusMessage = connectionLost ? "连接中断，正在重试" : error;
  const canAct = detail != null && detail.handling_mode !== "closed";
  const readOnly = detail != null && detail.owner?.id !== user.id;
  const activeCount = items.filter((item) => item.handling_mode !== "closed").length;

  return (
    <div className="wb-app">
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
        <StatusBar message={statusMessage} onRetry={() => void refresh()} />
        <SharedHeader detail={detail} supervisor items={items} agents={agents} summary={summary} />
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
            readOnly={readOnly}
            busy={busy}
            failed={failed}
            onTakeover={takeover}
            onHandback={() => {
              clearError();
              setHandbackOpen(true);
            }}
            onSend={send}
            onRetry={retry}
          />
        ) : (
          <main className="wb-chat">
            <div className="wb-chat-empty">
              {segment === "waiting" && activeCount > 0 ? (
                <>
                  <p>暂无待接管</p>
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
            showTicketLink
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
                    改派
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
      <TicketDrawer
        ticketId={ticketId}
        detail={detail}
        canSupervise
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
