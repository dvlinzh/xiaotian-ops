// 问题反馈：开发者后台的唯一大页。
// 工作台会话和应用内提交的问题/建议都汇总在这里，由开发者直接处理，不再拆接收/处理子页。
import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "../../api";
import { RefreshHint, SkeletonTableRows } from "../../components/ui/Skeleton";
import { markInboxSeen } from "../../inbox";
import type { FeedbackCounts, FeedbackStatus, FeedbackTicket, FeedbackTicketList } from "../../types";
import FeedbackDrawer from "../components/FeedbackDrawer";
import { fmtWhen } from "../components/SessionRow";
import {
  LIST_PAGE_SIZE,
  ListClear,
  ListEmptyRow,
  ListFooter,
  ListPanel,
  ListSearch,
  ListSelect,
  ListTable,
  ListToolbar,
  useDebouncedValue,
} from "../components/ListManager";
import "./ops.css";
import "../../styles/feedback.css";

type StatusTab = "all" | FeedbackStatus;

const EMPTY_COUNTS: FeedbackCounts = {
  all: 0,
  pending: 0,
  in_progress: 0,
  resolved: 0,
  closed: 0,
};

const STATUS_CLASS: Record<string, string> = {
  pending: "is-pending",
  in_progress: "is-progress",
  resolved: "is-resolved",
  closed: "is-closed",
};

export default function Feedback() {
  useEffect(() => {
    void markInboxSeen("feedback");
  }, []);

  const [status, setStatus] = useState<StatusTab>("pending");
  const [source, setSource] = useState("");
  const [query, setQuery] = useState("");
  const appliedQuery = useDebouncedValue(query, 260);
  const [tickets, setTickets] = useState<FeedbackTicket[]>([]);
  const [counts, setCounts] = useState<FeedbackCounts>(EMPTY_COUNTS);
  const [sources, setSources] = useState<{ value: string; label: string }[]>([]);
  const [listError, setListError] = useState("");
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selectedTicket, setSelectedTicket] = useState<FeedbackTicket | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    setPage(1);
  }, [status, source, appliedQuery]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res: FeedbackTicketList = await api.getFeedbackTickets({
        status: status === "all" ? "" : status,
        source,
        q: appliedQuery,
      });
      setTickets(res.tickets);
      setCounts(res.counts);
      setSources(res.sources ?? []);
      setListError("");
    } catch (err) {
      setListError(err instanceof Error ? err.message : "反馈列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [appliedQuery, source, status]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (selectedId === null) {
      setSelectedTicket(null);
      setDetailLoading(false);
      setDetailError("");
      return;
    }
    let alive = true;
    setDetailLoading(true);
    setDetailError("");
    api
      .getFeedbackTicket(selectedId)
      .then((res) => {
        if (!alive) return;
        setSelectedTicket(res.ticket);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setDetailError(err instanceof Error ? err.message : "反馈详情加载失败");
      })
      .finally(() => {
        if (alive) setDetailLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedId]);

  const pageCount = Math.max(1, Math.ceil(tickets.length / LIST_PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const paged = useMemo(
    () => tickets.slice((safePage - 1) * LIST_PAGE_SIZE, safePage * LIST_PAGE_SIZE),
    [safePage, tickets],
  );

  const openTicket = (ticket: FeedbackTicket) => {
    setSelectedId(ticket.id);
    setSelectedTicket(ticket);
  };

  const close = () => {
    setSelectedId(null);
    setSelectedTicket(null);
    setDetailError("");
  };

  const onChanged = (updated: FeedbackTicket) => {
    setTickets((prev) => prev.map((ticket) => (ticket.id === updated.id ? updated : ticket)));
    setSelectedTicket(updated);
    void load();
  };

  const stats: { key: StatusTab; label: string; value: number }[] = [
    { key: "all", label: "全部", value: counts.all },
    { key: "pending", label: "待处理", value: counts.pending },
    { key: "in_progress", label: "处理中", value: counts.in_progress },
    { key: "resolved", label: "已解决", value: counts.resolved },
    { key: "closed", label: "已关闭", value: counts.closed },
  ];

  return (
    <div className="adm-page ops-page ops-page--observe ops-page--diagnosis feedback-page">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">问题反馈</h1>
        <p className="adm-page-sub">
          系统和 Agent 的问题、建议都汇总到这里，由开发者统一处理。
        </p>
        <RefreshHint show={loading && tickets.length > 0} />
      </header>

      <section className="ops-stats" aria-label="反馈统计">
        {stats.map((item) => (
          <button
            type="button"
            key={item.key}
            className={`ops-stat${status === item.key ? " is-on" : ""}`}
            data-stat={item.key}
            onClick={() => setStatus(item.key)}
            aria-pressed={status === item.key}
          >
            <span className="ops-stat__value">{item.value}</span>
            <span className="ops-stat__label">{item.label}</span>
          </button>
        ))}
      </section>

      <ListPanel label="问题反馈列表">
        <ListToolbar
          end={
            <ListClear
              active={Boolean(source || query.trim())}
              onClick={() => {
                setSource("");
                setQuery("");
              }}
            />
          }
        >
          <ListSearch
            value={query}
            onChange={setQuery}
            placeholder="搜单号 / 会话号 / 关键词"
            label="按反馈单号、会话号或关键词搜索"
          />
          <ListSelect
            value={source}
            onChange={setSource}
            allLabel="全部来源"
            label="按来源筛选"
            options={sources}
          />
        </ListToolbar>

        <ListTable
          widths={[56, 100, 96, 92, 0, 104, 150, 92, 124]}
          minWidth={1080}
          label="问题反馈列表"
        >
          <thead>
            <tr>
              <th scope="col">序号</th>
              <th scope="col">单号</th>
              <th scope="col">来源</th>
              <th scope="col">类型</th>
              <th scope="col">问题摘要</th>
              <th scope="col">提交人</th>
              <th scope="col">关联位置</th>
              <th scope="col">状态</th>
              <th scope="col">提交时间</th>
            </tr>
          </thead>
          <tbody>
            {listError ? <ListEmptyRow colSpan={9}>{listError}</ListEmptyRow> : null}
            {!listError && loading && tickets.length === 0 ? (
              <SkeletonTableRows rows={LIST_PAGE_SIZE} cols={9} />
            ) : null}
            {!listError && !loading && tickets.length === 0 ? (
              <ListEmptyRow colSpan={9}>{emptyText(status)}</ListEmptyRow>
            ) : null}
            {paged.map((ticket, index) => (
              <tr
                key={ticket.id}
                className={`adm-lm__trow${ticket.id === selectedId ? " is-active" : ""}`}
                tabIndex={0}
                aria-label={`${ticket.feedback_no} ${ticket.summary || "（无摘要）"}`}
                onClick={() => openTicket(ticket)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    openTicket(ticket);
                  }
                }}
              >
                <td className="adm-lm__seq">{(safePage - 1) * LIST_PAGE_SIZE + index + 1}</td>
                <td>
                  <span className="adm-lm__row-no">{ticket.feedback_no}</span>
                </td>
                <td>
                  <span className={`fb-source is-${ticket.source}`}>{ticket.source_label}</span>
                </td>
                <td>
                  <span className="fb-cat">{ticket.category}</span>
                </td>
                <td className="ops-cell--summary" title={ticket.description || ticket.summary}>
                  {ticket.summary || "（无摘要）"}
                </td>
                <td className="ops-cell--sub">{ticket.submitter?.name || "—"}</td>
                <td className="ops-cell--sub" title={ticket.page_path || ticket.conversation_no}>
                  {ticket.source === "workbench"
                    ? ticket.conversation_no || ticket.session_id || "—"
                    : ticket.page_label || ticket.page_path || "—"}
                </td>
                <td>
                  <span className={`fb-status ${STATUS_CLASS[ticket.status] ?? ""}`}>
                    {ticket.status_label || ticket.status}
                  </span>
                </td>
                <td className="ops-cell--when">{fmtWhen(ticket.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </ListTable>

        {!loading || tickets.length > 0 ? (
          <ListFooter
            total={tickets.length}
            page={safePage}
            pageCount={pageCount}
            pageSize={LIST_PAGE_SIZE}
            onPage={setPage}
            unit="张"
          />
        ) : null}
      </ListPanel>

      {selectedTicket ? (
        <FeedbackDrawer
          ticket={selectedTicket}
          loading={detailLoading}
          error={detailError}
          onClose={close}
          onChanged={onChanged}
        />
      ) : null}
    </div>
  );
}

function emptyText(status: StatusTab): string {
  if (status === "pending") return "没有待处理的反馈。";
  if (status === "in_progress") return "没有处理中的反馈。";
  if (status === "resolved") return "还没有已解决的反馈。";
  if (status === "closed") return "还没有已关闭的反馈。";
  return "还没有收到问题反馈。";
}
