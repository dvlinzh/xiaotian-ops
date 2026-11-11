// 评测体系 · 运行配置：评测跑批用的全局提示词版本与节点参数。
//
// 四个 LLM 节点（safety / route / think / respond）并排一页：逐节点选当前提示词版本、
// 改模型与生成参数。提示词正文的新建与编辑在「配置 · LLM 节点」页，这里只切版本。
import { useCallback, useEffect, useState } from "react";
import { api, loadUser } from "../../api";
import type { LLMNodeConfig, LLMNodePromptListResponse } from "../../types";
import { LLM_NODES } from "../data/configmodel";
import "./config.css";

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

const nodeName = (nodeId: string) => LLM_NODES.find((item) => item.key === nodeId)?.name ?? nodeId;

const errText = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

export default function RunConfig() {
  const canWrite = loadUser()?.role === "supervisor";

  const [configs, setConfigs] = useState<LLMNodeConfig[]>([]);
  const [prompts, setPrompts] = useState<Record<string, LLMNodePromptListResponse>>({});
  const [versionDrafts, setVersionDrafts] = useState<Record<string, string>>({});
  const [paramDrafts, setParamDrafts] = useState<Record<string, NodeDraft>>({});
  const [load, setLoad] = useState({ loading: true, error: "" });
  /** 正在保存的节点 id；同时只保存一个节点 */
  const [busy, setBusy] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});

  const loadAll = useCallback(async () => {
    if (!canWrite) {
      setLoad({ loading: false, error: "" });
      return;
    }
    setLoad({ loading: true, error: "" });
    try {
      const list = await api.getLlmNodeConfigs();
      const pairs = await Promise.all(
        list.map(
          async (item) =>
            [item.node_id, await api.getLlmNodePrompts(item.node_id)] as const,
        ),
      );
      setConfigs(list);
      setParamDrafts(Object.fromEntries(list.map((item) => [item.node_id, toDraft(item)])));
      setPrompts(Object.fromEntries(pairs));
      setVersionDrafts(
        Object.fromEntries(pairs.map(([nodeId, resp]) => [nodeId, resp.current_version])),
      );
      setLoad({ loading: false, error: "" });
    } catch (err) {
      setLoad({ loading: false, error: errText(err, "读取运行配置失败") });
    }
  }, [canWrite]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const setNote = (nodeId: string, note: string) =>
    setNotes((prev) => ({ ...prev, [nodeId]: note }));

  const saveNode = async (config: LLMNodeConfig) => {
    const nodeId = config.node_id;
    const draft = paramDrafts[nodeId];
    if (!draft) return;
    setBusy(nodeId);
    setNote(nodeId, "");
    try {
      const targetVersion = versionDrafts[nodeId] ?? "";
      if (targetVersion && targetVersion !== prompts[nodeId]?.current_version) {
        await api.activateLlmNodePrompt(nodeId, targetVersion);
      }
      const updated = await api.saveLlmNodeConfig(nodeId, {
        model: draft.model.trim() || null,
        temperature: Number(draft.temperature),
        max_tokens: Number(draft.max_tokens),
        timeout_s: Number(draft.timeout_s),
        enabled: draft.enabled,
      });
      const promptResp = await api.getLlmNodePrompts(nodeId);
      setConfigs((prev) => prev.map((item) => (item.node_id === nodeId ? updated : item)));
      setParamDrafts((prev) => ({ ...prev, [nodeId]: toDraft(updated) }));
      setPrompts((prev) => ({ ...prev, [nodeId]: promptResp }));
      setVersionDrafts((prev) => ({ ...prev, [nodeId]: promptResp.current_version }));
      setNote(nodeId, "已保存");
    } catch (err) {
      setNote(nodeId, errText(err, "保存失败"));
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="adm-page cfg-page rcfg-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">运行配置</h1>
      </div>

      {!canWrite ? (
        <section className="cfg-panel">
          <div className="cfg-panel__body">
            <p className="cfg-node-vars">运行配置仅主管可查看和修改；当前身份是客服，只能运行单次测试。</p>
          </div>
        </section>
      ) : load.error ? (
        <section className="cfg-panel">
          <div className="cfg-panel__body">
            <p className="cfg-node-vars">读取失败：{load.error}</p>
          </div>
        </section>
      ) : load.loading ? (
        <p className="cfg-node-vars">读取中…</p>
      ) : (
        <div className="cfg-stack">
          {configs.map((config) => {
            const promptResp = prompts[config.node_id];
            const draft = paramDrafts[config.node_id] ?? toDraft(config);
            const version = versionDrafts[config.node_id] ?? "";
            const note = notes[config.node_id] ?? "";
            return (
              <section className="cfg-panel" key={config.node_id}>
                <div className="cfg-panel__head">
                  <h2 className="cfg-panel__title">
                    {nodeName(config.node_id)}
                    <code className="rcfg-node__key">{config.node_id}</code>
                  </h2>
                  <span className="cfg-node-vars">
                    当前提示词 {promptResp?.current_version || "代码基线"}
                  </span>
                </div>
                <div className="cfg-panel__body">
                  <div className="rcfg-grid">
                    <label className="cfg-field">
                      <span>提示词版本</span>
                      <select
                        className="adm-input"
                        value={version}
                        disabled={busy === config.node_id}
                        onChange={(event) => {
                          const value = event.target.value;
                          setVersionDrafts((prev) => ({ ...prev, [config.node_id]: value }));
                          setNote(config.node_id, "");
                        }}
                      >
                        {promptResp?.prompts.length ? null : (
                          <option value="">代码基线（库里还没有版本）</option>
                        )}
                        {promptResp?.prompts.map((item) => (
                          <option key={item.version} value={item.version}>
                            {item.version}
                            {item.is_current ? " · 当前" : ""}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="cfg-field">
                      <span>模型（留空跟随全局）</span>
                      <input
                        className="adm-input"
                        value={draft.model}
                        placeholder={config.global_model || "跟随全局模型"}
                        onChange={(event) =>
                          setParamDrafts((prev) => ({
                            ...prev,
                            [config.node_id]: { ...draft, model: event.target.value },
                          }))
                        }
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
                        onChange={(event) =>
                          setParamDrafts((prev) => ({
                            ...prev,
                            [config.node_id]: { ...draft, temperature: event.target.value },
                          }))
                        }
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
                        onChange={(event) =>
                          setParamDrafts((prev) => ({
                            ...prev,
                            [config.node_id]: { ...draft, max_tokens: event.target.value },
                          }))
                        }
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
                        onChange={(event) =>
                          setParamDrafts((prev) => ({
                            ...prev,
                            [config.node_id]: { ...draft, timeout_s: event.target.value },
                          }))
                        }
                      />
                    </label>
                    <label className="cfg-field">
                      <span>状态</span>
                      <select
                        className="adm-input"
                        value={draft.enabled ? "on" : "off"}
                        onChange={(event) =>
                          setParamDrafts((prev) => ({
                            ...prev,
                            [config.node_id]: { ...draft, enabled: event.target.value === "on" },
                          }))
                        }
                      >
                        <option value="on">启用</option>
                        <option value="off">停用</option>
                      </select>
                    </label>
                    <div className="rcfg-actions">
                      <button
                        type="button"
                        className="adm-btn adm-btn--primary"
                        onClick={() => void saveNode(config)}
                        disabled={busy === config.node_id}
                      >
                        {busy === config.node_id ? "保存中…" : "保存"}
                      </button>
                      {note ? <span className="cfg-inline-note">{note}</span> : null}
                    </div>
                  </div>
                </div>
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
