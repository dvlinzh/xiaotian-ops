// 单次测试配置向导：节点配置（逐节点）→ 评估器 → 确认。
//
// 一次只配一个节点：模型只从已有配置里选，不填空；提示词完整展示正文，
// 改了正文就存成该节点的新版本。左栏是步骤条，右栏是当前这一步的内容。
// 打开时默认用「上次跑这份用例的配置」铺底（前端内存，不落库）。
import { Fragment, useEffect, useRef, useState } from "react";
import { api } from "../../api";
import { SkeletonForm } from "../../components/ui/Skeleton";
import type {
  EvalConfigNodeVars,
  EvalConfigSnapshot,
  EvalNodeModelOption,
  EvalNodePromptVersion,
  EvalRun,
  EvalRunConfig,
  EvalRunConfigEvaluatorOption,
  EvalRunConfigNode,
} from "../../types";
import "./evalset.css";

/** 节点固定顺序 */
const NODE_ORDER = ["safety", "route", "think", "respond"];

const nodeRank = (nodeId: string) => {
  const index = NODE_ORDER.indexOf(nodeId);
  return index === -1 ? NODE_ORDER.length : index;
};

const clampInt = (value: number, min: number, max: number) =>
  Math.min(max, Math.max(min, Math.round(Number.isFinite(value) ? value : min)));

const numOr = (text: string, fallback: number) => {
  const value = Number(text);
  return text.trim() !== "" && Number.isFinite(value) ? value : fallback;
};

const fmtDefaultSnapshotName = () => {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, "0");
  return `配置 ${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
};

/** 后端可能还没返回 nodes；缺字段时给安全默认值，页面不崩 */
const normalizeNodes = (config: EvalRunConfig | null): EvalRunConfigNode[] =>
  (config?.nodes ?? [])
    .filter((node) => node && node.node_id)
    .map((node) => ({
      ...node,
      name: node.name || node.node_id,
      model_options: (node.model_options ?? []).map((option) => ({
        value: option.value ?? "",
        label: option.label || option.value || option.model || "",
        source: option.source ?? "",
        model: option.model ?? "",
        temperature: option.temperature ?? 0,
        max_tokens: option.max_tokens ?? 0,
        timeout_s: option.timeout_s ?? 0,
        context_window: option.context_window ?? null,
        top_k: option.top_k ?? null,
        reasoning_effort: option.reasoning_effort ?? null,
        model_profile_id: option.model_profile_id ?? null,
        model_snapshot: option.model_snapshot ?? null,
      })),
      current: {
        model: node.current?.model ?? "",
        temperature: node.current?.temperature ?? 0,
        max_tokens: node.current?.max_tokens ?? 0,
        timeout_s: node.current?.timeout_s ?? 0,
        context_window: node.current?.context_window ?? null,
        top_k: node.current?.top_k ?? null,
        reasoning_effort: node.current?.reasoning_effort ?? null,
        enabled: node.current?.enabled ?? true,
      },
      prompts: (node.prompts ?? []).map((prompt) => ({
        version: prompt.version ?? "",
        body: prompt.body ?? "",
        is_current: Boolean(prompt.is_current),
        source: prompt.source ?? "",
        created_by: prompt.created_by ?? "",
        created_at: prompt.created_at ?? null,
      })),
      current_prompt_version: node.current_prompt_version ?? "",
    }))
    .sort((left, right) => nodeRank(left.node_id) - nodeRank(right.node_id));

type NodeDraft = {
  /** 选中的已有配置（"global" / "node" / "snapshot:<id>"） */
  optionValue: string;
  temperature: string;
  max_tokens: string;
  timeout_s: string;
  context_window: string;
  top_k: string;
  reasoning_effort: string;
  promptVersion: string;
  promptBody: string;
};

const pickModelOption = (node: EvalRunConfigNode): EvalNodeModelOption | null => {
  if (node.model_options.length === 0) return null;
  const exact = node.model_options.find(
    (option) =>
      option.model === node.current.model &&
      option.temperature === node.current.temperature &&
      option.max_tokens === node.current.max_tokens &&
      option.timeout_s === node.current.timeout_s &&
      (option.context_window ?? null) === (node.current.context_window ?? null) &&
      (option.top_k ?? null) === (node.current.top_k ?? null),
  );
  return exact ?? node.model_options.find((option) => option.value === "node") ?? node.model_options[0];
};

const pickPrompt = (node: EvalRunConfigNode): EvalNodePromptVersion | null =>
  node.prompts.find((prompt) => prompt.version === node.current_prompt_version) ??
  node.prompts[0] ??
  null;

const draftFromNode = (node: EvalRunConfigNode): NodeDraft => {
  const option = pickModelOption(node);
  const prompt = pickPrompt(node);
  return {
    optionValue: option?.value ?? "",
    temperature: String(option?.temperature ?? node.current.temperature ?? ""),
    max_tokens: String(option?.max_tokens ?? node.current.max_tokens ?? ""),
    timeout_s: String(option?.timeout_s ?? node.current.timeout_s ?? ""),
    context_window: String(option?.context_window ?? node.current.context_window ?? ""),
    top_k: String(option?.top_k ?? node.current.top_k ?? ""),
    reasoning_effort: String(
      option?.reasoning_effort ?? node.current.reasoning_effort ?? "",
    ),
    promptVersion: prompt?.version ?? "",
    promptBody: prompt?.body ?? "",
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

const EVALUATOR_SOURCE_LABEL: Record<string, string> = {
  explicit: "手动指定",
  default: "默认评估器",
};

/** 上次跑这份用例用的配置：只存前端内存，不落库、不写 localStorage */
type RememberedConfig = {
  nodeConfigs: Record<string, EvalConfigNodeVars>;
  promptVersions: Record<string, string>;
  repetitions: number;
  feedbackKeys: string[];
};

const rememberedFromRun = (run: EvalRun | undefined): RememberedConfig | null => {
  const snapshot = run?.config_snapshot;
  const nodeConfigs = snapshot?.node_configs;
  if (!run || !nodeConfigs || Object.keys(nodeConfigs).length === 0) return null;
  return {
    nodeConfigs,
    promptVersions: snapshot.prompt_versions ?? {},
    repetitions: clampInt(snapshot.repetitions || run.repetitions || 1, 1, 10),
    feedbackKeys: (run.evaluators ?? []).map((item) => item.feedback_key).filter(Boolean),
  };
};

type AppliedConfig = {
  drafts: Record<string, NodeDraft>;
  prompts: Record<string, EvalNodePromptVersion[]>;
  evaluatorIds: string[];
  repetitions: number;
};

/** 把「上次运行」的节点变量铺进草稿；拿不到评估器对应关系时退回 run-config 的默认评估器 */
const applyRemembered = (
  remembered: RememberedConfig | null,
  nodes: EvalRunConfigNode[],
  baseDrafts: Record<string, NodeDraft>,
  basePrompts: Record<string, EvalNodePromptVersion[]>,
  config: EvalRunConfig,
): AppliedConfig => {
  const fallback: AppliedConfig = {
    drafts: baseDrafts,
    prompts: basePrompts,
    evaluatorIds: [...(config.evaluator_ids ?? [])],
    repetitions: clampInt(config.repetitions ?? 1, 1, 10),
  };
  if (!remembered) return fallback;
  const drafts = { ...baseDrafts };
  const prompts = { ...basePrompts };
  nodes.forEach((node) => {
    const vars = remembered.nodeConfigs[node.node_id];
    const draft = drafts[node.node_id];
    if (!vars || !draft) return;
    const matched =
      node.model_options.find(
        (option) =>
          option.model === vars.model &&
          option.temperature === vars.temperature &&
          option.max_tokens === vars.max_tokens &&
          option.timeout_s === vars.timeout_s &&
          (option.context_window ?? null) === (vars.context_window ?? null) &&
          (option.top_k ?? null) === (vars.top_k ?? null),
      ) ?? node.model_options.find((option) => option.model === vars.model);
    const promptVersion =
      vars.prompt_version || remembered.promptVersions[node.node_id] || draft.promptVersion;
    let promptList = prompts[node.node_id] ?? [];
    let body = promptList.find((item) => item.version === promptVersion)?.body;
    if (body == null && vars.prompt_body != null) {
      promptList = [
        ...promptList.filter((item) => item.version !== promptVersion),
        {
          version: promptVersion,
          body: vars.prompt_body,
          is_current: false,
          source: "上次运行",
          created_by: "",
          created_at: null,
        },
      ];
      prompts[node.node_id] = promptList;
      body = vars.prompt_body;
    }
    drafts[node.node_id] = {
      optionValue: matched?.value ?? draft.optionValue,
      temperature: String(vars.temperature ?? draft.temperature),
      max_tokens: String(vars.max_tokens ?? draft.max_tokens),
      timeout_s: String(vars.timeout_s ?? draft.timeout_s),
      context_window: String(vars.context_window ?? draft.context_window),
      top_k: String(vars.top_k ?? draft.top_k),
      reasoning_effort: String(vars.reasoning_effort ?? draft.reasoning_effort),
      promptVersion: body != null ? promptVersion : draft.promptVersion,
      promptBody: body ?? draft.promptBody,
    };
  });
  const optionByKey = new Map(
    (config.evaluator_options ?? []).map((option) => [option.feedback_key, option.id]),
  );
  const evaluatorIds = Array.from(
    new Set(
      remembered.feedbackKeys
        .map((key) => optionByKey.get(key))
        .filter((id): id is string => Boolean(id)),
    ),
  );
  return {
    drafts,
    prompts,
    evaluatorIds: evaluatorIds.length > 0 ? evaluatorIds : fallback.evaluatorIds,
    repetitions: remembered.repetitions || fallback.repetitions,
  };
};

export type WizardSubmit = {
  evaluatorIds: string[];
  repetitions: number;
  temperature: string;
  nodeConfigs: Record<string, EvalConfigNodeVars>;
  snapshotId: number | null;
};

type Props = {
  caseId: string;
  caseName: string;
  config: EvalRunConfig | null;
  loading: boolean;
  error: string;
  submitting: boolean;
  onClose: () => void;
  onReload: () => void;
  onSubmit: (result: WizardSubmit) => void;
};

export default function EvalRunWizard({
  caseId,
  caseName,
  config,
  loading,
  error,
  submitting,
  onClose,
  onReload,
  onSubmit,
}: Props) {
  const [nodes, setNodes] = useState<EvalRunConfigNode[]>(() => normalizeNodes(config));
  const [drafts, setDrafts] = useState<Record<string, NodeDraft>>(() => initDrafts(normalizeNodes(config)));
  const [localPrompts, setLocalPrompts] = useState<Record<string, EvalNodePromptVersion[]>>(() =>
    initPrompts(normalizeNodes(config)),
  );
  const [evaluatorIds, setEvaluatorIds] = useState<string[]>(() => [...(config?.evaluator_ids ?? [])]);
  const [repetitions, setRepetitions] = useState(() =>
    clampInt(config?.repetitions ?? 1, 1, 10),
  );
  const [snapshots, setSnapshots] = useState<EvalConfigSnapshot[]>(() => config?.snapshots ?? []);
  /** 这次从哪儿开始配："" = 当前生效配置；"last" = 上次运行配置；其余 = 快照 id 字符串 */
  const [configSource, setConfigSource] = useState("");
  const rememberedRef = useRef<RememberedConfig | null>(null);
  const [rememberedReady, setRememberedReady] = useState(false);
  const [stepIndex, setStepIndex] = useState(0);
  const [saveOpen, setSaveOpen] = useState(false);
  const [snapshotName, setSnapshotName] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "delete" | "prompt">("");
  const [wizardError, setWizardError] = useState("");
  const [snapshotNotice, setSnapshotNotice] = useState("");

  // 先看这份用例上次跑的时候用了什么配置；拿不到就回落当前生效值
  useEffect(() => {
    let cancelled = false;
    setRememberedReady(false);
    api
      .getEvalCaseRunHistory(caseId, 5)
      .then((resp) => {
        if (cancelled) return;
        rememberedRef.current = rememberedFromRun((resp.runs ?? [])[0]);
      })
      .catch(() => {
        rememberedRef.current = null;
      })
      .finally(() => {
        if (!cancelled) setRememberedReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, [caseId]);

  // 配置和「上次运行配置」都到齐了再填默认值
  useEffect(() => {
    if (!config || !rememberedReady) return;
    const nextNodes = normalizeNodes(config);
    setNodes(nextNodes);
    const applied = applyRemembered(
      rememberedRef.current,
      nextNodes,
      initDrafts(nextNodes),
      initPrompts(nextNodes),
      config,
    );
    setDrafts(applied.drafts);
    setLocalPrompts(applied.prompts);
    setEvaluatorIds(applied.evaluatorIds);
    setRepetitions(applied.repetitions);
    setSnapshots(config.snapshots ?? []);
    setConfigSource(rememberedRef.current ? "last" : "");
    setStepIndex(0);
  }, [config, rememberedReady]);

  // 运行配置里没带快照时，单独再取一次
  useEffect(() => {
    if (!config || (config.snapshots?.length ?? 0) > 0) return;
    let cancelled = false;
    api
      .getEvalRunConfigSnapshots()
      .then((resp) => {
        if (!cancelled) setSnapshots(resp.snapshots ?? []);
      })
      .catch(() => {
        /* 快照读不到不影响单次测试 */
      });
    return () => {
      cancelled = true;
    };
  }, [config]);

  const evaluatorOptions = config?.evaluator_options ?? [];
  /** 规则评分器与模型评分器分开选：规则可一次全选，模型按需挑 */
  const ruleEvaluators = evaluatorOptions.filter((item) => item.type === "code");
  const modelEvaluators = evaluatorOptions.filter((item) => item.type !== "code");
  const selectedEvaluators = [...ruleEvaluators, ...modelEvaluators].filter((item) =>
    evaluatorIds.includes(item.id),
  );
  const ruleSelectedCount = ruleEvaluators.filter((item) => evaluatorIds.includes(item.id)).length;
  const modelSelectedCount = modelEvaluators.filter((item) => evaluatorIds.includes(item.id)).length;
  const sourceSnapshot =
    configSource === "" || configSource === "last"
      ? null
      : snapshots.find((item) => String(item.id) === configSource) ?? null;
  const sourceLabel =
    configSource === ""
      ? "当前生效配置"
      : configSource === "last"
        ? "上次运行配置"
        : `快照 · ${sourceSnapshot?.name ?? configSource}`;

  const steps: Array<
    | { kind: "node"; key: string; node: EvalRunConfigNode; group: string }
    | { kind: "nodeEmpty"; key: string; group: string }
    | { kind: "evaluators"; key: string; group: string }
  > = [
    ...(nodes.length > 0
      ? nodes.map((node) => ({
          kind: "node" as const,
          key: node.node_id,
          node,
          group: "节点配置",
        }))
      : [{ kind: "nodeEmpty" as const, key: "nodes-empty", group: "节点配置" }]),
    { kind: "evaluators" as const, key: "evaluators", group: "评估器" },
  ];
  const safeStepIndex = Math.min(stepIndex, steps.length - 1);
  const step = steps[safeStepIndex];

  const selectedVars = (node: EvalRunConfigNode): EvalConfigNodeVars => {
    const draft = drafts[node.node_id];
    if (!draft) {
      return {
        model: node.current.model,
        temperature: node.current.temperature,
        max_tokens: node.current.max_tokens,
        timeout_s: node.current.timeout_s,
        context_window: node.current.context_window ?? null,
        top_k: node.current.top_k ?? null,
        reasoning_effort: node.current.reasoning_effort ?? null,
        prompt_version: node.current_prompt_version,
      };
    }
    const option = node.model_options.find((item) => item.value === draft.optionValue);
    const vars: EvalConfigNodeVars = {
      model: option?.model || node.current.model,
      temperature: numOr(draft.temperature, option?.temperature ?? node.current.temperature),
      max_tokens: numOr(draft.max_tokens, option?.max_tokens ?? node.current.max_tokens),
      timeout_s: numOr(draft.timeout_s, option?.timeout_s ?? node.current.timeout_s),
      context_window: draft.context_window.trim()
        ? Number(draft.context_window)
        : (option?.context_window ?? node.current.context_window ?? null),
      top_k: draft.top_k.trim()
        ? Number(draft.top_k)
        : (option?.top_k ?? node.current.top_k ?? null),
      reasoning_effort: (draft.reasoning_effort ||
        option?.reasoning_effort ||
        node.current.reasoning_effort ||
        null) as EvalConfigNodeVars["reasoning_effort"],
      model_profile_id: option?.model_profile_id ?? null,
      model_snapshot: option?.model_snapshot ?? null,
      prompt_version: draft.promptVersion || node.current_prompt_version,
    };
    const prompt = (localPrompts[node.node_id] ?? []).find((item) => item.version === draft.promptVersion);
    if (prompt && draft.promptBody !== prompt.body) vars.prompt_body = draft.promptBody;
    return vars;
  };

  /** 配置来源只决定节点草稿从哪儿铺底，不影响之后的微调 */
  const applyConfigSource = (next: string) => {
    setConfigSource(next);
    setWizardError("");
    if (next === "") {
      setDrafts(initDrafts(nodes));
      return;
    }
    if (next === "last") {
      if (!config || !rememberedRef.current) {
        setDrafts(initDrafts(nodes));
        return;
      }
      const applied = applyRemembered(
        rememberedRef.current,
        nodes,
        initDrafts(nodes),
        { ...initPrompts(nodes), ...localPrompts },
        config,
      );
      setDrafts(applied.drafts);
      setLocalPrompts(applied.prompts);
      return;
    }
    const snapshot = snapshots.find((item) => String(item.id) === next);
    if (!snapshot) {
      setDrafts(initDrafts(nodes));
      return;
    }
    const nextDrafts: Record<string, NodeDraft> = { ...drafts };
    const nextPrompts: Record<string, EvalNodePromptVersion[]> = { ...localPrompts };
    nodes.forEach((node) => {
      const vars = snapshot.nodes?.[node.node_id];
      const draft = drafts[node.node_id];
      if (!vars || !draft) return;
      const matched =
        node.model_options.find(
          (option) =>
            option.model === vars.model &&
            option.temperature === vars.temperature &&
            option.max_tokens === vars.max_tokens &&
            option.timeout_s === vars.timeout_s,
        ) ?? node.model_options.find((option) => option.model === vars.model);
      let prompts = nextPrompts[node.node_id] ?? [];
      let body = prompts.find((item) => item.version === vars.prompt_version)?.body;
      // 快照里的提示词版本没在当前版本列表里时，用快照正文补一条，正文没有就沿用当前版本
      if (body == null && vars.prompt_body != null) {
        prompts = [
          ...prompts.filter((item) => item.version !== vars.prompt_version),
          {
            version: vars.prompt_version,
            body: vars.prompt_body,
            is_current: false,
            source: "配置快照",
            created_by: "",
            created_at: null,
          },
        ];
        nextPrompts[node.node_id] = prompts;
        body = vars.prompt_body;
      }
      nextDrafts[node.node_id] = {
        ...draft,
        optionValue: matched?.value ?? draft.optionValue,
        temperature: String(vars.temperature ?? draft.temperature),
        max_tokens: String(vars.max_tokens ?? draft.max_tokens),
        timeout_s: String(vars.timeout_s ?? draft.timeout_s),
        promptVersion: body != null ? vars.prompt_version : draft.promptVersion,
        promptBody: body ?? draft.promptBody,
      };
    });
    setDrafts(nextDrafts);
    setLocalPrompts(nextPrompts);
  };

  const saveSnapshot = async () => {
    const name = snapshotName.trim() || fmtDefaultSnapshotName();
    setBusy("save");
    setWizardError("");
    try {
      const resp = await api.createEvalRunConfigSnapshot({
        name,
        nodes: buildNodeConfigs(),
        repetitions,
      });
      setSnapshots((prev) => [resp.snapshot, ...prev]);
      setConfigSource(String(resp.snapshot.id));
      setSnapshotNotice(`已保存：${resp.snapshot.name}`);
      setSaveOpen(false);
      setSnapshotName("");
    } catch (err) {
      setWizardError(err instanceof Error ? err.message : "保存配置快照失败");
    } finally {
      setBusy("");
    }
  };

  const buildNodeConfigs = (): Record<string, EvalConfigNodeVars> => {
    const result: Record<string, EvalConfigNodeVars> = {};
    nodes.forEach((node) => {
      result[node.node_id] = selectedVars(node);
    });
    return result;
  };

  const nodeChanged = (node: EvalRunConfigNode): boolean => {
    const draft = drafts[node.node_id];
    if (!draft) return false;
    const vars = selectedVars(node);
    const prompt = (localPrompts[node.node_id] ?? []).find((item) => item.version === draft.promptVersion);
    const promptChanged =
      draft.promptVersion !== node.current_prompt_version ||
      (prompt != null && draft.promptBody !== prompt.body);
    return (
      vars.model !== node.current.model ||
      vars.temperature !== node.current.temperature ||
      vars.max_tokens !== node.current.max_tokens ||
      vars.timeout_s !== node.current.timeout_s ||
      (vars.context_window ?? null) !== (node.current.context_window ?? null) ||
      (vars.top_k ?? null) !== (node.current.top_k ?? null) ||
      (vars.reasoning_effort ?? null) !== (node.current.reasoning_effort ?? null) ||
      promptChanged
    );
  };

  const updateDraft = (nodeId: string, patch: Partial<NodeDraft>) => {
    setDrafts((prev) => (prev[nodeId] ? { ...prev, [nodeId]: { ...prev[nodeId], ...patch } } : prev));
  };

  const chooseModelOption = (node: EvalRunConfigNode, value: string) => {
    const option = node.model_options.find((item) => item.value === value);
    updateDraft(node.node_id, {
      optionValue: value,
      temperature: String(option?.temperature ?? node.current.temperature ?? ""),
      max_tokens: String(option?.max_tokens ?? node.current.max_tokens ?? ""),
      timeout_s: String(option?.timeout_s ?? node.current.timeout_s ?? ""),
      context_window: String(option?.context_window ?? node.current.context_window ?? ""),
      top_k: String(option?.top_k ?? node.current.top_k ?? ""),
      reasoning_effort: String(
        option?.reasoning_effort ?? node.current.reasoning_effort ?? "",
      ),
    });
  };

  const choosePrompt = (node: EvalRunConfigNode, version: string) => {
    const prompt = (localPrompts[node.node_id] ?? []).find((item) => item.version === version);
    updateDraft(node.node_id, {
      promptVersion: version,
      promptBody: prompt?.body ?? "",
    });
  };

  const toggleEvaluator = (id: string) =>
    setEvaluatorIds((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));

  /** 整块全选/清空：只动这一块，不碰另一块 */
  const setSectionEvaluators = (ids: string[], select: boolean) =>
    setEvaluatorIds((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => (select ? next.add(id) : next.delete(id)));
      return Array.from(next);
    });

  const renderEvaluatorCard = (item: EvalRunConfigEvaluatorOption) => {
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

  const savePrompt = async (node: EvalRunConfigNode) => {
    const draft = drafts[node.node_id];
    if (!draft) return;
    if (!draft.promptBody.trim()) {
      setWizardError("提示词正文不能为空");
      return;
    }
    const prompts = localPrompts[node.node_id] ?? [];
    const version = nextPromptVersion(node.node_id, prompts);
    setBusy("prompt");
    setWizardError("");
    try {
      const resp = await api.createLlmNodePrompt(node.node_id, {
        version,
        body: draft.promptBody,
      });
      const created: EvalNodePromptVersion = {
        version: resp.prompt?.version || version,
        body: resp.prompt?.body || draft.promptBody,
        is_current: Boolean(resp.prompt?.is_current),
        source: "db",
        created_by: resp.prompt?.created_by || "",
        created_at: resp.prompt?.created_at ?? null,
      };
      setLocalPrompts((prev) => ({
        ...prev,
        [node.node_id]: [...(prev[node.node_id] ?? []).filter((item) => item.version !== created.version), created],
      }));
      updateDraft(node.node_id, { promptVersion: created.version, promptBody: created.body });
    } catch (err) {
      setWizardError(err instanceof Error ? err.message : "保存提示词版本失败");
    } finally {
      setBusy("");
    }
  };

  const goNext = () => setStepIndex((prev) => Math.min(prev + 1, steps.length - 1));
  const goPrev = () => setStepIndex((prev) => Math.max(prev - 1, 0));

  const submit = () => {
    // 配置来源只决定草稿从哪儿铺底，最终跑的是逐节点微调后的 node_configs
    onSubmit({
      // 内置默认评估器的 default:<key> 伪 id 后端已支持，直接传即可（取消勾选哪几个就只跑哪几个）
      evaluatorIds: [...evaluatorIds],
      repetitions,
      temperature: "",
      nodeConfigs: buildNodeConfigs(),
      snapshotId: null,
    });
  };

  const removeSnapshot = async (id: number) => {
    const ok = window.confirm("删掉这份配置快照？");
    if (!ok) return;
    setBusy("delete");
    setWizardError("");
    try {
      await api.deleteEvalRunConfigSnapshot(id);
      setSnapshots((prev) => prev.filter((item) => item.id !== id));
      if (configSource === String(id)) {
        setConfigSource("");
        setDrafts(initDrafts(nodes));
      }
      setSnapshotNotice("");
    } catch (err) {
      setWizardError(err instanceof Error ? err.message : "删除配置快照失败");
    } finally {
      setBusy("");
    }
  };

  const stepLabel = (item: (typeof steps)[number]) =>
    item.kind === "node" ? item.node.name : item.kind === "nodeEmpty" ? "节点配置" : "评估器";

  const renderStepButton = (item: (typeof steps)[number], index: number) => (
    <button
      type="button"
      key={item.key}
      className={`evc-wz__step${index === safeStepIndex ? " is-active" : ""}${
        index < safeStepIndex ? " is-done" : ""
      }`}
      onClick={() => setStepIndex(index)}
    >
      <span className="evc-wz__stepno">{index + 1}</span>
      <span className="evc-wz__steplabel">{stepLabel(item)}</span>
    </button>
  );

  const nodeStep = step?.kind === "node" ? step.node : null;
  const nodeDraft = nodeStep ? drafts[nodeStep.node_id] : null;
  const promptList = nodeStep ? localPrompts[nodeStep.node_id] ?? [] : [];
  const promptSelected = nodeStep && nodeDraft
    ? promptList.find((item) => item.version === nodeDraft.promptVersion) ?? null
    : null;
  const bodyDirty = Boolean(nodeDraft && promptSelected && nodeDraft.promptBody !== promptSelected.body);
  const lastStep = safeStepIndex === steps.length - 1;
  /** 任一节点改了正文还没存版本：先存版本再往下走，避免这次运行用的其实是旧版本 */
  const anyPromptUnsaved = nodes.some((node) => {
    const draft = drafts[node.node_id];
    if (!draft) return false;
    const prompt = (localPrompts[node.node_id] ?? []).find((item) => item.version === draft.promptVersion);
    return Boolean(prompt && draft.promptBody !== prompt.body);
  });

  /** 首次打开：等当前生效配置与上次运行配置都读完再渲染，避免默认值闪一下 */
  const initializing = loading || !rememberedReady;

  return (
    <div className="evc-modal" role="dialog" aria-modal="true" aria-label="单次测试配置">
      <div className="evc-modal__mask" onClick={onClose} />
      <div className="evc-modal__card evc-modal__card--wide">
        <header className="evc-modal__head">
          <div>
            <h3>单次测试</h3>
            <span className="evc-muted">
              {caseId} · {caseName}
            </span>
          </div>
          <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onClose}>
            关闭
          </button>
        </header>

        <div className="evc-modal__body">
          {initializing ? <SkeletonForm rows={5} label="读取配置" /> : null}
          {error ? <p className="evc-error">{error}</p> : null}
          {wizardError ? <p className="evc-error">{wizardError}</p> : null}
          {!loading && !config ? (
            <div className="evc-block__foot">
              <button type="button" className="adm-btn adm-btn--sm" onClick={onReload}>
                重新读取
              </button>
            </div>
          ) : null}

          <div className="evc-wz" hidden={initializing}>
            <aside className="evc-wz__steps" aria-label="配置步骤">
              {steps.map((item, index) => (
                <Fragment key={item.key}>
                  {index === 0 || steps[index - 1].group !== item.group ? (
                    <span className="evc-wz__group">{item.group}</span>
                  ) : null}
                  {renderStepButton(item, index)}
                </Fragment>
              ))}
            </aside>

            <main className="evc-wz__main">
              {step?.kind === "nodeEmpty" ? (
                <div className="evc-wz__page">
                  <header className="evc-wz__pagehead">
                    <h4>第 {safeStepIndex + 1} 步 · 节点配置</h4>
                  </header>
                  <p className="evc-muted">暂无可选配置</p>
                </div>
              ) : null}
              {step?.kind === "node" && nodeStep && nodeDraft ? (
                <div className="evc-wz__page">
                  <header className="evc-wz__pagehead">
                    <h4>
                      第 {safeStepIndex + 1} 步 · {nodeStep.name}
                    </h4>
                    <span className="evc-mono">{nodeStep.node_id}</span>
                    <span className="evc-spacer" />
                    {nodeChanged(nodeStep) ? (
                      <span className="evc-chip">与当前配置不同</span>
                    ) : null}
                  </header>

                  <div className="evc-wz__source">
                    <label className="evc-pick evc-wz__sourcepick">
                      <span>配置来源</span>
                      <select
                        className="adm-input"
                        value={configSource}
                        onChange={(event) => applyConfigSource(event.target.value)}
                      >
                        <option value="">当前生效配置</option>
                        {rememberedRef.current ? (
                          <option value="last">上次运行配置</option>
                        ) : null}
                        {snapshots.map((item) => (
                          <option key={item.id} value={String(item.id)}>
                            快照 · {item.name} · {item.repetitions} 轮
                          </option>
                        ))}
                      </select>
                    </label>
                    <span className="evc-spacer" />
                    {sourceSnapshot ? (
                      <>
                        <span className="evc-chip">来自快照：{sourceSnapshot.name}</span>
                        <button
                          type="button"
                          className="evc-linkbtn"
                          onClick={() => void removeSnapshot(sourceSnapshot.id)}
                          disabled={busy === "delete"}
                        >
                          删除这份快照
                        </button>
                      </>
                    ) : null}
                    <button
                      type="button"
                      className="evc-linkbtn"
                      onClick={() => {
                        setSaveOpen((prev) => !prev);
                        setSnapshotName((prev) => prev || fmtDefaultSnapshotName());
                      }}
                    >
                      保存为配置快照
                    </button>
                    {snapshotNotice ? <span className="evc-chip">{snapshotNotice}</span> : null}
                  </div>

                  {saveOpen ? (
                    <div className="evc-wz__savebar">
                      <label className="evc-pick">
                        <span>快照名</span>
                        <input
                          className="adm-input"
                          value={snapshotName}
                          onChange={(event) => setSnapshotName(event.target.value)}
                        />
                      </label>
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--primary"
                        onClick={() => void saveSnapshot()}
                        disabled={busy === "save"}
                      >
                        {busy === "save" ? "保存中…" : "保存"}
                      </button>
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--ghost"
                        onClick={() => setSaveOpen(false)}
                      >
                        取消
                      </button>
                    </div>
                  ) : null}

                  <section className="evc-wz__block">
                    <div className="evc-wz__blockhead">
                      <span className="evc-wz__label">模型设置</span>
                      <span className="evc-spacer" />
                      {nodeStep.model_options.length === 0 ? (
                        <span className="evc-muted">暂无可选配置</span>
                      ) : null}
                    </div>
                    <div className="evc-wz__inputs">
                      <label className="evc-pick">
                        <span>配置</span>
                        <select
                          className="adm-input"
                          value={nodeDraft.optionValue}
                          disabled={nodeStep.model_options.length === 0}
                          onChange={(event) => chooseModelOption(nodeStep, event.target.value)}
                        >
                          {nodeStep.model_options.length === 0 ? (
                            <option value="">暂无可选配置</option>
                          ) : null}
                          {nodeStep.model_options.map((option) => (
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
                            nodeStep.model_options.find((item) => item.value === nodeDraft.optionValue)
                              ?.model ||
                            nodeStep.current.model ||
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
                          value={nodeDraft.temperature}
                          onChange={(event) =>
                            updateDraft(nodeStep.node_id, { temperature: event.target.value })
                          }
                        />
                      </label>
                      <label className="evc-pick">
                        <span>max_tokens</span>
                        <input
                          className="adm-input"
                          type="number"
                          min="1"
                          step="64"
                          value={nodeDraft.max_tokens}
                          onChange={(event) =>
                            updateDraft(nodeStep.node_id, { max_tokens: event.target.value })
                          }
                        />
                      </label>
                      <label className="evc-pick">
                        <span>超时（秒）</span>
                        <input
                          className="adm-input"
                          type="number"
                          min="1"
                          step="5"
                          value={nodeDraft.timeout_s}
                          onChange={(event) =>
                            updateDraft(nodeStep.node_id, { timeout_s: event.target.value })
                          }
                        />
                      </label>
                      <label className="evc-pick">
                        <span>上下文窗口</span>
                        <input
                          className="adm-input"
                          type="number"
                          min="0"
                          step="1000"
                          placeholder="留空跟随配置"
                          value={nodeDraft.context_window}
                          onChange={(event) =>
                            updateDraft(nodeStep.node_id, {
                              context_window: event.target.value,
                            })
                          }
                        />
                      </label>
                      <label className="evc-pick">
                        <span>top_k</span>
                        <input
                          className="adm-input"
                          type="number"
                          min="0"
                          max="1000"
                          placeholder="留空默认"
                          value={nodeDraft.top_k}
                          onChange={(event) =>
                            updateDraft(nodeStep.node_id, { top_k: event.target.value })
                          }
                        />
                      </label>
                      <label className="evc-pick">
                        <span>思考强度</span>
                        <select
                          className="adm-input"
                          value={nodeDraft.reasoning_effort}
                          onChange={(event) =>
                            updateDraft(nodeStep.node_id, {
                              reasoning_effort: event.target.value,
                            })
                          }
                        >
                          <option value="">跟随配置</option>
                          <option value="off">关闭</option>
                          <option value="low">低</option>
                          <option value="medium">中</option>
                          <option value="high">高</option>
                        </select>
                      </label>
                    </div>
                  </section>

                  <section className="evc-wz__block">
                    <div className="evc-wz__blockhead">
                      <span className="evc-wz__label">提示词设置</span>
                      <span className="evc-spacer" />
                      <a
                        className="evc-linkbtn"
                        href="/admin/developer/model"
                        target="_blank"
                        rel="noreferrer"
                      >
                        在「开发 · 模型配置」里编辑 ↗
                      </a>
                    </div>
                    <div className="evc-wz__promptbar">
                      <label className="evc-pick">
                        <span>版本</span>
                        <select
                          className="adm-input"
                          value={nodeDraft.promptVersion}
                          disabled={promptList.length === 0}
                          onChange={(event) => choosePrompt(nodeStep, event.target.value)}
                        >
                          {promptList.length === 0 ? (
                            <option value="">暂无可选提示词</option>
                          ) : null}
                          {promptList.map((prompt) => (
                            <option key={prompt.version} value={prompt.version}>
                              {prompt.version}
                              {prompt.is_current ? " · 当前生效" : ""}
                            </option>
                          ))}
                        </select>
                      </label>
                      <span className="evc-spacer" />
                      {bodyDirty ? (
                        <div className="evc-wz__promptacts">
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--primary"
                            onClick={() => void savePrompt(nodeStep)}
                            disabled={busy === "prompt" || !nodeDraft.promptBody.trim()}
                          >
                            {busy === "prompt" ? "保存中…" : "保存为新版本"}
                          </button>
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--ghost"
                            onClick={() =>
                              updateDraft(nodeStep.node_id, {
                                promptBody: promptSelected?.body ?? "",
                              })
                            }
                          >
                            还原
                          </button>
                          <span className="evc-chip evc-chip--warn">未保存</span>
                        </div>
                      ) : null}
                    </div>
                    <textarea
                      className="adm-input evc-wz__prompt"
                      spellCheck={false}
                      value={nodeDraft.promptBody}
                      disabled={promptList.length === 0}
                      placeholder={promptList.length === 0 ? "暂无可选配置" : ""}
                      onChange={(event) =>
                        updateDraft(nodeStep.node_id, { promptBody: event.target.value })
                      }
                    />
                  </section>
                </div>
              ) : null}

              {step?.kind === "evaluators" ? (
                <div className="evc-wz__page">
                  <header className="evc-wz__pagehead">
                    <h4>第 {safeStepIndex + 1} 步 · 评估器</h4>
                    <span className="evc-spacer" />
                    <span className="evc-muted">
                      来源：{EVALUATOR_SOURCE_LABEL[config?.evaluator_source ?? ""] ?? "—"}
                    </span>
                  </header>

                  {evaluatorOptions.length === 0 ? (
                    <p className="evc-muted">暂无可选评估器。</p>
                  ) : (
                    <>
                      {config?.evaluator_source === "explicit" ? null : (
                        <p className="evc-muted">未勾选时按默认评估器执行</p>
                      )}

                      {ruleEvaluators.length > 0 ? (
                        <section className="evc-wz__block">
                          <div className="evc-wz__blockhead">
                            <span className="evc-wz__label">规则评分器</span>
                            <span className="evc-chip">
                              已选 {ruleSelectedCount}/{ruleEvaluators.length}
                            </span>
                            <span className="evc-spacer" />
                            <button
                              type="button"
                              className="evc-linkbtn"
                              onClick={() =>
                                setSectionEvaluators(
                                  ruleEvaluators.map((item) => item.id),
                                  true,
                                )
                              }
                              disabled={ruleSelectedCount === ruleEvaluators.length}
                            >
                              全选
                            </button>
                            <button
                              type="button"
                              className="evc-linkbtn"
                              onClick={() =>
                                setSectionEvaluators(
                                  ruleEvaluators.map((item) => item.id),
                                  false,
                                )
                              }
                              disabled={ruleSelectedCount === 0}
                            >
                              清空
                            </button>
                          </div>
                          <div className="evc-evalcards">
                            {ruleEvaluators.map((item) => renderEvaluatorCard(item))}
                          </div>
                        </section>
                      ) : null}

                      {modelEvaluators.length > 0 ? (
                        <section className="evc-wz__block">
                          <div className="evc-wz__blockhead">
                            <span className="evc-wz__label">模型评分器</span>
                            <span className="evc-chip">
                              已选 {modelSelectedCount}/{modelEvaluators.length}
                            </span>
                            <span className="evc-spacer" />
                            <button
                              type="button"
                              className="evc-linkbtn"
                              onClick={() =>
                                setSectionEvaluators(
                                  modelEvaluators.map((item) => item.id),
                                  true,
                                )
                              }
                              disabled={modelSelectedCount === modelEvaluators.length}
                            >
                              全选
                            </button>
                            <button
                              type="button"
                              className="evc-linkbtn"
                              onClick={() =>
                                setSectionEvaluators(
                                  modelEvaluators.map((item) => item.id),
                                  false,
                                )
                              }
                              disabled={modelSelectedCount === 0}
                            >
                              清空
                            </button>
                          </div>
                          <div className="evc-evalcards">
                            {modelEvaluators.map((item) => renderEvaluatorCard(item))}
                          </div>
                        </section>
                      ) : null}
                    </>
                  )}

                  <section className="evc-wz__block">
                    <div className="evc-wz__round">
                      <label className="evc-pick">
                        <span title="同一用例跑几遍；每遍独立跑 agent 并由所有裁判各判一次">轮次</span>
                        <select
                          className="adm-input"
                          value={repetitions}
                          onChange={(event) =>
                            setRepetitions(clampInt(Number(event.target.value), 1, 10))
                          }
                        >
                          {Array.from({ length: 10 }, (_, index) => index + 1).map((count) => (
                            <option key={count} value={count}>
                              {count}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                  </section>
                </div>
              ) : null}
            </main>
          </div>
        </div>

        <footer className="evc-modal__foot">
          {anyPromptUnsaved ? <span className="evc-muted">有提示词未保存</span> : null}
          <span className="evc-spacer" />
          <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={onClose}>
            取消
          </button>
          {initializing ? null : (
            <>
              {safeStepIndex > 0 ? (
                <button type="button" className="adm-btn adm-btn--sm" onClick={goPrev}>
                  上一步
                </button>
              ) : null}
              {lastStep ? (
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--primary"
                  onClick={submit}
                  disabled={submitting || anyPromptUnsaved}
                  title={anyPromptUnsaved ? "先保存提示词版本" : undefined}
                >
                  {submitting ? "启动中…" : "开始测试"}
                </button>
              ) : (
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--primary"
                  onClick={goNext}
                  disabled={anyPromptUnsaved}
                  title={anyPromptUnsaved ? "先保存提示词版本" : undefined}
                >
                  下一步
                </button>
              )}
            </>
          )}
        </footer>
      </div>
    </div>
  );
}
