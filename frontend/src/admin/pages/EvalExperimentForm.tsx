// 评测体系 · Studio 发起区：一次把跑什么定全——数据集、配置、评估器、轮次、基线。
//
// 常驻在页面顶部（不是弹窗）：配置与评估器在发起时快照进实验，之后改配置或改评估器
// 都不影响这次批跑，跑完能复现。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api";
import type {
  EvalConfigNodeVars,
  EvalDataset,
  EvalExperiment,
  EvalNodeModelOption,
  EvalNodePromptVersion,
  EvalRunConfig,
  EvalRunConfigNode,
} from "../../types";
import "./evalstudio.css";

type NodeDraft = {
  /** 选中的已有配置（"global" / "node" / "snapshot:<id>"） */
  optionValue: string;
  temperature: string;
  max_tokens: string;
  timeout_s: string;
  promptVersion: string;
};

type Props = {
  datasets: EvalDataset[];
  /** 已有的批跑：拿来做基线候选 */
  experiments: EvalExperiment[];
  defaultDatasetId?: string;
  /** 发起成功后回调（父组件刷新列表） */
  onStarted: (experimentId: number) => void;
};

const numOr = (value: string, fallback: number) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

const pickModelOption = (node: EvalRunConfigNode): EvalNodeModelOption | null => {
  if (node.model_options.length === 0) return null;
  const exact = node.model_options.find(
    (option) =>
      option.model === node.current.model &&
      option.temperature === node.current.temperature &&
      option.max_tokens === node.current.max_tokens &&
      option.timeout_s === node.current.timeout_s,
  );
  return (
    exact ??
    node.model_options.find((option) => option.value === "node") ??
    node.model_options[0]
  );
};

const draftFromNode = (node: EvalRunConfigNode): NodeDraft => {
  const option = pickModelOption(node);
  return {
    optionValue: option?.value ?? "",
    temperature: String(option?.temperature ?? node.current.temperature ?? ""),
    max_tokens: String(option?.max_tokens ?? node.current.max_tokens ?? ""),
    timeout_s: String(option?.timeout_s ?? node.current.timeout_s ?? ""),
    promptVersion: node.current_prompt_version ?? "",
  };
};

const initDrafts = (nodes: EvalRunConfigNode[]) => {
  const drafts: Record<string, NodeDraft> = {};
  nodes.forEach((node) => {
    drafts[node.node_id] = draftFromNode(node);
  });
  return drafts;
};

const initPrompts = (nodes: EvalRunConfigNode[]) => {
  const prompts: Record<string, EvalNodePromptVersion[]> = {};
  nodes.forEach((node) => {
    prompts[node.node_id] = [...node.prompts];
  });
  return prompts;
};

/** 新提示词版本号：取该节点现有版本号最大值 +1，如 think-v7 */
const nextPromptVersion = (nodeId: string, prompts: EvalNodePromptVersion[]) => {
  const numbers = prompts
    .map((prompt) => Number((prompt.version.match(/(\d+)\s*$/) ?? [])[1] ?? ""))
    .filter((value) => Number.isFinite(value));
  const next = numbers.length > 0 ? Math.max(...numbers) + 1 : 1;
  return `${nodeId}-v${next}`;
};

/** 版本名默认给一个带数据集与时间的，人可以直接改。 */
const defaultName = (datasetName: string) => {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${datasetName || "批跑"} ${now.getMonth() + 1}/${now.getDate()} ${pad(
    now.getHours(),
  )}:${pad(now.getMinutes())}`;
};

export default function EvalExperimentForm({
  datasets,
  experiments,
  defaultDatasetId,
  onStarted,
}: Props) {
  const [datasetId, setDatasetId] = useState(defaultDatasetId ?? datasets[0]?.id ?? "");
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);
  const [repetitions, setRepetitions] = useState(1);
  const [baselineId, setBaselineId] = useState<number | null>(null);
  const [config, setConfig] = useState<EvalRunConfig | null>(null);
  const [drafts, setDrafts] = useState<Record<string, NodeDraft>>({});
  const [localPrompts, setLocalPrompts] = useState<Record<string, EvalNodePromptVersion[]>>({});
  const [evaluatorIds, setEvaluatorIds] = useState<string[]>([]);
  /** 左边选中的节点：右边显示它的详细配置 */
  const [activeNode, setActiveNode] = useState("");
  const [promptDraft, setPromptDraft] = useState("");
  const [promptDirty, setPromptDirty] = useState(false);
  const [configSource, setConfigSource] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  /** 节点配置编辑器默认收起：发起区保持一屏，历史不被挤到首屏外；点开才改模型/提示词。 */
  const [configOpen, setConfigOpen] = useState(false);
  /** 配置请求的序号：后发起的才算数，先发起的回来了就丢掉，别拿旧配置盖掉新的。 */
  const loadSeq = useRef(0);

  /** 换数据集 → 重新取配置默认值：评估器默认勾该数据集挂载的判定组。 */
  const loadConfig = useCallback(async (targetDatasetId: string) => {
    const seq = ++loadSeq.current;
    try {
      const resp = await api.getEvalRunConfig(undefined, targetDatasetId || undefined);
      if (seq !== loadSeq.current) return;
      setConfig(resp);
      setDrafts(initDrafts(resp.nodes ?? []));
      setLocalPrompts(initPrompts(resp.nodes ?? []));
      setEvaluatorIds([...(resp.evaluator_ids ?? [])]);
      setConfigSource("");
      setPromptDirty(false);
      setPromptDraft("");
    } catch (err) {
      if (seq !== loadSeq.current) return;
      setError(err instanceof Error ? err.message : "读取配置失败");
    }
  }, []);

  // 数据集列表是异步到的：首帧列表还空，datasetId 会停在空串——
  // 下拉显示着第一个数据集、状态却是空的，开跑按钮就永远点不动。列表回来后补上默认项。
  useEffect(() => {
    if (!datasetId && datasets.length > 0) {
      setDatasetId(defaultDatasetId ?? datasets[0].id);
    }
  }, [datasetId, datasets, defaultDatasetId]);

  useEffect(() => {
    void loadConfig(datasetId);
  }, [datasetId, loadConfig]);

  // 换数据集时给个新的默认版本名；人改过就不动了。
  useEffect(() => {
    if (nameTouched) return;
    const label = datasets.find((item) => item.id === datasetId)?.name ?? "";
    setName(defaultName(label));
  }, [datasetId, datasets, nameTouched]);

  const nodes = config?.nodes ?? [];
  const evaluatorOptions = config?.evaluator_options ?? [];
  const ruleEvaluators = evaluatorOptions.filter((item) => item.type === "code");
  const modelEvaluators = evaluatorOptions.filter((item) => item.type !== "code");
  const baselineOptions = useMemo(
    () => experiments.filter((item) => item.dataset_id === datasetId && item.status === "done"),
    [experiments, datasetId],
  );

  /** 右边详情面板显示的节点：默认第一个 */
  const activeNodeId = activeNode || nodes[0]?.node_id || "";
  const activeNodeCfg = nodes.find((node) => node.node_id === activeNodeId) ?? null;
  const activePrompts = activeNodeCfg
    ? localPrompts[activeNodeCfg.node_id] ?? activeNodeCfg.prompts
    : [];
  const activeVersion = activeNodeCfg ? drafts[activeNodeCfg.node_id]?.promptVersion ?? "" : "";
  const activeBody =
    activePrompts.find((item) => item.version === activeVersion)?.body ?? "";
  const promptText = promptDirty ? promptDraft : activeBody;

  const updateDraft = (nodeId: string, patch: Partial<NodeDraft>) =>
    setDrafts((prev) =>
      prev[nodeId] ? { ...prev, [nodeId]: { ...prev[nodeId], ...patch } } : prev,
    );

  const chooseModelOption = (node: EvalRunConfigNode, value: string) => {
    const option = node.model_options.find((item) => item.value === value);
    updateDraft(node.node_id, {
      optionValue: value,
      temperature: String(option?.temperature ?? node.current.temperature ?? ""),
      max_tokens: String(option?.max_tokens ?? node.current.max_tokens ?? ""),
      timeout_s: String(option?.timeout_s ?? node.current.timeout_s ?? ""),
    });
  };

  /** 配置快照给底：逐节点铺好模型与提示词版本，之后还能微调。 */
  const applySnapshot = (snapshotId: string) => {
    setConfigSource(snapshotId);
    const snapshot = (config?.snapshots ?? []).find((item) => String(item.id) === snapshotId);
    if (!snapshot) return;
    const next: Record<string, NodeDraft> = { ...drafts };
    nodes.forEach((node) => {
      const vars = snapshot.nodes?.[node.node_id];
      const draft = next[node.node_id];
      if (!vars || !draft) return;
      const matched =
        node.model_options.find(
          (option) =>
            option.model === vars.model &&
            option.temperature === vars.temperature &&
            option.max_tokens === vars.max_tokens &&
            option.timeout_s === vars.timeout_s,
        ) ?? node.model_options.find((option) => option.model === vars.model);
      next[node.node_id] = {
        ...draft,
        optionValue: matched?.value ?? draft.optionValue,
        temperature: String(vars.temperature ?? draft.temperature),
        max_tokens: String(vars.max_tokens ?? draft.max_tokens),
        timeout_s: String(vars.timeout_s ?? draft.timeout_s),
        promptVersion: vars.prompt_version || draft.promptVersion,
      };
    });
    setDrafts(next);
  };

  const toggleEvaluator = (id: string) =>
    setEvaluatorIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );

  const setSectionEvaluators = (ids: string[], select: boolean) =>
    setEvaluatorIds((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => (select ? next.add(id) : next.delete(id)));
      return Array.from(next);
    });

  const selectedVars = (node: EvalRunConfigNode): EvalConfigNodeVars => {
    const draft = drafts[node.node_id];
    const option = node.model_options.find((item) => item.value === draft?.optionValue);
    return {
      model: option?.model || node.current.model,
      temperature: numOr(draft?.temperature ?? "", option?.temperature ?? node.current.temperature),
      max_tokens: numOr(draft?.max_tokens ?? "", option?.max_tokens ?? node.current.max_tokens),
      timeout_s: numOr(draft?.timeout_s ?? "", option?.timeout_s ?? node.current.timeout_s),
      prompt_version: draft?.promptVersion || node.current_prompt_version,
    };
  };

  const buildNodeConfigs = () => {
    const result: Record<string, EvalConfigNodeVars> = {};
    nodes.forEach((node) => {
      result[node.node_id] = selectedVars(node);
    });
    return result;
  };

  const buildPromptVersions = () => {
    const result: Record<string, string> = {};
    nodes.forEach((node) => {
      const version = drafts[node.node_id]?.promptVersion;
      if (version) result[node.node_id] = version;
    });
    return result;
  };

  /** 改提示词：正文改完存成新版本并选中。 */
  const savePrompt = async (node: EvalRunConfigNode, body: string) => {
    const trimmed = body.trim();
    if (!trimmed || busy === "prompt") return;
    setBusy("prompt");
    setError("");
    try {
      const prompts = localPrompts[node.node_id] ?? [];
      const version = nextPromptVersion(node.node_id, prompts);
      const resp = await api.createLlmNodePrompt(node.node_id, { version, body: trimmed });
      const created: EvalNodePromptVersion = {
        version: resp.prompt?.version || version,
        body: resp.prompt?.body || trimmed,
        is_current: Boolean(resp.prompt?.is_current),
        source: "库里版本",
        created_by: resp.prompt?.created_by || "",
        created_at: resp.prompt?.created_at ?? null,
      };
      setLocalPrompts((prev) => ({
        ...prev,
        [node.node_id]: [
          ...(prev[node.node_id] ?? []).filter((item) => item.version !== created.version),
          created,
        ],
      }));
      updateDraft(node.node_id, { promptVersion: created.version });
      setPromptDirty(false);
      setPromptDraft("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存提示词版本失败");
    } finally {
      setBusy("");
    }
  };

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed || !datasetId || busy) return;
    setBusy("run");
    setError("");
    try {
      const resp = await api.createEvalExperiment({
        name: trimmed,
        dataset_id: datasetId,
        repetitions,
        baseline_experiment_id: baselineId,
        evaluator_ids: evaluatorIds,
        node_configs: buildNodeConfigs(),
        prompt_versions: buildPromptVersions(),
      });
      setNameTouched(false);
      setConfigOpen(false);
      onStarted(resp.experiment_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "开跑失败");
    } finally {
      setBusy("");
    }
  };

  const renderEvaluator = (item: { id: string; name: string; feedback_key: string }) => {
    const on = evaluatorIds.includes(item.id);
    return (
      <label className="evx-evalitem" key={item.id}>
        <input type="checkbox" checked={on} onChange={() => toggleEvaluator(item.id)} />
        <span className="evx-evalitem__name">{item.name}</span>
        <span className="evx-evalitem__key">{item.feedback_key}</span>
      </label>
    );
  };

  return (
    <section className="evx-start">
      <div className="evx-start__head">
        <strong>发起实验</strong>
        <span className="evc-muted">
          {datasets.length === 0 ? "还没有数据集，先去 Dataset 页建一个。" : null}
        </span>
        <span className="evc-spacer" />
        <button
          type="button"
          className="adm-btn adm-btn--sm adm-btn--primary"
          onClick={() => void submit()}
          disabled={busy !== "" || !name.trim() || !datasetId || datasets.length === 0}
        >
          {busy === "run" ? "开跑中…" : "开跑"}
        </button>
      </div>
      {error ? <p className="evc-error evx-start__error">{error}</p> : null}

      <div className="evx-start__body">
        <div className="evx-start__block">
          <div className="evx-start__blockhead">
            <span className="evc-wz__label">跑什么</span>
          </div>
          <div className="evc-wz__inputs">
            <label className="evc-pick">
              <span>数据集</span>
              <select
                className="adm-input"
                value={datasetId}
                onChange={(event) => setDatasetId(event.target.value)}
              >
                {datasets.length === 0 ? <option value="">还没有数据集</option> : null}
                {datasets.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}（{item.example_count} 条）
                  </option>
                ))}
              </select>
            </label>
            <label className="evc-pick">
              <span>版本名</span>
              <input
                className="adm-input"
                value={name}
                placeholder="版本名，如「退款提示词 v2」"
                onChange={(event) => {
                  setNameTouched(true);
                  setName(event.target.value);
                }}
              />
            </label>
            <label className="evc-pick">
              <span>轮次</span>
              <select
                className="adm-input"
                value={repetitions}
                onChange={(event) => setRepetitions(Number(event.target.value) || 1)}
              >
                {Array.from({ length: 10 }, (_, index) => index + 1).map((count) => (
                  <option key={count} value={count}>
                    每条 {count} 轮
                  </option>
                ))}
              </select>
            </label>
            <label className="evc-pick">
              <span>基线</span>
              <select
                className="adm-input"
                value={baselineId ?? ""}
                onChange={(event) => setBaselineId(Number(event.target.value) || null)}
              >
                <option value="">不对比</option>
                {baselineOptions.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </div>

        <div className="evx-start__block">
          <div className="evx-start__blockhead">
            <button
              type="button"
              className="evx-blocktoggle"
              aria-expanded={configOpen}
              onClick={() => setConfigOpen((open) => !open)}
            >
              <span className="evc-wz__label">配置</span>
              {!configOpen ? (
                <span className="evx-blocktoggle__hint">
                  {(config?.snapshots ?? []).length > 0 && configSource ? "按快照 · " : "当前生效 · "}
                  {nodes.length} 个节点
                </span>
              ) : null}
              <span className="evx-blocktoggle__caret" aria-hidden="true">
                {configOpen ? "▴" : "▾"}
              </span>
            </button>
            <span className="evc-spacer" />
            {configOpen && (config?.snapshots ?? []).length > 0 ? (
              <label className="evc-pick">
                <span>配置快照</span>
                <select
                  className="adm-input"
                  value={configSource}
                  onChange={(event) => applySnapshot(event.target.value)}
                >
                  <option value="">当前生效</option>
                  {(config?.snapshots ?? []).map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </div>
          {configOpen ? (
            nodes.length === 0 ? (
              <p className="evc-muted">读取配置中…</p>
            ) : (
            <div className="evx-config">
              {/* 左：4 个节点 */}
              <div className="evx-node-list">
                {nodes.map((node) => {
                  const on = node.node_id === activeNodeId;
                  const version = drafts[node.node_id]?.promptVersion ?? "";
                  return (
                    <button
                      type="button"
                      key={node.node_id}
                      className={`evx-node-item${on ? " is-on" : ""}`}
                      onClick={() => {
                        setActiveNode(node.node_id);
                        setPromptDirty(false);
                        setPromptDraft("");
                      }}
                    >
                      <span className="evx-node-item__name">{node.name}</span>
                      <span className="evx-node-item__meta">
                        {version || node.node_id}
                      </span>
                    </button>
                  );
                })}
              </div>

              {/* 右：选中节点的详细配置 */}
              {activeNodeCfg ? (
                <div className="evx-node-detail">
                  <div className="evx-node-detail__head">
                    <span className="evx-node-detail__title">{activeNodeCfg.name}</span>
                    <span className="evc-mono evc-muted">{activeNodeCfg.node_id}</span>
                    <span className="evc-spacer" />
                    <span className="evc-muted">
                      {selectedVars(activeNodeCfg).model || "—"} · 温度{" "}
                      {selectedVars(activeNodeCfg).temperature}
                    </span>
                  </div>
                  <div className="evc-wz__inputs">
                    <label className="evc-pick">
                      <span>配置</span>
                      <select
                        className="adm-input"
                        value={drafts[activeNodeCfg.node_id]?.optionValue ?? ""}
                        disabled={activeNodeCfg.model_options.length === 0}
                        onChange={(event) =>
                          chooseModelOption(activeNodeCfg, event.target.value)
                        }
                      >
                        {activeNodeCfg.model_options.length === 0 ? (
                          <option value="">暂无可选配置</option>
                        ) : null}
                        {activeNodeCfg.model_options.map((item) => (
                          <option key={item.value} value={item.value}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="evc-pick">
                      <span>温度</span>
                      <input
                        className="adm-input"
                        type="number"
                        min="0"
                        max="2"
                        step="0.1"
                        value={drafts[activeNodeCfg.node_id]?.temperature ?? ""}
                        onChange={(event) =>
                          updateDraft(activeNodeCfg.node_id, { temperature: event.target.value })
                        }
                      />
                    </label>
                    <label className="evc-pick">
                      <span>max_tokens</span>
                      <input
                        className="adm-input"
                        type="number"
                        min="64"
                        step="64"
                        value={drafts[activeNodeCfg.node_id]?.max_tokens ?? ""}
                        onChange={(event) =>
                          updateDraft(activeNodeCfg.node_id, { max_tokens: event.target.value })
                        }
                      />
                    </label>
                    <label className="evc-pick">
                      <span>超时（秒）</span>
                      <input
                        className="adm-input"
                        type="number"
                        min="5"
                        step="5"
                        value={drafts[activeNodeCfg.node_id]?.timeout_s ?? ""}
                        onChange={(event) =>
                          updateDraft(activeNodeCfg.node_id, { timeout_s: event.target.value })
                        }
                      />
                    </label>
                  </div>
                  <label className="evc-pick">
                    <span>提示词版本</span>
                    <select
                      className="adm-input"
                      value={activeVersion}
                      disabled={activePrompts.length === 0}
                      onChange={(event) => {
                        updateDraft(activeNodeCfg.node_id, { promptVersion: event.target.value });
                        setPromptDirty(false);
                        setPromptDraft("");
                      }}
                    >
                      {activePrompts.length === 0 ? (
                        <option value="">暂无可选提示词</option>
                      ) : null}
                      {activePrompts.map((prompt) => (
                        <option key={prompt.version} value={prompt.version}>
                          {prompt.version}
                          {prompt.is_current ? " · 当前生效" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="evx-node-detail__prompt">
                    <textarea
                      className="adm-input"
                      spellCheck={false}
                      value={promptText}
                      placeholder="改完存成新版本，本次实验就用新版本"
                      onChange={(event) => {
                        setPromptDraft(event.target.value);
                        setPromptDirty(true);
                      }}
                    />
                    <div className="evx-node__ops">
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--primary"
                        disabled={busy !== "" || !promptDirty || !promptText.trim()}
                        onClick={() => void savePrompt(activeNodeCfg, promptText)}
                      >
                        {busy === "prompt" ? "保存中…" : "保存为新版本"}
                      </button>
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--ghost"
                        disabled={!promptDirty}
                        onClick={() => {
                          setPromptDirty(false);
                          setPromptDraft("");
                        }}
                      >
                        还原
                      </button>
                      {promptDirty ? <span className="evc-chip evc-chip--warn">未保存</span> : null}
                    </div>
                  </div>
                </div>
              ) : null}
            </div>
            )
          ) : null}
        </div>

        <div className="evx-start__block">
          <div className="evx-start__blockhead">
            <span className="evc-wz__label">评估器</span>
            <span className="evc-muted">
              已选 {evaluatorIds.length}/{evaluatorOptions.length} · 规则{" "}
              {ruleEvaluators.length} · 模型 {modelEvaluators.length} ·{" "}
              {config?.evaluator_source === "explicit" ? "手动指定" : "数据集挂载"}
            </span>
            <span className="evc-spacer" />
            <button
              type="button"
              className="evc-linkbtn"
              onClick={() => setSectionEvaluators(evaluatorOptions.map((item) => item.id), true)}
            >
              全选
            </button>
            <button
              type="button"
              className="evc-linkbtn"
              onClick={() => setSectionEvaluators(evaluatorOptions.map((item) => item.id), false)}
            >
              清空
            </button>
          </div>
          <div className="evx-evals">
            {ruleEvaluators.length > 0 ? (
              <>
                <div className="evx-evals__group">规则评分器 · {ruleEvaluators.length}</div>
                {ruleEvaluators.map((item) => renderEvaluator(item))}
              </>
            ) : null}
            {modelEvaluators.length > 0 ? (
              <>
                <div className="evx-evals__group">模型评分器 · {modelEvaluators.length}</div>
                {modelEvaluators.map((item) => renderEvaluator(item))}
              </>
            ) : null}
            {evaluatorOptions.length === 0 ? (
              <p className="evc-muted">还没有评估器，先去 Evaluator 页建。</p>
            ) : null}
          </div>
        </div>
      </div>
    </section>
  );
}
