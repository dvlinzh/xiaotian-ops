import { useEffect, useState } from "react";
import { ConfigProvider, Drawer } from "antd";

import { api, ApiError } from "../../api";
import { SkeletonList } from "../../components/ui/Skeleton";
import type { OrderNote } from "../../types";
import { serverDate } from "../../format";

interface Props {
  orderNo: string | null;
  orderLabel?: string;
  onClose: () => void;
}

function noteTime(iso: string): string {
  const date = serverDate(iso);
  if (!date) return "—";
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")} ${String(date.getHours()).padStart(2, "0")}:${String(
    date.getMinutes(),
  ).padStart(2, "0")}`;
}

export default function OrderNotesDrawer({ orderNo, orderLabel, onClose }: Props) {
  const [notes, setNotes] = useState<OrderNote[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [customerDraft, setCustomerDraft] = useState("");
  const [agentDraft, setAgentDraft] = useState("");

  const load = async () => {
    if (!orderNo) return;
    setLoading(true);
    setError("");
    try {
      setNotes(await api.listOrderNotes(orderNo));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "备注加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setCustomerDraft("");
    setAgentDraft("");
    if (orderNo) void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orderNo]);

  const add = async (kind: "customer" | "agent") => {
    if (!orderNo) return;
    const content = (kind === "customer" ? customerDraft : agentDraft).trim();
    if (!content) {
      setError(kind === "customer" ? "请填写顾客备注" : "请填写客服备注");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const note = await api.addOrderNote(orderNo, { kind, content });
      setNotes((prev) => [...prev, note]);
      if (kind === "customer") setCustomerDraft("");
      else setAgentDraft("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "备注保存失败");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (note: OrderNote) => {
    if (!orderNo || !note.can_delete) return;
    if (!window.confirm("删除这条客服备注？删除后列表不再展示，但系统仍保留审计记录。")) return;
    setBusy(true);
    setError("");
    try {
      setNotes(await api.deleteOrderNote(orderNo, note.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "备注删除失败");
    } finally {
      setBusy(false);
    }
  };

  const customerNotes = notes.filter((note) => note.kind === "customer");
  const agentNotes = notes.filter((note) => note.kind === "agent");

  return (
    <ConfigProvider theme={{ token: { colorPrimary: "#2f5c8f", borderRadius: 16 } }}>
      <Drawer
        open={orderNo != null}
        onClose={onClose}
        placement="right"
        width="var(--drawer-w)"
        title={orderNo ? `订单备注 · ${orderNo}` : "订单备注"}
        className="wb-drawer"
        rootClassName="wb-drawer-root"
      >
        {orderLabel ? <p className="od-note-order">{orderLabel}</p> : null}
        {error ? <p className="od-note-error">{error}</p> : null}

        <section className="od-note-block">
          <div className="od-note-head">
            <h4>顾客备注</h4>
            <span>商家可见 · 只能追加，不能修改或删除</span>
          </div>
          <div className="od-note-list">
            {customerNotes.length === 0 ? (
              loading ? (
                <SkeletonList rows={2} height={48} label="正在加载顾客备注" />
              ) : (
                <p className="od-note-empty">还没有顾客备注</p>
              )
            ) : (
              customerNotes.map((note) => (
                <article key={note.id} className="od-note-item">
                  <p>{note.content}</p>
                  <footer>
                    <span>{note.author_name}</span>
                    <time>{noteTime(note.created_at)}</time>
                  </footer>
                </article>
              ))
            )}
          </div>
          <textarea
            className="od-note-input"
            rows={2}
            maxLength={500}
            value={customerDraft}
            onChange={(event) => setCustomerDraft(event.target.value)}
            placeholder="代顾客补充一条备注，提交后不可修改/删除"
          />
          <div className="od-note-foot">
            <span>{customerDraft.length}/500</span>
            <button
              type="button"
              className="wb-btn primary"
              disabled={busy || !customerDraft.trim()}
              onClick={() => void add("customer")}
            >
              添加顾客备注
            </button>
          </div>
        </section>

        <section className="od-note-block">
          <div className="od-note-head">
            <h4>客服备注</h4>
            <span>仅客服团队内部可见 · 内容不可改，可逐条删除</span>
          </div>
          <div className="od-note-list">
            {agentNotes.length === 0 ? (
              loading ? (
                <SkeletonList rows={2} height={48} label="正在加载客服备注" />
              ) : (
                <p className="od-note-empty">还没有客服备注</p>
              )
            ) : (
              agentNotes.map((note) => (
                <article key={note.id} className="od-note-item is-internal">
                  <p>{note.content}</p>
                  <footer>
                    <span>{note.author_name}</span>
                    <time>{noteTime(note.created_at)}</time>
                    {note.can_delete ? (
                      <button
                        type="button"
                        className="od-note-delete"
                        disabled={busy}
                        onClick={() => void remove(note)}
                      >
                        删除
                      </button>
                    ) : null}
                  </footer>
                </article>
              ))
            )}
          </div>
          <textarea
            className="od-note-input"
            rows={2}
            maxLength={500}
            value={agentDraft}
            onChange={(event) => setAgentDraft(event.target.value)}
            placeholder="内部备注，供应商/顾客不可见"
          />
          <div className="od-note-foot">
            <span>{agentDraft.length}/500</span>
            <button
              type="button"
              className="wb-btn primary"
              disabled={busy || !agentDraft.trim()}
              onClick={() => void add("agent")}
            >
              添加客服备注
            </button>
          </div>
        </section>
      </Drawer>
    </ConfigProvider>
  );
}
