import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api";
import type { ModelSettings } from "../types";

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
    </div>
  );
}
