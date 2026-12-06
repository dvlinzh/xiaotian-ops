import { useEffect, useState } from "react";
import { ConfigProvider, Drawer } from "antd";

import { api, ApiError } from "../../api";
import TicketDetail, { type ActionPayload } from "../TicketDetail";
import type { ConversationDetail, Message, Ticket } from "../../types";

const POLL_MS = 3000;

interface Props {
  ticketId: number | null;
  detail: ConversationDetail | null;
  canSupervise: boolean;
  onClose: () => void;
  onChanged: () => void;
}

export default function TicketDrawer({ ticketId, detail, canSupervise, onClose, onChanged }: Props) {
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (ticketId == null) {
      setTicket(null);
      setError("");
      return;
    }
    let cancelled = false;
    setLoading(true);
    setTicket(null);
    setError("");
    const load = async () => {
      try {
        const data = await api.ticket(ticketId, detail?.session_id);
        if (!cancelled) {
          setTicket(data);
          setLoading(false);
        }
      } catch (err) {
        if (cancelled) return;
        setLoading(false);
        setError(err instanceof ApiError ? err.message : "工单加载失败");
      }
    };
    void load();
    const timer = window.setInterval(() => {
      if (!document.hidden) void load();
    }, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [ticketId, detail?.session_id]);

  const onAction = async (payload: ActionPayload) => {
    if (!ticket) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api.act(ticket.id, payload, detail?.session_id);
      setTicket(updated);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const onDownload = async (fileId: string, filename: string) => {
    if (!ticket) return;
    try {
      await api.downloadEvidence(ticket.id, fileId, filename);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "下载失败");
    }
  };

  const conversation: Message[] = detail
    ? detail.messages.map((message) => ({
        id: message.id,
        role: message.role,
        content: message.content,
        actor_id: message.actor_id,
        actor_name: message.actor_name,
        created_at: message.created_at,
      }))
    : [];

  return (
    <ConfigProvider theme={{ token: { colorPrimary: "#2f5c8f", borderRadius: 16 } }}>
      <Drawer
        open={ticketId != null}
        onClose={onClose}
        placement="right"
        width="var(--drawer-w)"
        title="工单详情"
        className="wb-drawer"
        rootClassName="wb-drawer-root"
      >
        {loading && !ticket ? (
          <div className="wb-loading">工单加载中…</div>
        ) : ticket ? (
          <TicketDetail
            key={ticket.id}
            ticket={ticket}
            conversation={conversation}
            canSupervise={canSupervise}
            busy={busy}
            error={error}
            onAction={(payload) => void onAction(payload)}
            onDownload={(fileId, filename) => void onDownload(fileId, filename)}
          />
        ) : (
          <div className="wb-loading">{error || "工单不存在"}</div>
        )}
      </Drawer>
    </ConfigProvider>
  );
}
