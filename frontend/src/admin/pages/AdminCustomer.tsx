// 客服作业 · 顾客端预览：录制回放 + 本轮执行轨迹。
// 左是「我的会话」，中是「顾客会话」，右是「执行流程」。
// 三栏照 Material 3 的 supporting pane 铺满内容槽：靠色调分层，不描边、不投影、不留纸缝。
import { Fragment, useEffect, useRef, useState } from "react";

import { api } from "../../api";
import type { DebugTurn, ShowcaseRecordedTurn, ShowcaseScenario } from "../../types";
import type { CustomerNodeKey } from "../data/customer";
import { CUSTOMER_MAIN_NODES, CUSTOMER_NODES } from "../data/customer";
import "./AdminCustomer.css";

const GREETING: ChatMessage = {
  role: "agent",
  text: "您好，我是天天周末客服小天，请问有什么可以帮您的？",
};

const SUGGESTIONS = ["订单查询", "退款咨询", "周末活动推荐"];

/** 会话管理：只留最近 5 条，存在本地，刷新页面还在 */
const SESSION_KEY = "ttzm_customer_sessions";
const MAX_SESSIONS = 5;

const EVENT_LABELS: Record<string, string> = {
  route_decision: "分流",
  think_decision: "决策",
  tool_call: "调用工具",
  tool_result: "工具结果",
  screening: "安全筛查",
  safety: "安全筛查",
  safety_decision: "安全筛查",
  route: "分流",
  think: "思考",
  verify: "核对",
  respond: "生成回复",
  reply: "生成回复",
  handoff: "转人工",
  pending_question_set: "追问",
  pending_question_answered: "顾客回答",
  pending_question_reasked: "再次追问",
  fact_overwrite: "事实覆盖",
  fact_write: "写入事实",
  task_update: "任务更新",
  turn_start: "开始本轮",
  conversation_takeover: "接管会话",
  conversation_handback: "交还会话",
};

// 事件类型 → 归属节点，用于点节点时过滤事件
const EVENT_NODE: Record<string, CustomerNodeKey> = {
  tool_call: "act",
  tool_result: "act",
  handoff: "handoff",
  reply: "respond",
  respond: "respond",
  safety: "safety",
  safety_decision: "safety",
  screening: "safety",
  route: "route",
  route_decision: "route",
  think: "think",
  think_decision: "think",
  pending_question_set: "think",
  pending_question_answered: "think",
  pending_question_reasked: "think",
  fact_overwrite: "think",
  fact_write: "think",
  verify: "verify",
  turn_start: "safety",
};

const TOTAL_NODES = CUSTOMER_MAIN_NODES.length + 2;

type ChatMessage = { role: "customer" | "agent"; text: string };

type StoredSession = {
  id: string;
  title: string;
  updatedAt: number;
  messages: ChatMessage[];
};

type Part = { text: string; link?: string };

const wait = (ms: number) =>
  new Promise<void>((resolve) => window.setTimeout(resolve, ms));

const RECORDED_NODE_ORDER: CustomerNodeKey[] = [
  "safety",
  "route",
  "think",
  "act",
  "verify",
  "respond",
  "handoff",
];

/** 录制的一步没有现成的节点耗时：按事件归到节点，再把真实总耗时摊回去。 */
function recordedNodes(turn: ShowcaseRecordedTurn) {
  const keys = new Set<CustomerNodeKey>();
  for (const event of turn.events ?? []) {
    const key = EVENT_NODE[event.type];
    if (key) keys.add(key);
  }
  const list = RECORDED_NODE_ORDER.filter((key) => keys.has(key));
  const names = list.length > 0 ? list : (["think"] as CustomerNodeKey[]);
  const total = Math.max(1, turn.duration_ms);
  const each = Math.max(1, Math.round(total / names.length));
  return names.map((name, index) => ({
    name,
    ms: index === names.length - 1 ? total - each * (names.length - 1) : each,
  }));
}

/** 把正式跑那一遍的一步还原成右侧轨迹：事件原样用，节点耗时按真实总耗时摊。 */
function recordedTurn(turn: ShowcaseRecordedTurn, scenarioId: string): DebugTurn {
  return {
    session_id: `recording:${scenarioId}`,
    message: turn.message,
    reply: turn.reply,
    handling_mode: turn.handling_mode,
    handoff: turn.handoff,
    nodes: recordedNodes(turn),
    events: turn.events ?? [],
    model_calls: [],
    usages: [],
    created_at: turn.events?.[0]?.created_at ?? new Date().toISOString(),
  };
}

/** 页面只用了三个图标，直接内联，不再引一套图标库 */
const ICONS = {
  chevron: "M6 9l6 6 6-6",
  close: "M6 6l12 12M18 6 6 18",
  send: "M12 19V5M5 12l7-7 7 7",
};

function Icon({ name, size = 18 }: { name: keyof typeof ICONS; size?: number }) {
  return (
    <svg
      className="sfp-icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={ICONS[name]} />
    </svg>
  );
}

function splitLinks(value: string): Part[] {
  const parts: Part[] = [];
  const pattern = /(https?:\/\/[^\s）)】]+)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(value)) !== null) {
    if (match.index > last) parts.push({ text: value.slice(last, match.index) });
    parts.push({ text: match[1], link: match[1] });
    last = match.index + match[1].length;
  }
  if (last < value.length) parts.push({ text: value.slice(last) });
  return parts.length > 0 ? parts : [{ text: value }];
}

type DebugNode = NonNullable<DebugTurn["nodes"]>[number];

/** 把一轮会话里的多步合成一张轨迹：节点耗时累加，事件按时间顺序铺开。 */
function mergeTurns(turns: DebugTurn[]): DebugTurn | null {
  if (turns.length === 0) return null;
  const latest = turns[0];
  const chrono = [...turns].reverse();
  const nodeMap = new Map<string, DebugNode>();
  chrono.forEach((turn) => {
    (turn.nodes ?? []).forEach((node) => {
      const prev = nodeMap.get(node.name);
      nodeMap.set(node.name, { ...node, ms: (prev?.ms ?? 0) + node.ms });
    });
  });
  return {
    ...latest,
    nodes: [...nodeMap.values()],
    events: chrono.flatMap((turn) => turn.events ?? []),
    model_calls: chrono.flatMap((turn) => turn.model_calls ?? []),
    handoff: turns.some((turn) => turn.handoff),
  };
}

type TurnStats = { ms: number; prompt: number; completion: number; total: number; hasUsage: boolean };

/** 只看最新一轮：回完用了多久、模型回报了多少 token */
function statsOf(turn?: DebugTurn | null): TurnStats | null {
  if (!turn) return null;
  const usages = turn.usages ?? [];
  const prompt = usages.reduce((sum, item) => sum + (item.prompt_tokens ?? 0), 0);
  const completion = usages.reduce((sum, item) => sum + (item.completion_tokens ?? 0), 0);
  return {
    ms: (turn.nodes ?? []).reduce((sum, node) => sum + node.ms, 0),
    prompt,
    completion,
    total: usages.reduce(
      (sum, item) => sum + (item.total_tokens || (item.prompt_tokens ?? 0) + (item.completion_tokens ?? 0)),
      0,
    ),
    hasUsage: usages.length > 0,
  };
}

/** token 上千读起来费劲：一万以上折成「1.2 万」 */
function fmtTokens(value: number): string {
  if (!value) return "0";
  return value >= 10000 ? `${(value / 10000).toFixed(1)} 万` : value.toLocaleString("en-US");
}

const clock = (value?: string) =>
  value
    ? new Date(value).toLocaleTimeString("zh-CN", { hour12: false })
    : "";

function readSessions(): StoredSession[] {
  try {
    const raw = localStorage.getItem(SESSION_KEY);
    if (!raw) return [];
    const list = JSON.parse(raw) as StoredSession[];
    if (!Array.isArray(list)) return [];
    return list.filter((item) => item?.id && Array.isArray(item.messages)).slice(0, MAX_SESSIONS);
  } catch {
    return [];
  }
}

/** 会话标题用顾客的第一句话 */
function titleOf(messages: ChatMessage[]): string {
  const text = (messages.find((message) => message.role === "customer")?.text ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "新会话";
  return text.length > 12 ? `${text.slice(0, 12)}…` : text;
}

const pad = (value: number) => String(value).padStart(2, "0");

/** 列表里只给时间：今天给时分，往日给月-日 */
function stamp(ts: number): string {
  const date = new Date(ts);
  if (date.toDateString() === new Date().toDateString()) {
    return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
  return `${date.getMonth() + 1}-${pad(date.getDate())}`;
}

export default function AdminCustomer() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([GREETING]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState<DebugTurn | null>(null);
  const [latestStats, setLatestStats] = useState<TurnStats | null>(null);
  const [picked, setPicked] = useState<CustomerNodeKey | null>(null);
  const [openEvents, setOpenEvents] = useState<Record<string, boolean>>({});
  const [showcaseOpen, setShowcaseOpen] = useState(false);
  const [showcaseRunning, setShowcaseRunning] = useState(false);
  const [showcaseStep, setShowcaseStep] = useState("");
  const [showcaseScenarios, setShowcaseScenarios] = useState<ShowcaseScenario[]>([]);
  const [sessions, setSessions] = useState<StoredSession[]>(readSessions);
  const msgsRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const activeRef = useRef<string | null>(null);

  // 当前会话的消息同步进会话管理，最近说过话的排最前
  useEffect(() => {
    if (!sessionId) return;
    setSessions((prev) => {
      const existing = prev.find((item) => item.id === sessionId);
      if (existing && JSON.stringify(existing.messages) === JSON.stringify(messages)) return prev;
      const next: StoredSession = {
        id: sessionId,
        title: existing?.title ?? titleOf(messages),
        updatedAt: Date.now(),
        messages,
      };
      return [next, ...prev.filter((item) => item.id !== sessionId)].slice(0, MAX_SESSIONS);
    });
  }, [messages, sessionId]);

  // 会话管理存在本地：刷新页面还能接着看
  useEffect(() => {
    try {
      localStorage.setItem(SESSION_KEY, JSON.stringify(sessions));
    } catch {
      // 本地存储写不进去也不影响会话本身
    }
  }, [sessions]);

  // 顾客视角看最新消息：发消息、收到回复都滚到底
  useEffect(() => {
    const list = msgsRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages, sending]);

  // 演示菜单：点外面或按 Esc 收起
  useEffect(() => {
    if (!showcaseOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setShowcaseOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setShowcaseOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [showcaseOpen]);

  // 演示菜单只列后端登记的场景；没录制时点开才提示，不在这里预跑。
  useEffect(() => {
    void api
      .showcaseScenarios()
      .then((result) => setShowcaseScenarios(result.scenarios))
      .catch(() => setShowcaseScenarios([]));
  }, []);

  const send = async (raw: string) => {
    const text = raw.trim();
    if (!text || sending || showcaseRunning) return;
    setInput("");
    setError("");
    setMessages((prev) => [...prev, { role: "customer", text }]);
    setSending(true);
    try {
      const result = await api.chat(sessionId, text);
      setSessionId(result.session_id);
      activeRef.current = result.session_id;
      if (result.reply.trim()) {
        setMessages((prev) => [...prev, { role: "agent", text: result.reply }]);
      }
      try {
        const debug = await api.getChatDebug(result.session_id, 12);
        if (activeRef.current === result.session_id) {
          setTurn(mergeTurns(debug.turns ?? []));
          setLatestStats(statsOf(debug.turns?.[0]));
        }
      } catch {
        // 轨迹失败不影响对话本身
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "发送失败，请重试");
    } finally {
      setSending(false);
    }
  };

  const resetChat = () => {
    activeRef.current = null;
    setSessionId(null);
    setMessages([GREETING]);
    setTurn(null);
    setLatestStats(null);
    setPicked(null);
    setError("");
    setInput("");
    setOpenEvents({});
  };

  // 切到历史会话：消息本地就有，轨迹再跟后端要一次
  const openSession = (id: string) => {
    if (id === sessionId || sending || showcaseRunning) return;
    const entry = sessions.find((item) => item.id === id);
    if (!entry) return;
    activeRef.current = id;
    setSessionId(id);
    setMessages(entry.messages);
    setTurn(null);
    setLatestStats(null);
    setPicked(null);
    setOpenEvents({});
    setError("");
    setInput("");
    void api
      .getChatDebug(id, 12)
      .then((debug) => {
        if (activeRef.current === id) {
          setTurn(mergeTurns(debug.turns ?? []));
          setLatestStats(statsOf(debug.turns?.[0]));
        }
      })
      .catch(() => {});
  };

  const removeSession = (id: string) => {
    setSessions((prev) => prev.filter((item) => item.id !== id));
    if (id === sessionId) resetChat();
  };

  // 演示：只回放正式跑那一遍的录制，不调用后端模型。
  const runShowcase = async (scenarioId: string) => {
    if (sending || showcaseRunning) return;
    setShowcaseOpen(false);
    setShowcaseRunning(true);
    setError("");
    setPicked(null);
    setOpenEvents({});
    setMessages([GREETING]);
    setSessionId(null);
    setTurn(null);
    setLatestStats(null);
    activeRef.current = null;
    try {
      const { recording } = await api.showcaseRecording(scenarioId);
      const traces: DebugTurn[] = [];
      for (const [index, step] of recording.turns.entries()) {
        setShowcaseStep(`演示中 ${index + 1}/${recording.turns.length}`);
        setMessages((prev) => [...prev, { role: "customer", text: step.message }]);
        await wait(Math.max(600, step.duration_ms));
        if (step.reply.trim()) {
          setMessages((prev) => [...prev, { role: "agent", text: step.reply }]);
        }
        const trace = recordedTurn(step, scenarioId);
        traces.unshift(trace);
        setTurn(mergeTurns(traces));
        setLatestStats(statsOf(trace));
      }
      setShowcaseStep(`已完成 ${recording.turns.length}/${recording.turns.length}`);
      setTurn(mergeTurns(traces));
      setLatestStats(statsOf(traces[0]));
    } catch (err) {
      setError(err instanceof Error ? err.message : "演示回放失败，请先跑录制脚本");
    } finally {
      setShowcaseRunning(false);
      setShowcaseStep("");
    }
  };

  const nodeSteps = turn?.nodes ?? [];
  const modelCalls = turn?.model_calls ?? [];
  const events = turn?.events ?? [];
  const nodeMs = new Map(nodeSteps.map((step) => [step.name, step.ms]));

  const nodeRan = (key: CustomerNodeKey) =>
    key === "handoff" ? Boolean(turn?.handoff) : nodeMs.has(key);

  const ranCount =
    CUSTOMER_MAIN_NODES.filter((key) => nodeRan(key)).length +
    (nodeRan("act") ? 1 : 0) +
    (nodeRan("handoff") ? 1 : 0);

  const toggleEvent = (key: string) => {
    setOpenEvents((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const pickNode = (key: CustomerNodeKey) => {
    setPicked((prev) => (prev === key ? null : key));
  };

  const eventsFor = (key: CustomerNodeKey) => events.filter((event) => EVENT_NODE[event.type] === key);

  /** 某个节点的事件，点节点时插在该节点下方展开 */
  const eventList = (key: CustomerNodeKey) => {
    const list = eventsFor(key);
    if (list.length === 0) {
      return (
        <p className="sfp-empty sfp-empty--inline">
          {turn
            ? `「${CUSTOMER_NODES[key].zh}」本轮没有事件记录。`
            : "还没有执行记录。在中间发一条消息，真实跑一轮。"}
        </p>
      );
    }
    return list.map((event, index) => {
      const evKey = `${event.type}-${event.id ?? index}-${event.created_at ?? ""}`;
      const open = Boolean(openEvents[evKey]);
      const hasPayload = Boolean(event.payload && Object.keys(event.payload).length > 0);
      const prevTaskId = list[index - 1]?.task_id;
      const showTask = event.task_id != null && event.task_id !== prevTaskId;
      return (
        <div className={`sfp-ev${open ? " is-open" : ""}`} key={evKey}>
          <span className="sfp-ev__time">{clock(event.created_at)}</span>
          <div className="sfp-ev__body">
            <div className="sfp-ev__head">
              <b>{EVENT_LABELS[event.type] ?? event.type}</b>
              {event.ticket_id ? <span className="sfp-ev__tag">工单 {event.ticket_id}</span> : null}
              {showTask ? <span className="sfp-ev__tag">任务 {event.task_id}</span> : null}
            </div>
            {event.summary ? <p className="sfp-ev__summary">{event.summary}</p> : null}
          </div>
          {hasPayload ? (
            <button
              type="button"
              className="sfp-ev__more"
              aria-expanded={open}
              onClick={() => toggleEvent(evKey)}
            >
              {open ? "收起" : "详情"}
            </button>
          ) : null}
          {open && hasPayload ? (
            <pre className="sfp-ev__payload">{JSON.stringify(event.payload, null, 2)}</pre>
          ) : null}
        </div>
      );
    });
  };

  const dagNode = (key: CustomerNodeKey) => {
    const item = CUSTOMER_NODES[key];
    const active = picked === key;
    const ran = nodeRan(key);
    const ms = nodeMs.get(key);
    return (
      <button
        type="button"
        className={`sfp-node${active ? " is-active" : ""}${ran ? " is-ran" : ""}`}
        aria-pressed={active}
        title="点击筛选下方事件"
        onClick={() => pickNode(key)}
      >
        <span className="sfp-node__text">
          <span className="sfp-node__zh">{item.zh}</span>
          <span className="sfp-node__en">{item.en}</span>
        </span>
        {ms ? <span className="sfp-node__ms">{(ms / 1000).toFixed(1)}s</span> : null}
      </button>
    );
  };

  return (
    <div className="sfp-page">
      <h1 className="sfp-sr-only">顾客端</h1>

      <div className="sfp-main">
        <aside className="sfp-pane sfp-sessions" aria-label="我的会话">
          <div className="sfp-pane__head">
            <h2 className="sfp-pane__title">我的会话</h2>
            <span className="sfp-pane__count">
              {sessions.length}/{MAX_SESSIONS}
            </span>
          </div>
          <div className="sfp-sessions__list">
            {sessions.length === 0 ? (
              <div className="sfp-empty">
                <b>还没有会话记录</b>
                <span>在中间发一条消息，就会记在这里。</span>
              </div>
            ) : (
              sessions.map((item) => {
                const active = item.id === sessionId;
                const turns = item.messages.filter((message) => message.role === "customer").length;
                return (
                  <div className={`sfp-session${active ? " is-active" : ""}`} key={item.id}>
                    <button
                      type="button"
                      className="sfp-session__open"
                      title={item.title}
                      aria-current={active ? "true" : undefined}
                      onClick={() => openSession(item.id)}
                    >
                      <span className="sfp-session__title">{item.title}</span>
                      <span className="sfp-session__meta">
                        {stamp(item.updatedAt)} · {turns} 轮
                      </span>
                    </button>
                    <button
                      type="button"
                      className="sfp-session__del"
                      aria-label={`删除会话「${item.title}」`}
                      title="删除这条会话"
                      onClick={() => removeSession(item.id)}
                    >
                      <Icon name="close" size={16} />
                    </button>
                  </div>
                );
              })
            )}
          </div>
          <p className="sfp-sessions__foot">最多保留 5 个最近会话</p>
        </aside>

        <section className="sfp-pane sfp-chat" aria-label="顾客会话">
          <div className="sfp-pane__head sfp-chat__head">
            <span className="sfp-chat__avatar" aria-hidden="true">客</span>
            <h2 className="sfp-pane__title">顾客会话</h2>
            <div className="sfp-chat__actions" ref={menuRef}>
              <div className="sfp-menu-wrap">
                <button
                  type="button"
                  className="sfp-btn sfp-btn--tonal sfp-showcase-btn"
                  aria-haspopup="menu"
                  aria-expanded={showcaseOpen}
                  disabled={showcaseRunning || sending}
                  onClick={() => setShowcaseOpen((open) => !open)}
                >
                  <span>{showcaseRunning ? showcaseStep : "演示"}</span>
                  <Icon name="chevron" size={16} />
                </button>
                <div className={showcaseOpen ? "sfp-menu is-open" : "sfp-menu"} role="menu">
                  <div className="sfp-menu__title">演示场景</div>
                  {showcaseScenarios.length === 0 ? (
                    <div className="sfp-menu__title">还没有可回放的场景</div>
                  ) : (
                    showcaseScenarios.map((scene) => (
                      <button
                        type="button"
                        role="menuitem"
                        key={scene.id}
                        className="sfp-menu__item"
                        onClick={() => void runShowcase(scene.id)}
                      >
                        <span>{scene.title}</span>
                        <em>{scene.category_label} · {scene.turns.length} 轮</em>
                      </button>
                    ))
                  )}
                </div>
              </div>
              <button type="button" className="sfp-btn" disabled={showcaseRunning} onClick={resetChat}>
                新对话
              </button>
            </div>
          </div>

          <div className="sfp-msgs" ref={msgsRef}>
            {messages.map((message, index) => (
              <div key={`${message.role}-${index}`} className={`sfp-msg sfp-msg--${message.role}`}>
                {splitLinks(message.text).map((part, partIndex) =>
                  part.link ? (
                    <a key={partIndex} href={part.link} target="_blank" rel="noreferrer">
                      {part.text}
                    </a>
                  ) : (
                    <Fragment key={partIndex}>{part.text}</Fragment>
                  ),
                )}
              </div>
            ))}
            {sending ? (
              <div className="sfp-msg sfp-msg--agent sfp-msg--typing" role="status">
                <span className="sfp-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
                <span>正在思考…</span>
              </div>
            ) : null}
            {showcaseRunning ? (
              <div className="sfp-msg sfp-msg--agent sfp-msg--typing" role="status">
                <span className="sfp-dots" aria-hidden="true">
                  <i />
                  <i />
                  <i />
                </span>
                <span>{showcaseStep}</span>
              </div>
            ) : null}
            {error ? (
              <p className="sfp-error" role="alert">
                {error}
              </p>
            ) : null}
          </div>

          <div className="sfp-composer">
            <div className="sfp-composer__inner">
              <div className="sfp-suggests">
                {SUGGESTIONS.map((chip) => (
                  <button
                    type="button"
                    className="sfp-suggest"
                    key={chip}
                    disabled={sending || showcaseRunning}
                    onClick={() => void send(chip)}
                  >
                    {chip}
                  </button>
                ))}
              </div>
              <div className="sfp-field">
                <input
                  className="sfp-input"
                  placeholder="以顾客身份试聊…"
                  aria-label="以顾客身份输入消息"
                  value={input}
                  disabled={sending || showcaseRunning}
                  onChange={(event) => setInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      void send(input);
                    }
                  }}
                />
                <button
                  type="button"
                  className="sfp-send"
                  aria-label="发送"
                  title="发送"
                  disabled={sending || showcaseRunning || !input.trim()}
                  onClick={() => void send(input)}
                >
                  <Icon name="send" size={20} />
                </button>
              </div>
            </div>
          </div>
        </section>

        <section className="sfp-pane sfp-flow" aria-label="执行流程">
          {/* 这一轮最要紧的两个数：多久回完、烧了多少 token */}
          <div className="sfp-kpis">
            <div className="sfp-kpi">
              <span className="sfp-kpi__k">本轮耗时</span>
              <span className="sfp-kpi__v">
                {latestStats ? (latestStats.ms / 1000).toFixed(1) : "—"}
                {latestStats ? <i>秒</i> : null}
              </span>
              <span className="sfp-kpi__sub">{latestStats ? "发消息 → 回复完成" : "还没跑过"}</span>
            </div>
            <div className="sfp-kpi">
              <span className="sfp-kpi__k">Token 消耗</span>
              <span className="sfp-kpi__v">{latestStats?.hasUsage ? fmtTokens(latestStats.total) : "—"}</span>
              <span className="sfp-kpi__sub">
                {!latestStats
                  ? "还没跑过"
                  : latestStats.hasUsage
                    ? `入 ${fmtTokens(latestStats.prompt)} · 出 ${fmtTokens(latestStats.completion)}`
                    : "回放不统计 Token"}
              </span>
            </div>
          </div>

          <div className="sfp-flow__card">
            <div className="sfp-pane__head sfp-flow__head">
              <h2 className="sfp-pane__title">执行流程</h2>
              <span className="sfp-pane__meta">{turn ? `${ranCount}/${TOTAL_NODES} 节点` : "未运行"}</span>
            </div>

            <div className="sfp-flow__list">
              {CUSTOMER_MAIN_NODES.map((key, index) => (
                <Fragment key={key}>
                  <div className="sfp-step">
                    <span
                      className={`sfp-dot${nodeRan(key) ? " is-ran" : ""}${picked === key ? " is-active" : ""}`}
                    >
                      {index + 1}
                    </span>
                    <div className="sfp-step__body">
                      {dagNode(key)}
                      {picked === key ? <div className="sfp-expand">{eventList(key)}</div> : null}
                    </div>
                  </div>
                  {key === "verify" ? (
                    <div className="sfp-branch">
                      {(["act", "handoff"] as CustomerNodeKey[]).map((branchKey) => (
                        <div className="sfp-branch__row" key={branchKey}>
                          <span className={`sfp-dot sfp-dot--branch${nodeRan(branchKey) ? " is-ran" : ""}${picked === branchKey ? " is-active" : ""}`} />
                          <div className="sfp-branch__body">
                            {dagNode(branchKey)}
                            {picked === branchKey ? <div className="sfp-expand">{eventList(branchKey)}</div> : null}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : null}
                </Fragment>
              ))}
              <div className="sfp-step sfp-step--end">
                <span className="sfp-dot sfp-dot--end" />
                <span className="sfp-step__end">发出给顾客</span>
              </div>
            </div>

            {turn ? (
              <div className="sfp-events__foot">
                {events.length} 条事件 ·{" "}
                {turn.session_id?.startsWith("recording:") ? "录制回放" : `${modelCalls.length} 次调用`} ·{" "}
                {turn.handoff ? "已转人工" : "未转人工"}
              </div>
            ) : null}
          </div>
        </section>
      </div>
    </div>
  );
}
