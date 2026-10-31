import { useEffect, useMemo, useRef, useState } from "react";

import { api, ApiError } from "../api";
import ChatInput from "../components/ChatInput";
import ChatMessage from "../components/ChatMessage";
import DebugPanel from "../components/DebugPanel";
import type { DemoScenario, DemoState, DemoStepResult, Message } from "../types";
import "./demo.css";
import "./debug.css";

const SESSION_KEY = "ttzm_chat_session";
const POLL_MS = 2000;

const DEMO_CATEGORY_ORDER = ["order_query"];

function envDebugEnabled(): boolean {
  const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;
  return env?.VITE_DEBUG_CONSOLE === "1";
}

interface LocalMessage {
  id?: number;
  role: string;
  content: string;
  created_at: string;
  imageUrl?: string;
}

function toLocal(row: Message): LocalMessage {
  return {
    id: row.id,
    role: row.role,
    content: row.content,
    created_at: row.created_at,
  };
}

function maxId(rows: { id?: number }[]): number {
  return rows.reduce(
    (max, row) => (typeof row.id === "number" && row.id > 0 ? Math.max(max, row.id) : max),
    0,
  );
}

function emptyDemoResult(state: DemoState): DemoStepResult {
  return {
    ...state,
    index: -1,
    message: "",
    reply: "",
    handoff: false,
    checks: [],
    ok: true,
    done: false,
    turn: { message: "", expect_tools: [], workbench_events: [] },
  };
}

export default function CustomerChat() {
  const [sessionId, setSessionId] = useState<string | null>(() => sessionStorage.getItem(SESSION_KEY));
  const [messages, setMessages] = useState<LocalMessage[]>([]);
  const [handlingMode, setHandlingMode] = useState("ai");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [connectionLost, setConnectionLost] = useState(false);

  const [demoScenarios, setDemoScenarios] = useState<DemoScenario[]>([]);
  const [demoPickerOpen, setDemoPickerOpen] = useState(false);
  const [demoScenario, setDemoScenario] = useState<DemoScenario | null>(null);
  const [demoSessionId, setDemoSessionId] = useState<string | null>(null);
  const [demoIndex, setDemoIndex] = useState(0);
  const [demoResult, setDemoResult] = useState<DemoStepResult | null>(null);
  const [demoBusy, setDemoBusy] = useState(false);
  const [demoPanelOpen, setDemoPanelOpen] = useState(false);
  const [demoText, setDemoText] = useState("");

  // 调试面板：演示会话、?debug=1 或 VITE_DEBUG_CONSOLE=1 时开启。
  const [debugOpen, setDebugOpen] = useState(true);
  const [debugTick, setDebugTick] = useState(0);
  const queryDebug = useMemo(
    () => new URLSearchParams(window.location.search).get("debug") === "1",
    [],
  );
  const envDebug = useMemo(envDebugEnabled, []);

  const bottomRef = useRef<HTMLDivElement>(null);
  const lastIdRef = useRef(0);
  const tempIdRef = useRef(-1);
  const pollFailsRef = useRef(0);
  const previewsRef = useRef(new Map<string, string>());

  const demoMode = demoSessionId !== null;
  const debugMode = demoMode || queryDebug || envDebug;
  const currentDemoTurn =
    demoMode && demoScenario && demoResult && demoResult.index >= 0
      ? demoScenario.turns[demoResult.index] ?? null
      : null;
  const demoChecks = demoResult?.checks ?? [];
  const demoChecksOk = demoChecks.every((check) => check.ok);
  const demoFailed = demoChecks.filter((check) => !check.ok);
  const demoDone = demoResult?.done ?? false;
  const demoStopped = demoResult !== null && !demoResult.ok;
  const demoMessages: LocalMessage[] = (demoResult?.messages ?? []).map((row) => ({
    id: row.id,
    role: row.role,
    content: row.content,
    created_at: "",
  }));
  const renderedMessages = demoMode ? demoMessages : messages;
  const effectiveHandlingMode = demoMode
    ? demoResult?.handling_mode || "ai"
    : handlingMode;

  const demoGroups = useMemo(() => {
    const groups: { category: string; label: string; items: DemoScenario[] }[] = [];
    for (const category of DEMO_CATEGORY_ORDER) {
      const items = demoScenarios.filter((item) => item.category === category);
      if (items.length) {
        groups.push({ category, label: items[0].category_label, items });
      }
    }
    return groups;
  }, [demoScenarios]);

  const nextTempId = () => {
    const id = tempIdRef.current;
    tempIdRef.current -= 1;
    return id;
  };

  const mergeServer = (prev: LocalMessage[], rows: Message[]): LocalMessage[] => {
    const next = [...prev];
    let changed = false;
    for (const row of rows) {
      const local = toLocal(row);
      const imageUrl = previewsRef.current.get(local.content);
      const byId = next.findIndex((message) => message.id === row.id);
      if (byId >= 0) {
        if (imageUrl && !next[byId].imageUrl) {
          next[byId] = { ...next[byId], imageUrl };
          changed = true;
        }
        continue;
      }
      const temp = next.findIndex(
        (message) =>
          (message.id == null || message.id < 0) &&
          message.role === row.role &&
          message.content === row.content,
      );
      if (temp >= 0) {
        next[temp] = { ...next[temp], ...local, imageUrl: next[temp].imageUrl ?? imageUrl };
        changed = true;
        continue;
      }
      if (row.content.startsWith("[图片：")) {
        // 服务端会清洗文件名，本地预览与落库文案可能不一致，按「待确认的图片消息」兜底匹配。
        const pendingImage = next.findIndex(
          (message) =>
            (message.id == null || message.id < 0) &&
            message.role === "user" &&
            message.content.startsWith("[图片："),
        );
        if (pendingImage >= 0) {
          next[pendingImage] = {
            ...next[pendingImage],
            ...local,
            imageUrl: next[pendingImage].imageUrl ?? imageUrl,
          };
          changed = true;
          continue;
        }
      }
      next.push({ ...local, imageUrl });
      changed = true;
    }
    return changed ? next : prev;
  };

  useEffect(() => {
    const saved = sessionStorage.getItem(SESSION_KEY);
    if (!saved) return;
    api
      .history(saved)
      .then((poll) => {
        lastIdRef.current = maxId(poll.messages);
        setMessages(
          poll.messages.map((message) => ({
            ...toLocal(message),
            imageUrl: previewsRef.current.get(message.content),
          })),
        );
        setHandlingMode(poll.handling_mode);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    return () => {
      previewsRef.current.forEach((url) => URL.revokeObjectURL(url));
      previewsRef.current.clear();
    };
  }, []);

  useEffect(() => {
    if (!sessionId || demoMode) return;
    let cancelled = false;
    const tick = async () => {
      if (document.hidden) return;
      try {
        const poll = await api.history(sessionId, lastIdRef.current);
        if (cancelled) return;
        setHandlingMode(poll.handling_mode);
        setConnectionLost(false);
        pollFailsRef.current = 0;
        if (poll.messages.length > 0) {
          lastIdRef.current = Math.max(lastIdRef.current, maxId(poll.messages));
          setMessages((prev) => mergeServer(prev, poll.messages));
        }
      } catch {
        if (cancelled) return;
        pollFailsRef.current += 1;
        if (pollFailsRef.current >= 3) setConnectionLost(true);
      }
    };
    const timer = window.setInterval(() => void tick(), POLL_MS);
    const onVisible = () => {
      if (!document.hidden) void tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [sessionId, demoMode]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy, demoResult, demoBusy]);

  useEffect(() => {
    if (!demoPickerOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setDemoPickerOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [demoPickerOpen]);

  useEffect(() => {
    if (debugMode) setDebugOpen(true);
  }, [debugMode]);

  const push = (message: Omit<LocalMessage, "created_at"> & { created_at?: string }) => {
    setMessages((prev) => [
      ...prev,
      { ...message, created_at: message.created_at ?? new Date().toISOString() },
    ]);
  };

  const rememberSession = (id: string) => {
    sessionStorage.setItem(SESSION_KEY, id);
    setSessionId(id);
  };

  const applyChatResult = (result: Awaited<ReturnType<typeof api.chat>>, tempId: number) => {
    if (result.handling_mode) setHandlingMode(result.handling_mode);
    else if (result.handoff) setHandlingMode("waiting_human");
    const messageId = result.message_id;
    if (messageId != null) {
      lastIdRef.current = Math.max(lastIdRef.current, messageId);
    }
    if (result.reply_message_id != null) {
      lastIdRef.current = Math.max(lastIdRef.current, result.reply_message_id);
    }
    const reply = result.reply;
    const replyId = result.reply_message_id ?? nextTempId();
    setMessages((prev) => {
      let next = prev.map((message) =>
        message.id === tempId && messageId != null ? { ...message, id: messageId } : message,
      );
      if (reply) {
        if (!next.some((message) => message.id === replyId)) {
          next = [
            ...next,
            { id: replyId, role: "bot", content: reply, created_at: new Date().toISOString() },
          ];
        }
      }
      return next;
    });
    setDebugTick((tick) => tick + 1);
  };

  const send = async (text: string) => {
    const tempId = nextTempId();
    push({ id: tempId, role: "user", content: text });
    setBusy(true);
    setError("");
    try {
      const result = await api.chat(sessionId, text);
      rememberSession(result.session_id);
      applyChatResult(result, tempId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "网络异常，请稍后再试");
      setMessages((prev) => prev.filter((message) => message.id !== tempId));
      push({ role: "bot", content: "抱歉，系统暂时有点问题，麻烦稍后再试一次。" });
      throw err;
    } finally {
      setBusy(false);
    }
  };

  const openDemoPicker = async () => {
    setError("");
    setDemoPickerOpen(true);
    if (demoScenarios.length) return;
    try {
      const data = await api.demoScenarios();
      setDemoScenarios(data.scenarios);
    } catch {
      setError("演示场景加载失败，请稍后再试");
    }
  };

  const startDemo = async (scenario: DemoScenario) => {
    setDemoPickerOpen(false);
    setDemoBusy(true);
    setError("");
    try {
      const run = await api.resetDemoScenario(scenario.id);
      const state = await api.demoState(scenario.id, run.session_id);
      setDemoScenario(scenario);
      setDemoSessionId(run.session_id);
      setDemoIndex(0);
      setDemoResult(emptyDemoResult(state));
      setDemoPanelOpen(false);
      setDemoText(scenario.turns[0]?.message ?? "");
      setDebugTick((tick) => tick + 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "演示启动失败，请稍后再试");
    } finally {
      setDemoBusy(false);
    }
  };

  const runDemoStep = async () => {
    if (!demoScenario || !demoSessionId || demoBusy || demoStopped) return;
    setDemoBusy(true);
    setError("");
    try {
      const data = await api.runDemoStep(demoScenario.id, demoSessionId, demoIndex);
      setDemoResult(data);
      setDebugTick((tick) => tick + 1);
      if (!data.ok) {
        // 断言失败停在当前步，清空台词避免重复发送；重置后从第一句重跑。
        setDemoText("");
      } else if (data.done) {
        setDemoText("");
      } else {
        const next = demoScenario.turns[demoIndex + 1];
        setDemoIndex(demoIndex + 1);
        setDemoText(next?.message ?? "");
      }
    } catch (err) {
      // 后端已落库这一步的台词，重试会被判跳步；清空台词，让顾客用「重置」重跑。
      setDemoText("");
      setError(
        `${err instanceof ApiError ? err.message : "演示执行失败"}，可点「重置」重新运行。`,
      );
    } finally {
      setDemoBusy(false);
    }
  };

  const resetDemo = async () => {
    if (demoScenario) await startDemo(demoScenario);
  };

  const exitDemo = () => {
    setDemoSessionId(null);
    setDemoScenario(null);
    setDemoResult(null);
    setDemoIndex(0);
    setDemoPanelOpen(false);
    setDemoPickerOpen(false);
    setDemoText("");
    setError("");
  };

  const pickImage = async (file: File) => {
    if (!sessionId) {
      push({
        role: "bot",
        content: "麻烦先把手机号和订单号发我一下，我帮您查到订单后再发材料哦。",
      });
      return;
    }
    if (handlingMode === "closed") {
      setError("本次对话已结束，请先发送文字消息重新开启会话，再发送图片。");
      return;
    }
    const content = `[图片：${file.name}]`;
    const previewUrl = URL.createObjectURL(file);
    previewsRef.current.set(content, previewUrl);
    const tempId = nextTempId();
    push({ id: tempId, role: "user", content, imageUrl: previewUrl });
    setBusy(true);
    setError("");
    let result: Awaited<ReturnType<typeof api.uploadEvidence>>;
    try {
      result = await api.uploadEvidence(sessionId, file);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "图片发送失败，请稍后再试";
      setError(message);
      previewsRef.current.delete(content);
      URL.revokeObjectURL(previewUrl);
      setMessages((prev) => prev.filter((item) => item.id !== tempId));
      push({ role: "bot", content: `图片没有发成功：${message}。您可以再发一次，或者直接告诉我情况。` });
      setBusy(false);
      return;
    }
    if (result.reply) {
      push({ role: "bot", content: result.reply });
    }
    try {
      const poll = await api.history(sessionId, lastIdRef.current);
      lastIdRef.current = Math.max(lastIdRef.current, maxId(poll.messages));
      setMessages((prev) => mergeServer(prev, poll.messages));
      setHandlingMode(poll.handling_mode);
    } catch {
      setError("图片已发送，消息刷新稍后自动恢复");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={debugMode ? "debug-layout" : "chat-layout"}>
      <div className="customer-page">
          <header className="customer-head">
            <div>
              <strong>天天周末客服</strong>
              <span className="muted small">
                {demoMode && demoScenario ? demoScenario.title : "在线 · 订单查询"}
              </span>
            </div>
            <div className="customer-head-actions">
              {debugMode ? <span className="debug-mode-pill">调试模式</span> : null}
              {demoMode ? (
                <button type="button" className="ghost-button demo-button" onClick={exitDemo}>
                  退出演示
                </button>
              ) : (
                <button
                  type="button"
                  className="ghost-button demo-button"
                  onClick={() => void openDemoPicker()}
                  disabled={busy}
                >
                  演示
                </button>
              )}
            </div>
          </header>
        <div className="customer-stream">
          <div className="chat-day">
            {demoMode && demoScenario
              ? `演示场景 · ${demoScenario.category_label} · ${demoScenario.goal}`
              : "示例对话 · 记忆重建"}
          </div>
          {effectiveHandlingMode === "human" || effectiveHandlingMode === "waiting_human" ? (
            <div className="chat-mode-note">人工接待中，请稍等。</div>
          ) : null}
          {effectiveHandlingMode === "closed" ? (
            <div className="chat-mode-note closed">
              本次对话已结束，发送文字消息可继续咨询并重新开启会话；开启后才能发送图片。
            </div>
          ) : null}
          {renderedMessages.length === 0 && !demoMode ? (
            <div className="chat-intro">
              <p>您好，在的，有什么可以帮到您？</p>
              <p>您把要办的事跟我说说，我这边帮您看。</p>
            </div>
          ) : null}
          {demoMode && renderedMessages.length === 0 ? (
            <div className="chat-intro">
              <p>演示已就绪，第一句台词已填入输入框，点「发送」开始。</p>
              <p className="muted small">场景：{demoScenario?.goal}</p>
            </div>
          ) : null}
          {renderedMessages.map((message, index) => (
            <ChatMessage
              key={message.id != null ? `id-${message.id}` : `idx-${index}`}
              role={message.role}
              content={message.content}
              imageUrl={message.imageUrl}
            />
          ))}
          {busy || demoBusy ? <ChatMessage role="bot" content="正在输入…" pending /> : null}
          {connectionLost ? <div className="chat-reconnect">网络不稳定，正在重连…</div> : null}
          {error ? <div className="inline-error">{error}</div> : null}
          {demoStopped ? (
            <div className="inline-error">
              断言未通过：
              {demoFailed
                .map((check) => (check.detail ? `${check.name}（${check.detail}）` : check.name))
                .join("；") || "请查看演示状态"}
              。已停在当前步，可点「重置」重新运行。
            </div>
          ) : null}
          {demoDone && !demoStopped ? (
            <div className="demo-success">全部步骤通过，演示完成。</div>
          ) : null}
          <div ref={bottomRef} />
        </div>

        {demoMode && demoPanelOpen && demoResult && !debugMode ? (
          <aside className="customer-demo-panel">
            <h3>演示状态</h3>
            <section>
              <h4>任务</h4>
              <p>
                阶段：{String(demoResult.task?.stage || "无")} · 状态：
                {String(demoResult.task?.status || "无")} · SOP：
                {String(demoResult.task?.sop || "无")}
              </p>
              <p>
                待答：
                {String((demoResult.workbench?.pending_question || {}).type || "无")}
                {String((demoResult.workbench?.pending_question || {}).slot || "")}
              </p>
            </section>
            <section>
              <h4>事实本</h4>
              {demoResult.facts.length === 0 ? (
                <p className="demo-muted">暂无事实</p>
              ) : (
                <ul className="demo-facts">
                  {demoResult.facts.map((fact) => (
                    <li key={fact.key}>
                      <code>{fact.key}</code>
                      <span>
                        {typeof fact.value === "object" && fact.value !== null
                          ? JSON.stringify(fact.value)
                          : String(fact.value)}
                      </span>
                      <small>{fact.source_type}</small>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section>
              <h4>工作台审计</h4>
              <ol className="demo-events">
                {demoResult.events.slice(-12).map((event) => (
                  <li key={event.id}>
                    <span className="demo-event-type">{event.type}</span>
                    <span>{event.summary || event.after}</span>
                  </li>
                ))}
              </ol>
            </section>
            <section>
              <h4>本步断言</h4>
              <ul className="demo-checks">
                {demoChecks.map((check, index) => (
                  <li key={`${check.name}-${index}`} className={check.ok ? "ok" : "fail"}>
                    <span className="demo-check-mark">{check.ok ? "通过" : "未通过"}</span>
                    <span className="demo-check-name">{check.name}</span>
                    <span className="demo-check-detail">{check.detail}</span>
                  </li>
                ))}
              </ul>
            </section>
          </aside>
        ) : null}

        <footer className="customer-footer">
          {demoMode ? (
            <div className="customer-demo-strip">
              <div className="customer-demo-info">
                <strong>{demoScenario?.title}</strong>
                <span>
                  第{" "}
                  {demoDone
                    ? demoScenario?.turns.length ?? 0
                    : Math.min(demoIndex + 1, demoScenario?.turns.length ?? 0)}
                  /{demoScenario?.turns.length ?? 0} 步
                </span>
                {demoChecks.length ? (
                  <span className={demoChecksOk ? "demo-pass" : "demo-fail"}>
                    {demoChecksOk
                      ? "断言通过"
                      : `未通过：${demoFailed.map((check) => check.name).join("、")}`}
                  </span>
                ) : null}
              </div>
              <div className="customer-demo-actions">
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => void resetDemo()}
                  disabled={demoBusy}
                >
                  重置
                </button>
                {debugMode ? (
                  <button
                    type="button"
                    className="ghost-button"
                    onClick={() => setDebugOpen((open) => !open)}
                  >
                    {debugOpen ? "收起调试" : "调试面板"}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="ghost-button"
                    onClick={() => setDemoPanelOpen((open) => !open)}
                  >
                    {demoPanelOpen ? "收起状态" : "查看状态"}
                  </button>
                )}
              </div>
            </div>
          ) : null}
          <ChatInput
            onSend={demoMode ? runDemoStep : send}
            onPickImage={demoMode ? undefined : pickImage}
            disabled={demoMode ? demoBusy || demoDone || demoStopped : busy}
            imageDisabled={handlingMode === "closed"}
            text={demoMode ? demoText : undefined}
            onTextChange={demoMode ? setDemoText : undefined}
            readOnly={demoMode}
          />
          <p className="muted small">订单信息以工作人员核对结果为准，请不要发送与订单无关的个人信息。</p>
        </footer>

        {demoPickerOpen ? (
          <>
            <div className="demo-picker-overlay" onClick={() => setDemoPickerOpen(false)} />
            <aside className="demo-picker" role="dialog" aria-modal="true" aria-label="选择演示场景">
              <header>
                <h3>订单查询演示</h3>
                <button type="button" className="ghost-button" onClick={() => setDemoPickerOpen(false)}>
                  关闭
                </button>
              </header>
              {demoGroups.length === 0 ? (
                <p className="demo-muted demo-picker-empty">加载场景中…</p>
              ) : (
                demoGroups.map((group) => (
                  <section key={group.category}>
                    <h4>{group.label}</h4>
                    <div className="demo-picker-list">
                      {group.items.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          className="demo-picker-item"
                          onClick={() => void startDemo(item)}
                        >
                          <strong>{item.title}</strong>
                          <span>{item.goal}</span>
                          <small>{item.turns.length} 步</small>
                        </button>
                      ))}
                    </div>
                  </section>
                ))
              )}
            </aside>
          </>
        ) : null}
      </div>

      {debugMode ? (
        <>
          {debugOpen ? (
            <div className="debug-scrim" onClick={() => setDebugOpen(false)} />
          ) : null}
          <DebugPanel
            open={debugOpen}
            onClose={() => setDebugOpen(false)}
            sessionId={demoMode ? demoSessionId : sessionId}
            refreshToken={debugTick}
            demoChecks={demoMode ? demoChecks : []}
            demoTurn={demoMode ? currentDemoTurn : null}
            demoStep={demoMode && demoResult ? demoResult.index + 1 : null}
            demoMessage={demoResult?.message ?? ""}
            demoReply={demoResult?.reply ?? ""}
          />
          {!debugOpen ? (
            <button type="button" className="debug-fab" onClick={() => setDebugOpen(true)}>
              调试
            </button>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
