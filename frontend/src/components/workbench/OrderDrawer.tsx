import { useEffect, useState } from "react";
import { ConfigProvider, Drawer } from "antd";

import { api, ApiError } from "../../api";
import type { AdminOrder, ConversationDetail, ConversationOrder } from "../../types";
import { serverDate } from "./listUtils";
import "../../workbench.css";

interface Props {
  orderNo: string | null;
  detail?: ConversationDetail | null;
  /** 后台订单页模式：直接调 /api/orders 接口 */
  admin?: boolean;
  adminOrder?: AdminOrder | null;
  initialPanel?: "refund" | "edit" | null;
  onClose: () => void;
  /** 退款/改资料后刷新会话详情或订单列表 */
  onChanged: () => void;
}

function displayDate(iso: string | null | undefined, withTime = false): string {
  const date = serverDate(iso);
  if (!date) return "—";
  const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
  if (!withTime) return day;
  return `${day} ${String(date.getHours()).padStart(2, "0")}:${String(
    date.getMinutes(),
  ).padStart(2, "0")}`;
}

function yuan(value: number | null | undefined): string {
  return `¥${Number(value || 0).toFixed(2)}`;
}

function statusTone(status: string): string {
  if (status === "已退款") return "is-done";
  if (status === "部分退款") return "is-part";
  if (status === "退改中") return "is-warn";
  return "is-open";
}

export default function OrderDrawer({
  orderNo,
  detail,
  admin = false,
  adminOrder = null,
  initialPanel = null,
  onClose,
  onChanged,
}: Props) {
  const [adminState, setAdminState] = useState<AdminOrder | null>(adminOrder);
  const [privateContact, setPrivateContact] = useState<{ phone: string; idNo: string } | null>(null);
  useEffect(() => {
    setAdminState(adminOrder);
  }, [adminOrder]);
  useEffect(() => {
    if (!admin || !orderNo) return;
    let cancelled = false;
    api
      .getOrder(orderNo)
      .then((next) => {
        if (!cancelled) setAdminState(next);
      })
      .catch(() => {
        /* 列表行已带基础字段，详情失败时仍可退款/改资料 */
      });
    return () => {
      cancelled = true;
    };
  }, [admin, orderNo]);

  // 工作台订单卡只有脱敏字段，编辑时单独取一次完整联系资料回填。
  useEffect(() => {
    if (admin || !orderNo) {
      setPrivateContact(null);
      return;
    }
    let cancelled = false;
    api
      .getOrder(orderNo)
      .then((next) => {
        if (!cancelled) {
          setPrivateContact({
            phone: next.customer_phone || "",
            idNo: next.customer_id_no || "",
          });
        }
      })
      .catch(() => {
        /* 无订单编辑权限时保持空白，但仍显示脱敏占位值 */
      });
    return () => {
      cancelled = true;
    };
  }, [admin, orderNo]);

  const orders = detail?.orders?.length
    ? detail.orders
    : detail?.order
      ? [detail.order]
      : [];
  const order: ConversationOrder | null = admin
    ? adminState
    : orderNo
      ? orders.find((item) => item.no === orderNo) ?? null
      : null;
  const quote = order?.quote ?? null;
  const remaining = quote?.remaining_quantity ?? 0;
  const unit = quote?.unit_refundable ?? 0;
  const unitPaid = quote?.unit_paid ?? 0;
  const manualRefund = Boolean(quote?.manual_allowed);
  const canRefund = Boolean(quote?.eligible || quote?.manual_allowed);
  const originalName = order?.customer_name || "";
  const originalPhone = admin
    ? adminState?.customer_phone || ""
    : privateContact?.phone || "";
  const originalIdNo = admin
    ? adminState?.customer_id_no || ""
    : privateContact?.idNo || "";

  const [mode, setMode] = useState<"refund" | "edit" | null>(null);
  const [qty, setQty] = useState(1);
  const [amount, setAmount] = useState("");
  const [supplier, setSupplier] = useState("");
  const [note, setNote] = useState("");
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [idNo, setIdNo] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // 列表上的「退款」「改资料」直接打开对应面板，不再先看一遍订单详情。
  useEffect(() => {
    if (!orderNo) return;
    setMode(initialPanel);
    setError("");
    setNotice("");
  }, [orderNo, initialPanel]);

  // 换订单或退款落账后，表单按最新可退份数重置。
  useEffect(() => {
    if (!order) return;
    const nextQty = Math.max(0, order.quote?.remaining_quantity ?? 0);
    if (order.quote?.eligible) {
      setQty(nextQty || 1);
      setAmount(order.quote.suggested_amount ? order.quote.suggested_amount.toFixed(2) : "");
      setSupplier(
        order.quote.supplier_suggested_amount
          ? order.quote.supplier_suggested_amount.toFixed(2)
          : "",
      );
    } else {
      // 规则判定不可退时走人工：不预填金额，让客服自己填并写原因。
      setQty(Math.min(1, nextQty) || 1);
      setAmount("");
      setSupplier("");
    }
    setNote("");
    setName(originalName);
    setPhone(originalPhone);
    setIdNo(originalIdNo);
    setError("");
  }, [order?.no, order?.refunded_quantity, order?.customer_name, originalPhone, originalIdNo]);

  useEffect(() => {
    if (!orderNo) setNotice("");
  }, [orderNo]);

  useEffect(() => {
    setNotice("");
  }, [order?.no]);

  const pickQty = (next: number) => {
    const safe = Math.min(Math.max(1, next), Math.max(1, remaining));
    setQty(safe);
    if (quote?.eligible) {
      setAmount((unit * safe).toFixed(2));
      setSupplier((unit * safe).toFixed(2));
    }
  };

  const amountValue = Number(amount || 0);
  const supplierValue = Number(supplier || 0);
  const ceiling = (quote?.eligible ? unit : unitPaid) * qty;
  const refundInvalid =
    remaining <= 0 ||
    qty < 1 ||
    qty > remaining ||
    !Number.isFinite(amountValue) ||
    !Number.isFinite(supplierValue) ||
    amountValue <= 0 ||
    amountValue > ceiling + 0.005 ||
    supplierValue > amountValue + 0.005 ||
    (manualRefund && !note.trim());

  const submitRefund = async () => {
    if (!order || (!detail && !admin)) return;
    setBusy(true);
    setError("");
    try {
      const payload = {
        quantity: qty,
        refund_amount: amountValue,
        supplier_amount: supplierValue,
        note: note.trim(),
        override: manualRefund,
      };
      if (admin) {
        setAdminState(await api.refundAdminOrder(order.no, payload));
      } else if (detail) {
        await api.refundOrder(detail.session_id, order.no, payload);
      }
      setNotice(
        `已记录${manualRefund ? "人工" : ""}退款：${qty} 份 · ${yuan(amountValue)}（模拟执行）`,
      );
      setMode(null);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "退款登记失败");
    } finally {
      setBusy(false);
    }
  };

  const editDirty =
    name.trim() !== originalName.trim() ||
    phone.trim() !== originalPhone.trim() ||
    idNo.trim() !== originalIdNo.trim();

  const submitEdit = async () => {
    if (!order || (!detail && !admin)) return;
    const payload: { customer_name?: string; customer_phone?: string; customer_id_no?: string } = {};
    if (name.trim() && name.trim() !== originalName.trim()) payload.customer_name = name.trim();
    if (phone.trim() && phone.trim() !== originalPhone.trim()) payload.customer_phone = phone.trim();
    if (idNo.trim() && idNo.trim() !== originalIdNo.trim()) payload.customer_id_no = idNo.trim();
    if (Object.keys(payload).length === 0) {
      setError("没有需要保存的修改");
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (admin) {
        setAdminState(await api.updateAdminOrderCustomer(order.no, payload));
      } else if (detail) {
        await api.updateOrderCustomer(detail.session_id, order.no, payload);
      }
      setNotice("出行人信息已更新");
      setMode(null);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <ConfigProvider theme={{ token: { colorPrimary: "#2f5c8f", borderRadius: 16 } }}>
      <Drawer
        open={orderNo != null}
        onClose={onClose}
        placement="right"
        width="var(--drawer-w)"
        title={order ? `订单 ${order.no}` : "订单详情"}
        className="wb-drawer"
        rootClassName="wb-drawer-root"
      >
        {order ? (
          <div className="od">
            <div className="od-head">
              <div>
                <div className="od-product">{order.product_name}</div>
                <div className="od-sub">
                  {order.customer_name || "—"}
                  <span>·</span>
                  <span className="mono">{order.phone_masked || "—"}</span>
                </div>
                {order.product_id ? (
                  <a
                    className="od-product-link"
                    href={`/product/${order.product_id}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    查看商品预览 ↗
                  </a>
                ) : null}
              </div>
              <span className={`wb-order-status ${statusTone(order.status)}`}>{order.status}</span>
            </div>

            <dl className="od-facts">
              <div>
                <dt>出行</dt>
                <dd>{displayDate(order.travel_date, true)}</dd>
              </div>
              <div>
                <dt>数量</dt>
                <dd>
                  {order.quantity} 张
                  {order.refunded_quantity ? (
                    <span className="od-muted">（已退 {order.refunded_quantity} 张）</span>
                  ) : null}
                </dd>
              </div>
              <div>
                <dt>实付</dt>
                <dd className="mono">{yuan(order.paid_amount)}</dd>
              </div>
              <div>
                <dt>下单</dt>
                <dd>{displayDate(order.ordered_at, true)}</dd>
              </div>
              <div>
                <dt>支付</dt>
                <dd>{order.payment_method || "—"}</dd>
              </div>
              <div>
                <dt>出行人</dt>
                <dd>{order.customer_name || "—"}</dd>
              </div>
              <div>
                <dt>手机号</dt>
                <dd className="mono">{order.phone_masked || "—"}</dd>
              </div>
              <div>
                <dt>证件号</dt>
                <dd className="mono">{order.id_no_masked || "未登记"}</dd>
              </div>
            </dl>

            {notice ? <p className="od-notice">{notice}</p> : null}
            {error ? <p className="od-error">{error}</p> : null}

            <div className="od-actions">
              <button
                type="button"
                className={mode === "edit" ? "wb-btn primary" : "wb-btn"}
                onClick={() => {
                  setMode(mode === "edit" ? null : "edit");
                  setError("");
                }}
              >
                修改资料
              </button>
              <button
                type="button"
                className={mode === "refund" || mode === null ? "wb-btn primary" : "wb-btn"}
                disabled={remaining <= 0 || !canRefund}
                title={
                  remaining <= 0
                    ? "已无剩余份数"
                    : quote?.eligible
                      ? "按规则登记退款"
                      : quote?.manual_allowed
                        ? "规则不可退，可人工退款"
                        : quote?.reason || "当前订单不可退"
                }
                onClick={() => {
                  setMode(mode === "refund" ? null : "refund");
                  setError("");
                }}
              >
                退款
              </button>
            </div>
            {!quote?.eligible && quote?.reason ? (
              <p className="od-muted od-reason">
                {quote.reason}
                {manualRefund ? " · 可人工退款" : ""}
              </p>
            ) : null}

            {mode === "edit" ? (
              <section className="od-panel">
                <div className="od-panel-title">修改出行人资料</div>
                <label className="od-field">
                  <span>姓名</span>
                  <input
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="请输入姓名"
                    maxLength={30}
                  />
                </label>
                <label className="od-field">
                  <span>手机号</span>
                  <input
                    value={phone}
                    onChange={(event) => setPhone(event.target.value)}
                    placeholder="请输入 11 位手机号"
                    maxLength={11}
                    inputMode="numeric"
                  />
                </label>
                <label className="od-field">
                  <span>证件号</span>
                  <input
                    value={idNo}
                    onChange={(event) => setIdNo(event.target.value)}
                    placeholder="请输入证件号"
                    maxLength={18}
                  />
                </label>
                <p className="od-hint">手机号会同步该顾客名下其他订单。</p>
                <div className="od-panel-actions">
                  <button type="button" className="wb-btn" onClick={() => setMode(null)} disabled={busy}>
                    取消
                  </button>
                  <button
                    type="button"
                    className="wb-btn primary"
                    onClick={() => void submitEdit()}
                    disabled={busy || !editDirty}
                  >
                    {busy ? "保存中…" : "保存"}
                  </button>
                </div>
              </section>
            ) : null}

            {mode === "refund" ? (
              <section className="od-panel">
                <div className="od-panel-title">{manualRefund ? "人工退款" : "退款"}</div>
                {manualRefund ? (
                  <p className="od-warn">
                    规则判定不可退：{quote?.reason}。如确需退款，按实付金额登记并写明原因。
                  </p>
                ) : (
                  <p className="od-quote">
                    {quote?.rule_version ? `规则 ${quote.rule_version} · ` : ""}
                    {quote?.reason || "按退款规则预填"}
                  </p>
                )}

                <div className="od-field">
                  <span>退款份数</span>
                  <div className="od-stepper">
                    <button
                      type="button"
                      onClick={() => pickQty(qty - 1)}
                      disabled={qty <= 1}
                      aria-label="减少份数"
                    >
                      −
                    </button>
                    <b>{qty}</b>
                    <button
                      type="button"
                      onClick={() => pickQty(qty + 1)}
                      disabled={qty >= remaining}
                      aria-label="增加份数"
                    >
                      +
                    </button>
                    <button type="button" className="od-stepper-all" onClick={() => pickQty(remaining)}>
                      全部 {remaining} 份
                    </button>
                  </div>
                </div>

                <label className="od-field">
                  <span>退款金额</span>
                  <div className="od-money">
                    <i>¥</i>
                    <input
                      value={amount}
                      onChange={(event) => setAmount(event.target.value)}
                      inputMode="decimal"
                      placeholder="0.00"
                    />
                    <em>
                      最多 {yuan(ceiling)} · {yuan(quote?.eligible ? unit : unitPaid)} / 份
                    </em>
                  </div>
                </label>

                <label className="od-field">
                  <span>供应商退款</span>
                  <div className="od-money">
                    <i>¥</i>
                    <input
                      value={supplier}
                      onChange={(event) => setSupplier(event.target.value)}
                      inputMode="decimal"
                      placeholder="0.00"
                    />
                    <em>{quote?.eligible ? "按规则预填，可下调" : "按供应商结算填写"}</em>
                  </div>
                </label>

                <label className="od-field">
                  <span>备注{manualRefund ? "（必填原因）" : ""}</span>
                  <textarea
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                    rows={2}
                    maxLength={200}
                    placeholder={
                      manualRefund
                        ? "必填，例如：顾客孩子发烧，主管同意破例全退"
                        : "选填，例如：顾客孩子发烧，协商退 1 份"
                    }
                  />
                </label>

                {refundInvalid ? (
                  <p className="od-hint">
                    {manualRefund && !note.trim()
                      ? "人工退款需填写原因"
                      : amountValue > ceiling + 0.005
                        ? `退款金额不能超过 ${yuan(ceiling)}`
                        : supplierValue > amountValue + 0.005
                          ? "供应商退款不能超过退款金额"
                          : "请填写有效的退款金额"}
                  </p>
                ) : null}

                <div className="od-panel-actions">
                  <button type="button" className="wb-btn" onClick={() => setMode(null)} disabled={busy}>
                    取消
                  </button>
                  <button
                    type="button"
                    className="wb-btn primary"
                    onClick={() => void submitRefund()}
                    disabled={busy || refundInvalid}
                  >
                    {busy ? "登记中…" : manualRefund ? "确认人工退款" : "确认退款"}
                  </button>
                </div>
              </section>
            ) : null}

            <section className="od-records">
              <div className="od-panel-title">退款记录</div>
              {order.refunds && order.refunds.length > 0 ? (
                order.refunds.map((item) => (
                  <div className="od-record" key={item.id}>
                    <span className="od-record-time">{displayDate(item.created_at, true)}</span>
                    <span className="od-record-main">
                      {item.actor_name || "客服"} 退 {item.quantity} 份 · 退款 {yuan(item.refund_amount)}
                      <span className="od-muted"> / 供应商 {yuan(item.supplier_amount)}</span>
                      {item.manual ? <span className="od-manual">人工</span> : null}
                    </span>
                    {item.note ? <span className="od-record-note">{item.note}</span> : null}
                  </div>
                ))
              ) : (
                <p className="od-empty">还没有退款记录</p>
              )}
              <p className="od-showcase">退款为模拟执行，仅记录审计，不接支付通道。</p>
            </section>
          </div>
        ) : (
          <div className="wb-loading">订单不在当前会话里</div>
        )}
      </Drawer>
    </ConfigProvider>
  );
}
