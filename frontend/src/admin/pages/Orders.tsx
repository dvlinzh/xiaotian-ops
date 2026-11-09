import { useMemo, useState, type FormEvent } from "react";

import "./orders.css";
import { ORDER_ROWS, type OrderRow, type OrderStatus } from "../data/orders";

const PAGE_SIZE = 14;

interface OrderFilters {
  orderNo: string;
  phone: string;
  travelDate: string;
  status: "" | OrderStatus;
}

const EMPTY_FILTERS: OrderFilters = {
  orderNo: "",
  phone: "",
  travelDate: "",
  status: "",
};

const STATUS_CLASS: Record<OrderStatus, string> = {
  待出行: "adm-state--run",
  退改中: "adm-state--warn",
  已完成: "adm-state--muted",
};

function applyFilters(rows: OrderRow[], filters: OrderFilters): OrderRow[] {
  const orderNo = filters.orderNo.trim();
  const phone = filters.phone.trim();
  const travelDate = filters.travelDate.trim();
  return rows.filter((row) => {
    if (orderNo && !row.orderNo.includes(orderNo)) return false;
    if (phone && !row.phone.includes(phone)) return false;
    if (travelDate && row.travelDate !== travelDate) return false;
    if (filters.status && row.status !== filters.status) return false;
    return true;
  });
}

/** 订单数据页：页头 + 筛选条 + 平铺表格 + 分页，一屏内完成查询与翻页。 */
export default function Orders() {
  const [form, setForm] = useState<OrderFilters>(EMPTY_FILTERS);
  const [applied, setApplied] = useState<OrderFilters>(EMPTY_FILTERS);
  const [page, setPage] = useState(1);

  const filtered = useMemo(() => applyFilters(ORDER_ROWS, applied), [applied]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);

  // 只在点「查询」时应用条件，避免输入一个字符列表就跳一下。
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setApplied(form);
    setPage(1);
  };

  const pageNumbers = Array.from({ length: pageCount }, (_, i) => i + 1);
  const visible = filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  return (
    <div className="adm-page orders-page">
      <header className="adm-page-head">
        <h1 className="adm-page-title">订单</h1>
        <span className="ord-tag">示例数据</span>
      </header>

      <section className="ord-panel" aria-label="订单列表">
        <form className="ord-toolbar" onSubmit={submit} aria-label="订单筛选">
          <label className="adm-field ord-field">
            <span className="adm-field__label">订单号</span>
            <input
              className="adm-input"
              value={form.orderNo}
              onChange={(event) => setForm({ ...form, orderNo: event.target.value })}
              placeholder="如 202611300100"
            />
          </label>
          <label className="adm-field ord-field">
            <span className="adm-field__label">手机号</span>
            <input
              className="adm-input"
              type="tel"
              value={form.phone}
              onChange={(event) => setForm({ ...form, phone: event.target.value })}
              placeholder="11 位手机号"
            />
          </label>
          <label className="adm-field ord-field">
            <span className="adm-field__label">出行日期</span>
            <input
              className="adm-input"
              value={form.travelDate}
              onChange={(event) => setForm({ ...form, travelDate: event.target.value })}
              placeholder="2026-12-06"
            />
          </label>
          <label className="adm-field ord-field">
            <span className="adm-field__label">状态</span>
            <select
              className="adm-input"
              value={form.status}
              onChange={(event) => setForm({ ...form, status: event.target.value as OrderFilters["status"] })}
            >
              <option value="">全部状态</option>
              <option value="待出行">待出行</option>
              <option value="退改中">退改中</option>
              <option value="已完成">已完成</option>
            </select>
          </label>
          <button type="submit" className="adm-btn adm-btn--primary ord-toolbar__go">
            查询
          </button>
        </form>

        <div className="adm-table-wrap">
          <table className="adm-table ord-table">
            <colgroup>
              <col style={{ width: 160 }} />
              <col />
              <col style={{ width: 116 }} />
              <col style={{ width: 64 }} />
              <col style={{ width: 96 }} />
              <col style={{ width: 96 }} />
              <col style={{ width: 92 }} />
              <col style={{ width: 80 }} />
            </colgroup>
            <thead>
              <tr>
                <th scope="col">订单号</th>
                <th scope="col">产品与单价</th>
                <th scope="col">出行日期</th>
                <th scope="col" className="num">
                  数量
                </th>
                <th scope="col" className="num">
                  金额
                </th>
                <th scope="col">状态</th>
                <th scope="col">渠道</th>
                <th scope="col" className="num">
                  操作
                </th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => (
                <tr key={row.orderNo}>
                  <td>
                    <span className="ord-no">{row.orderNo}</span>
                  </td>
                  <td>
                    <span className="ord-prod">
                      <span className="ord-prod__name">{row.product}</span>
                      <span className="ord-prod__unit">¥{row.unitPrice} / 张</span>
                    </span>
                  </td>
                  <td>
                    <span className="ord-date">{row.travelDate}</span>
                  </td>
                  <td className="num">{row.qty}</td>
                  <td className="num strong">¥{row.amount}</td>
                  <td>
                    <span className={`adm-state ${STATUS_CLASS[row.status]}`}>
                      <i className="adm-state__dot" />
                      {row.status}
                    </span>
                  </td>
                  <td>
                    <span className="ord-channel">{row.channel}</span>
                  </td>
                  <td className="num">
                    <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost ord-row-action">
                      详情
                    </button>
                  </td>
                </tr>
              ))}
              {visible.length === 0 ? (
                <tr>
                  <td colSpan={8} className="ord-empty">
                    没有符合条件的订单
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="ord-pager">
          <span className="ord-pager__info">
            共 {filtered.length} 条 · 每页 {PAGE_SIZE} 条
          </span>
          <div className="ord-pager__btns">
            <button
              type="button"
              className="ord-pager__nav"
              disabled={currentPage === 1}
              onClick={() => setPage(currentPage - 1)}
            >
              上一页
            </button>
            {pageNumbers.map((num) => (
              <button
                key={num}
                type="button"
                className={num === currentPage ? "ord-pager__num is-active" : "ord-pager__num"}
                aria-current={num === currentPage ? "page" : undefined}
                onClick={() => setPage(num)}
              >
                {num}
              </button>
            ))}
            <button
              type="button"
              className="ord-pager__nav"
              disabled={currentPage === pageCount}
              onClick={() => setPage(currentPage + 1)}
            >
              下一页
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
