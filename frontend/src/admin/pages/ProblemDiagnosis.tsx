// 会话诊断：一条命中问题标签的会话 = 一张工单。
// 客服只看派给自己的（标题「我的工单」）；主管 / 运营看全部，可跨客服改派。
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, loadUser } from "../../api";
import { RefreshHint, SkeletonTableRows } from "../../components/ui/Skeleton";
import { markInboxSeen } from "../../inbox";
import type {
  DiagnosisAgent,
  DiagnosisCounts,
  DiagnosisReturnInfo,
  DiagnosisTicket,
  ObserveSessionDetail,
  ObserveTag,
} from "../../types";
import DiagnosisDrawer from "../components/DiagnosisDrawer";
import DiagnosisRow from "../components/DiagnosisRow";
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

/** 列表的四种看法：三个状态 + 一个横切的「已加入评测集」 */
type StatusTab = "all" | "pending" | "done" | "dismissed";

const EMPTY_COUNTS: DiagnosisCounts = {
  all: 0,
  pending: 0,
  done: 0,
  dismissed: 0,
  promoted: 0,
  to_promote: 0,
};

export default function ProblemDiagnosis() {
  // 进过工单页就算看过：新工单与超时工单的数字随之清掉
  useEffect(() => {
    void markInboxSeen("diagnosis");
  }, []);

  const user = loadUser();
  const isAgent = user?.role === "agent";
  const [scope, setScope] = useState<"mine" | "all">(isAgent ? "mine" : "all");
  const [status, setStatus] = useState<StatusTab>("pending");
  const [promotedOnly, setPromotedOnly] = useState(false);
  const [readyOnly, setReadyOnly] = useState(false);
  const [tag, setTag] = useState("");
  const [query, setQuery] = useState("");
  const appliedQuery = useDebouncedValue(query, 260);
  const [tickets, setTickets] = useState<DiagnosisTicket[]>([]);
  const [counts, setCounts] = useState<DiagnosisCounts>(EMPTY_COUNTS);
  const [tags, setTags] = useState<ObserveTag[]>([]);
  const [agents, setAgents] = useState<DiagnosisAgent[]>([]);
  const [listError, setListError] = useState("");
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selectedTicket, setSelectedTicket] = useState<DiagnosisTicket | null>(null);
  const [detail, setDetail] = useState<ObserveSessionDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [returnInfo, setReturnInfo] = useState<DiagnosisReturnInfo | null>(null);
  const [returnEvents, setReturnEvents] = useState<Array<DiagnosisReturnInfo & { id: number }>>([]);
  const canPromote = Boolean(
    user && (user.role === "developer" || user.permissions?.diagnosis_eval === "edit"),
  );
  const [page, setPage] = useState(1);

  // 换筛选条件回到第一页
  useEffect(() => {
    setPage(1);
  }, [status, promotedOnly, readyOnly, tag, appliedQuery, scope]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getDiagnosisTickets({
        scope: isAgent ? "mine" : scope,
        status: status === "all" ? "" : status,
        tag,
        promoted: promotedOnly ? true : null,
        ready: readyOnly,
        q: appliedQuery,
      });
      setTickets(res.tickets);
      setCounts(res.counts);
      setTags(res.tags ?? []);
      setListError("");
    } catch (err) {
      setListError(err instanceof Error ? err.message : "工单列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [appliedQuery, isAgent, promotedOnly, readyOnly, scope, status, tag]);

  useEffect(() => {
    void load();
  }, [load]);

  const pageCount = Math.max(1, Math.ceil(tickets.length / LIST_PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const paged = tickets.slice((safePage - 1) * LIST_PAGE_SIZE, safePage * LIST_PAGE_SIZE);

  useEffect(() => {
    api
      .getDiagnosisAgents()
      .then((res) => setAgents(res.agents ?? []))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (selectedId === null) {
      setDetail(null);
      setDetailError("");
      setReturnInfo(null);
      setReturnEvents([]);
      return;
    }
    let alive = true;
    setDetailError("");
    setDetail(null);
    api
      .getDiagnosisTicket(selectedId)
      .then((res) => {
        if (!alive) return;
        setDetail(res.detail);
        setReturnInfo(res.return_info ?? null);
        setReturnEvents(res.return_events ?? []);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setDetailError(err instanceof Error ? err.message : "工单详情加载失败");
      });
    return () => {
      alive = false;
    };
  }, [selectedId]);

  const tagByKey = useMemo(() => new Map(tags.map((tag) => [tag.key, tag])), [tags]);
  const selected = selectedTicket;
  const selectedIndex = tickets.findIndex((ticket) => ticket.id === selectedId);

  const close = useCallback(() => {
    setSelectedId(null);
    setSelectedTicket(null);
    setDetail(null);
    setDetailError("");
  }, []);

  const openTicket = (ticket: DiagnosisTicket) => {
    setSelectedId(ticket.id);
    setSelectedTicket(ticket);
  };

  useEffect(() => {
    if (selectedId === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [selectedId, close]);

  const onChanged = (updated: DiagnosisTicket) => {
    setTickets((prev) => prev.map((ticket) => (ticket.id === updated.id ? updated : ticket)));
    setSelectedTicket(updated);
    setDetail((prev) =>
      prev
        ? {
            ...prev,
            ticket: {
              id: updated.id,
              ticket_no: updated.ticket_no ?? `PG-${updated.id}`,
              status: updated.status,
              assignee_name: updated.assignee?.name ?? "",
            },
          }
        : prev,
    );
    // 客服把工单改派出去后就不再可见，直接收起抽屉。
    if (isAgent && updated.assignee?.id !== user?.id) close();
    void load();
  };

  const pickStatus = (next: StatusTab) => {
    setStatus(next);
    setPromotedOnly(false);
    setReadyOnly(false);
  };

  const stats: {
    key: StatusTab | "promoted" | "to_promote";
    label: string;
    value: number;
    on: boolean;
    pick: () => void;
  }[] = [
    {
      key: "all",
      label: "全部缺口",
      value: counts.all,
      on: status === "all" && !promotedOnly && !readyOnly,
      pick: () => pickStatus("all"),
    },
    {
      key: "pending",
      label: "待处理",
      value: counts.pending,
      on: status === "pending" && !promotedOnly && !readyOnly,
      pick: () => pickStatus("pending"),
    },
    {
      key: "done",
      label: "已处理",
      value: counts.done,
      on: status === "done" && !promotedOnly && !readyOnly,
      pick: () => pickStatus("done"),
    },
    {
      key: "to_promote",
      label: "待入集",
      value: counts.to_promote,
      on: readyOnly,
      pick: () => {
        setReadyOnly(true);
        setPromotedOnly(false);
        setStatus("done");
      },
    },
    {
      key: "dismissed",
      label: "无需处理",
      value: counts.dismissed,
      on: status === "dismissed" && !promotedOnly && !readyOnly,
      pick: () => pickStatus("dismissed"),
    },
    {
      key: "promoted",
      label: "已加入评测集",
      value: counts.promoted,
      on: promotedOnly,
      // 横切标记：不看状态，只看有没有转成用例。
      pick: () => {
        setPromotedOnly(true);
        setReadyOnly(false);
        setStatus("all");
      },
    },
  ];

  return (
    <div className="adm-page ops-page ops-page--observe ops-page--diagnosis">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">{isAgent ? "我的工单" : "会话诊断"}</h1>
        <RefreshHint show={loading && tickets.length > 0} />
      </header>

      <section className="ops-stats" aria-label="工单统计">
        {stats.map((item) => (
          <button
            type="button"
            key={item.key}
            className={`ops-stat${item.on ? " is-on" : ""}`}
            data-stat={item.key}
            onClick={item.pick}
            aria-pressed={item.on}
          >
            <span className="ops-stat__value">{item.value}</span>
            <span className="ops-stat__label">{item.label}</span>
          </button>
        ))}
      </section>

      <ListPanel label="诊断工单列表">
        <ListToolbar
          end={
            <ListClear
              active={Boolean(tag || query.trim())}
              onClick={() => {
                setTag("");
                setQuery("");
              }}
            />
          }
        >
          <ListSearch
            value={query}
            onChange={setQuery}
            placeholder="搜工单号 / 会话号 / 关键词"
            label="按工单号或关键词搜索"
          />

          <ListSelect
            value={tag}
            onChange={setTag}
            allLabel="全部问题"
            label="按问题标签筛选"
            options={tags.map((item) => ({ value: item.key, label: item.label }))}
          />

          {!isAgent ? (
            <ListSelect
              value={scope}
              onChange={(next) => setScope(next as "mine" | "all")}
              label="工单范围"
              options={[
                { value: "all", label: "全部工单" },
                { value: "mine", label: "我的工单" },
              ]}
            />
          ) : null}
        </ListToolbar>

        <ListTable widths={[56, 80, 72, 0, 0, 180, 76, 118, 108, 124]} minWidth={1140} label="诊断工单列表">
          <thead>
            <tr>
              <th scope="col">序号</th>
              <th scope="col">工单号</th>
              <th scope="col">会话号</th>
              <th scope="col">问题摘要</th>
              <th scope="col">诊断概要</th>
              <th scope="col">问题标签</th>
              <th scope="col">指派</th>
              <th scope="col">状态</th>
              <th scope="col">评测集</th>
              <th scope="col">最后消息</th>
            </tr>
          </thead>
          <tbody>
            {listError ? <ListEmptyRow colSpan={10}>{listError}</ListEmptyRow> : null}
            {!listError && loading && tickets.length === 0 ? (
              <SkeletonTableRows rows={LIST_PAGE_SIZE} cols={10} />
            ) : null}
            {!listError && !loading && tickets.length === 0 ? (
              <ListEmptyRow colSpan={10}>{emptyText(status, promotedOnly, readyOnly)}</ListEmptyRow>
            ) : null}
            {paged.map((ticket, index) => (
              <DiagnosisRow
                key={ticket.id}
                ticket={ticket}
                tagByKey={tagByKey}
                active={ticket.id === selectedId}
                seq={(safePage - 1) * LIST_PAGE_SIZE + index + 1}
                onClick={() => openTicket(ticket)}
              />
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

      {selected ? (
        <DiagnosisDrawer
          ticket={selected}
          tagByKey={tagByKey}
          detail={detail}
          detailError={detailError}
          agents={agents}
          canAnnotate={user?.role === "developer" || user?.permissions?.diagnosis === "edit"}
          canPromote={canPromote}
          canReturn={Boolean(user && user.role !== "agent")}
          userName={user?.name ?? ""}
          returnInfo={returnInfo}
          returnEvents={returnEvents}
          index={selectedIndex}
          total={tickets.length}
          onClose={close}
          onPrev={() => {
            const target = tickets[selectedIndex - 1];
            if (target) openTicket(target);
          }}
          onNext={() => {
            const target = tickets[selectedIndex + 1];
            if (target) openTicket(target);
          }}
          onChanged={onChanged}
        />
      ) : null}
    </div>
  );
}

function emptyText(status: StatusTab, promotedOnly: boolean, readyOnly: boolean): string {
  if (readyOnly) return "没有待入集的工单：已处理、有诊断、还没转用例的会出现在这里。";
  if (promotedOnly) return "还没有工单加入评测集。";
  if (status === "pending") return "没有待处理的工单。";
  if (status === "done") return "还没有已处理的工单。";
  if (status === "dismissed") return "还没有无需处理的工单。";
  return "还没有诊断工单。";
}

