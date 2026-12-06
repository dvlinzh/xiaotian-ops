import { useEffect, useMemo, useState } from "react";
import { Modal } from "antd";

import { api, ApiError } from "../../api";
import type { AdminOrder } from "../../types";
import FieldTip from "./FieldTip";

interface Props {
  open: boolean;
  orders: AdminOrder[];
  onClose: () => void;
  onDone: (message: string) => void;
}

function unit(value: number | null | undefined): string {
  return `¥${Number(value || 0).toFixed(2)}`;
}

export default function OrderBatchRefundDialog({ open, orders, onClose, onDone }: Props) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [noteInvalid, setNoteInvalid] = useState("");

  useEffect(() => {
    if (!open) return;
    setNote("");
    setError("");
    setNoteInvalid("");
  }, [open]);

  const rows = useMemo(
    () =>
      orders.map((order) => {
        const quote = order.quote;
        const remaining = Math.max(
          0,
          quote?.remaining_quantity ?? order.quantity - Number(order.refunded_quantity || 0),
        );
        const eligible = Boolean(quote?.eligible);
        const manual = Boolean(quote?.manual_allowed);
        const amount = eligible
          ? Number(quote?.suggested_amount || 0)
          : manual
            ? Number(quote?.unit_paid || 0) * remaining
            : 0;
        return {
          order,
          remaining,
          eligible,
          manual,
          amount,
          reason: !remaining
            ? "已无剩余份数"
            : !eligible && !manual
              ? quote?.reason || "当前订单不可退"
              : "",
        };
      }),
    [orders],
  );

  const blocked = rows.filter((row) => row.reason);
  const manualCount = rows.filter((row) => row.manual).length;
  const total = rows.reduce((sum, row) => sum + row.amount, 0);

  // 允许跨产品混选：按产品分组展示，每组各自带产品名和编号
  const groups = useMemo(() => {
    const map = new Map<string, { id: number | null; name: string; list: typeof rows }>();
    rows.forEach((row) => {
      const key = String(row.order.product_id ?? "");
      let group = map.get(key);
      if (!group) {
        group = {
          id: row.order.product_id ?? null,
          name: row.order.product_name || "—",
          list: [],
        };
        map.set(key, group);
      }
      group.list.push(row);
    });
    return Array.from(map.values());
  }, [rows]);

  const confirm = async () => {
    if (orders.length < 2) {
      setError("批量退款至少选择 2 笔订单");
      return;
    }
    if (blocked.length > 0) {
      setError(`有 ${blocked.length} 笔订单不可退，请先取消勾选`);
      return;
    }
    if (manualCount > 0 && !note.trim()) {
      setError("");
      setNoteInvalid("请填写批量退款原因");
      return;
    }
    setNoteInvalid("");
    setBusy(true);
    setError("");
    try {
      const result = await api.batchRefundOrders({
        order_nos: orders.map((order) => order.no),
        note: note.trim(),
      });
      onDone(
        `已批量退款 ${result.refunded.length} 笔，合计 ${unit(result.total_refund)}（模拟执行）`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量退款失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="批量退款"
      width={620}
      okText="确认批量退款"
      cancelText="取消"
      confirmLoading={busy}
      okButtonProps={{ disabled: blocked.length > 0 }}
      onOk={() => void confirm()}
      destroyOnClose
    >
      <p className="obr-tip">
        按每笔订单当前可退份数计算，规则外退款需要填写原因。可以一次退多个产品。
      </p>
      {groups.map((group) => (
        <div key={String(group.id)} className="obr-group">
          <div className="obr-product">
            <span>产品</span>
            <b>{group.name}</b>
            <code>编号 {group.id ?? "—"}</code>
            <em>{group.list.length} 笔</em>
          </div>
          <div className="obr-list">
            {group.list.map((row) => (
              <div key={row.order.no} className={`obr-row${row.reason ? " is-blocked" : ""}`}>
                <div>
                  <b>{row.order.no}</b>
                  <span>
                    {" · "}
                    {row.order.customer_name} · {row.order.phone_masked}
                  </span>
                </div>
                <div className="obr-qty">退 {row.remaining} 份</div>
                <div className="obr-amount">{row.reason ? row.reason : unit(row.amount)}</div>
              </div>
            ))}
          </div>
        </div>
      ))}
      <div className="obr-total">
        <span>预计退款合计</span>
        <b>{unit(total)}</b>
      </div>
      <label className="obr-note">
        <span>
          退款原因 / 备注
          {manualCount > 0 ? <em>（含规则外退款，必填）</em> : <i>（选填）</i>}
        </span>
        <FieldTip open={Boolean(noteInvalid)} text={noteInvalid}>
          <textarea
            rows={2}
            maxLength={500}
            value={note}
            onChange={(event) => {
              setNote(event.target.value);
              setNoteInvalid("");
            }}
            placeholder={manualCount > 0 ? "说明为什么规则外仍退款，会写入审计" : "可选，记录本次批量退款原因"}
          />
        </FieldTip>
      </label>
      {error ? <p className="obr-error">{error}</p> : null}
    </Modal>
  );
}
