// 开发者后台 · 模型配置：4 个节点的模型参数，布局对齐提示词配置页。
// 保存只写草稿，整页发布后才生效。
import { useCallback, useEffect, useState } from "react";

import { api, loadUser } from "../../api";
import { SkeletonText } from "../../components/ui/Skeleton";
import type {
  LLMNodeConfig,
  LLMNodeConfigDraft,
  LLMNodeConfigVersion,
  LLMNodeFallbackConfig,
  ModelProvider,
  ReasoningEffort,
} from "../../types";
import { LLM_NODES, NODE_TAB_NAMES } from "../data/configmodel";
import { canEditPath } from "../page-roles";
import VersionHistoryCard from "../components/VersionHistoryCard";
import "./developer-console.css";

/** 历史只留最近 5 个上线过的版本 */
const HISTORY_LIMIT = 5;

const REASONING_OPTIONS: { value: ReasoningEffort; label: string }[] = [
  { value: "off", label: "关闭" },
  { value: "low", label: "低" },
  { value: "medium", label: "中" },
  { value: "high", label: "高" },
];

const reasoningLabel = (value: string | null | undefined) =>
  REASONING_OPTIONS.find((item) => item.value === value)?.label ?? "—";

type ModelDraft = {
  /** "" = 跟随全局；数字 = 选中的模型配置；custom = 自己填提供商和参数；legacy = 旧的自由填写模型 */
  profileId: number | "legacy" | "custom" | "";
  /** "" = 跟随模型目录条目的默认思考强度 */
  reasoning_effort: ReasoningEffort | "";
  customProviderId: number | "";
  customModel: string;
  context_window: string;
  temperature: string;
  max_tokens: string;
  timeout_s: string;
};

/** 后端时间不带时区，按 UTC 解析；页面显示本机时间。 */
const fmtAt = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const at = new Date(/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(at.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
};

const numberOrNull = (text: string): number | null => {
  if (!text.trim()) return null;
  const value = Number(text);
  return Number.isFinite(value) ? value : null;
};

const toDraft = (config: LLMNodeConfig): ModelDraft => {
  const custom = Boolean(config.model_snapshot) && config.model_snapshot?.profile_id == null;
  return {
    profileId: custom
      ? "custom"
      : (config.model_profile_id ?? (config.model ? "legacy" : "")),
    reasoning_effort: config.reasoning_effort ?? "",
    customProviderId: custom ? (config.model_snapshot?.provider_id ?? "") : "",
    customModel: custom ? (config.model ?? "") : "",
    context_window:
      config.context_window == null ? "" : String(config.context_window),
    temperature: String(config.temperature),
    max_tokens: String(config.max_tokens),
    timeout_s: String(config.timeout_s),
  };
};

/** 降级模型同样铺成一份草稿；null = 不启用降级。 */
const toFallbackDraft = (
  fallback: LLMNodeFallbackConfig | null,
): ModelDraft | null => {
  if (!fallback) return null;
  const custom =
    Boolean(fallback.model_snapshot) && fallback.model_snapshot?.profile_id == null;
  return {
    profileId: custom
      ? "custom"
      : (fallback.model_profile_id ?? (fallback.model ? "legacy" : "")),
    reasoning_effort: fallback.reasoning_effort ?? "",
    customProviderId: custom ? (fallback.model_snapshot?.provider_id ?? "") : "",
    customModel: custom ? (fallback.model ?? "") : "",
    context_window:
      fallback.context_window == null ? "" : String(fallback.context_window),
    temperature: fallback.temperature == null ? "" : String(fallback.temperature),
    max_tokens: fallback.max_tokens == null ? "" : String(fallback.max_tokens),
    timeout_s: fallback.timeout_s == null ? "" : String(fallback.timeout_s),
  };
};

/** 有草稿时按草稿值铺表单，没草稿用线上值。 */
const withDraft = (
  config: LLMNodeConfig,
  draft: LLMNodeConfigDraft | null,
): LLMNodeConfig => {
  if (!draft) return config;
  const values = draft.values;
  return {
    ...config,
    model: values.model,
    model_profile_id: values.model_profile_id,
    model_snapshot: values.model_snapshot,
    fallback: values.fallback === undefined ? config.fallback : values.fallback,
    reasoning_effort: values.reasoning_effort,
    context_window: values.context_window,
    top_k: values.top_k,
    temperature: values.temperature ?? config.temperature,
    max_tokens: values.max_tokens ?? config.max_tokens,
    timeout_s: values.timeout_s ?? config.timeout_s,
  };
};

export default function DeveloperModelConfig() {
  const canWrite = canEditPath(loadUser(), "/admin/config/llm");
  const [nodeKey, setNodeKey] = useState<(typeof LLM_NODES)[number]["key"]>(
    LLM_NODES[0].key,
  );
  const node = LLM_NODES.find((item) => item.key === nodeKey) ?? LLM_NODES[0];

  const [configs, setConfigs] = useState<LLMNodeConfig[]>([]);
  const [drafts, setDrafts] = useState<LLMNodeConfigDraft[]>([]);
  const [providers, setProviders] = useState<ModelProvider[]>([]);
  const [draft, setDraft] = useState<ModelDraft | null>(null);
  const [baseline, setBaseline] = useState<ModelDraft | null>(null);
  const [fallbackDraft, setFallbackDraft] = useState<ModelDraft | null>(null);
  const [fallbackBaseline, setFallbackBaseline] = useState<ModelDraft | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [configVersions, setConfigVersions] = useState<LLMNodeConfigVersion[]>([]);
  const [loadingHistoryVersion, setLoadingHistoryVersion] = useState<number | null>(null);
  const [historyNotice, setHistoryNotice] = useState("");
  const [historyError, setHistoryError] = useState("");

  const loadConfigs = useCallback(async () => {
    try {
      const list = await api.getLlmNodeConfigs();
      setConfigs(list);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取模型配置失败");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDrafts = useCallback(async () => {
    try {
      setDrafts(await api.getLlmNodeConfigDrafts());
    } catch {
      setDrafts([]);
    }
  }, []);

  const loadProviders = useCallback(async () => {
    try {
      setProviders(await api.getModelProviders());
    } catch {
      setProviders([]);
    }
  }, []);

  const loadConfigVersions = useCallback(async () => {
    try {
      const resp = await api.getLlmNodeConfigVersions(nodeKey);
      setConfigVersions(resp.versions ?? []);
    } catch {
      setConfigVersions([]);
    }
  }, [nodeKey]);

  useEffect(() => {
    void loadConfigs();
    void loadDrafts();
    void loadProviders();
  }, [loadConfigs, loadDrafts, loadProviders]);

  useEffect(() => {
    void loadConfigVersions();
    setHistoryNotice("");
    setHistoryError("");
  }, [loadConfigVersions]);

  useEffect(() => {
    const found = configs.find((item) => item.node_id === nodeKey) ?? null;
    const row = drafts.find((item) => item.node_id === nodeKey) ?? null;
    const effective = found ? withDraft(found, row) : null;
    const next = effective ? toDraft(effective) : null;
    setDraft(next);
    setBaseline(next);
    const nextFallback = effective ? toFallbackDraft(effective.fallback) : null;
    setFallbackDraft(nextFallback);
    setFallbackBaseline(nextFallback);
  }, [configs, drafts, nodeKey]);

  const config = configs.find((item) => item.node_id === nodeKey) ?? null;
  const draftRow = drafts.find((item) => item.node_id === nodeKey) ?? null;
  const effectiveConfig = config ? withDraft(config, draftRow) : null;
  const dirty =
    Boolean(draft && baseline) &&
    (JSON.stringify(draft) !== JSON.stringify(baseline) ||
      JSON.stringify(fallbackDraft) !== JSON.stringify(fallbackBaseline));

  /** 历史版本不能直接生效，先原样落成草稿，再走发布 */
  const loadConfigVersionAsDraft = async (item: LLMNodeConfigVersion) => {
    if (
      (dirty || draftRow) &&
      !window.confirm(
        "用这一版覆盖当前草稿？未保存的改动和已有草稿都会被替换，线上配置不受影响。",
      )
    ) {
      return;
    }
    setLoadingHistoryVersion(item.id);
    setHistoryNotice("");
    setHistoryError("");
    try {
      await api.saveLlmNodeConfigVersionAsDraft(nodeKey, item.id);
      await loadDrafts();
      setHistoryNotice(
        `已把 ${fmtAt(item.created_at)} 的模型参数存成草稿，发布后才会生效。`,
      );
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "存草稿失败");
    } finally {
      setLoadingHistoryVersion(null);
    }
  };

  const switchNode = (key: (typeof LLM_NODES)[number]["key"]) => {
    if (key === nodeKey) return;
    if (dirty && !window.confirm("当前节点参数有未保存的改动，切换会丢失，继续？")) {
      return;
    }
    setNotice("");
    setError("");
    setNodeKey(key);
  };

  const saveDraft = async () => {
    if (!draft) return;
    if (draft.profileId === "custom") {
      if (!draft.customProviderId) {
        setError("自定义模型要先选提供商");
        return;
      }
      if (!draft.customModel.trim()) {
        setError("自定义模型 ID 不能为空");
        return;
      }
    }
    if (fallbackDraft?.profileId === "custom") {
      if (!fallbackDraft.customProviderId) {
        setError("降级模型要先选提供商");
        return;
      }
      if (!fallbackDraft.customModel.trim()) {
        setError("降级模型的模型 ID 不能为空");
        return;
      }
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const payload: Parameters<typeof api.saveLlmNodeConfigDraft>[1] = {
        reasoning_effort: draft.reasoning_effort || null,
        temperature: Number(draft.temperature),
        max_tokens: Number(draft.max_tokens),
        timeout_s: Number(draft.timeout_s),
      };
      if (draft.profileId === "") {
        payload.use_global_model = true;
      } else if (typeof draft.profileId === "number") {
        payload.model_profile_id = draft.profileId;
      } else if (draft.profileId === "custom") {
        payload.custom_model = {
          provider_id: Number(draft.customProviderId),
          model: draft.customModel.trim(),
          context_window: draft.context_window.trim()
            ? Number(draft.context_window)
            : null,
        };
      }
      if (fallbackDraft) {
        const fallback: NonNullable<typeof payload.fallback> = {
          reasoning_effort: fallbackDraft.reasoning_effort || null,
          temperature: numberOrNull(fallbackDraft.temperature),
          max_tokens: numberOrNull(fallbackDraft.max_tokens),
          timeout_s: numberOrNull(fallbackDraft.timeout_s),
        };
        if (typeof fallbackDraft.profileId === "number") {
          fallback.model_profile_id = fallbackDraft.profileId;
        } else if (fallbackDraft.profileId === "custom") {
          fallback.custom_model = {
            provider_id: Number(fallbackDraft.customProviderId),
            model: fallbackDraft.customModel.trim(),
            context_window: fallbackDraft.context_window.trim()
              ? Number(fallbackDraft.context_window)
              : null,
          };
        } else if (fallbackDraft.profileId === "legacy") {
          fallback.model = effectiveConfig?.fallback?.model ?? null;
        }
        payload.fallback = fallback;
      } else {
        payload.fallback = null;
      }
      await api.saveLlmNodeConfigDraft(nodeKey, payload);
      await loadDrafts();
      setNotice("已保存草稿，发布后生效");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存草稿失败");
    } finally {
      setSaving(false);
    }
  };

  const selectedModel =
    draft && typeof draft.profileId === "number"
      ? providers
          .flatMap((provider) => provider.models)
          .find((entry) => entry.id === draft.profileId)
      : null;
  const followReasoningLabel =
    selectedModel?.reasoning_label || effectiveConfig?.model_snapshot?.reasoning_label;
  const fallbackSelectedModel =
    fallbackDraft && typeof fallbackDraft.profileId === "number"
      ? providers
          .flatMap((provider) => provider.models)
          .find((entry) => entry.id === fallbackDraft.profileId)
      : null;
  const fallbackFollowReasoningLabel =
    fallbackSelectedModel?.reasoning_label ||
    effectiveConfig?.fallback?.model_snapshot?.reasoning_label;

  /** 选中降级模型即启用；参数先照搬一级，模型本身不动。 */
  const selectFallbackModel = (value: string) => {
    if (!value) {
      setFallbackDraft(null);
      return;
    }
    const defaultProvider = providers.find((item) => item.enabled) ?? providers[0];
    setFallbackDraft({
      profileId:
        value === "custom"
          ? "custom"
          : value === "legacy"
            ? "legacy"
            : Number(value),
      reasoning_effort: draft?.reasoning_effort ?? "",
      customProviderId:
        value === "custom" && defaultProvider ? defaultProvider.id : "",
      customModel: "",
      context_window: "",
      temperature: draft?.temperature ?? "",
      max_tokens: draft?.max_tokens ?? "",
      timeout_s: draft?.timeout_s ?? "",
    });
    setError("");
    setNotice("");
  };

  /** 一键同步：只同步运行参数，不覆盖降级模型和上下文窗口。 */
  const syncFallbackFromPrimary = () => {
    if (!draft || !fallbackDraft) return;
    setFallbackDraft({
      ...fallbackDraft,
      reasoning_effort: draft.reasoning_effort,
      temperature: draft.temperature,
      max_tokens: draft.max_tokens,
      timeout_s: draft.timeout_s,
    });
    setError("");
    setNotice("");
  };

  return (
    <div className="dev-prompts">
      <div className="dev-work">
        <aside className="dev-rail">
          <section className="adm-card dev-params">
            <h2 className="dev-section-title">模型配置</h2>

            <div className="dev-node-list" role="tablist" aria-label="模型节点">
              {LLM_NODES.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  role="tab"
                  aria-selected={item.key === node.key}
                  className={`dev-node-item${item.key === node.key ? " is-active" : ""}`}
                  onClick={() => switchNode(item.key)}
                >
                  <span>{NODE_TAB_NAMES[item.key] ?? item.name}</span>
                </button>
              ))}
            </div>

            <div className="dev-param-block dev-param-block--live">
              <div className="dev-param-block__head">
                <span className="dev-param-block__tag">当前生效</span>
              </div>
              {config ? (
                <div className="dev-read-grid">
                  <div className="dev-read-field">
                    <span>模型</span>
                    <b>
                      {config.model_snapshot?.profile_name ||
                        config.model ||
                        config.global_model}
                    </b>
                  </div>
                  <div className="dev-read-field">
                    <span>降级</span>
                    <b>
                      {config.fallback
                        ? config.fallback.model_snapshot?.profile_name ||
                          config.fallback.model ||
                          "已配置"
                        : "未启用"}
                    </b>
                  </div>
                  <div className="dev-read-field">
                    <span>提供方</span>
                    <b>{config.model_snapshot?.provider_name || "—"}</b>
                  </div>
                  <div className="dev-read-field">
                    <span>思考强度</span>
                    <b>
                      {config.reasoning_effort
                        ? reasoningLabel(config.reasoning_effort)
                        : config.model_snapshot?.reasoning_label || "—"}
                    </b>
                  </div>
                  <div className="dev-read-field">
                    <span>温度</span>
                    <b>{config.temperature}</b>
                  </div>
                  <div className="dev-read-field">
                    <span>最大输出</span>
                    <b>{config.max_tokens} tokens</b>
                  </div>
                  <div className="dev-read-field">
                    <span>上下文窗口</span>
                    <b>
                      {config.context_window
                        ? `${config.context_window.toLocaleString()} tokens`
                        : "跟随提供方"}
                    </b>
                  </div>
                  <div className="dev-read-field">
                    <span>超时</span>
                    <b>{config.timeout_s} 秒</b>
                  </div>
                </div>
              ) : loading ? (
                <div className="skl-stack" role="status" aria-busy="true">
                  <span className="skl-sr">正在读取模型配置</span>
                  <SkeletonText lines={3} />
                </div>
              ) : (
                <p className="dev-empty-text">—</p>
              )}
            </div>

            <div className="dev-param-block">
              <div className="dev-param-block__head">
                <span className="dev-param-block__tag">草稿</span>
                <em className={dirty ? "is-dirty" : ""}>
                  {dirty
                    ? "有改动未保存"
                    : draftRow
                      ? `待发布${draftRow.updated_at ? ` · ${fmtAt(draftRow.updated_at)}` : ""}`
                      : "与线上一致"}
                </em>
              </div>
              <div className="dev-params__ops">
                <button
                  type="button"
                  className="adm-btn adm-btn--primary adm-btn--block"
                  disabled={!canWrite || !dirty || saving}
                  onClick={() => void saveDraft()}
                >
                  {saving
                    ? "保存中…"
                    : dirty
                      ? "保存草稿"
                      : draftRow
                        ? "草稿已保存"
                        : "保存草稿"}
                </button>
              </div>
            </div>

            {notice ? <p className="dev-notice">{notice}</p> : null}
            {error ? <p className="dev-error">{error}</p> : null}
          </section>

          <VersionHistoryCard
            limit={HISTORY_LIMIT}
            subtitle="只保留发布过的模型参数，按最近上线时间排序。不能直接切回线上，先存为草稿，发布后才会生效。"
            empty="还没有上线记录。发布新版本后，上一版会留在这里。"
            notice={historyNotice}
            error={historyError}
            items={configVersions.slice(0, HISTORY_LIMIT).map((item, index) => ({
              key: item.id,
              time: fmtAt(item.created_at),
              badge: index === 0 ? "上一版" : undefined,
              summary: (
                <>
                  <b>{item.label || item.model || "跟随全局"}</b>
                  <span>
                    温度 {item.temperature ?? "—"} · 最大输出{" "}
                    {item.max_tokens ?? "—"} · 超时 {item.timeout_s ?? "—"} 秒
                  </span>
                </>
              ),
              who: item.created_by || "—",
              actionLoading: loadingHistoryVersion === item.id,
              actionDisabled: !canWrite || loadingHistoryVersion !== null,
              actionTitle: "把这一版模型参数存成草稿，发布后才会生效",
              onAction: () => void loadConfigVersionAsDraft(item),
            }))}
          />
        </aside>

        <div className="dev-panel">
          <section className="adm-card dev-prompt-card">
            <div className="dev-prompt-head">
              <h2 className="dev-section-title">
                {NODE_TAB_NAMES[node.key] ?? node.name} · 模型参数
              </h2>
            </div>

            {draft ? (
              <>
                <div className="dev-model-level">
                  <div className="dev-model-level__head">
                    <span className="dev-model-level__tag">一级</span>
                  </div>
                  <div className="dev-model-form">
                <label className="dev-model-field dev-model-field--span2">
                  <span>模型配置</span>
                  <select
                    className="adm-select"
                    value={
                      draft.profileId === "legacy" || draft.profileId === "custom"
                        ? draft.profileId
                        : String(draft.profileId)
                    }
                    disabled={!canWrite}
                    onChange={(event) => {
                      const value = event.target.value;
                      setDraft({
                        ...draft,
                        profileId:
                          value === "legacy"
                            ? "legacy"
                            : value === "custom"
                              ? "custom"
                              : value === ""
                                ? ""
                                : Number(value),
                        reasoning_effort: "",
                        customProviderId:
                          value === "custom"
                            ? (draft.customProviderId ||
                              providers.find((provider) => provider.enabled)?.id ||
                              providers[0]?.id ||
                              "")
                            : draft.customProviderId,
                        customModel: value === "custom" ? draft.customModel : "",
                      });
                    }}
                  >
                    <option value="">
                      跟随全局{config?.global_model ? `（${config.global_model}）` : ""}
                    </option>
                    <option value="custom">自定义参数（提供商 + 模型 ID）</option>
                    {providers.map((provider) =>
                      provider.models.length > 0 ? (
                        <optgroup
                          key={provider.id}
                          label={`${provider.name}${provider.enabled ? "" : "（停用）"}`}
                        >
                          {provider.models.map((entry) => (
                            <option
                              key={entry.id}
                              value={entry.id}
                              disabled={
                                (!provider.enabled || !entry.enabled) &&
                                entry.id !== effectiveConfig?.model_profile_id
                              }
                            >
                              {entry.name === entry.model
                                ? entry.model
                                : `${entry.name} · ${entry.model}`}
                              {entry.enabled ? "" : "（停用）"}
                            </option>
                          ))}
                        </optgroup>
                      ) : null,
                    )}
                    {draft.profileId === "legacy" ? (
                      <option value="legacy">
                        旧配置：{effectiveConfig?.model}（建议改选模型配置）
                      </option>
                    ) : null}
                  </select>
                </label>
                {providers.every((provider) => provider.models.length === 0) ? (
                  <p className="dev-model-hint">
                    还没有模型配置，先到 <a href="/admin/config/models">运营工作空间 · 模型配置</a> 添加。
                  </p>
                ) : null}
                {draft.profileId === "custom" ? (
                  <>
                    <label className="dev-model-field">
                      <span>提供商</span>
                      <select
                        className="adm-select"
                        value={draft.customProviderId}
                        disabled={!canWrite}
                        onChange={(event) =>
                          setDraft({
                            ...draft,
                            customProviderId: event.target.value
                              ? Number(event.target.value)
                              : "",
                          })
                        }
                      >
                        <option value="">请选择提供商</option>
                        {providers.map((provider) => (
                          <option key={provider.id} value={provider.id}>
                            {provider.name}
                            {provider.enabled ? "" : "（停用）"}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="dev-model-field">
                      <span>模型 ID</span>
                      <input
                        className="adm-input"
                        value={draft.customModel}
                        placeholder="如 MiniMax-M3"
                        disabled={!canWrite}
                        onChange={(event) =>
                          setDraft({ ...draft, customModel: event.target.value })
                        }
                      />
                    </label>
                    <label className="dev-model-field">
                      <span>上下文窗口 tokens</span>
                      <input
                        className="adm-input"
                        type="number"
                        min={0}
                        value={draft.context_window}
                        placeholder="留空跟随提供方"
                        disabled={!canWrite}
                        onChange={(event) =>
                          setDraft({ ...draft, context_window: event.target.value })
                        }
                      />
                    </label>
                    <p className="dev-model-hint">
                      上下文窗口会实际用于裁剪历史消息。
                    </p>
                  </>
                ) : null}
                <label className="dev-model-field">
                  <span>思考强度</span>
                  <select
                    className="adm-select"
                    value={draft.reasoning_effort}
                    disabled={!canWrite}
                    onChange={(event) =>
                      setDraft({
                        ...draft,
                        reasoning_effort: event.target.value as ReasoningEffort | "",
                      })
                    }
                  >
                    <option value="">
                      {followReasoningLabel
                        ? `跟随模型配置（${followReasoningLabel}）`
                        : "跟随默认（不传）"}
                    </option>
                    {REASONING_OPTIONS.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="dev-model-field">
                  <span>温度</span>
                  <input
                    className="adm-input"
                    type="number"
                    min={0}
                    max={2}
                    step={0.1}
                    value={draft.temperature}
                    disabled={!canWrite}
                    onChange={(event) =>
                      setDraft({ ...draft, temperature: event.target.value })
                    }
                  />
                </label>
                <label className="dev-model-field">
                  <span>最大输出 tokens</span>
                  <input
                    className="adm-input"
                    type="number"
                    min={1}
                    value={draft.max_tokens}
                    disabled={!canWrite}
                    onChange={(event) =>
                      setDraft({ ...draft, max_tokens: event.target.value })
                    }
                  />
                </label>
                <label className="dev-model-field">
                  <span>超时（秒）</span>
                  <input
                    className="adm-input"
                    type="number"
                    min={1}
                    value={draft.timeout_s}
                    disabled={!canWrite}
                    onChange={(event) =>
                      setDraft({ ...draft, timeout_s: event.target.value })
                    }
                  />
                </label>
                  </div>
                </div>

                <div className="dev-model-divider" role="separator" />

                <div className="dev-model-level">
                  <div className="dev-model-level__head">
                    <span className="dev-model-level__tag">降级</span>
                    {fallbackDraft ? (
                      <button
                        type="button"
                        className="evc-linkbtn"
                        disabled={!canWrite}
                        onClick={syncFallbackFromPrimary}
                      >
                        同步一级参数
                      </button>
                    ) : null}
                  </div>
                  <div className="dev-model-form">
                    <label className="dev-model-field dev-model-field--span2">
                      <span>模型配置</span>
                      <select
                        className="adm-select"
                        value={
                          !fallbackDraft
                            ? ""
                            : typeof fallbackDraft.profileId === "number"
                              ? String(fallbackDraft.profileId)
                              : fallbackDraft.profileId
                        }
                        disabled={!canWrite}
                        onChange={(event) => selectFallbackModel(event.target.value)}
                      >
                        <option value="">不启用降级</option>
                        <option value="custom">自定义参数（提供商 + 模型 ID）</option>
                        {providers.map((provider) =>
                          provider.models.length > 0 ? (
                            <optgroup
                              key={provider.id}
                              label={`${provider.name}${provider.enabled ? "" : "（停用）"}`}
                            >
                              {provider.models.map((entry) => (
                                <option
                                  key={entry.id}
                                  value={entry.id}
                                  disabled={
                                    (!provider.enabled || !entry.enabled) &&
                                    entry.id !==
                                      effectiveConfig?.fallback?.model_profile_id
                                  }
                                >
                                  {entry.name === entry.model
                                    ? entry.model
                                    : `${entry.name} · ${entry.model}`}
                                  {entry.enabled ? "" : "（停用）"}
                                </option>
                              ))}
                            </optgroup>
                          ) : null,
                        )}
                        {fallbackDraft?.profileId === "legacy" ? (
                          <option value="legacy">
                            旧配置：
                            {effectiveConfig?.fallback?.model || "未知模型"}
                          </option>
                        ) : null}
                      </select>
                    </label>

                    {fallbackDraft?.profileId === "custom" ? (
                      <>
                        <label className="dev-model-field">
                          <span>提供商</span>
                          <select
                            className="adm-select"
                            value={fallbackDraft.customProviderId}
                            disabled={!canWrite}
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                customProviderId: Number(event.target.value),
                                customModel: "",
                              })
                            }
                          >
                            <option value="">选择提供商</option>
                            {providers.map((provider) => (
                              <option key={provider.id} value={provider.id}>
                                {provider.name}
                                {provider.enabled ? "" : "（停用）"}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="dev-model-field">
                          <span>模型 ID</span>
                          <input
                            className="adm-input"
                            value={fallbackDraft.customModel}
                            disabled={!canWrite}
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                customModel: event.target.value,
                              })
                            }
                            placeholder="如 deepseek-chat"
                          />
                        </label>
                        <label className="dev-model-field dev-model-field--span2">
                          <span>上下文窗口（token，可空）</span>
                          <input
                            className="adm-input"
                            type="number"
                            min={0}
                            value={fallbackDraft.context_window}
                            disabled={!canWrite}
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                context_window: event.target.value,
                              })
                            }
                          />
                        </label>
                      </>
                    ) : null}

                    {fallbackDraft ? (
                      <>
                        <label className="dev-model-field">
                          <span>思考强度</span>
                          <select
                            className="adm-select"
                            value={fallbackDraft.reasoning_effort}
                            disabled={!canWrite}
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                reasoning_effort: event.target
                                  .value as ModelDraft["reasoning_effort"],
                              })
                            }
                          >
                            <option value="">
                              跟随模型
                              {fallbackFollowReasoningLabel
                                ? `（${fallbackFollowReasoningLabel}）`
                                : "默认"}
                            </option>
                            <option value="off">关闭</option>
                            <option value="low">低</option>
                            <option value="medium">中</option>
                            <option value="high">高</option>
                          </select>
                        </label>
                        <label className="dev-model-field">
                          <span>温度</span>
                          <input
                            className="adm-input"
                            type="number"
                            min={0}
                            max={2}
                            step={0.1}
                            value={fallbackDraft.temperature}
                            disabled={!canWrite}
                            placeholder="继承一级"
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                temperature: event.target.value,
                              })
                            }
                          />
                        </label>
                        <label className="dev-model-field">
                          <span>最大输出 tokens</span>
                          <input
                            className="adm-input"
                            type="number"
                            min={64}
                            max={8192}
                            value={fallbackDraft.max_tokens}
                            disabled={!canWrite}
                            placeholder="继承一级"
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                max_tokens: event.target.value,
                              })
                            }
                          />
                        </label>
                        <label className="dev-model-field">
                          <span>超时（秒）</span>
                          <input
                            className="adm-input"
                            type="number"
                            min={5}
                            max={300}
                            value={fallbackDraft.timeout_s}
                            disabled={!canWrite}
                            placeholder="继承一级"
                            onChange={(event) =>
                              setFallbackDraft({
                                ...fallbackDraft,
                                timeout_s: event.target.value,
                              })
                            }
                          />
                        </label>
                      </>
                    ) : (
                      <p className="dev-model-hint">
                        选一个模型即启用降级；一级失败时只切这一次，不会再次降级。
                      </p>
                    )}
                  </div>
                </div>
              </>
            ) : loading ? (
              <div className="skl-stack" role="status" aria-busy="true">
                <span className="skl-sr">正在读取节点配置</span>
                <SkeletonText lines={3} />
              </div>
            ) : (
              <p className="dev-empty-text">没有这个节点的配置。</p>
            )}

            <div className="dev-prompt-editorfoot">
              <span>这里只保存草稿；到「发布管理」运行回归并发布后才生效。</span>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
