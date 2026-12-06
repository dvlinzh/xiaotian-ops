// 运营工作空间 · 模型配置：参照 DSH，按「模型提供商 → 模型目录」维护。
// 一个提供商一套连接信息（地址 / 密钥 / 协议），下面挂多个模型；
// 节点只能从模型目录里选，选中后把参数复制成节点快照。
import { useCallback, useEffect, useState } from "react";

import { api, loadUser } from "../../api";
import { SkeletonList } from "../../components/ui/Skeleton";
import type {
  ModelEntryIn,
  ModelProvider,
  ModelProviderIn,
  ModelProtocol,
  ReasoningEffort,
} from "../../types";
import { LLM_NODES } from "../data/configmodel";
import { canEditPath } from "../page-roles";
import "./models.css";

const PROTOCOLS: { value: ModelProtocol; label: string }[] = [
  { value: "openai-chat", label: "OpenAI Chat Completions" },
  { value: "openai-responses", label: "OpenAI Responses" },
];

const RETRY_POLICIES = [
  { value: "default", label: "默认（仅临时错误）" },
  { value: "none", label: "不重试" },
  { value: "always", label: "总是重试" },
];

const REASONING_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: "off", label: "关闭" },
  { value: "low", label: "低" },
  { value: "medium", label: "中" },
  { value: "high", label: "高" },
];

const PRESET_FALLBACK = [
  {
    key: "deepseek-official",
    name: "DeepSeek",
    protocol: "openai-chat" as ModelProtocol,
    vendor: "deepseek",
    base_url: "https://api.deepseek.com/v1",
  },
  {
    key: "openai",
    name: "OpenAI",
    protocol: "openai-chat" as ModelProtocol,
    vendor: "openai",
    base_url: "https://api.openai.com/v1",
  },
  {
    key: "qwen",
    name: "阿里云百炼",
    protocol: "openai-chat" as ModelProtocol,
    vendor: "qwen",
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
  },
  {
    key: "kimi",
    name: "Kimi",
    protocol: "openai-chat" as ModelProtocol,
    vendor: "openai-compatible",
    base_url: "https://api.moonshot.cn/v1",
  },
];

type ModelDraft = {
  uid: string;
  id?: number;
  model: string;
  name: string;
  context_window: string;
  max_output_tokens: string;
  top_k: string;
  input_text: boolean;
  input_image: boolean;
  reasoning_effort: ReasoningEffort;
  enabled: boolean;
  used_by_nodes: string[];
  expanded: boolean;
};

type ProviderDraft = {
  key: string;
  name: string;
  protocol: ModelProtocol;
  vendor: string;
  base_url: string;
  retry_policy: string;
  is_custom: boolean;
  enabled: boolean;
  apiKey: string;
  clearKey: boolean;
  models: ModelDraft[];
};

type AddTab = "preset" | "custom";

const uid = () => Math.random().toString(36).slice(2, 9);

const errText = (err: unknown, fallback: string) =>
  err instanceof Error ? err.message : fallback;

const nodeName = (key: string) =>
  LLM_NODES.find((node) => node.key === key)?.name ?? key;

const emptyModel = (): ModelDraft => ({
  uid: uid(),
  model: "",
  name: "",
  context_window: "",
  max_output_tokens: "",
  top_k: "",
  input_text: true,
  input_image: false,
  reasoning_effort: "off",
  enabled: true,
  used_by_nodes: [],
  expanded: true,
});

const toModelDraft = (entry: ModelProvider["models"][number]): ModelDraft => ({
  uid: uid(),
  id: entry.id,
  model: entry.model,
  name: entry.name,
  context_window: entry.context_window,
  max_output_tokens: entry.max_output_tokens,
  top_k: entry.top_k == null ? "" : String(entry.top_k),
  input_text: entry.input_text,
  input_image: entry.input_image,
  reasoning_effort: entry.reasoning_effort,
  enabled: entry.enabled,
  used_by_nodes: entry.used_by_nodes,
  expanded: false,
});

const toProviderDraft = (provider: ModelProvider): ProviderDraft => ({
  key: provider.key,
  name: provider.name,
  protocol: provider.protocol,
  vendor: provider.vendor,
  base_url: provider.base_url,
  retry_policy: provider.retry_policy,
  is_custom: provider.is_custom,
  enabled: provider.enabled,
  apiKey: "",
  clearKey: false,
  models: provider.models.map(toModelDraft),
});

/** 展开状态不算改动 */
const draftSignature = (draft: ProviderDraft) =>
  JSON.stringify({
    ...draft,
    models: draft.models.map(({ expanded, ...rest }) => rest),
  });

const validateDraft = (draft: ProviderDraft): string => {
  if (!/^[a-z][a-z0-9-]{1,59}$/.test(draft.key.trim())) {
    return "Provider ID 要小写字母开头，只能包含小写字母、数字和连字符";
  }
  if (!draft.name.trim()) return "显示名称不能为空";
  if (
    draft.base_url.trim() &&
    !/^https?:\/\//.test(draft.base_url.trim())
  ) {
    return "API 地址需要以 http:// 或 https:// 开头";
  }
  const seen = new Set<string>();
  for (let index = 0; index < draft.models.length; index += 1) {
    const entry = draft.models[index];
    const model = entry.model.trim();
    if (!model) return `模型 ${index + 1}: 模型 ID 不能为空`;
    if (seen.has(model)) return `模型 ${index + 1}: 模型 ID 重复`;
    seen.add(model);
  }
  return "";
};

function modelsPayload(draft: ProviderDraft): ModelEntryIn[] {
  return draft.models.map((entry) => ({
    id: entry.id,
    model: entry.model.trim(),
    name: entry.name.trim(),
    context_window: entry.context_window.trim(),
    max_output_tokens: entry.max_output_tokens.trim(),
    top_k: entry.top_k.trim() ? Number(entry.top_k) : null,
    input_text: entry.input_text,
    input_image: entry.input_image,
    reasoning_effort: entry.reasoning_effort,
    enabled: entry.enabled,
  }));
}

function providerPayload(draft: ProviderDraft): ModelProviderIn {
  const payload: ModelProviderIn = {
    key: draft.key.trim(),
    name: draft.name.trim(),
    protocol: draft.protocol,
    vendor: draft.vendor,
    base_url: draft.base_url.trim(),
    retry_policy: draft.retry_policy,
    is_custom: draft.is_custom,
    enabled: draft.enabled,
    models: modelsPayload(draft),
  };
  if (draft.apiKey.trim()) payload.api_key = draft.apiKey.trim();
  else if (draft.clearKey) payload.api_key = "";
  return payload;
}

export default function ConfigModels() {
  const canWrite = canEditPath(loadUser(), "/admin/config/models");
  const [providers, setProviders] = useState<ModelProvider[]>([]);
  const [presets, setPresets] = useState(PRESET_FALLBACK);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draft, setDraft] = useState<ProviderDraft | null>(null);
  const [baseline, setBaseline] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [addTab, setAddTab] = useState<AddTab>("preset");
  const [addPreset, setAddPreset] = useState(PRESET_FALLBACK[0].key);
  const [addApiKey, setAddApiKey] = useState("");
  const [addKey, setAddKey] = useState("");
  const [addName, setAddName] = useState("");
  const [addBaseUrl, setAddBaseUrl] = useState("");
  const [addProtocol, setAddProtocol] = useState<ModelProtocol>("openai-chat");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState("");

  const dirty = Boolean(draft && baseline && draftSignature(draft) !== baseline);

  const load = useCallback(async () => {
    try {
      const list = await api.getModelProviders();
      setProviders(list);
      setError("");
      return list;
    } catch (err) {
      setError(errText(err, "读取模型提供商失败"));
      return [];
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    void api
      .getModelProviderPresets()
      .then((items) => {
        if (items.length > 0) {
          setPresets(items);
          setAddPreset(items[0].key);
        }
      })
      .catch(() => undefined);
  }, [load]);

  const startEdit = (provider: ModelProvider) => {
    if (draft && dirty && !window.confirm("当前修改未保存，切换会丢失，继续？")) {
      return;
    }
    const next = toProviderDraft(provider);
    setEditingId(provider.id);
    setDraft(next);
    setBaseline(draftSignature(next));
    setError("");
    setNotice("");
    setTestResult(null);
  };

  const stopEdit = () => {
    if (dirty && !window.confirm("当前修改未保存，取消会丢失，继续？")) return;
    setEditingId(null);
    setDraft(null);
    setBaseline("");
    setError("");
    setNotice("");
    setTestResult(null);
  };

  const openAdd = () => {
    if (draft && dirty && !window.confirm("当前修改未保存，继续？")) return;
    setAddOpen(true);
    setAddTab("preset");
    setAddError("");
    setAddApiKey("");
    setAddKey("");
    setAddName("");
    setAddBaseUrl("");
    setAddProtocol("openai-chat");
  };

  const setField = <K extends keyof ProviderDraft>(
    key: K,
    value: ProviderDraft[K],
  ) => {
    if (!draft) return;
    setDraft({ ...draft, [key]: value });
    setNotice("");
  };

  const patchModel = (index: number, patch: Partial<ModelDraft>) => {
    if (!draft) return;
    const models = draft.models.map((item, itemIndex) =>
      itemIndex === index ? { ...item, ...patch } : item,
    );
    setDraft({ ...draft, models });
    setNotice("");
  };

  const addModel = () => {
    if (!draft) return;
    const next = emptyModel();
    setDraft({ ...draft, models: [...draft.models, next] });
    setNotice("");
  };

  const removeModel = (index: number) => {
    if (!draft) return;
    const target = draft.models[index];
    if (target.used_by_nodes.length > 0) {
      setError(
        `这条模型正被 ${target.used_by_nodes.map(nodeName).join("、")} 使用，先换掉才能删除`,
      );
      return;
    }
    if (!window.confirm(`删除模型「${target.name || target.model || "未命名"}」？`)) {
      return;
    }
    setDraft({
      ...draft,
      models: draft.models.filter((_, itemIndex) => itemIndex !== index),
    });
    setNotice("");
  };

  const save = async () => {
    if (!draft || editingId === null) return;
    const message = validateDraft(draft);
    if (message) {
      setError(message);
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    setTestResult(null);
    try {
      const saved = await api.updateModelProvider(editingId, providerPayload(draft));
      await load();
      const next = toProviderDraft(saved);
      setDraft(next);
      setBaseline(draftSignature(next));
      setNotice("已保存");
    } catch (err) {
      setError(errText(err, "保存失败"));
    } finally {
      setSaving(false);
    }
  };

  const removeProvider = async (provider: ModelProvider) => {
    if (
      !window.confirm(
        `删除提供商「${provider.name}」？它下面的 ${provider.models.length} 个模型会一起删除。`,
      )
    ) {
      return;
    }
    setError("");
    setNotice("");
    try {
      await api.deleteModelProvider(provider.id);
      if (editingId === provider.id) {
        setEditingId(null);
        setDraft(null);
        setBaseline("");
      }
      await load();
      setNotice("已删除");
    } catch (err) {
      setError(errText(err, "删除失败"));
    }
  };

  const test = async () => {
    if (editingId === null || dirty) {
      setError(dirty ? "先保存再测试" : "先保存提供商");
      return;
    }
    setTesting(true);
    setError("");
    setTestResult(null);
    try {
      const first = draft?.models.find((item) => item.id)?.id ?? null;
      setTestResult(await api.testModelProvider(editingId, first));
    } catch (err) {
      setTestResult({ ok: false, message: errText(err, "连接测试失败") });
    } finally {
      setTesting(false);
    }
  };

  const createProvider = async () => {
    setAdding(true);
    setAddError("");
    try {
      let payload: ModelProviderIn;
      if (addTab === "preset") {
        const preset = presets.find((item) => item.key === addPreset) ?? presets[0];
        payload = {
          key: preset.key,
          name: preset.name,
          protocol: preset.protocol,
          vendor: preset.vendor,
          base_url: preset.base_url,
          retry_policy: "default",
          is_custom: false,
          api_key: addApiKey.trim() || "",
          models: [],
        };
      } else {
        if (!/^[a-z][a-z0-9-]{1,59}$/.test(addKey.trim())) {
          setAddError("Provider ID 要小写字母开头，只能包含小写字母、数字和连字符");
          return;
        }
        if (!addName.trim()) {
          setAddError("显示名称不能为空");
          return;
        }
        if (addBaseUrl.trim() && !/^https?:\/\//.test(addBaseUrl.trim())) {
          setAddError("API 地址需要以 http:// 或 https:// 开头");
          return;
        }
        payload = {
          key: addKey.trim(),
          name: addName.trim(),
          protocol: addProtocol,
          vendor: "openai-compatible",
          base_url: addBaseUrl.trim(),
          retry_policy: "default",
          is_custom: true,
          api_key: addApiKey.trim() || "",
          models: [],
        };
      }
      const created = await api.createModelProvider(payload);
      await load();
      setAddOpen(false);
      const next = toProviderDraft(created);
      setEditingId(created.id);
      setDraft(next);
      setBaseline(draftSignature(next));
      setNotice("提供商已添加，接着补模型目录");
    } catch (err) {
      setAddError(errText(err, "创建失败"));
    } finally {
      setAdding(false);
    }
  };

  const preset = presets.find((item) => item.key === addPreset) ?? presets[0];

  return (
    <div className="adm-page cfg-page mp-page">
      <header className="adm-page-head adm-page-head--rule mp-head">
        <h1 className="adm-page-title">模型配置</h1>
        <div className="mp-head__actions">
          {!canWrite ? <span className="cfg-node-vars">只读</span> : null}
        </div>
      </header>

      {error ? <p className="cfg-error mp-page-error">{error}</p> : null}
      {notice ? <p className="cfg-inline-note mp-page-note">{notice}</p> : null}

      <div className="mp-list">
        {loading ? (
          <SkeletonList rows={2} height={180} label="正在读取模型提供商" />
        ) : providers.length === 0 ? (
          <div className="mp-empty">
            <p>{canWrite ? "还没有模型提供商，点下方添加。" : "还没有模型提供商。"}</p>
          </div>
        ) : (
          providers.map((provider) =>
            provider.id === editingId && draft ? (
              <section key={provider.id} className="mp-provider is-editing">
                <div className="mp-provider__head">
                  <div className="mp-provider__title">
                    <b>{draft.name || "未命名提供商"}</b>
                    <code>{draft.key}</code>
                    <i className={`mp-dot${draft.enabled ? "" : " is-off"}`} />
                  </div>
                  <div className="mp-provider__meta">
                    {draft ? draft.models.length : provider.models.length} 个模型
                    {provider.used_by_nodes.length
                      ? ` · ${provider.used_by_nodes.length} 个节点在用`
                      : ""}
                  </div>
                </div>

                <div className="mp-editor">
                  <label className="mp-field">
                    <span>API 密钥</span>
                    <div className="mp-key-row">
                      <input
                        className="adm-input"
                        type="password"
                        value={draft.apiKey}
                        placeholder={
                          draft.clearKey
                            ? "保存后跟随全局"
                            : provider.api_key_source === "provider"
                              ? `使用已保存的 API key（末四位 ${provider.api_key_last4}）`
                              : provider.api_key_source === "global"
                                ? `跟随全局（末四位 ${provider.api_key_last4}）`
                                : "输入 API 密钥"
                        }
                        disabled={!canWrite}
                        onChange={(event) => {
                          setDraft({
                            ...draft,
                            apiKey: event.target.value,
                            clearKey: false,
                          });
                          setNotice("");
                        }}
                      />
                      {provider.api_key_source === "provider" && !draft.clearKey ? (
                        <button
                          type="button"
                          className="adm-btn"
                          disabled={!canWrite}
                          onClick={() => {
                            setDraft({ ...draft, apiKey: "", clearKey: true });
                            setNotice("");
                          }}
                        >
                          改为跟随全局
                        </button>
                      ) : null}
                    </div>
                    {provider.api_key_source === "provider" &&
                    !draft.apiKey.trim() &&
                    !draft.clearKey ? (
                      <em className="mp-key-hint">使用已保存的 API key</em>
                    ) : null}
                  </label>

                  <details className="mp-advanced">
                    <summary>自定义设置</summary>
                    <div className="mp-advanced__grid">
                      <label className="mp-field">
                        <span>显示名称</span>
                        <input
                          className="adm-input"
                          value={draft.name}
                          disabled={!canWrite}
                          onChange={(event) => setField("name", event.target.value)}
                        />
                      </label>
                      <label className="mp-field">
                        <span>Provider ID</span>
                        <input
                          className="adm-input mono"
                          value={draft.key}
                          disabled={!canWrite}
                          onChange={(event) => setField("key", event.target.value)}
                        />
                      </label>
                      <label className="mp-field">
                        <span>API 地址</span>
                        <input
                          className="adm-input mono"
                          value={draft.base_url}
                          placeholder="留空跟随全局"
                          disabled={!canWrite}
                          onChange={(event) => setField("base_url", event.target.value)}
                        />
                      </label>
                      <label className="mp-field">
                        <span>API 协议</span>
                        <select
                          className="adm-select"
                          value={draft.protocol}
                          disabled={!canWrite}
                          onChange={(event) =>
                            setField("protocol", event.target.value as ModelProtocol)
                          }
                        >
                          {PROTOCOLS.map((item) => (
                            <option key={item.value} value={item.value}>
                              {item.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="mp-field">
                        <span>重试策略</span>
                        <select
                          className="adm-select"
                          value={draft.retry_policy}
                          disabled={!canWrite}
                          onChange={(event) =>
                            setField("retry_policy", event.target.value)
                          }
                        >
                          {RETRY_POLICIES.map((item) => (
                            <option key={item.value} value={item.value}>
                              {item.label}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="mp-field">
                        <span>状态</span>
                        <select
                          className="adm-select"
                          value={draft.enabled ? "on" : "off"}
                          disabled={!canWrite}
                          onChange={(event) =>
                            setField("enabled", event.target.value === "on")
                          }
                        >
                          <option value="on">启用</option>
                          <option value="off">停用</option>
                        </select>
                      </label>
                    </div>
                  </details>

                  <div className="mp-models">
                    <div className="mp-models__head">
                      <b>模型目录</b>
                      <span>
                        {draft.models.length > 0
                          ? "已自定义模型目录"
                          : "还没有模型，节点暂时选不到这个提供商"}
                      </span>
                    </div>

                    {draft.models.map((entry, index) => (
                      <div key={entry.uid} className="mp-model-row">
                        <div className="mp-model-head">
                          <span className="mp-drag" aria-hidden="true">⋮⋮</span>
                          <input
                            className="adm-input mono"
                            value={entry.model}
                            placeholder="模型 ID"
                            disabled={!canWrite}
                            onChange={(event) =>
                              patchModel(index, { model: event.target.value })
                            }
                          />
                          <input
                            className="adm-input"
                            value={entry.name}
                            placeholder="显示名称"
                            disabled={!canWrite}
                            onChange={(event) =>
                              patchModel(index, { name: event.target.value })
                            }
                          />
                          <button
                            type="button"
                            className="mp-icon-btn"
                            aria-label={entry.expanded ? "收起" : "展开"}
                            onClick={() =>
                              patchModel(index, { expanded: !entry.expanded })
                            }
                          >
                            {entry.expanded ? "▴" : "▾"}
                          </button>
                          <button
                            type="button"
                            className="mp-icon-btn mp-icon-btn--danger"
                            aria-label="删除模型"
                            title={
                              entry.used_by_nodes.length
                                ? "先让节点换掉这个模型才能删除"
                                : "删除模型"
                            }
                            disabled={!canWrite || entry.used_by_nodes.length > 0}
                            onClick={() => removeModel(index)}
                          >
                            🗑
                          </button>
                        </div>
                        {entry.expanded ? (
                          <div className="mp-model-body">
                            <label className="mp-field">
                              <span>上下文窗口</span>
                              <input
                                className="adm-input"
                                value={entry.context_window}
                                placeholder="如 1M"
                                disabled={!canWrite}
                                onChange={(event) =>
                                  patchModel(index, {
                                    context_window: event.target.value,
                                  })
                                }
                              />
                            </label>
                            <label className="mp-field">
                              <span>最大输出 token 数</span>
                              <input
                                className="adm-input"
                                value={entry.max_output_tokens}
                                placeholder="如 128K"
                                disabled={!canWrite}
                                onChange={(event) =>
                                  patchModel(index, {
                                    max_output_tokens: event.target.value,
                                  })
                                }
                              />
                            </label>
                            <label className="mp-field">
                              <span>top_k（可选）</span>
                              <input
                                className="adm-input"
                                type="number"
                                min={0}
                                max={1000}
                                value={entry.top_k}
                                placeholder="留空用提供方默认"
                                disabled={!canWrite}
                                onChange={(event) =>
                                  patchModel(index, { top_k: event.target.value })
                                }
                              />
                            </label>
                            <label className="mp-field">
                              <span>思考强度</span>
                              <select
                                className="adm-select"
                                value={entry.reasoning_effort}
                                disabled={!canWrite}
                                onChange={(event) =>
                                  patchModel(index, {
                                    reasoning_effort: event.target
                                      .value as ReasoningEffort,
                                  })
                                }
                              >
                                {REASONING_OPTIONS.map((item) => (
                                  <option key={item.value} value={item.value}>
                                    {item.label}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <div className="mp-field">
                              <span>输入类型</span>
                              <div className="mp-checks">
                                <label>
                                  <input
                                    type="checkbox"
                                    checked={entry.input_text}
                                    disabled={!canWrite}
                                    onChange={(event) =>
                                      patchModel(index, {
                                        input_text: event.target.checked,
                                      })
                                    }
                                  />
                                  文本
                                </label>
                                <label>
                                  <input
                                    type="checkbox"
                                    checked={entry.input_image}
                                    disabled={!canWrite}
                                    onChange={(event) =>
                                      patchModel(index, {
                                        input_image: event.target.checked,
                                      })
                                    }
                                  />
                                  图片
                                </label>
                              </div>
                            </div>
                            {entry.used_by_nodes.length > 0 ? (
                              <p className="mp-model-used">
                                使用节点：{entry.used_by_nodes.map(nodeName).join("、")}
                              </p>
                            ) : null}
                          </div>
                        ) : null}
                      </div>
                    ))}

                    {canWrite ? (
                      <button type="button" className="mp-add-model" onClick={addModel}>
                        + 添加模型
                      </button>
                    ) : null}
                  </div>

                  {testResult ? (
                    <p
                      className={`cfg-inline-note${
                        testResult.ok ? "" : " cfg-inline-note--error"
                      }`}
                    >
                      {testResult.message}
                    </p>
                  ) : null}

                  <div className="mp-actions">
                    <button
                      type="button"
                      className="adm-btn adm-btn--ghost mp-delete"
                      title={
                        provider.used_by_nodes.length
                          ? "先让节点换掉这个提供商的模型才能删除"
                          : "删除提供商"
                      }
                      disabled={
                        !canWrite || saving || provider.used_by_nodes.length > 0
                      }
                      onClick={() => void removeProvider(provider)}
                    >
                      删除提供商
                    </button>
                    <span className="mp-actions__spacer" />
                    <button
                      type="button"
                      className="adm-btn"
                      disabled={!canWrite || testing || dirty || !draft.models.length}
                      onClick={() => void test()}
                    >
                      {testing ? "测试中…" : "测试连接"}
                    </button>
                    <button type="button" className="adm-btn" onClick={stopEdit}>
                      取消
                    </button>
                    <button
                      type="button"
                      className="adm-btn adm-btn--primary"
                      disabled={!canWrite || saving || !dirty}
                      onClick={() => void save()}
                    >
                      {saving ? "保存中…" : dirty ? "保存" : "已保存"}
                    </button>
                  </div>
                </div>
              </section>
            ) : (
              <section key={provider.id} className="mp-provider">
                <div className="mp-provider__head">
                  <div className="mp-provider__title">
                    <b>{provider.name}</b>
                    <i className={`mp-dot${provider.enabled ? "" : " is-off"}`} />
                  </div>
                  <div className="mp-provider__meta">
                    {provider.key} · {provider.protocol_label}
                    {provider.api_key_source === "global" ? " · 跟随全局密钥" : ""}
                  </div>
                  <div className="mp-provider__models">
                    {provider.models.length
                      ? provider.models.map((entry) => (
                          <span key={entry.id} className="mp-model-chip">
                            {entry.name || entry.model}
                            <em>{entry.reasoning_label}</em>
                          </span>
                        ))
                      : "还没有模型"}
                  </div>
                  <div className="mp-provider__actions">
                    {canWrite ? (
                      <>
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm"
                          onClick={() => startEdit(provider)}
                        >
                          编辑
                        </button>
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--ghost mp-delete"
                          title={
                            provider.used_by_nodes.length
                              ? "先让节点换掉这个提供商的模型才能删除"
                              : "删除提供商"
                          }
                          disabled={provider.used_by_nodes.length > 0}
                          onClick={() => void removeProvider(provider)}
                        >
                          删除
                        </button>
                      </>
                    ) : null}
                  </div>
                </div>
              </section>
            ),
          )
        )}
        {canWrite && !loading ? (
          <button type="button" className="mp-add" onClick={openAdd}>
            <span aria-hidden="true">＋</span> 添加模型提供商
          </button>
        ) : null}
      </div>

      {addOpen ? (
        <div
          className="mp-modal-mask"
          role="dialog"
          aria-modal="true"
          aria-label="添加模型提供商"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setAddOpen(false);
          }}
        >
          <div className="mp-modal">
            <div className="mp-modal__head">
              <b>添加模型提供商</b>
              <button
                type="button"
                className="mp-icon-btn"
                aria-label="关闭"
                onClick={() => setAddOpen(false)}
              >
                ×
              </button>
            </div>
            <div className="mp-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={addTab === "preset"}
                className={`mp-tab${addTab === "preset" ? " is-active" : ""}`}
                onClick={() => {
                  setAddTab("preset");
                  setAddError("");
                }}
              >
                第三方模型提供商
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={addTab === "custom"}
                className={`mp-tab${addTab === "custom" ? " is-active" : ""}`}
                onClick={() => {
                  setAddTab("custom");
                  setAddError("");
                }}
              >
                自定义模型 API
              </button>
            </div>

            {addTab === "preset" ? (
              <div className="mp-modal__body">
                <p className="mp-modal__hint">
                  从预置列表选择 DeepSeek、OpenAI、通义千问、Kimi、智谱 GLM，填入 API 密钥即可使用。
                </p>
                <label className="mp-field">
                  <span>提供商</span>
                  <select
                    className="adm-select"
                    value={addPreset}
                    onChange={(event) => setAddPreset(event.target.value)}
                  >
                    {presets.map((item) => (
                      <option key={item.key} value={item.key}>
                        {item.name}（{item.key}）
                      </option>
                    ))}
                  </select>
                </label>
                <label className="mp-field">
                  <span>API 密钥</span>
                  <input
                    className="adm-input"
                    type="password"
                    value={addApiKey}
                    placeholder="留空跟随全局"
                    onChange={(event) => setAddApiKey(event.target.value)}
                  />
                </label>
                {preset ? (
                  <p className="mp-modal__meta">API 地址：{preset.base_url}</p>
                ) : null}
              </div>
            ) : (
              <div className="mp-modal__body">
                <p className="mp-modal__hint">
                  连接中转站、自部署服务或其他兼容 OpenAI 的接口，需要填 API 地址、协议和密钥。
                </p>
                <label className="mp-field">
                  <span>Provider ID</span>
                  <input
                    className="adm-input mono"
                    value={addKey}
                    placeholder="acme-gateway"
                    onChange={(event) => setAddKey(event.target.value)}
                  />
                  <em className="mp-field__hint">
                    小写字母开头，请求中用它唯一标识该提供商。
                  </em>
                </label>
                <label className="mp-field">
                  <span>显示名称</span>
                  <input
                    className="adm-input"
                    value={addName}
                    placeholder="Acme 中转"
                    onChange={(event) => setAddName(event.target.value)}
                  />
                </label>
                <label className="mp-field">
                  <span>API 地址</span>
                  <input
                    className="adm-input mono"
                    value={addBaseUrl}
                    placeholder="https://gateway.example/v1"
                    onChange={(event) => setAddBaseUrl(event.target.value)}
                  />
                </label>
                <label className="mp-field">
                  <span>API 协议</span>
                  <select
                    className="adm-select"
                    value={addProtocol}
                    onChange={(event) =>
                      setAddProtocol(event.target.value as ModelProtocol)
                    }
                  >
                    {PROTOCOLS.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="mp-field">
                  <span>API 密钥</span>
                  <input
                    className="adm-input"
                    type="password"
                    value={addApiKey}
                    placeholder="输入 API 密钥"
                    onChange={(event) => setAddApiKey(event.target.value)}
                  />
                </label>
                <p className="mp-modal__meta">
                  创建后接着补模型目录；没有模型时节点选不到这个提供商。
                </p>
              </div>
            )}

            {addError ? <p className="cfg-error">{addError}</p> : null}
            <div className="mp-actions">
              <span className="mp-actions__spacer" />
              <button type="button" className="adm-btn" onClick={() => setAddOpen(false)}>
                取消
              </button>
              <button
                type="button"
                className="adm-btn adm-btn--primary"
                disabled={adding}
                onClick={() => void createProvider()}
              >
                {adding ? "创建中…" : "添加提供商"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
