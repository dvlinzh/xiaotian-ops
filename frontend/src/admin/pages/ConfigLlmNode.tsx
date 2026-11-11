// 配置 · LLM 节点：四个节点（safety / route / think / respond）共用一页，
// 页内切换节点；每个节点页内平铺节点参数 / 提示词版本 / 挂载资源。
//
// 节点参数与提示词版本都落后端（/api/settings/llm-nodes）；提示词正文的修改方式
// 是新建一个版本，再把它设为当前版本，历史版本保留。
import { useCallback, useEffect, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { api, loadUser } from "../../api";
import type { LLMNodeConfig, LLMNodePromptListResponse } from "../../types";
import { AdminSubtabs } from "../AdminSubnav";
import { LLM_NODES, type LlmNodeDef } from "../data/configmodel";
import ResourceManager, { buildKb, buildSkills, buildTools } from "../components/ResourceManager";
import "./config.css";

const errText = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

export default function ConfigLlmNode() {
  const { node: nodeKey } = useParams();
  const node = LLM_NODES.find((item) => item.key === nodeKey);
  const canWrite = loadUser()?.role === "supervisor";

  if (!node) return <Navigate to="/admin/config/llm/safety" replace />;

  return (
    <div className="adm-page cfg-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">{node.name}</h1>
      </div>
      <AdminSubtabs />

      {canWrite ? (
        <div className="cfg-stack">
          <NodeParamsPanel key={`${node.key}-params`} nodeKey={node.key} />
          <PromptVersionsPanel key={`${node.key}-prompt`} nodeKey={node.key} variables={node.variables} />
          <ResourcePanel key={`${node.key}-res`} node={node} />
        </div>
      ) : (
        <section className="cfg-panel">
          <div className="cfg-panel__body">
            <p className="cfg-node-vars">节点参数与提示词版本仅主管可查看和修改。</p>
          </div>
        </section>
      )}
    </div>
  );
}

/* ---------- 1 节点参数：模型 / 温度 / 最大输出 / 超时 / 启停 ---------- */

type NodeDraft = {
  model: string;
  temperature: string;
  max_tokens: string;
  timeout_s: string;
  enabled: boolean;
};

const toDraft = (config: LLMNodeConfig): NodeDraft => ({
  model: config.model ?? "",
  temperature: String(config.temperature),
  max_tokens: String(config.max_tokens),
  timeout_s: String(config.timeout_s),
  enabled: config.enabled,
});

function NodeParamsPanel({ nodeKey }: { nodeKey: string }) {
  const [config, setConfig] = useState<LLMNodeConfig | null>(null);
  const [draft, setDraft] = useState<NodeDraft | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const list = await api.getLlmNodeConfigs();
      const found = list.find((item) => item.node_id === nodeKey) ?? null;
      setConfig(found);
      setDraft(found ? toDraft(found) : null);
      setError("");
    } catch (err) {
      setError(errText(err, "读取节点参数失败"));
    }
  }, [nodeKey]);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    setNote("");
    setError("");
    try {
      const updated = await api.saveLlmNodeConfig(nodeKey, {
        model: draft.model.trim() || null,
        temperature: Number(draft.temperature),
        max_tokens: Number(draft.max_tokens),
        timeout_s: Number(draft.timeout_s),
        enabled: draft.enabled,
      });
      setConfig(updated);
      setDraft(toDraft(updated));
      setNote("已保存");
    } catch (err) {
      setError(errText(err, "保存失败"));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="cfg-panel" aria-label="节点参数">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">节点参数</h2>
        {config ? (
          <span className="cfg-node-vars">全局模型 {config.global_model || "—"}</span>
        ) : null}
      </div>

      <div className="cfg-panel__body">
        {error ? <p className="cfg-error">{error}</p> : null}
        {draft && config ? (
          <div className="cfg-form-grid">
            <label className="cfg-field cfg-field--span2">
              <span>模型（留空跟随全局）</span>
              <input
                className="adm-input mono"
                value={draft.model}
                placeholder={config.global_model || "跟随全局模型"}
                onChange={(event) => setDraft({ ...draft, model: event.target.value })}
              />
            </label>
            <label className="cfg-field">
              <span>温度</span>
              <input
                className="adm-input"
                type="number"
                min={0}
                max={2}
                step={0.1}
                value={draft.temperature}
                onChange={(event) => setDraft({ ...draft, temperature: event.target.value })}
              />
            </label>
            <label className="cfg-field">
              <span>最大输出 tokens</span>
              <input
                className="adm-input"
                type="number"
                min={64}
                max={8192}
                step={100}
                value={draft.max_tokens}
                onChange={(event) => setDraft({ ...draft, max_tokens: event.target.value })}
              />
            </label>
            <label className="cfg-field">
              <span>超时（秒）</span>
              <input
                className="adm-input"
                type="number"
                min={5}
                max={300}
                step={1}
                value={draft.timeout_s}
                onChange={(event) => setDraft({ ...draft, timeout_s: event.target.value })}
              />
            </label>
            <label className="cfg-field">
              <span>状态</span>
              <select
                className="adm-input"
                value={draft.enabled ? "on" : "off"}
                onChange={(event) => setDraft({ ...draft, enabled: event.target.value === "on" })}
              >
                <option value="on">启用</option>
                <option value="off">停用</option>
              </select>
            </label>
          </div>
        ) : !error ? (
          <p className="cfg-node-vars">读取中…</p>
        ) : null}
      </div>

      <div className="cfg-panel__foot">
        <button
          type="button"
          className="adm-btn adm-btn--primary"
          onClick={() => void save()}
          disabled={saving || !draft}
        >
          {saving ? "保存中…" : "保存"}
        </button>
        {note ? <span className="cfg-inline-note">{note}</span> : null}
      </div>
    </section>
  );
}

/* ---------- 2 提示词版本：左版本列表 / 右正文与新建 ---------- */

function PromptVersionsPanel({ nodeKey, variables }: { nodeKey: string; variables: string }) {
  const [data, setData] = useState<LLMNodePromptListResponse | null>(null);
  const [selectedVersion, setSelectedVersion] = useState("");
  /** 正文编辑框即新版本草稿：选版本会把该版正文带进来，新建时版本名必填。 */
  const [draft, setDraft] = useState({ version: "", body: "" });
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const fetchPrompts = useCallback(() => api.getLlmNodePrompts(nodeKey), [nodeKey]);

  const apply = useCallback((resp: LLMNodePromptListResponse, version: string) => {
    const item = resp.prompts.find((prompt) => prompt.version === version) ?? null;
    setData(resp);
    setSelectedVersion(item?.version ?? "");
    setDraft({ version: "", body: item?.body ?? "" });
  }, []);

  const load = useCallback(async () => {
    try {
      const resp = await fetchPrompts();
      apply(resp, resp.current_version || resp.prompts[0]?.version || "");
      setError("");
    } catch (err) {
      setError(errText(err, "读取提示词版本失败"));
    }
  }, [fetchPrompts, apply]);

  useEffect(() => {
    void load();
  }, [load]);

  const pickVersion = (version: string) => {
    const item = data?.prompts.find((prompt) => prompt.version === version);
    setSelectedVersion(version);
    if (item) setDraft({ version: "", body: item.body });
    setNote("");
  };

  const createVersion = async () => {
    const version = draft.version.trim();
    if (!version) {
      setError("先填版本名，如 think-v6");
      return;
    }
    setBusy(true);
    setError("");
    setNote("");
    try {
      const resp = await api.createLlmNodePrompt(nodeKey, { version, body: draft.body });
      const refreshed = await fetchPrompts();
      apply(refreshed, resp.prompt.version);
      setNote(`已新建 ${version}，还没生效`);
    } catch (err) {
      setError(errText(err, "新建版本失败"));
    } finally {
      setBusy(false);
    }
  };

  const activate = async (version: string) => {
    if (!version) return;
    setBusy(true);
    setError("");
    setNote("");
    try {
      await api.activateLlmNodePrompt(nodeKey, version);
      const refreshed = await fetchPrompts();
      apply(refreshed, version);
      setNote(`已把 ${version} 设为当前版本`);
    } catch (err) {
      setError(errText(err, "切换版本失败"));
    } finally {
      setBusy(false);
    }
  };

  const currentVersion = data?.current_version ?? "";

  return (
    <section className="cfg-panel" aria-label="提示词版本">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">提示词版本</h2>
        <span className="cfg-node-vars">当前 {currentVersion || "代码基线"}</span>
      </div>

      <div className="cfg-panel__body cfg-prompt-layout">
        {/* 左：版本列表 */}
        <div className="cfg-version-list" aria-label="版本列表">
          {data === null ? (
            <p className="cfg-node-vars">读取中…</p>
          ) : data.prompts.length === 0 ? (
            <p className="cfg-node-vars">库里还没有版本，运行时用代码里的基线提示词。</p>
          ) : (
            data.prompts.map((item) => (
              <button
                type="button"
                key={item.version}
                className={`cfg-version${item.version === selectedVersion ? " is-active" : ""}`}
                aria-current={item.version === selectedVersion ? "true" : undefined}
                onClick={() => pickVersion(item.version)}
              >
                <b>{item.version}</b>
                <small>
                  {item.created_by || "—"} · {fmtTime(item.created_at)}
                </small>
                {item.is_current ? (
                  <span className="adm-state adm-state--ok">
                    <i className="adm-state__dot" />
                    当前
                  </span>
                ) : null}
              </button>
            ))
          )}
        </div>

        {/* 右：正文与新建 */}
        <div className="cfg-prompt-editor">
          <label className="cfg-field">
            <span>新版本名（新建时填，如 think-v6）</span>
            <input
              className="adm-input"
              value={draft.version}
              placeholder={`${nodeKey}-v1`}
              onChange={(event) => setDraft({ ...draft, version: event.target.value })}
            />
          </label>
          <label className="cfg-field cfg-field--grow">
            <span>提示词正文</span>
            <textarea
              className="adm-input cfg-node-prompt"
              value={draft.body}
              onChange={(event) => setDraft({ ...draft, body: event.target.value })}
              aria-label="提示词正文"
            />
          </label>
          <p className="cfg-node-vars">变量：{variables} · 调用时注入</p>
          <div className="cfg-node-actions">
            <button
              type="button"
              className="adm-btn adm-btn--primary"
              onClick={() => void createVersion()}
              disabled={busy}
            >
              新建版本
            </button>
            {selectedVersion && selectedVersion !== currentVersion ? (
              <button
                type="button"
                className="adm-btn"
                onClick={() => void activate(selectedVersion)}
                disabled={busy}
              >
                设为当前版本
              </button>
            ) : null}
            {note ? <span className="cfg-inline-note">{note}</span> : null}
            {error ? <span className="cfg-inline-note cfg-inline-note--error">{error}</span> : null}
          </div>
        </div>
      </div>
    </section>
  );
}

/* ---------- 3 挂载资源：skills / tools / 知识库（共用 ResourceManager） ---------- */

function ResourcePanel({ node }: { node: LlmNodeDef }) {
  return (
    <section className="cfg-panel cfg-panel--res" aria-label="挂载资源">
      <div className="cfg-panel__head">
        <h2 className="cfg-panel__title">挂载资源</h2>
      </div>
      <ResourceManager
        initial={{ skills: buildSkills(node.skills), tools: buildTools(node.tools), kb: buildKb(node.kb) }}
      />
    </section>
  );
}
