import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";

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
import { matchesFilter, sortConversations } from "./listUtils";
import { categoryOf, closedToday, DEFAULT_CATEGORIES, queueRank } from "./queueCategories";
import { useConversations } from "./useConversations";
import { useCopilotOverview } from "./useCopilot";

interface Props {
  user: User;
  onLogout: () => void;
  onStatus?: (status: string) => void;
  /** 队列范围：客服看自己的（mine），管理后台看全部（all） */
  scope?: "mine" | "all";
  /** 只读：能看全部会话，不能接管、不能发消息（开发者默认这样）。 */
  readOnly?: boolean;
}

export default function AgentWorkbench({ user, onLogout, onStatus, scope = "mine", readOnly = false }: Props) {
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
  } = useConversations(scope, scope === "all");
  const copilot = useCopilotOverview();
  const [segment, setSegment] = useState("default");
  const [filter, setFilter] = useState("");
  const [ticketId, setTicketId] = useState<number | null>(null);
  const [orderNo, setOrderNo] = useState<string | null>(null);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [closeOpen, setCloseOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const segmentRef = useRef(segment);
  const lastSessionRef = useRef<string | null>(null);

  useEffect(() => {
    // 只在真正换会话时收起抽屉；轮询时 detail 可能短暂为 null，不能误关。
    const sessionId = detail?.session_id ?? null;
    if (sessionId && sessionId !== lastSessionRef.current) {
      lastSessionRef.current = sessionId;
      setTicketId(null);
      setOrderNo(null);
    }
  }, [detail?.session_id]);

  const visible = useMemo(() => {
    const scoped = items
      .filter((item) =>
        segment === "default"
          ? DEFAULT_CATEGORIES.includes(categoryOf(item))
          : segment === "history"
            ? closedToday(item)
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

  const confirmReassign = async (ownerId: number) => {
    const ok = await reassign(ownerId);
    if (ok) setReassignOpen(false);
  };

  // 断线走整块遮罩（OfflineGate），顶部那条只留「这一步没成」的动作错误
  const statusMessage = connectionLost ? "" : error;
  const statusNode = statusMessage ? (
    <StatusBar message={statusMessage} tone="warn" onRetry={() => void refresh()} />
  ) : null;
  const aiCount = items.filter((item) => categoryOf(item) === "ai").length;
  const [previewStatus, setPreviewStatus] = useState(user.status);
  return (
    <div className="wb-app wb-app-cards">
      <SharedHeader
        supervisor={scope === "all"}
        items={items}
        agents={agents}
        summary={summary}
      />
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
          supervisor={false}
          groupBy="status"
          onGroupBy={() => undefined}
          onStatus={
            onStatus
              ? (next) => {
                  setPreviewStatus(next);
                  onStatus(next);
                }
              : undefined
          }
          status={previewStatus}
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
              hideSteps={scope === "all"}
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
                {segment === "default" && aiCount > 0 ? (
                  <>
                    <p>暂无待处理或接待中会话</p>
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
              onOpenOrder={setOrderNo}
              showPolicyEvidence={copilot.enabled}
              actions={
                !readOnly && detail.handling_mode !== "closed" ? (
                  <>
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
                      关闭会话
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
        canSupervise={false}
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
        pagePath="/admin/workbench"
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
