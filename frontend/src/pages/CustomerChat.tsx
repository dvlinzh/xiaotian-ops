import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import ChatInput from "../components/ChatInput";
import ChatMessage from "../components/ChatMessage";
import type { Message } from "../types";

const SESSION_KEY = "ttzm_chat_session";
const POLL_MS = 2000;

// 演示脚本：三条消息依次发出，完整触发「查订单 → 报价 → 确认 → 生成工单」。
const DEMO_LINES = [
  "明天去不了了，能退吗",
  "13500008802，订单 8802",
  "确认退款",
];

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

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

export default function CustomerChat() {
  const [sessionId, setSessionId] = useState<string | null>(() => sessionStorage.getItem(SESSION_KEY));
  const [messages, setMessages] = useState<LocalMessage[]>([]);
  const [handlingMode, setHandlingMode] = useState("ai");
  const [busy, setBusy] = useState(false);
  const [demoRunning, setDemoRunning] = useState(false);
  const [error, setError] = useState("");
  const [connectionLost, setConnectionLost] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const lastIdRef = useRef(0);
  const tempIdRef = useRef(-1);
  const pollFailsRef = useRef(0);
  const previewsRef = useRef(new Map<string, string>());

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
    if (!sessionId) return;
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
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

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

  const runDemo = async () => {
    if (busy || demoRunning) return;
    setDemoRunning(true);
    setError("");
    sessionStorage.removeItem(SESSION_KEY);
    setSessionId(null);
    setMessages([]);
    lastIdRef.current = 0;
    setHandlingMode("ai");
    setConnectionLost(false);
    let sid: string | null = null;
    try {
      for (const line of DEMO_LINES) {
        const tempId = nextTempId();
        push({ id: tempId, role: "user", content: line });
        setBusy(true);
        const result = await api.chat(sid, line);
        sid = result.session_id;
        rememberSession(sid);
        applyChatResult(result, tempId);
        setBusy(false);
        await wait(1100);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "演示暂时不可用，请稍后再试");
      push({ role: "bot", content: "抱歉，演示暂时中断了，请稍后再试一次。" });
    } finally {
      setBusy(false);
      setDemoRunning(false);
    }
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
    <div className="customer-page">
      <header className="customer-head">
        <div>
          <strong>天天周末客服</strong>
          <span className="muted small">在线 · 退款咨询</span>
        </div>
        <button
          type="button"
          className="ghost-button demo-button"
          onClick={() => void runDemo()}
          disabled={busy || demoRunning}
        >
          {demoRunning ? "演示中…" : "演示"}
        </button>
      </header>
      <div className="customer-stream">
        <div className="chat-day">示例对话 · 记忆重建</div>
        {handlingMode === "human" || handlingMode === "waiting_human" ? (
          <div className="chat-mode-note">人工接待中，请稍等。</div>
        ) : null}
        {handlingMode === "closed" ? (
          <div className="chat-mode-note closed">
            本次对话已结束，发送文字消息可继续咨询并重新开启会话；开启后才能发送图片。
          </div>
        ) : null}
        {messages.length === 0 ? (
          <div className="chat-intro">
            <p>您好，我是天天周末的客服助手。</p>
            <p>请问有什么可以帮您？如果需要退款，直接把手机号和订单号发我就好。</p>
          </div>
        ) : null}
        {messages.map((message, index) => (
          <ChatMessage
            key={message.id != null ? `id-${message.id}` : `idx-${index}`}
            role={message.role}
            content={message.content}
            imageUrl={message.imageUrl}
          />
        ))}
        {busy ? <ChatMessage role="bot" content="正在查询…" pending /> : null}
        {connectionLost ? <div className="chat-reconnect">网络不稳定，正在重连…</div> : null}
        {error ? <div className="inline-error">{error}</div> : null}
        <div ref={bottomRef} />
      </div>
      <footer className="customer-footer">
        <ChatInput
          onSend={send}
          onPickImage={pickImage}
          disabled={busy || demoRunning}
          imageDisabled={handlingMode === "closed"}
        />
        <p className="muted small">退款以工作人员核对结果为准，请不要发送与退款无关的个人信息。</p>
      </footer>
    </div>
  );
}
