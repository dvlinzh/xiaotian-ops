// 运营中心 · 顾客端预览：真实对话 + 本轮执行轨迹。
// 左侧是 agent 实际跑过的节点与事件（点节点筛事件、每条事件可展开原始 payload），
// 右侧是真实顾客会话（可直接输入，也可跑预置演示场景）。
import { Fragment, useEffect, useRef, useState } from "react";

import { api } from "../../api";
import type { DebugTurn } from "../../types";
import type { CustomerNodeKey } from "../data/customer";
import { CUSTOMER_MAIN_NODES, CUSTOMER_NODES, CUSTOMER_SCENES } from "../data/customer";
import "./AdminCustomer.css";

const GREETING: ChatMessage = {
  role: "agent",
  text: "您好，在的。需要查单、办理退款，还是找景点推荐？",
};

const SUGGESTIONS = ["帮我查一下我的订单", "11 月 8 号的美术馆票能退吗？", "周末带孩子有推荐吗？"];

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

type Part = { text: string; link?: string };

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

const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} 秒`;

const clock = (value?: string) =>
  value
    ? new Date(value).toLocaleTimeString("zh-CN", { hour12: false })
    : "";

export default function AdminCustomer() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([GREETING]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [turn, setTurn] = useState<DebugTurn | null>(null);
  const [picked, setPicked] = useState<CustomerNodeKey | null>(null);
  const [openEvents, setOpenEvents] = useState<Record<string, boolean>>({});
  const [demoOpen, setDemoOpen] = useState(false);
  const [demoRunning, setDemoRunning] = useState(false);
  const [demoStep, setDemoStep] = useState("");
  const msgsRef = useRef<HTMLDivElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  // 顾客视角看最新消息：发消息、收到回复都滚到底
  useEffect(() => {
    const list = msgsRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages, sending]);

  // 演示菜单：点外面或按 Esc 收起
  useEffect(() => {
    if (!demoOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setDemoOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDemoOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [demoOpen]);

  const send = async (raw: string) => {
    const text = raw.trim();
    if (!text || sending || demoRunning) return;
    setInput("");
    setError("");
    setMessages((prev) => [...prev, { role: "customer", text }]);
    setSending(true);
    try {
      const result = await api.chat(sessionId, text);
      setSessionId(result.session_id);
      if (result.reply.trim()) {
        setMessages((prev) => [...prev, { role: "agent", text: result.reply }]);
      }
      try {
        const debug = await api.getChatDebug(result.session_id, 1);
        setTurn(debug.turns?.[0] ?? null);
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
    setSessionId(null);
    setMessages([GREETING]);
    setTurn(null);
    setPicked(null);
    setError("");
    setInput("");
    setOpenEvents({});
  };

  // 演示：把场景里的顾客消息按顺序真实发给后端，助手回复同样来自真实 agent
  const runDemo = async (sceneKey: string) => {
    const scene = CUSTOMER_SCENES.find((item) => item.key === sceneKey);
    if (!scene || sending || demoRunning) return;
    const steps = scene.messages
      .filter((message) => message.from === "guest")
      .map((message) => message.parts.map((part) => part.text).join(""));
    if (steps.length === 0) return;
    setDemoOpen(false);
    setDemoRunning(true);
    setError("");
    setPicked(null);
    setOpenEvents({});
    setMessages([GREETING]);
    setSessionId(null);
    setTurn(null);
    let sid: string | null = null;
    try {
      for (let index = 0; index < steps.length; index += 1) {
        setDemoStep(`演示中 ${index + 1}/${steps.length}`);
        setMessages((prev) => [...prev, { role: "customer", text: steps[index] }]);
        const result = await api.chat(sid, steps[index]);
        sid = result.session_id;
        setSessionId(sid);
        if (result.reply.trim()) {
          setMessages((prev) => [...prev, { role: "agent", text: result.reply }]);
        }
        try {
          const debug = await api.getChatDebug(result.session_id, 1);
          setTurn(debug.turns?.[0] ?? null);
        } catch {
          // 轨迹失败不影响演示继续
        }
        if (index < steps.length - 1) {
          await new Promise((resolve) => window.setTimeout(resolve, 1200));
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "演示中断，请重试");
    } finally {
      setDemoRunning(false);
      setDemoStep("");
    }
  };

  const nodeSteps = turn?.nodes ?? [];
  const modelCalls = turn?.model_calls ?? [];
  const events = turn?.events ?? [];
  const nodeMs = new Map(nodeSteps.map((step) => [step.name, step.ms]));
  const totalMs = nodeSteps.reduce((sum, step) => sum + step.ms, 0);

  const counts: Record<CustomerNodeKey, number> = {
    safety: 0,
    route: 0,
    think: 0,
    act: 0,
    verify: 0,
    respond: 0,
    handoff: 0,
  };
  for (const event of events) {
    const key = EVENT_NODE[event.type];
    if (key) counts[key] += 1;
  }

  const nodeRan = (key: CustomerNodeKey) =>
    key === "handoff" ? Boolean(turn?.handoff) : nodeMs.has(key);

  const ranCount =
    CUSTOMER_MAIN_NODES.filter((key) => nodeRan(key)).length +
    (nodeRan("act") ? 1 : 0) +
    (nodeRan("handoff") ? 1 : 0);

  const nodeMeta = (key: CustomerNodeKey) => {
    if (!nodeRan(key)) return CUSTOMER_NODES[key].meta;
    if (key === "handoff") return turn?.handoff_reason || "本轮已转人工";
    const ms = nodeMs.get(key) ?? 0;
    const bits: string[] = [];
    if (ms >= 100) bits.push(seconds(ms));
    if (counts[key] > 0) bits.push(`${counts[key]} 条`);
    return bits.length > 0 ? bits.join(" · ") : "本轮已执行";
  };

  const visibleEvents = picked ? events.filter((event) => EVENT_NODE[event.type] === picked) : events;

  const toggleEvent = (key: string) => {
    setOpenEvents((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const pickNode = (key: CustomerNodeKey) => {
    setPicked((prev) => (prev === key ? null : key));
  };

  const dagNode = (key: CustomerNodeKey, branch = false) => {
    const item = CUSTOMER_NODES[key];
    const active = picked === key;
    const ran = nodeRan(key);
    return (
      <button
        type="button"
        className={`sfp-node${branch ? " sfp-node--branch" : ""}${active ? " is-active" : ""}${ran ? " is-ran" : ""}`}
        aria-pressed={active}
        title="点击筛选下方事件"
        onClick={() => pickNode(key)}
      >
        <span className="sfp-node__name">
          <i className="sfp-node__dot" aria-hidden="true" />
          {item.zh}
          <em>{item.en}</em>
        </span>
        <span className="sfp-node__meta">{nodeMeta(key)}</span>
      </button>
    );
  };

  return (
    <div className="sfp-page">
      <header className="adm-page-head sfp-head">
        <h1 className="adm-page-title">顾客端</h1>
        <span className="adm-page-sub">真实顾客会话与本轮执行轨迹</span>
      </header>
      <div className="sfp-main">
        <div className="sfp-left">
          <section className="adm-card sfp-panel sfp-flow">
            <div className="sfp-panel-head">
              <h2 className="sfp-panel-title">执行流程</h2>
              <span className="sfp-panel-meta">
                {turn ? `${ranCount}/${TOTAL_NODES} 节点 · ${seconds(totalMs)}` : "未运行"}
              </span>
            </div>

            <div className="sfp-flow__row">
              {CUSTOMER_MAIN_NODES.map((key, index) => (
                <Fragment key={key}>
                  {index > 0 ? (
                    <span className="sfp-flow__arrow" aria-hidden="true">
                      →
                    </span>
                  ) : null}
                  {dagNode(key)}
                </Fragment>
              ))}
              <span className="sfp-flow__arrow" aria-hidden="true">
                →
              </span>
              <span className="sfp-flow__end">发出</span>
            </div>

            <div className="sfp-flow__branches">
              {dagNode("act", true)}
              {dagNode("handoff", true)}
            </div>
          </section>

          <section className="adm-card sfp-panel sfp-events">
            <div className="sfp-panel-head">
              <h2 className="sfp-panel-title">本轮事件</h2>
              <span className="sfp-panel-meta">{events.length} 条</span>
              {picked ? (
                <button
                  type="button"
                  className="sfp-filter"
                  onClick={() => setPicked(null)}
                  title="清除节点筛选"
                >
                  {CUSTOMER_NODES[picked].zh} ×
                </button>
              ) : null}
              {turn ? (
                <span className="sfp-panel-meta sfp-panel-meta--right">
                  {seconds(totalMs)} · {modelCalls.length} 次模型调用
                </span>
              ) : null}
            </div>

            <div className="sfp-events__list">
              {visibleEvents.length === 0 ? (
                <p className="sfp-empty">
                  {turn
                    ? picked
                      ? `「${CUSTOMER_NODES[picked].zh}」本轮没有事件记录。`
                      : "本轮没有事件记录。"
                    : "还没有执行记录。在右侧发一条消息，真实跑一轮。"}
                </p>
              ) : (
                visibleEvents.map((event, index) => {
                  const key = `${event.type}-${event.id ?? index}`;
                  const open = Boolean(openEvents[key]);
                  const hasPayload = Boolean(event.payload && Object.keys(event.payload).length > 0);
                  // 同一任务的连续事件只标一次，避免每行重复同一个任务号
                  const prevTaskId = visibleEvents[index - 1]?.task_id;
                  const showTask = event.task_id != null && event.task_id !== prevTaskId;
                  return (
                    <div className={`sfp-ev${open ? " is-open" : ""}`} key={key}>
                      <span className="sfp-ev__time">{clock(event.created_at)}</span>
                      <div className="sfp-ev__body">
                        <div className="sfp-ev__head">
                          <b>{EVENT_LABELS[event.type] ?? event.type}</b>
                          {event.ticket_id ? <span className="sfp-ev__tag">工单 {event.ticket_id}</span> : null}
                          {showTask ? <span className="sfp-ev__tag">任务 {event.task_id}</span> : null}
                        </div>
                        {event.summary ? <p className="sfp-ev__summary">{event.summary}</p> : null}
                        {open && hasPayload ? (
                          <pre className="sfp-ev__payload">{JSON.stringify(event.payload, null, 2)}</pre>
                        ) : null}
                      </div>
                      {hasPayload ? (
                        <button
                          type="button"
                          className="sfp-ev__more"
                          aria-expanded={open}
                          onClick={() => toggleEvent(key)}
                        >
                          {open ? "收起" : "详情"}
                        </button>
                      ) : null}
                    </div>
                  );
                })
              )}
            </div>

            {turn ? (
              <div className="sfp-events__foot">
                本轮合计 {seconds(totalMs)} · {modelCalls.length} 次模型调用 ·{" "}
                {turn.handoff ? "已转人工" : "未转人工"}
              </div>
            ) : null}
          </section>
        </div>

        <section className="adm-card sfp-panel sfp-chat">
          <div className="sfp-panel-head">
            <h2 className="sfp-panel-title">顾客会话</h2>
            <div className="sfp-chat__actions" ref={menuRef}>
              <div className="sfp-menu-wrap">
                <button
                  type="button"
                  className="adm-btn adm-btn--sm"
                  aria-expanded={demoOpen}
                  disabled={demoRunning || sending}
                  onClick={() => setDemoOpen((open) => !open)}
                >
                  {demoRunning ? demoStep : "演示"}
                </button>
                <div className={demoOpen ? "sfp-menu is-open" : "sfp-menu"}>
                  <div className="sfp-menu__title">演示场景</div>
                  {CUSTOMER_SCENES.map((scene) => (
                    <button
                      type="button"
                      key={scene.key}
                      className="sfp-menu__item"
                      onClick={() => void runDemo(scene.key)}
                    >
                      <span>{scene.label}</span>
                      <em>{scene.sub}</em>
                    </button>
                  ))}
                </div>
              </div>
              <button
                type="button"
                className="adm-btn adm-btn--sm"
                disabled={demoRunning}
                onClick={resetChat}
              >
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
            {sending ? <div className="sfp-msg sfp-msg--agent sfp-msg--typing">正在思考…</div> : null}
            {demoRunning ? <div className="sfp-msg sfp-msg--agent sfp-msg--typing">正在演示：{demoStep}</div> : null}
            {error ? <p className="sfp-error">{error}</p> : null}
          </div>

          <div className="sfp-composer">
            <div className="sfp-suggests">
              {SUGGESTIONS.map((chip) => (
                <button
                  type="button"
                  className="sfp-suggest"
                  key={chip}
                  disabled={sending || demoRunning}
                  onClick={() => void send(chip)}
                >
                  {chip}
                </button>
              ))}
            </div>
            <div className="sfp-send">
              <input
                className="adm-input"
                placeholder="以顾客身份试聊…"
                value={input}
                disabled={sending || demoRunning}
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
                className="adm-btn adm-btn--primary"
                disabled={sending || demoRunning || !input.trim()}
                onClick={() => void send(input)}
              >
                发送
              </button>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
