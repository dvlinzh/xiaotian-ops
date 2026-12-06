// 历史会话：全量会话大列表，支持会话号 / 原文 / 客服姓名工号检索与多条件筛选；
// 点任意一条从右侧滑出抽屉看原文与每轮 trace。问题标签的归类筛选在「会话问题诊断」。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { api, loadUser } from "../../api";
import { RefreshHint, SkeletonTableRows } from "../../components/ui/Skeleton";
import type {
  ObserveAgentOption,
  ObserveSession,
  ObserveSessionDetail,
  ObserveTag,
} from "../../types";
import DateRange from "../components/DateRange";
import SessionDrawer from "../components/SessionDrawer";
import SessionRow from "../components/SessionRow";
import {
  LIST_PAGE_SIZE,
  ListEmptyRow,
  ListFilterChips,
  ListFooter,
  ListPanel,
  ListSearch,
  ListSelect,
  ListTable,
  ListToolbar,
  useDebouncedValue,
  type ListFilterChip,
} from "../components/ListManager";
import "./ops.css";

const pad = (value: number) => String(value).padStart(2, "0");

/** 历史会话里能筛的信号；抽样是入队机制、工单驳回归诊断页，都不放这里。 */
const SIGNAL_OPTIONS = [
  { value: "handoff", label: "转人工" },
  { value: "negative_feedback", label: "顾客不满" },
  { value: "tool_error", label: "工具异常" },
  { value: "repeat_question", label: "重复追问" },
];

/** 胶囊上显示的是人话，不是接口枚举。 */
const REPLY_MODE_LABELS: Record<string, string> = {
  ai: "仅 AI",
  human: "仅人工",
  mixed: "AI + 人工",
  none: "还没有回复",
};

const STATUS_LABELS: Record<string, string> = {
  pending: "待标注",
  annotated: "已标注",
};

export default function Observe() {
  const user = loadUser();
  // 客服只看自己名下的会话，主管与开发者看全量。
  const mineOnly = user?.role === "agent";
  const [sessions, setSessions] = useState<ObserveSession[]>([]);
  const [listLoading, setListLoading] = useState(true);  const [agents, setAgents] = useState<ObserveAgentOption[]>([]);
  const [tagCatalog, setTagCatalog] = useState<ObserveTag[]>([]);
  const [listError, setListError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // 检索命中消息：打开抽屉后滚到这句并高亮
  const [focusMessageId, setFocusMessageId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ObserveSessionDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  // 在抽屉里补了工单 / 用例后，重新拉一次详情
  const [detailNonce, setDetailNonce] = useState(0);
  // 抽屉动作按权限出现：补诊断、转评测集各一档。
  const canDiagnose =
    user?.role === "developer" || user?.permissions?.diagnosis === "edit";
  const canPromote =
    user?.role === "developer" || user?.permissions?.diagnosis_eval === "edit";
  // 检索与筛选：全部交给后端，消息正文不在前端。
  // 首屏从 URL 恢复条件，刷新或把链接发同事都能回到同一批会话。
  const bootParams = useRef(new URLSearchParams(window.location.search)).current;
  const [keyword, setKeyword] = useState(() => bootParams.get("q") ?? "");
  const appliedKeyword = useDebouncedValue(keyword, 260);
  const [replyMode, setReplyMode] = useState(() => bootParams.get("reply") ?? "");
  const [agentId, setAgentId] = useState(() => bootParams.get("agent") ?? "");
  const [signalFilter, setSignalFilter] = useState(() => bootParams.get("signal") ?? "");
  const [statusFilter, setStatusFilter] = useState(() => bootParams.get("status") ?? "");
  const [dateField, setDateField] = useState(() =>
    bootParams.get("date") === "created" ? "created" : "last",
  );
  const [from, setFrom] = useState(() => bootParams.get("from") ?? "");
  const [to, setTo] = useState(() => bootParams.get("to") ?? "");
  const [page, setPage] = useState(1);
  const [searchParams, setSearchParams] = useSearchParams();
  const deepLinkSession = searchParams.get("session") ?? "";
  // 连续改条件时只认最后一次请求，避免旧响应把新结果盖掉。
  const requestSeq = useRef(0);
  const lastFilterSignature = useRef("");

  const loadSessions = useCallback(async () => {
    const seq = ++requestSeq.current;
    setListLoading(true);
    try {
      // limit=0 = 不限制；过滤已在服务端完成，前端只负责分页。
      const res = await api.getObserveSessions({
        q: appliedKeyword.trim(),
        status: statusFilter,
        signal: signalFilter,
        replyMode,
        agentId,
        dateFrom: from,
        dateTo: to,
        dateField,
        limit: 0,
      });
      if (seq !== requestSeq.current) return;
      setSessions(res.sessions);
      setAgents(res.agents ?? []);
      setTagCatalog(res.tag_catalog ?? []);
      setListError("");
    } catch (err) {
      if (seq !== requestSeq.current) return;
      setListError(err instanceof Error ? err.message : "会话列表加载失败");
    } finally {
      if (seq === requestSeq.current) setListLoading(false);
    }
  }, [appliedKeyword, statusFilter, signalFilter, replyMode, agentId, from, to, dateField]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  // 条件回写 URL：只替换当前历史条目，不新增。
  const filterSignature = [
    appliedKeyword,
    replyMode,
    agentId,
    signalFilter,
    statusFilter,
    from,
    to,
    dateField,
  ].join("|");

  useEffect(() => {
    if (lastFilterSignature.current === filterSignature) return;
    lastFilterSignature.current = filterSignature;
    const next = new URLSearchParams(window.location.search);
    const put = (key: string, value: string) => {
      if (value) next.set(key, value);
      else next.delete(key);
    };
    put("q", appliedKeyword.trim());
    put("reply", replyMode);
    put("agent", agentId);
    put("signal", signalFilter);
    put("status", statusFilter);
    put("from", from);
    put("to", to);
    put("date", dateField === "last" ? "" : dateField);
    setSearchParams(next, { replace: true });
  }, [
    filterSignature,
    appliedKeyword,
    replyMode,
    agentId,
    signalFilter,
    statusFilter,
    from,
    to,
    dateField,
    setSearchParams,
  ]);

  // 带了 ?session= 就直接开这条的抽屉
  useEffect(() => {
    if (deepLinkSession) setSelectedId(deepLinkSession);
  }, [deepLinkSession]);

  const tagByKey = useMemo(
    () => new Map(tagCatalog.map((tag) => [tag.key, tag])),
    [tagCatalog],
  );

  const filtered = sessions;

  useEffect(() => {
    setPage(1);
  }, [appliedKeyword, replyMode, agentId, signalFilter, statusFilter, from, to, dateField]);

  const pageCount = Math.max(1, Math.ceil(filtered.length / LIST_PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const pageRows = filtered.slice((safePage - 1) * LIST_PAGE_SIZE, safePage * LIST_PAGE_SIZE);
  const selectedIndex = filtered.findIndex((item) => item.session_id === selectedId);
  const hasFilters = Boolean(
    keyword.trim() ||
      replyMode ||
      agentId ||
      signalFilter ||
      statusFilter ||
      from ||
      to ||
      dateField !== "last",
  );

  const clearFilters = useCallback(() => {
    setKeyword("");
    setReplyMode("");
    setAgentId("");
    setSignalFilter("");
    setStatusFilter("");
    setFrom("");
    setTo("");
    setDateField("last");
  }, []);

  // 已生效的筛选：一条条件一颗胶囊，各自带叉；顺序跟工具条上的控件一致。
  const filterChips = useMemo<ListFilterChip[]>(() => {
    const chips: ListFilterChip[] = [];
    const kw = keyword.trim();
    if (kw) {
      chips.push({ key: "q", label: "关键词", value: kw, onRemove: () => setKeyword("") });
    }
    if (replyMode) {
      chips.push({
        key: "reply",
        label: "回复方",
        value: REPLY_MODE_LABELS[replyMode] ?? replyMode,
        onRemove: () => setReplyMode(""),
      });
    }
    if (agentId) {
      const agent = agents.find((item) => String(item.id) === agentId);
      chips.push({
        key: "agent",
        label: "客服",
        value: agent
          ? `${agent.name || "未登记"}${agent.employee_no ? ` · ${agent.employee_no}` : ""}`
          : `#${agentId}`,
        onRemove: () => setAgentId(""),
      });
    }
    if (signalFilter) {
      chips.push({
        key: "signal",
        label: "信号",
        value: SIGNAL_OPTIONS.find((item) => item.value === signalFilter)?.label ?? signalFilter,
        onRemove: () => setSignalFilter(""),
      });
    }
    if (statusFilter) {
      chips.push({
        key: "status",
        label: "状态",
        value: STATUS_LABELS[statusFilter] ?? statusFilter,
        onRemove: () => setStatusFilter(""),
      });
    }
    if (dateField === "created") {
      chips.push({
        key: "date-field",
        label: "日期依据",
        value: "创建时间",
        onRemove: () => setDateField("last"),
      });
    }
    if (from || to) {
      const value = from && to ? `${from} 至 ${to}` : from ? `${from} 起` : `截至 ${to}`;
      chips.push({
        key: "range",
        label: "日期",
        value,
        onRemove: () => {
          setFrom("");
          setTo("");
        },
      });
    }
    return chips;
  }, [keyword, replyMode, agentId, agents, signalFilter, statusFilter, dateField, from, to]);

  /** 时间快捷键：span 天，往前 offset 天；今天 (1,0) / 昨天 (1,1) / 近7天 (7,0) */
  const pickRange = (spanDays: number, offsetDays = 0) => {
    const end = new Date();
    end.setDate(end.getDate() - offsetDays);
    const start = new Date(end);
    start.setDate(start.getDate() - (spanDays - 1));
    const fmt = (date: Date) =>
      `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
    setFrom(fmt(start));
    setTo(fmt(end));
  };

  // 换会话：拉原文 + 每轮 trace
  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let alive = true;
    setDetailError("");
    api
      .getObserveSession(selectedId)
      .then((res) => {
        if (alive) setDetail(res);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setDetail(null);
        setDetailError(err instanceof Error ? err.message : "会话详情加载失败");
      });
    return () => {
      alive = false;
    };
  }, [selectedId, detailNonce]);

  const close = useCallback(() => {
    setSelectedId(null);
    setFocusMessageId(null);
    setDetail(null);
    setDetailError("");
    if (searchParams.get("session")) {
      setSearchParams(
        (prev) => {
          prev.delete("session");
          return prev;
        },
        { replace: true },
      );
    }
  }, [searchParams, setSearchParams]);

  // Esc 收起抽屉
  useEffect(() => {
    if (!selectedId) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [selectedId, close]);

  const step = (delta: number) => {
    const target = filtered[selectedIndex + delta];
    if (target) {
      setSelectedId(target.session_id);
      setFocusMessageId(null);
    }
  };

  return (
    <div className="adm-page ops-page ops-page--observe">
      <header className="adm-page-head adm-page-head--rule">
        <h1 className="adm-page-title">{mineOnly ? "我的历史会话" : "历史会话"}</h1>
        <RefreshHint show={listLoading && sessions.length > 0} />
      </header>

      <ListPanel label={mineOnly ? "我的历史会话列表" : "历史会话列表"}>
        <ListToolbar>
          <ListSearch
            value={keyword}
            onChange={setKeyword}
            placeholder="搜会话号 / 顾客或客服原话 / 客服姓名工号"
            label="按会话号、原文、客服搜索"
          />
          <ListSelect
            value={replyMode}
            onChange={setReplyMode}
            label="回复方"
            allLabel="全部回复方"
            options={[
              { value: "ai", label: "仅 AI" },
              { value: "human", label: "仅人工" },
              { value: "mixed", label: "AI + 人工" },
              { value: "none", label: "还没有回复" },
            ]}
          />
          <ListSelect
            value={agentId}
            onChange={setAgentId}
            label="服务客服"
            allLabel="全部客服"
            options={agents.map((agent) => ({
              value: String(agent.id),
              label: `${agent.name || "未登记"}${agent.employee_no ? ` · ${agent.employee_no}` : ""}`,
            }))}
          />
          <ListSelect
            value={signalFilter}
            onChange={setSignalFilter}
            label="信号"
            allLabel="全部信号"
            options={SIGNAL_OPTIONS}
          />
          <ListSelect
            value={statusFilter}
            onChange={setStatusFilter}
            label="标注状态"
            allLabel="全部状态"
            options={[
              { value: "pending", label: "待标注" },
              { value: "annotated", label: "已标注" },
            ]}
          />
          <ListSelect
            value={dateField}
            onChange={setDateField}
            label="日期依据"
            options={[
              { value: "last", label: "按最后消息" },
              { value: "created", label: "按创建时间" },
            ]}
          />
          <DateRange from={from} to={to} onFrom={setFrom} onTo={setTo} label="按日期筛选" />
          <span className="ops-range">
            <button type="button" className="ops-range__btn" onClick={() => pickRange(1)}>
              今天
            </button>
            <button type="button" className="ops-range__btn" onClick={() => pickRange(1, 1)}>
              昨天
            </button>
            <button type="button" className="ops-range__btn" onClick={() => pickRange(7)}>
              近 7 天
            </button>
            <button type="button" className="ops-range__btn" onClick={() => pickRange(30)}>
              近 30 天
            </button>
          </span>
        </ListToolbar>

        <ListFilterChips items={filterChips} onClearAll={clearFilters} />

        <ListTable
          widths={[64, 84, 88, 0, 180, 56, 108, 200]}
          minWidth={1000}
          label={mineOnly ? "我的历史会话列表" : "历史会话列表"}
        >
          <thead>
            <tr>
              <th scope="col">序号</th>
              <th scope="col">会话号</th>
              <th scope="col">来源</th>
              <th scope="col">问题摘要</th>
              <th scope="col">回复方</th>
              <th scope="col" className="num">
                轮数
              </th>
              <th scope="col">最后消息</th>
              <th scope="col">标签</th>
            </tr>
          </thead>
          <tbody>
            {listError ? <ListEmptyRow colSpan={8}>{listError}</ListEmptyRow> : null}
            {!listError && listLoading && sessions.length === 0 ? (
              <SkeletonTableRows rows={LIST_PAGE_SIZE} cols={8} />
            ) : null}
            {!listError && !listLoading && pageRows.length === 0 ? (
              <ListEmptyRow colSpan={8}>
                {hasFilters ? "没有符合筛选条件的会话。" : "还没有会话。"}
              </ListEmptyRow>
            ) : null}
            {pageRows.map((item, index) => (
              <SessionRow
                key={item.session_id}
                item={item}
                tagByKey={tagByKey}
                active={item.session_id === selectedId}
                seq={(safePage - 1) * LIST_PAGE_SIZE + index + 1}
                onClick={() => {
                  setSelectedId(item.session_id);
                  setFocusMessageId(item.match?.message_id ?? null);
                }}
              />
            ))}
          </tbody>
        </ListTable>

        {!listLoading || sessions.length > 0 ? (
          <ListFooter
            total={sessions.length}
            filtered={filtered.length}
            page={safePage}
            pageCount={pageCount}
            pageSize={LIST_PAGE_SIZE}
            onPage={setPage}
          />
        ) : null}
      </ListPanel>

      {selectedId ? (
        <SessionDrawer
          detail={detail}
          detailError={detailError}
          focusMessageId={focusMessageId}
          canDiagnose={canDiagnose}
          canPromote={canPromote}
          onChanged={() => setDetailNonce((value) => value + 1)}
          onClose={close}
          index={selectedIndex}
          total={filtered.length}
          onPrev={() => step(-1)}
          onNext={() => step(1)}
        />
      ) : null}
    </div>
  );
}
