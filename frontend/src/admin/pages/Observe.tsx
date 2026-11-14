// Observe · 观察页：左侧全部会话大列表（信号一键筛选 / 搜索 / 按日期 / 翻页），
// 右侧观察窗（可沿左缘折叠成窄条）：选中会话的回溯，底部「加入评审 + 上下翻页」控件。
// 标注与存为用例在评审台（/admin/review）；本页只负责「看」和「挑出要评审的」。
import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { api } from "../../api";
import type { ObserveSession, ObserveSessionDetail } from "../../types";
import SessionTrace from "../components/SessionTrace";
import { signalLabel, visibleSignals } from "../components/signal-meta";
import "./ops.css";

const PAGE_SIZE = 15;

/** 一键筛选的信号（与列表标签一致；抽样是入队机制，不作为筛选与标签） */
const SIGNAL_CHIPS = ["handoff", "tool_error", "repeat_question", "ticket_rejected", "negative_feedback"];

/** 日期过滤：按本地日期（YYYY-MM-DD）比对最后一条消息时间 */
const dayOf = (iso: string | null) => {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toISOString().slice(0, 10);
};

export default function Observe() {
  const [sessions, setSessions] = useState<ObserveSession[]>([]);
  const [listError, setListError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ObserveSessionDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [flash, setFlash] = useState<{ text: string; tone: "ok" | "bad" } | null>(null);
  const [enqueuing, setEnqueuing] = useState(false);
  // 列表：信号一键筛选 / 搜索 / 日期 / 翻页
  const [signalFilter, setSignalFilter] = useState("");
  const [keyword, setKeyword] = useState("");
  const [day, setDay] = useState("");
  const [page, setPage] = useState(1);
  // 观察窗折叠
  const [windowOpen, setWindowOpen] = useState(true);
  const [searchParams] = useSearchParams();
  const deepLinkSession = searchParams.get("session") ?? "";

  const loadSessions = useCallback(async () => {
    try {
      // limit=0 = 不限制，全量会话进大列表；筛选 / 搜索 / 日期 / 翻页都在前端做。
      const res = await api.getObserveSessions("", 0);
      setSessions(res.sessions);
      setListError("");
    } catch (err) {
      setListError(err instanceof Error ? err.message : "会话列表加载失败");
    }
  }, []);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return sessions.filter((item) => {
      if (signalFilter && !item.signal_keys.includes(signalFilter)) return false;
      if (day && dayOf(item.last_message_at ?? item.created_at) !== day) return false;
      if (!kw) return true;
      return (
        item.conversation_no.toLowerCase().includes(kw) ||
        item.session_id.toLowerCase().includes(kw) ||
        (item.intent ?? "").toLowerCase().includes(kw) ||
        (item.request_summary ?? "").toLowerCase().includes(kw)
      );
    });
  }, [sessions, signalFilter, keyword, day]);

  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const pageRows = filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);
  const selectedIndex = filtered.findIndex((item) => item.session_id === selectedId);

  // 列表加载完默认选中第一条；带了 ?session= 就优先选那一条，并翻到它所在页。
  useEffect(() => {
    if (selectedId) return;
    if (deepLinkSession) {
      setSelectedId(deepLinkSession);
      const index = sessions.findIndex((item) => item.session_id === deepLinkSession);
      if (index >= 0) setPage(Math.floor(index / PAGE_SIZE) + 1);
      return;
    }
    if (sessions.length) setSelectedId(sessions[0].session_id);
  }, [sessions, selectedId, deepLinkSession]);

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
  }, [selectedId]);

  const step = (delta: number) => {
    const target = filtered[selectedIndex + delta];
    if (target) setSelectedId(target.session_id);
  };

  const pickSignal = (key: string) => {
    setSignalFilter(signalFilter === key ? "" : key);
    setPage(1);
  };

  const enqueue = async () => {
    if (!selectedId || enqueuing) return;
    setEnqueuing(true);
    try {
      const res = await api.enqueueObserveReview(selectedId);
      setFlash({
        text: res.created ? "已加入评审队列，去评审台处理。" : "这条会话已在评审队列里。",
        tone: "ok",
      });
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "加入评审失败", tone: "bad" });
    } finally {
      setEnqueuing(false);
    }
  };

  const listBody = (
    <>
      <div className="ops-list__tools">
        <div className="ops-list__chips">
          <button
            type="button"
            className={`ops-chip${signalFilter === "" ? " is-on" : ""}`}
            onClick={() => {
              setSignalFilter("");
              setPage(1);
            }}
          >
            全部
          </button>
          {SIGNAL_CHIPS.map((key) => (
            <button
              key={key}
              type="button"
              className={`ops-chip${signalFilter === key ? " is-on" : ""}`}
              onClick={() => pickSignal(key)}
              title={`只看命中「${signalLabel(key)}」的会话`}
            >
              {signalLabel(key)}
            </button>
          ))}
        </div>
        <input
          className="adm-input"
          placeholder="搜编号 / 摘要 / 意图"
          value={keyword}
          onChange={(event) => {
            setKeyword(event.target.value);
            setPage(1);
          }}
        />
        <input
          className="adm-input"
          type="date"
          value={day}
          onChange={(event) => {
            setDay(event.target.value);
            setPage(1);
          }}
        />
      </div>
      <div className="ops-queue__list">
        {listError ? <p className="ops-empty">{listError}</p> : null}
        {!listError && pageRows.length === 0 ? (
          <p className="ops-empty">{sessions.length === 0 ? "还没有会话。" : "没有符合条件会话。"}</p>
        ) : null}
        {pageRows.map((item) => {
          const isActive = item.session_id === selectedId;
          const signals = visibleSignals(item.signal_keys);
          return (
            <button
              key={item.session_id}
              type="button"
              className={`ops-qitem${isActive ? " is-active" : ""}`}
              onClick={() => setSelectedId(item.session_id)}
            >
              <span className="ops-qitem__top">
                <span className="ops-qitem__no">{item.conversation_no || "无编号"}</span>
                {item.handling_mode === "waiting_human" ? (
                  <span className="ops-tag ops-tag--handoff">转人工</span>
                ) : null}
                {item.annotated ? <span className="ops-tag ops-tag--pass">已标注</span> : null}
              </span>
              <span className="ops-qitem__sum">{item.request_summary || "（无摘要）"}</span>
              {signals.length ? (
                <span className="ops-qitem__signals">
                  {signals.map((key) => (
                    <span className="ops-tag ops-tag--signal" key={key}>
                      {signalLabel(key)}
                    </span>
                  ))}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      <div className="ops-list__foot">
        <span className="ops-list__count">
          {filtered.length === sessions.length
            ? `共 ${sessions.length} 条`
            : `筛出 ${filtered.length} / ${sessions.length} 条`}
        </span>
        <button
          type="button"
          className="ops-btn ops-btn--sm"
          disabled={safePage <= 1}
          onClick={() => setPage(safePage - 1)}
        >
          上一页
        </button>
        <span className="ops-list__page">
          {safePage} / {pageCount} 页
        </span>
        <button
          type="button"
          className="ops-btn ops-btn--sm"
          disabled={safePage >= pageCount}
          onClick={() => setPage(safePage + 1)}
        >
          下一页
        </button>
      </div>
    </>
  );

  return (
    <div
      className={`adm-page ops-page ops-page--observe${windowOpen ? "" : " is-window-closed"}`}
    >
      <header className="ops-head">
        <h1 className="adm-page-title">Observe · 观察</h1>
        <span className="ops-head__meta">
          共 {sessions.length} 条会话 · 信号只做标记，评审在 <a href="/admin/review">评审台</a> 进行
        </span>
      </header>

      {/* ---------- 左栏：全部会话大列表 ---------- */}
      <aside className="ops-panel ops-queue" aria-label="会话列表">
        {listBody}
      </aside>

      {/* ---------- 观察窗左缘：折叠手柄（贴着观察窗整条左边线） ---------- */}
      {windowOpen ? (
        <button
          type="button"
          className="ops-window-handle"
          onClick={() => setWindowOpen(false)}
          title="收起观察窗"
          aria-label="收起观察窗"
        >
          ‹
        </button>
      ) : null}

      {/* ---------- 右栏：观察窗 ---------- */}
      {windowOpen ? (
        <SessionTrace detail={detail} detailError={detailError}>
          {flash ? (
            <div className="ops-decide">
              <p className={`ops-flash is-${flash.tone}`}>{flash.text}</p>
            </div>
          ) : null}
          <div className="ops-decide">
            <div className="ops-decide__row">
              <button
                type="button"
                className="ops-btn ops-btn--primary"
                disabled={!selectedId || enqueuing}
                onClick={() => void enqueue()}
                title="把这条会话送进评审队列，由评审台处理"
              >
                加入评审
              </button>
              <button
                type="button"
                className="ops-btn ops-btn--icon"
                disabled={selectedIndex <= 0}
                onClick={() => step(-1)}
                title="上一条"
              >
                ↑
              </button>
              <span className="ops-list__page">
                {selectedIndex >= 0 ? selectedIndex + 1 : "—"} / {filtered.length}
              </span>
              <button
                type="button"
                className="ops-btn ops-btn--icon"
                disabled={selectedIndex < 0 || selectedIndex >= filtered.length - 1}
                onClick={() => step(1)}
                title="下一条"
              >
                ↓
              </button>
            </div>
          </div>
        </SessionTrace>
      ) : (
        <aside className="ops-panel ops-rail" aria-label="展开观察窗">
          <button
            type="button"
            className="ops-rail__btn"
            onClick={() => setWindowOpen(true)}
            title="展开观察窗"
            aria-label="展开观察窗"
          >
            ›
          </button>
        </aside>
      )}
    </div>
  );
}
