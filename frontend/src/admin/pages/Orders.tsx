import { useEffect, useMemo, useState } from "react";

import {
  LIST_PAGE_SIZE,
  ListClear,
  ListDate,
  ListEmptyRow,
  ListFooter,
  ListPanel,
  ListSearch,
  ListSelect,
  ListTable,
  ListToolbar,
  useDebouncedValue,
} from "../components/ListManager";
import OrderBatchRefundDialog from "../components/OrderBatchRefundDialog";
import OrderNotesDrawer from "../components/OrderNotesDrawer";
import OrderDrawer from "../../components/workbench/OrderDrawer";
import { api, ApiError, loadUser } from "../../api";
import { RefreshHint, SkeletonTableRows } from "../../components/ui/Skeleton";
import { serverDate } from "../../format";
import { canEditPath } from "../page-roles";
import type { AdminOrder } from "../../types";
import "./orders.css";

type DateField = "created" | "travel";
type SortValue = "created_desc" | "created_asc" | "travel_desc" | "travel_asc" | "amount_desc" | "amount_asc";

const DEFAULT_SORT: SortValue = "created_desc";
const DATE_OPTIONS = [
  { value: "created", label: "下单时间" },
  { value: "travel", label: "出行日期" },
];
const SORT_OPTIONS: { value: SortValue; label: string }[] = [
  { value: "created_desc", label: "下单时间 · 新到旧" },
  { value: "created_asc", label: "下单时间 · 旧到新" },
  { value: "travel_desc", label: "出行日期 · 远到近" },
  { value: "travel_asc", label: "出行日期 · 近到远" },
  { value: "amount_desc", label: "实付金额 · 高到低" },
  { value: "amount_asc", label: "实付金额 · 低到高" },
];

function maskPhone(phone: string | undefined): string {
  if (!phone) return "—";
  return phone;
}

function formatMoney(value: number): string {
  return `¥${Number(value || 0).toLocaleString("zh-CN")}`;
}

function day(iso: string | null | undefined): string {
  const date = serverDate(iso);
  if (!date) return "—";
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

function statusClass(status: string): string {
  if (status === "退改中" || status === "部分退款") return "adm-state--warn";
  if (status === "已退款" || status === "已完成") return "adm-state--muted";
  return "adm-state--run";
}

/** 订单页：真实订单列表；详情看商品预览，退款/修改/备注在行内直接操作。 */
export default function Orders() {
  const canWrite = canEditPath(loadUser(), "/admin/orders");
  const [rows, setRows] = useState<AdminOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [selectionError, setSelectionError] = useState("");
  const [keyword, setKeyword] = useState("");
  const appliedKeyword = useDebouncedValue(keyword, 260);
  const [status, setStatus] = useState("");
  const [product, setProduct] = useState("");
  const [dateField, setDateField] = useState<DateField>("created");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [amountMin, setAmountMin] = useState("");
  const [amountMax, setAmountMax] = useState("");
  const [sort, setSort] = useState<SortValue>(DEFAULT_SORT);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(LIST_PAGE_SIZE);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [batchOpen, setBatchOpen] = useState(false);
  const [refundOrder, setRefundOrder] = useState<AdminOrder | null>(null);
  const [editOrder, setEditOrder] = useState<AdminOrder | null>(null);
  const [notesOrder, setNotesOrder] = useState<AdminOrder | null>(null);

  const load = async () => {
    setLoading(true);
    setLoadError("");
    try {
      setRows(await api.listOrders());
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "订单加载失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  // 换筛选条件就重新选：避免旧选择被隐藏后仍参与批量退款。
  useEffect(() => {
    setSelected(new Set());
    setSelectionError("");
  }, [appliedKeyword, status, product, dateField, dateFrom, dateTo, amountMin, amountMax]);

  const statusOptions = useMemo(
    () => Array.from(new Set(rows.map((row) => row.status))).map((value) => ({ value, label: value })),
    [rows],
  );
  const productOptions = useMemo(
    () =>
      Array.from(new Set(rows.map((row) => row.product_name)))
        .filter(Boolean)
        .map((value) => ({ value, label: value })),
    [rows],
  );

  const minAmount = amountMin.trim() === "" ? null : Number(amountMin);
  const maxAmount = amountMax.trim() === "" ? null : Number(amountMax);
  const amountInvalid =
    (minAmount !== null && !Number.isFinite(minAmount)) ||
    (maxAmount !== null && !Number.isFinite(maxAmount));
  const amountRangeError =
    minAmount !== null && maxAmount !== null && Number.isFinite(minAmount) && Number.isFinite(maxAmount) && minAmount > maxAmount;
  const dateRangeError = Boolean(dateFrom && dateTo && dateFrom > dateTo);
  const filterError = dateRangeError
    ? "开始日期不能晚于结束日期。"
    : amountInvalid
      ? "金额只能填写数字。"
      : amountRangeError
        ? "最低金额不能高于最高金额。"
        : "";

  const filtered = useMemo(() => {
    if (filterError) return [];
    const kw = appliedKeyword.trim().toLowerCase();
    return rows.filter((row) => {
      if (kw) {
        const hit = [row.no, row.customer_name ?? "", row.phone_masked ?? "", row.product_name]
          .some((value) => value.toLowerCase().includes(kw));
        if (!hit) return false;
      }
      if (status && row.status !== status) return false;
      if (product && row.product_name !== product) return false;

      if (dateFrom || dateTo) {
        const value = dateField === "created" ? day(row.ordered_at) : day(row.travel_date);
        if (dateFrom && value < dateFrom) return false;
        if (dateTo && value > dateTo) return false;
      }

      if (minAmount !== null && Number.isFinite(minAmount) && row.paid_amount < minAmount) return false;
      if (maxAmount !== null && Number.isFinite(maxAmount) && row.paid_amount > maxAmount) return false;
      return true;
    });
  }, [
    rows,
    appliedKeyword,
    status,
    product,
    dateField,
    dateFrom,
    dateTo,
    minAmount,
    maxAmount,
    filterError,
  ]);

  const sorted = useMemo(() => {
    const list = [...filtered];
    list.sort((a, b) => {
      switch (sort) {
        case "created_asc":
          return a.ordered_at.localeCompare(b.ordered_at) || a.no.localeCompare(b.no);
        case "travel_desc":
          return b.travel_date.localeCompare(a.travel_date) || b.no.localeCompare(a.no);
        case "travel_asc":
          return a.travel_date.localeCompare(b.travel_date) || a.no.localeCompare(b.no);
        case "amount_desc":
          return b.paid_amount - a.paid_amount || b.no.localeCompare(a.no);
        case "amount_asc":
          return a.paid_amount - b.paid_amount || a.no.localeCompare(b.no);
        case "created_desc":
        default:
          return b.ordered_at.localeCompare(a.ordered_at) || b.no.localeCompare(a.no);
      }
    });
    return list;
  }, [filtered, sort]);

  useEffect(() => {
    setPage(1);
  }, [
    appliedKeyword,
    status,
    product,
    dateField,
    dateFrom,
    dateTo,
    amountMin,
    amountMax,
    sort,
  ]);

  const pageCount = Math.max(1, Math.ceil(sorted.length / pageSize));
  const currentPage = Math.min(page, pageCount);
  const visible = sorted.slice((currentPage - 1) * pageSize, currentPage * pageSize);
  const advancedCount = [product, amountMin.trim(), amountMax.trim()].filter(Boolean).length;
  const hasFilters = Boolean(
    keyword.trim() || status || product || dateFrom || dateTo || amountMin.trim() || amountMax.trim(),
  );

  const selectedRows = useMemo(
    () => rows.filter((row) => selected.has(row.no)),
    [rows, selected],
  );

  // 选择不受产品限制：勾选是勾选，能不能退是提交时逐单判断的事
  const toggleRow = (row: AdminOrder, checked: boolean) => {
    setSelectionError("");
    setNotice("");
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(row.no);
      else next.delete(row.no);
      return next;
    });
  };

  const togglePage = (checked: boolean) => {
    setSelectionError("");
    setNotice("");
    setSelected((prev) => {
      const next = new Set(prev);
      visible.forEach((row) => {
        if (checked) next.add(row.no);
        else next.delete(row.no);
      });
      return next;
    });
  };

  const clearFilters = () => {
    setKeyword("");
    setStatus("");
    setProduct("");
    setDateField("created");
    setDateFrom("");
    setDateTo("");
    setAmountMin("");
    setAmountMax("");
    setSort(DEFAULT_SORT);
  };

  const allVisibleSelected =
    visible.length > 0 && visible.every((row) => selected.has(row.no));

  return (
    <div className="adm-page orders-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">订单</h1>
        <RefreshHint show={loading && rows.length > 0} />
      </header>

      <ListPanel label="订单列表">
        <ListToolbar
          end={
            <div className="ord-toolbar-end">
              {canWrite ? (
                <button
                  type="button"
                  className="adm-btn ord-batch-btn"
                  disabled={selectedRows.length < 2}
                  onClick={() => {
                    setSelectionError("");
                    setBatchOpen(true);
                  }}
                >
                  批量退款
                  {selectedRows.length > 0 ? <span className="adm-badge adm-badge--info">{selectedRows.length}</span> : null}
                </button>
              ) : null}
              <button
                type="button"
                className={`adm-btn ord-filter-toggle${advancedOpen ? " is-open" : ""}`}
                aria-expanded={advancedOpen}
                aria-controls={advancedOpen ? "order-advanced-filters" : undefined}
                onClick={() => setAdvancedOpen((open) => !open)}
              >
                <span>{advancedOpen ? "收起筛选" : "更多筛选"}</span>
                {advancedCount > 0 ? <span className="adm-badge adm-badge--info">{advancedCount}</span> : null}
                <svg
                  className="ord-filter-chevron"
                  viewBox="0 0 24 24"
                  width="12"
                  height="12"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="m6 9 6 6 6-6" />
                </svg>
              </button>
              <ListClear active={hasFilters} onClick={clearFilters} />
            </div>
          }
        >
          <ListSearch
            value={keyword}
            onChange={setKeyword}
            placeholder="搜订单号 / 客户 / 手机号 / 产品"
            label="按订单号、客户、手机号或产品搜索"
          />
          <ListSelect
            value={status}
            onChange={setStatus}
            allLabel="全部状态"
            label="按状态筛选"
            options={statusOptions}
          />
          <ListSelect
            value={dateField}
            onChange={(next) => setDateField(next as DateField)}
            label="日期筛选依据"
            options={DATE_OPTIONS}
          />
          <div className="adm-lm__range" role="group" aria-label="日期范围">
            <ListDate
              value={dateFrom}
              onChange={setDateFrom}
              label={dateField === "created" ? "下单开始日期" : "出行开始日期"}
              max={dateTo || undefined}
            />
            <span className="adm-lm__range-label">至</span>
            <ListDate
              value={dateTo}
              onChange={setDateTo}
              label={dateField === "created" ? "下单结束日期" : "出行结束日期"}
              min={dateFrom || undefined}
            />
          </div>
        </ListToolbar>

        {advancedOpen ? (
          <div className="ord-advanced" id="order-advanced-filters">
            <div className="ord-field ord-field--sort">
              <span className="ord-field__label">排序</span>
              <ListSelect
                value={sort}
                onChange={(next) => setSort(next as SortValue)}
                label="排序方式"
                options={SORT_OPTIONS}
              />
            </div>
            <div className="ord-field ord-field--amount">
              <span className="ord-field__label">实付金额</span>
              <div className="ord-amount">
                <input
                  className="adm-input ord-amount__input"
                  type="number"
                  min="0"
                  step="1"
                  inputMode="numeric"
                  value={amountMin}
                  onChange={(event) => setAmountMin(event.target.value)}
                  placeholder="最低"
                  aria-label="最低实付金额"
                />
                <span className="ord-amount__sep">至</span>
                <input
                  className="adm-input ord-amount__input"
                  type="number"
                  min="0"
                  step="1"
                  inputMode="numeric"
                  value={amountMax}
                  onChange={(event) => setAmountMax(event.target.value)}
                  placeholder="最高"
                  aria-label="最高实付金额"
                />
              </div>
            </div>
            <div className="ord-field ord-field--product">
              <span className="ord-field__label">产品</span>
              <ListSelect
                value={product}
                onChange={setProduct}
                allLabel="全部产品"
                label="按产品筛选"
                options={productOptions}
              />
            </div>
          </div>
        ) : null}

        {filterError ? (
          <p className="ord-filter-error" role="alert">
            {filterError}
          </p>
        ) : null}
        {loadError ? (
          <p className="ord-filter-error" role="alert">
            {loadError}
          </p>
        ) : null}
        {selectionError ? (
          <p className="ord-filter-error" role="alert">
            {selectionError}
          </p>
        ) : null}
        {notice ? <p className="ord-notice">{notice}</p> : null}

        <ListTable
          widths={canWrite ? [36, 48, 112, 200, 200, 110, 110, 60, 96, 124, 240] : [48, 112, 200, 200, 110, 110, 60, 96, 124, 240]}
          minWidth={canWrite ? 1336 : 1300}
          label="订单列表"
        >
          <thead>
            <tr>
              {canWrite ? (
                <th scope="col">
                  <input
                    type="checkbox"
                    aria-label="全选本页"
                    checked={allVisibleSelected}
                    onChange={(event) => togglePage(event.target.checked)}
                  />
                </th>
              ) : null}
              <th scope="col">序号</th>
              <th scope="col">订单号</th>
              <th scope="col">客户</th>
              <th scope="col">产品</th>
              <th scope="col">出行日期</th>
              <th scope="col">下单时间</th>
              <th scope="col" className="num">数量</th>
              <th scope="col" className="num">实付</th>
              <th scope="col" className="ord-col-status">状态</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((row, index) => (
              <tr key={row.no} className={canWrite && selected.has(row.no) ? "is-selected" : ""}>
                {canWrite ? (
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`选择订单 ${row.no}`}
                      checked={selected.has(row.no)}
                      onChange={(event) => toggleRow(row, event.target.checked)}
                    />
                  </td>
                ) : null}
                <td className="adm-lm__seq">{(currentPage - 1) * pageSize + index + 1}</td>
                <td><span className="ord-no">{row.no}</span></td>
                <td title={`${row.customer_name} ${row.phone_masked}`}>
                  <span className="ord-sub">
                    {row.customer_name || "—"} · {maskPhone(row.phone_masked)}
                  </span>
                </td>
                <td title={row.product_name}><span className="ord-prod__name">{row.product_name}</span></td>
                <td><span className="ord-date">{day(row.travel_date)}</span></td>
                <td><span className="ord-date">{day(row.ordered_at)}</span></td>
                <td className="num">{row.quantity}</td>
                <td className="num strong">{formatMoney(row.paid_amount)}</td>
                <td className="ord-col-status">
                  <span className={`adm-state ${statusClass(row.status)}`}>
                    <i className="adm-state__dot" />
                    {row.status}
                  </span>
                </td>
                <td>
                  <div className="ord-row-actions">
                    {row.product_id ? (
                      <a
                        className="ord-row-act"
                        href={`/product/${row.product_id}`}
                        target="_blank"
                        rel="noreferrer"
                        title="查看商品预览"
                      >
                        详情
                      </a>
                    ) : (
                      <span className="ord-row-act is-disabled" title="商品信息缺失">
                        详情
                      </span>
                    )}
                    {canWrite ? (
                      <>
                        <button type="button" className="ord-row-act" onClick={() => setRefundOrder(row)}>
                          退款
                        </button>
                        <button type="button" className="ord-row-act" onClick={() => setEditOrder(row)}>
                          修改
                        </button>
                        <button type="button" className="ord-row-act" onClick={() => setNotesOrder(row)}>
                          备注
                        </button>
                      </>
                    ) : null}
                  </div>
                </td>
              </tr>
            ))}
            {visible.length === 0 ? (
              loading ? (
                <SkeletonTableRows rows={pageSize} cols={canWrite ? 11 : 10} />
              ) : (
                <ListEmptyRow colSpan={canWrite ? 11 : 10}>
                  {filterError || "没有符合当前条件的订单，试试放宽日期或金额范围。"}
                </ListEmptyRow>
              )
            ) : null}
          </tbody>
        </ListTable>

        {!loading || rows.length > 0 ? (
          <ListFooter
            total={rows.length}
            filtered={sorted.length}
            page={currentPage}
            pageCount={pageCount}
            pageSize={pageSize}
            pageSizeOptions={[12, 20, 50]}
            onPageSize={(size) => {
              setPageSize(size);
              setPage(1);
            }}
            unit="单"
            onPage={setPage}
          />
        ) : null}
      </ListPanel>

      <OrderDrawer
        orderNo={refundOrder?.no ?? null}
        admin
        adminOrder={refundOrder}
        initialPanel="refund"
        onClose={() => setRefundOrder(null)}
        onChanged={() => void load()}
      />
      <OrderDrawer
        orderNo={editOrder?.no ?? null}
        admin
        adminOrder={editOrder}
        initialPanel="edit"
        onClose={() => setEditOrder(null)}
        onChanged={() => void load()}
      />
      <OrderNotesDrawer
        orderNo={notesOrder?.no ?? null}
        orderLabel={notesOrder ? `${notesOrder.customer_name} · ${notesOrder.product_name}` : ""}
        onClose={() => setNotesOrder(null)}
      />
      <OrderBatchRefundDialog
        open={batchOpen}
        orders={selectedRows}
        onClose={() => setBatchOpen(false)}
        onDone={(message) => {
          setBatchOpen(false);
          setSelected(new Set());
          setNotice(message);
          void load();
        }}
      />
    </div>
  );
}
