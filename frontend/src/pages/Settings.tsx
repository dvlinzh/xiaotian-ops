import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api";
import type { BehaviorSettings, ModelSettings } from "../types";

const PROVIDERS = [
  { value: "deepseek", label: "DeepSeek（OpenAI 兼容）" },
  { value: "openai-compatible", label: "其他 OpenAI 兼容端点" },
];

export default function Settings() {
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [provider, setProvider] = useState("deepseek");
  const [baseUrl, setBaseUrl] = useState("https://api.deepseek.com");
  const [model, setModel] = useState("deepseek-chat");
  const [temperature, setTemperature] = useState(0.2);
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [behavior, setBehavior] = useState<BehaviorSettings | null>(null);
  const [maxTasks, setMaxTasks] = useState(2);
  const [maxChars, setMaxChars] = useState(300);
  const [behaviorBusy, setBehaviorBusy] = useState(false);
  const [behaviorError, setBehaviorError] = useState("");
  const [behaviorNotice, setBehaviorNotice] = useState("");

  useEffect(() => {
    api
      .getModelSettings()
      .then((value) => {
        setSettings(value);
        setProvider(value.provider);
        setBaseUrl(value.base_url);
        setModel(value.model);
        setTemperature(value.temperature);
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "设置加载失败"));
    api
      .getBehaviorSettings()
      .then((value) => {
        setBehavior(value);
        setMaxTasks(value.max_tasks_per_turn);
        setMaxChars(value.max_reply_chars);
      })
      .catch((err) => setBehaviorError(err instanceof ApiError ? err.message : "行为参数加载失败"));
  }, []);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await api.saveModelSettings({
        provider,
        base_url: baseUrl.trim(),
        model: model.trim(),
        temperature,
        api_key: apiKey.trim() ? apiKey.trim() : null,
      });
      setSettings(updated);
      setApiKey("");
      setNotice("已保存。下一次对话会使用新配置。");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setBusy(true);
    setError("");
    setTestResult(null);
    try {
      const result = await api.testModel();
      setTestResult(result);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "连接测试失败");
    } finally {
      setBusy(false);
    }
  };

  const saveBehavior = async (event: FormEvent) => {
    event.preventDefault();
    setBehaviorBusy(true);
    setBehaviorError("");
    setBehaviorNotice("");
    try {
      const updated = await api.saveBehaviorSettings({
        max_tasks_per_turn: maxTasks,
        max_reply_chars: maxChars,
      });
      setBehavior(updated);
      setBehaviorNotice("已保存。下一轮对话起生效。");
    } catch (err) {
      setBehaviorError(err instanceof ApiError ? err.message : "行为参数保存失败");
    } finally {
      setBehaviorBusy(false);
    }
  };

  return (
    <div className="settings-page">
      <header className="page-head">
        <div>
          <h1>模型设置</h1>
          <p className="muted small">仅主管可见 · API Key 加密存储，接口只返回末四位</p>
        </div>
      </header>

      {settings && !settings.api_key_set ? (
        <div className="callout warn">请先在设置中配置模型。未配置时退款确定性流程仍可运行，开放对话会回落到固定话术。</div>
      ) : null}
      {error ? <div className="callout danger">{error}</div> : null}
      {notice ? <div className="callout success">{notice}</div> : null}

      <form className="panel form-stack settings-form" onSubmit={save}>
        <label>
          提供方
          <select value={provider} onChange={(event) => setProvider(event.target.value)}>
            {PROVIDERS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Base URL
          <input value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} required />
        </label>
        <label>
          模型名
          <input value={model} onChange={(event) => setModel(event.target.value)} required />
        </label>
        <label>
          Temperature
          <input
            type="number"
            min={0}
            max={2}
            step={0.1}
            value={temperature}
            onChange={(event) => setTemperature(Number(event.target.value))}
          />
        </label>
        <label>
          API Key
          <input
            type="password"
            value={apiKey}
            placeholder={
              settings?.api_key_set ? `已保存（末四位 ${settings.api_key_last4}），留空表示不修改` : "尚未配置"
            }
            onChange={(event) => setApiKey(event.target.value)}
          />
        </label>
        <div className="muted small">
          当前生效来源：{settings?.source === "settings" ? "设置页" : settings?.source === "env" ? "环境变量" : "未配置"}
        </div>
        <div className="action-row">
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? "处理中…" : "保存配置"}
          </button>
          <button type="button" className="ghost-button" onClick={test} disabled={busy}>
            测试连接
          </button>
        </div>
        {testResult ? (
          <div className={`callout ${testResult.ok ? "success" : "danger"}`}>{testResult.message}</div>
        ) : null}
      </form>

      <form className="panel form-stack settings-form" onSubmit={saveBehavior}>
        <h2>对话行为</h2>
        <div className="muted small">
          仅主管可改。追问上限、任务优先级与场景规则留在代码与场景卡中，不在这里配置。
        </div>
        {behavior ? (
          <div className="muted small">
            当前生效：每轮最多 {behavior.max_tasks_per_turn} 个任务，单条回复 {behavior.max_reply_chars} 字。
          </div>
        ) : null}
        {behaviorError ? <div className="callout danger">{behaviorError}</div> : null}
        {behaviorNotice ? <div className="callout success">{behaviorNotice}</div> : null}
        <label>
          每轮最多处理任务数（1–3）
          <input
            type="number"
            min={1}
            max={3}
            step={1}
            value={maxTasks}
            onChange={(event) => setMaxTasks(Number(event.target.value))}
          />
        </label>
        <label>
          单条回复字数上限（40–1000）
          <input
            type="number"
            min={40}
            max={1000}
            step={10}
            value={maxChars}
            onChange={(event) => setMaxChars(Number(event.target.value))}
          />
        </label>
        <div className="action-row">
          <button type="submit" className="primary-button" disabled={behaviorBusy}>
            {behaviorBusy ? "处理中…" : "保存行为参数"}
          </button>
        </div>
      </form>
    </div>
  );
}
