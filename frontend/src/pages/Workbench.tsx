import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError, loadUser } from "../api";
import TicketDetail, { type ActionPayload } from "../components/TicketDetail";
import TicketQueue from "../components/TicketQueue";
import type { Message, Ticket } from "../types";

const REASON_OPTIONS = [
  { value: "change_of_plan", label: "临时去不了" },
  { value: "illness", label: "生病" },
  { value: "weather", label: "天气" },
  { value: "consumed", label: "已消费" },
  { value: "other", label: "其他" },
];

function ManualTicketForm({ onCreated, onCancel }: { onCreated: (ticket: Ticket) => void; onCancel: () => void }) {
  const [orderNo, setOrderNo] = useState("");
  const [phone, setPhone] = useState("");
  const [request, setRequest] = useState("");
  const [reason, setReason] = useState("change_of_plan");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const ticket = await api.manualTicket({
        order_no: orderNo.trim(),
        phone: phone.trim(),
        request: request.trim(),
        reason_category: reason,
      });
      onCreated(ticket);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "建单失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="panel manual-form" onSubmit={submit}>
      <header className="panel-head">
        <h3>人工建单</h3>
        <span className="muted small">bot 故障或电话咨询时使用</span>
      </header>
      <div className="form-grid">
        <label>
          订单号
          <input value={orderNo} onChange={(event) => setOrderNo(event.target.value)} required />
        </label>
        <label>
          手机号
          <input value={phone} onChange={(event) => setPhone(event.target.value)} required />
        </label>
        <label>
          原因分类
          <select value={reason} onChange={(event) => setReason(event.target.value)}>
            {REASON_OPTIONS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label>
        顾客诉求
        <textarea rows={2} value={request} onChange={(event) => setRequest(event.target.value)} required />
      </label>
      {error ? <div className="callout danger">{error}</div> : null}
      <div className="action-row">
        <button type="submit" className="primary-button" disabled={busy}>
          {busy ? "创建中…" : "创建工单"}
        </button>
        <button type="button" className="ghost-button" onClick={onCancel}>
          取消
        </button>
      </div>
    </form>
  );
}

export default function Workbench() {
  const user = loadUser();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [filter, setFilter] = useState("");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<Ticket | null>(null);
  const [conversation, setConversation] = useState<Message[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showManual, setShowManual] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const list = await api.tickets(filter || undefined);
      setTickets(list);
      setLoading(false);
      setSelectedId((prev) => prev ?? (list.length ? list[0].id : null));
    } catch (err) {
      setLoading(false);
      setError(err instanceof ApiError ? err.message : "工单加载失败");
    }
  }, [filter]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (selectedId == null) {
      setDetail(null);
      setConversation([]);
      return;
    }
    let cancelled = false;
    api
      .ticket(selectedId)
      .then((ticket) => {
        if (!cancelled) setDetail(ticket);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof ApiError ? err.message : "工单加载失败");
      });
    const timer = window.setInterval(() => {
      api
        .ticket(selectedId)
        .then((ticket) => setDetail(ticket))
        .catch(() => undefined);
    }, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [selectedId]);

  const sessionId = detail?.session_id ?? null;
  useEffect(() => {
    if (!sessionId) {
      setConversation([]);
      return;
    }
    let cancelled = false;
    api
      .history(sessionId)
      .then((rows) => {
        if (!cancelled) setConversation(rows);
      })
      .catch(() => {
        if (!cancelled) setConversation([]);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const onAction = async (payload: ActionPayload) => {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      const updated = await api.act(detail.id, payload);
      setDetail(updated);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const onDownload = async (fileId: string, filename: string) => {
    if (!detail) return;
    try {
      await api.downloadEvidence(detail.id, fileId, filename);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "下载失败");
    }
  };

  return (
    <div className="workbench">
      <div className="workbench-toolbar">
        <div className="muted small">每 3 秒自动刷新 · 所有金额与政策以工单快照为准</div>
        <button type="button" className="ghost-button" onClick={() => setShowManual((value) => !value)}>
          {showManual ? "收起建单" : "手动建单"}
        </button>
      </div>
      {showManual ? (
        <ManualTicketForm
          onCancel={() => setShowManual(false)}
          onCreated={(ticket) => {
            setShowManual(false);
            setSelectedId(ticket.id);
            void refresh();
          }}
        />
      ) : null}
      <div className="workbench-body">
        <TicketQueue
          tickets={tickets}
          filter={filter}
          selectedId={selectedId}
          loading={loading}
          onFilter={(value) => {
            setFilter(value);
            setSelectedId(null);
            setDetail(null);
          }}
          onSelect={setSelectedId}
        />
        {detail ? (
          <TicketDetail
            key={detail.id}
            ticket={detail}
            conversation={conversation}
            canSupervise={user?.role === "supervisor"}
            busy={busy}
            error={error}
            onAction={onAction}
            onDownload={onDownload}
          />
        ) : (
          <div className="empty-detail">
            <h2>选择一张工单</h2>
            <p className="muted">左侧队列按创建时间排序；新工单会自动分配，但需要客服打开后才进入核对中。</p>
            {error ? <div className="callout danger">{error}</div> : null}
          </div>
        )}
      </div>
    </div>
  );
}
