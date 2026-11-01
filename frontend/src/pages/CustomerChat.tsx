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

const DEMO_CATEGORY_ORDER = [
  "order_query",
  "refund_apply",
  "change_booking",
  "presale_recommend",
];
const EVIDENCE_ACCEPT = "image/jpeg,image/png,image/webp,image/gif,application/pdf";

type EvidenceState = "uploaded" | "extracted" | "provided" | "failed";

interface EvidenceNote {
  fileName: string;
  state: EvidenceState;
  text?: string;
  hint?: string;
}

const EVIDENCE_STATE_LABEL: Record<EvidenceState, string> = {
  uploaded: "已上传",
  extracted: "待确认",
  provided: "已确认",
  failed: "需重传",
};

const EVIDENCE_STATE_COLOR: Record<EvidenceState, string> = {
  uploaded: "#9a5b00",
  extracted: "#175cd3",
  provided: "#157347",
  failed: "#b42318",
};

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
  const [demoText, setDemoText] = useState("");
  const [evidenceNote, setEvidenceNote] = useState<EvidenceNote | null>(null);

  // 过程面板：普通对话与演示都常驻显示；桌面默认展开，窄屏默认收起为抽屉。
  const [processOpen, setProcessOpen] = useState(
    () => window.matchMedia("(min-width: 1100px)").matches,
  );
  const [processTick, setProcessTick] = useState(0);

  const bottomRef = useRef<HTMLDivElement>(null);
  const lastIdRef = useRef(0);
  const tempIdRef = useRef(-1);
  const pollFailsRef = useRef(0);
  const previewsRef = useRef(new Map<string, string>());

  const demoMode = demoSessionId !== null;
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
        setProcessTick((tick) => tick + 1);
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
    if (demoMode) setProcessOpen(true);
  }, [demoMode]);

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
    setProcessTick((tick) => tick + 1);
  };

  const send = async (text: string) => {
    const tempId = nextTempId();
    push({ id: tempId, role: "user", content: text });
    if (evidenceNote?.state === "extracted" && /确认|正确|没问题|对的|是的|好的/.test(text)) {
      setEvidenceNote((current) =>
        current ? { ...current, state: "provided", hint: "已确认材料文字，等待建单。" } : current,
      );
    }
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
    setEvidenceNote(null);
    try {
      const run = await api.resetDemoScenario(scenario.id);
      const state = await api.demoState(scenario.id, run.session_id);
      setDemoScenario(scenario);
      setDemoSessionId(run.session_id);
      setDemoIndex(0);
      setDemoResult(emptyDemoResult(state));
      setDemoText(scenario.turns[0]?.message ?? "");
      setProcessTick((tick) => tick + 1);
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
      setProcessTick((tick) => tick + 1);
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
    setDemoPickerOpen(false);
    setDemoText("");
    setEvidenceNote(null);
    setError("");
  };

  const pickEvidence = async (file: File) => {
    if (!sessionId) {
      setError("请先发一条文字消息开始会话，再上传材料。");
      return;
    }
    if (handlingMode === "closed") {
      setError("本次对话已结束，请先发送文字消息重新开启会话，再上传材料。");
      return;
    }
    const isImage = file.type.startsWith("image/");
    const content = isImage ? `[图片：${file.name}]` : `[文件：${file.name}]`;
    const previewUrl = isImage ? URL.createObjectURL(file) : undefined;
    if (previewUrl) previewsRef.current.set(content, previewUrl);
    const tempId = nextTempId();
    push({ id: tempId, role: "user", content, imageUrl: previewUrl });
    setEvidenceNote({ fileName: file.name, state: "uploaded", hint: "正在上传并识别材料…" });
    setBusy(true);
    setError("");
    let result: Awaited<ReturnType<typeof api.uploadEvidence>>;
    try {
      result = await api.uploadEvidence(sessionId, file);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "材料上传失败，请稍后再试";
      setError(message);
      if (previewUrl) {
        previewsRef.current.delete(content);
        URL.revokeObjectURL(previewUrl);
      }
      setMessages((prev) => prev.filter((item) => item.id !== tempId));
      setEvidenceNote({ fileName: file.name, state: "failed", hint: message });
      push({ role: "bot", content: `材料没有上传成功：${message}。您可以再上传一次。` });
      setBusy(false);
      return;
    }
    const failed = Boolean(result.retry_required) || result.ok === false;
    const extracted = (result.evidence_text || "").trim();
    const fileName = result.file_name || file.name;
    if (failed) {
      setEvidenceNote({
        fileName,
        state: "failed",
        hint: result.message || "材料没有识别清楚，请重传更清晰的照片或文件。",
      });
    } else if (result.material_status === "provided" || (result.needs_confirm === false && extracted)) {
      setEvidenceNote({
        fileName,
        state: "provided",
        text: extracted || undefined,
        hint: result.message || "材料已确认。",
      });
    } else if (extracted || result.needs_confirm) {
      setEvidenceNote({
        fileName,
        state: "extracted",
        text: extracted || undefined,
        hint:
          result.message ||
          "已识别材料文字，请确认内容是否正确；如有误请重新上传或直接告诉我更正内容。",
      });
    } else {
      setEvidenceNote({
        fileName,
        state: "uploaded",
        hint: result.message || "材料已上传。",
      });
    }
    const replyText = result.reply || result.message || "";
    if (replyText) {
      push({ role: "bot", content: replyText });
    }
    try {
      const poll = await api.history(sessionId, lastIdRef.current);
      lastIdRef.current = Math.max(lastIdRef.current, maxId(poll.messages));
      setMessages((prev) => mergeServer(prev, poll.messages));
      setHandlingMode(poll.handling_mode);
    } catch {
      setError("材料已上传，消息刷新稍后自动恢复");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={processOpen ? "debug-layout" : "debug-layout debug-collapsed"}>
      <div className="customer-page">
          <header className="customer-head">
            <div>
              <strong>天天周末客服</strong>
              <span className="muted small">
                {demoMode && demoScenario ? demoScenario.title : "在线 · 订单查询 / 退款办理"}
              </span>
            </div>
            <div className="customer-head-actions">
              <span className="debug-mode-pill">对话过程</span>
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
          {evidenceNote ? (
            <div
              className="chat-evidence-note"
              style={{
                alignSelf: "center",
                width: "100%",
                maxWidth: 560,
                background: "#fff",
                border: "1px solid var(--border)",
                borderRadius: 12,
                boxShadow: "var(--shadow)",
                padding: "10px 14px",
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                }}
              >
                <span style={{ fontSize: 13, fontWeight: 600, wordBreak: "break-all" }}>
                  {evidenceNote.fileName}
                </span>
                <span
                  style={{
                    flexShrink: 0,
                    fontSize: 11,
                    fontWeight: 600,
                    padding: "1px 8px",
                    borderRadius: 999,
                    background: "#f4f5f7",
                    color: EVIDENCE_STATE_COLOR[evidenceNote.state],
                  }}
                >
                  {EVIDENCE_STATE_LABEL[evidenceNote.state]}
                </span>
              </div>
              {evidenceNote.text ? (
                <p
                  style={{
                    margin: "8px 0 0",
                    fontSize: 12.5,
                    lineHeight: 1.6,
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-word",
                    color: "var(--text)",
                  }}
                >
                  {evidenceNote.text}
                </p>
              ) : null}
              {evidenceNote.hint ? (
                <p className="muted small" style={{ margin: "6px 0 0" }}>
                  {evidenceNote.hint}
                </p>
              ) : null}
            </div>
          ) : null}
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
                <button
                  type="button"
                  className="ghost-button"
                  onClick={() => setProcessOpen((open) => !open)}
                >
                  {processOpen ? "收起过程" : "过程面板"}
                </button>
              </div>
            </div>
          ) : null}
          <ChatInput
            onSend={demoMode ? runDemoStep : send}
            onPickFile={demoMode ? undefined : pickEvidence}
            accept={EVIDENCE_ACCEPT}
            disabled={demoMode ? demoBusy || demoDone || demoStopped : busy}
            fileDisabled={handlingMode === "closed"}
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
                <h3>选择演示场景</h3>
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

      {processOpen ? (
        <div className="debug-scrim" onClick={() => setProcessOpen(false)} />
      ) : null}
      <DebugPanel
        open={processOpen}
        onClose={() => setProcessOpen(false)}
        sessionId={demoMode ? demoSessionId : sessionId}
        refreshToken={processTick}
        demoChecks={demoMode ? demoChecks : []}
        demoTurn={demoMode ? currentDemoTurn : null}
        demoStep={demoMode && demoResult ? demoResult.index + 1 : null}
        demoMessage={demoResult?.message ?? ""}
        demoReply={demoResult?.reply ?? ""}
      />
      {!processOpen ? (
        <button type="button" className="debug-fab" onClick={() => setProcessOpen(true)}>
          过程
        </button>
      ) : null}
    </div>
  );
}
