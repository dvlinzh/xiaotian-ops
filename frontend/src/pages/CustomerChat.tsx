import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import ChatInput from "../components/ChatInput";
import ChatMessage from "../components/ChatMessage";

const SESSION_KEY = "ttzm_chat_session";

// 演示脚本：三条消息依次发出，完整触发「查订单 → 报价 → 确认 → 生成工单」。
const DEMO_LINES = [
  "明天去不了了，能退吗",
  "13500008802，订单 8802",
  "确认退款",
];

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

interface LocalMessage {
  role: string;
  content: string;
  created_at: string;
  imageUrl?: string;
}

export default function CustomerChat() {
  const [sessionId, setSessionId] = useState<string | null>(() => sessionStorage.getItem(SESSION_KEY));
  const [messages, setMessages] = useState<LocalMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [demoRunning, setDemoRunning] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const saved = sessionStorage.getItem(SESSION_KEY);
    if (!saved) return;
    api
      .history(saved)
      .then((rows) => setMessages(rows))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const push = (message: Omit<LocalMessage, "created_at"> & { created_at?: string }) => {
    setMessages((prev) => [...prev, { ...message, created_at: message.created_at ?? new Date().toISOString() }]);
  };

  const rememberSession = (id: string) => {
    sessionStorage.setItem(SESSION_KEY, id);
    setSessionId(id);
  };

  const send = async (text: string) => {
    push({ role: "user", content: text });
    setBusy(true);
    setError("");
    try {
      const result = await api.chat(sessionId, text);
      rememberSession(result.session_id);
      push({ role: "bot", content: result.reply });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "网络异常，请稍后再试");
      push({ role: "bot", content: "抱歉，系统暂时有点问题，麻烦稍后再试一次。" });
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
    let sid: string | null = null;
    try {
      for (const line of DEMO_LINES) {
        push({ role: "user", content: line });
        setBusy(true);
        const result = await api.chat(sid, line);
        sid = result.session_id;
        rememberSession(sid);
        push({ role: "bot", content: result.reply });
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
    const previewUrl = URL.createObjectURL(file);
    push({ role: "user", content: `[图片：${file.name}]`, imageUrl: previewUrl });
    setBusy(true);
    setError("");
    try {
      const result = await api.uploadEvidence(sessionId, file);
      push({ role: "bot", content: result.reply });
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "图片发送失败，请稍后再试";
      setError(message);
      push({ role: "bot", content: `图片没有发成功：${message}。您可以再发一次，或者直接告诉我情况。` });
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
        {messages.length === 0 ? (
          <div className="chat-intro">
            <p>您好，我是天天周末的客服助手。</p>
            <p>请问有什么可以帮您？如果需要退款，直接把手机号和订单号发我就好。</p>
          </div>
        ) : null}
        {messages.map((message, index) => (
          <ChatMessage key={index} role={message.role} content={message.content} imageUrl={message.imageUrl} />
        ))}
        {busy ? <ChatMessage role="bot" content="正在查询…" pending /> : null}
        {error ? <div className="inline-error">{error}</div> : null}
        <div ref={bottomRef} />
      </div>
      <footer className="customer-footer">
        <ChatInput onSend={send} onPickImage={pickImage} disabled={busy || demoRunning} />
        <p className="muted small">退款以工作人员核对结果为准，请不要发送与退款无关的个人信息。</p>
      </footer>
    </div>
  );
}
