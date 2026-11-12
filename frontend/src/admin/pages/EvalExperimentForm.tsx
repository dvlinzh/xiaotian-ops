// 评测体系 · 新建批跑（LangSmith 的 New Experiment 面板）：
// 选数据集 → 调配置（逐节点模型 / 温度 / 提示词版本）→ 勾评估器 → 定轮次与基线 → 开跑。
//
// 配置与评估器在发起时定下并快照进实验：之后改配置或改评估器都不影响这次批跑。
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import type {
  EvalConfigNodeVars,
  EvalDataset,
  EvalExperiment,
  EvalNodeModelOption,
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
  /** 同页的批跑列表：拿来做基线候选 */
  experiments: EvalExperiment[];
  defaultDatasetId?: string;
  onClose: () => void;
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

/** 版本名默认给一个带数据集与时间的，人可以直接改。 */
const defaultName = (datasetName: string) => {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${datasetName || "批跑"} ${now.getMonth() + 1}/${now.getDate()} ${pad(now.getHours())}:${pad(
    now.getMinutes(),
  )}`;
};

/** 新建实验：一次把「跑什么」定全——数据集、配置、评估器、轮次、基线。 */
export default function EvalExperimentForm({
  datasets,
  experiments,
  defaultDatasetId,
  onClose,
  onStarted,
}: Props) {
  const [datasetId, setDatasetId] = useState(defaultDatasetId ?? datasets[0]?.id ?? "");
  const [name, setName] = useState("");
  const [nameTouched, setNameTouched] = useState(false);
  const [repetitions, setRepetitions] = useState(1);
  const [baselineId, setBaselineId] = useState<number | null>(null);
  const [config, setConfig] = useState<EvalRunConfig | null>(null);
  const [drafts, setDrafts] = useState<Record<string, NodeDraft>>({});
  const [evaluatorIds, setEvaluatorIds] = useState<string[]>([]);
  const [configSource, setConfigSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  /** 换数据集 → 重新取配置默认值：评估器默认勾该数据集挂载的判定组。 */
  const loadConfig = useCallback(async (targetDatasetId: string) => {
    try {
      const resp = await api.getEvalRunConfig(undefined, targetDatasetId || undefined);
      setConfig(resp);
      setDrafts(initDrafts(resp.nodes ?? []));
      setEvaluatorIds([...(resp.evaluator_ids ?? [])]);
      setConfigSource("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取配置失败");
    }
  }, []);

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
  const ruleEvaluators = (config?.evaluator_options ?? []).filter(
    (item) => item.type === "code",
  );
  const modelEvaluators = (config?.evaluator_options ?? []).filter(
    (item) => item.type !== "code",
  );
  const baselineOptions = useMemo(
    () => experiments.filter((item) => item.dataset_id === datasetId && item.status === "done"),
    [experiments, datasetId],
  );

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

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed || !datasetId || busy) return;
    setBusy(true);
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
      onStarted(resp.experiment_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "开跑失败");
    } finally {
      setBusy(false);
    }
  };

  const renderEvaluatorCard = (item: { id: string; name: string; feedback_key: string }) => {
    const on = evaluatorIds.includes(item.id);
    return (
      <label className={`evc-evalcard${on ? " is-on" : ""}`} key={item.id}>
        <input type="checkbox" checked={on} onChange={() => toggleEvaluator(item.id)} />
        <span className="evc-evalcard__name">{item.name}</span>
        <span className="evc-evalcard__meta">
          <span className="evc-evalcard__key">{item.feedback_key}</span>
        </span>
      </label>
    );
  };

  return (
    <div className="evc-modal" role="dialog" aria-label="新建实验">
      <div className="evc-modal__mask" onClick={onClose} />
      <div className="evc-modal__card evc-modal__card--wide">
        <header className="evc-modal__head">
          <h3>新建实验</h3>
          <span className="evc-spacer" />
          <button type="button" className="evc-linkbtn" onClick={onClose}>
            关闭
          </button>
        </header>
        <div className="evc-modal__body">
          <section className="evc-wz__block">
            <div className="evc-wz__blockhead">
              <span className="evc-wz__label">跑什么</span>
            </div>
            <div className="evc-wz__inputs">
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
          </section>

          <section className="evc-wz__block">
            <div className="evc-wz__blockhead">
              <span className="evc-wz__label">配置</span>
              <span className="evc-spacer" />
              {(config?.snapshots ?? []).length > 0 ? (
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
            {nodes.length === 0 ? (
              <p className="evc-muted">读取配置中…</p>
            ) : (
              <div className="evx-nodes">
                {nodes.map((node) => {
                  const draft = drafts[node.node_id];
                  if (!draft) return null;
                  return (
                    <div className="evx-node" key={node.node_id}>
                      <div className="evx-node__head">
                        <span className="evx-node__name">{node.name}</span>
                        <span className="evc-mono evc-muted">{node.node_id}</span>
                      </div>
                      <div className="evc-wz__inputs">
                        <label className="evc-pick">
                          <span>配置</span>
                          <select
                            className="adm-input"
                            value={draft.optionValue}
                            disabled={node.model_options.length === 0}
                            onChange={(event) => chooseModelOption(node, event.target.value)}
                          >
                            {node.model_options.length === 0 ? (
                              <option value="">暂无可选配置</option>
                            ) : null}
                            {node.model_options.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="evc-pick">
                          <span>模型</span>
                          <input
                            className="adm-input"
                            readOnly
                            value={
                              node.model_options.find(
                                (item) => item.value === draft.optionValue,
                              )?.model ||
                              node.current.model ||
                              "—"
                            }
                          />
                        </label>
                        <label className="evc-pick">
                          <span>温度</span>
                          <input
                            className="adm-input"
                            type="number"
                            min="0"
                            max="2"
                            step="0.1"
                            value={draft.temperature}
                            onChange={(event) =>
                              updateDraft(node.node_id, { temperature: event.target.value })
                            }
                          />
                        </label>
                        <label className="evc-pick">
                          <span>提示词版本</span>
                          <select
                            className="adm-input"
                            value={draft.promptVersion}
                            disabled={node.prompts.length === 0}
                            onChange={(event) =>
                              updateDraft(node.node_id, { promptVersion: event.target.value })
                            }
                          >
                            {node.prompts.length === 0 ? (
                              <option value="">暂无可选提示词</option>
                            ) : null}
                            {node.prompts.map((prompt) => (
                              <option key={prompt.version} value={prompt.version}>
                                {prompt.version}
                                {prompt.is_current ? " · 当前生效" : ""}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="evc-wz__block">
            <div className="evc-wz__blockhead">
              <span className="evc-wz__label">评估器</span>
              <span className="evc-chip">已选 {evaluatorIds.length}</span>
              <span className="evc-spacer" />
              <span className="evc-muted">
                来源：{config?.evaluator_source === "explicit" ? "手动指定" : "数据集挂载"}
              </span>
            </div>
            {ruleEvaluators.length > 0 ? (
              <>
                <div className="evc-wz__blockhead">
                  <span className="evc-wz__label">规则评分器</span>
                  <span className="evc-spacer" />
                  <button
                    type="button"
                    className="evc-linkbtn"
                    onClick={() => setSectionEvaluators(ruleEvaluators.map((item) => item.id), true)}
                  >
                    全选
                  </button>
                  <button
                    type="button"
                    className="evc-linkbtn"
                    onClick={() =>
                      setSectionEvaluators(ruleEvaluators.map((item) => item.id), false)
                    }
                  >
                    清空
                  </button>
                </div>
                <div className="evc-evalcards">
                  {ruleEvaluators.map((item) => renderEvaluatorCard(item))}
                </div>
              </>
            ) : null}
            {modelEvaluators.length > 0 ? (
              <>
                <div className="evc-wz__blockhead">
                  <span className="evc-wz__label">模型评分器</span>
                  <span className="evc-spacer" />
                  <button
                    type="button"
                    className="evc-linkbtn"
                    onClick={() => setSectionEvaluators(modelEvaluators.map((item) => item.id), true)}
                  >
                    全选
                  </button>
                  <button
                    type="button"
                    className="evc-linkbtn"
                    onClick={() =>
                      setSectionEvaluators(modelEvaluators.map((item) => item.id), false)
                    }
                  >
                    清空
                  </button>
                </div>
                <div className="evc-evalcards">
                  {modelEvaluators.map((item) => renderEvaluatorCard(item))}
                </div>
              </>
            ) : null}
            {ruleEvaluators.length === 0 && modelEvaluators.length === 0 ? (
              <p className="evc-muted">还没有评估器，先去 Evaluator 页建。</p>
            ) : null}
          </section>
          {error ? <p className="evc-error">{error}</p> : null}
        </div>
        <footer className="evc-modal__foot">
          <span className="evc-spacer" />
          <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--primary"
            onClick={() => void submit()}
            disabled={busy || !name.trim() || !datasetId}
          >
            {busy ? "开跑中…" : "开跑"}
          </button>
        </footer>
      </div>
    </div>
  );
}
