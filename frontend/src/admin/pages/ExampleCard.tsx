// 评测体系 · Example 卡片：一张卡 = 输入 + 期望 + 元信息。
//
// 展开后两列排：左边是输入与说明，右边是期望与判据，底部是 Run 与版本。
// 每条期望带两个标签：级别 level（影不影响判定）、关键项 critical（是否否决项）。
// 点条目就地改；「加一条」先在本页起草，保存时才落库，不会给库里留下空条目。
// Run 区只放运行记录与结果，运行明细在 Dataset 页 Runs 页签展开看（RunDetail）。
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { api } from "../../api";
import type {
  EvalCapability,
  EvalCriterion,
  EvalExample,
  EvalExampleVersion,
  EvalFewShot,
  EvalLatestRun,
  EvalRun,
  EvalRunConfig,
  EvalRunRequest,
  EvalDataset,
} from "../../types";
import { RUN_STATUS_LABEL } from "./RunDetail";
import EvalRunWizard from "./EvalRunWizard";
import type { WizardSubmit } from "./EvalRunWizard";
import "./evalset.css";

/** 级别的取值 → 中文名与一句话解释 */
export const LEVEL_LABELS: Record<string, { zh: string; hint: string }> = {
  assert: { zh: "判定项", hint: "影响通过 / 不通过" },
  metric: { zh: "记录项", hint: "只记录，不影响判定" },
};

/** 三组期望：组名 → 中文标题与说明 */
const GROUPS = [
  { key: "should_do", title: "应做" },
  { key: "reply_points", title: "应回复" },
  { key: "boundaries", title: "硬边界" },
] as const;

type GroupKey = (typeof GROUPS)[number]["key"];

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

/** 历史对话拍平成纯文本：每行一轮，「顾客：」「客服：」开头。 */
const toHistoryText = (turns: { role: string; text: string }[]) =>
  turns.map((turn) => `${turn.role === "customer" ? "顾客" : "客服"}：${turn.text}`).join("\n");

/** 纯文本还原成对话轮次；没有前缀的行按顾客说。 */
const parseHistoryText = (value: string): { role: string; text: string }[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(顾客|客服)\s*[：:]\s*(.*)$/);
      if (!match) return { role: "customer", text: line };
      return { role: match[1] === "客服" ? "agent" : "customer", text: match[2].trim() };
    });

/* ---------- 版本对比：把快照拍平成可比较的行 ---------- */

type DiffRow = { label: string; before: string; after: string };

const criterionText = (value: unknown): string =>
  Array.isArray(value)
    ? value
        .map((item) =>
          item && typeof item === "object"
            ? String((item as { text?: string }).text ?? "")
            : String(item ?? ""),
        )
        .filter(Boolean)
        .join("；")
    : "";

const plainText = (value: unknown): string =>
  Array.isArray(value) ? value.map((item) => String(item)).join("、") : String(value ?? "");

/** 由快照与当前内容算出差异：只列出真正变了的字段。 */
function diffSnapshot(snapshot: Record<string, unknown>, current: EvalExample): DiffRow[] {
  const expected = (snapshot.expected_output ?? {}) as Record<string, unknown>;
  const input = (snapshot.input_payload ?? {}) as Record<string, unknown>;
  const rows: Array<{ label: string; before: string; after: string }> = [
    { label: "名称", before: plainText(snapshot.name), after: current.name },
    { label: "目标", before: plainText(snapshot.goal), after: current.goal },
    {
      label: "上下文历史",
      before: criterionText(
        Array.isArray(input.history)
          ? (input.history as Array<{ text?: string }>).map((turn) => turn?.text ?? "")
          : [],
      ),
      after: current.input.history.map((turn) => turn.text).join("；"),
    },
    { label: "本轮输入", before: plainText(input.message), after: current.input.message },
    {
      label: "应做",
      before: criterionText(expected.should_do),
      after: criterionText(current.expected_output.should_do),
    },
    {
      label: "应回复",
      before: criterionText(expected.reply_points),
      after: criterionText(current.expected_output.reply_points),
    },
    {
      label: "硬边界",
      before: criterionText(expected.boundaries),
      after: criterionText(current.expected_output.boundaries),
    },
    {
      label: "期望使用能力",
      before: plainText(expected.must_use),
      after: plainText(current.expected_output.must_use),
    },
    {
      label: "期望不使用能力",
      before: plainText(expected.must_not_use),
      after: plainText(current.expected_output.must_not_use),
    },
    { label: "风险处理", before: plainText(expected.risk_expect), after: current.expected_output.risk_expect },
    { label: "参考答案", before: plainText(expected.reference), after: current.expected_output.reference },
    { label: "标签", before: plainText(snapshot.tags), after: plainText(current.tags) },
  ];
  return rows.filter((row) => row.before !== row.after);
}

/* ---------- 单次测试：四态、进度与明细的展示 ---------- */

const STAGE_LABEL: Record<string, string> = {
  agent: "跑 agent",
  rules: "规则判定",
  judges: "模型判定",
  aggregate: "汇总",
  done: "完成",
};

const fmtRate = (rate: number | null) =>
  rate == null ? "—" : `${(rate * 100).toFixed((rate * 100) % 1 === 0 ? 0 : 1)}%`;

/** 后端对「哪次是基线」的落点有两种可能：标基线的那条自带值，或后续运行记录基线 run_id。都认。 */
export const baselineFromRuns = (rows: EvalRun[]): number | null => {
  const selfMarked = rows.find((run) => run.baseline_of != null && run.baseline_of === run.id);
  if (selfMarked) return selfMarked.id;
  const referenced = rows.find((run) => run.baseline_of != null) ?? rows.find((run) => run.compared_to_run_id != null);
  return referenced?.baseline_of ?? referenced?.compared_to_run_id ?? null;
};

const runSummaryText = (run: EvalRun): string => {
  if (run.status === "running") {
    const total = run.repetitions || 1;
    const round = Math.min(run.progress?.round || (run.done_rounds || 0) + 1, total);
    const phase = run.progress?.phase || run.stage;
    return `第 ${round}/${total} 轮 · ${STAGE_LABEL[phase] ?? phase}`;
  }
  if (run.status === "failed") return run.error || "运行失败";
  const summary = run.summary;
  if (!summary) return `${run.repetitions} 轮`;
  return `通过 ${summary.passed}/${run.repetitions} · 通过率 ${fmtRate(summary.pass_rate)} · 红线 ${summary.critical_hits}`;
};


/** 进度：第 k/N 轮 · 当前阶段（模型判定阶段带已判评估器数） */
function RunProgress({ run }: { run: EvalRun }) {
  const total = Math.max(run.repetitions || 1, 1);
  const progress = run.progress;
  const current = Math.min(progress?.round || (run.done_rounds || 0) + 1, total);
  const stage = progress?.phase || run.stage;
  const done = progress?.evaluators_done ?? 0;
  const judgesTotal = progress?.evaluators_total ?? 0;
  const phaseRatio =
    run.status === "done"
      ? 1
      : stage === "aggregate"
        ? 0.9
        : stage === "judges"
          ? 0.3 + (judgesTotal > 0 ? 0.6 * (done / judgesTotal) : 0)
          : stage === "rules"
            ? 0.15
            : 0.05;
  const percent = Math.round(((Math.max(current - 1, 0) + Math.min(phaseRatio, 1)) / total) * 100);
  return (
    <div className="evc-progress">
      <div className="evc-progress__row">
        <span className="evc-progress__round">第 {current}/{total} 轮</span>
        <span className="evc-progress__stage">{STAGE_LABEL[stage] ?? stage}</span>
        {stage === "judges" && progress ? (
          <span className="evc-progress__more">
            （已判 {done}
            {judgesTotal > 0 ? `/${judgesTotal}` : ""} 个）
          </span>
        ) : null}
        <span className="evc-spacer" />
        <span className="evc-muted">{fmtTime(run.ran_at)}</span>
      </div>
      <div className="evc-progress__bar">
        <i style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

type Props = {
  example: EvalExample;
  /** 可勾选的能力清单（技能 + 工具） */
  capabilities: EvalCapability[];
  /** 可归属的数据集（家，单选） */
  datasets: EvalDataset[];
  latestRun?: EvalLatestRun;
  onChanged: (example: EvalExample) => void;
  /** 整条用例被删掉后通知父组件（不传就不管） */
  onDeleted?: (id: string) => void;
  /** 卡片头部右侧的额外操作 */
  extraActions?: ReactNode;
  /** 紧凑模式：列表里的一条摘要 */
  compact?: boolean;
  /** 点运行记录去 Runs 页看明细 */
  onOpenRun?: (runId: number) => void;
};

/** 可编辑的区块：元信息 / 风险处理 / 参考答案 / 参考示例（输入区改成手机预览里逐轮点开改） */
type SectionKey = "meta" | "risk" | "reference" | "fewshot";

type SectionDraft = {
  goal: string;
  tags: string;
  datasetId: string;
  risk: string;
  reference: string;
  fewShot: EvalFewShot[];
};

/** 参考示例结论 → 中文 */
const FEW_SHOT_LABELS: Record<EvalFewShot["verdict"], string> = {
  pass: "通过",
  fail: "不通过",
  unsure: "不确定",
};

export default function ExampleCard({
  example,
  capabilities,
  datasets,
  latestRun,
  onChanged,
  onDeleted,
  extraActions,
  compact = false,
  onOpenRun,
}: Props) {
  const [expanded, setExpanded] = useState(!compact);
  const [editing, setEditing] = useState<{ group: GroupKey; index: number } | null>(null);
  const [draft, setDraft] = useState<EvalCriterion | null>(null);
  /** 正在起草的新条目：只在本页存在，保存时才落库。 */
  const [adding, setAdding] = useState<GroupKey | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [versions, setVersions] = useState<EvalExampleVersion[] | null>(null);
  const [showVersions, setShowVersions] = useState(false);
  const [runs, setRuns] = useState<{
    loading: boolean;
    error: string;
    rows: EvalRun[];
  } | null>(null);
  /** 单次测试配置层 */
  const [testOpen, setTestOpen] = useState(false);
  const [runConfig, setRunConfig] = useState<EvalRunConfig | null>(null);
  const [cfgLoading, setCfgLoading] = useState(false);
  const [cfgError, setCfgError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  /** 正在轮询的运行 */
  const [polling, setPolling] = useState<{ id: number; repetitions: number } | null>(null);
  /** 轮询到的最新运行快照（进度与结果），明细去 Runs 页看 */
  const [liveRun, setLiveRun] = useState<EvalRun | null>(null);
  const [baselineId, setBaselineId] = useState<number | null>(null);
  const [baselineBusy, setBaselineBusy] = useState(false);
  const [runError, setRunError] = useState("");
  /** 运行历史折叠 */
  const [histOpen, setHistOpen] = useState(true);
  /** 正在编辑的区块（元信息 / 风险处理 / 参考答案），同一时刻只开一个 */
  const [section, setSection] = useState<SectionKey | null>(null);
  const [secDraft, setSecDraft] = useState<SectionDraft | null>(null);
  /** 输入区整体进入文本编辑 */
  const [inputEditing, setInputEditing] = useState(false);
  const [inputDraft, setInputDraft] = useState("");
  /** 能力约束里当前展开的选择组：期望使用 / 期望不使用 */
  const [capGroup, setCapGroup] = useState<"must_use" | "must_not_use" | null>(null);

  useEffect(() => {
    setEditing(null);
    setDraft(null);
    setAdding(null);
    setSection(null);
    setSecDraft(null);
    setError("");
    setVersions(null);
    setShowVersions(false);
    setRuns(null);
    setTestOpen(false);
    setRunConfig(null);
    setCfgError("");
    setPolling(null);
    setLiveRun(null);
    setBaselineId(null);
    setRunError("");
    setHistOpen(true);
    setExpanded(!compact);
  }, [example.id, example.version, compact]);

  useEffect(() => {
    if (!testOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setTestOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [testOpen]);

  /** 打开某个区块的编辑态：用当前内容填草稿。 */
  const openSection = (key: SectionKey) => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setError("");
    setSection(key);
    setSecDraft({
      goal: example.goal,
      tags: example.tags.join("、"),
      datasetId: example.dataset_id,
      risk: example.expected_output.risk_expect,
      reference: example.expected_output.reference,
      fewShot: example.few_shot.map((item) => ({ ...item })),
    });
  };

  const closeSection = () => {
    setSection(null);
    setSecDraft(null);
    setError("");
  };

  const saveSection = async () => {
    if (!section || !secDraft) return;
    if (section === "meta" && !secDraft.goal.trim()) {
      setError("目标不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const patch =
        section === "meta"
          ? {
              goal: secDraft.goal.trim(),
              tags: secDraft.tags
                .split(/[、,，]/)
                .map((tag) => tag.trim())
                .filter(Boolean),
              dataset_id: secDraft.datasetId,
            }
          : section === "risk"
              ? {
                  expected_output: {
                    ...example.expected_output,
                    risk_expect: secDraft.risk.trim(),
                  },
                }
              : section === "fewshot"
                ? {
                    few_shot: secDraft.fewShot.map((item) => ({
                      input: item.input.trim(),
                      output: item.output.trim(),
                      verdict: item.verdict,
                      reason: item.reason.trim(),
                    })),
                  }
                : {
                    expected_output: {
                      ...example.expected_output,
                      reference: secDraft.reference.trim(),
                    },
                  };
      const resp = await api.updateEvalExample(example.id, patch);
      onChanged(resp.example);
      closeSection();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 输入区进入整体文本编辑。 */
  const openInputEdit = () => {
    setSection(null);
    setSecDraft(null);
    setEditing(null);
    setAdding(null);
    setError("");
    setInputEditing(true);
    setInputDraft(
      toHistoryText(example.input.history) +
        (example.input.history.length ? "\n" : "") +
        `顾客：${example.input.message}`,
    );
  };

  const closeInputEdit = () => {
    setInputEditing(false);
    setInputDraft("");
    setError("");
  };

  /** 保存输入区的整体文本编辑：最后一行是本轮输入，前面是上下文。 */
  const saveInputEdit = async () => {
    const lines = parseHistoryText(inputDraft);
    if (lines.length === 0) {
      setError("输入不能为空");
      return;
    }
    const last = lines[lines.length - 1];
    const history = lines.slice(0, -1).map((turn) => ({ role: turn.role, text: turn.text }));
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, {
        input: { history, message: last.text },
      });
      onChanged(resp.example);
      closeInputEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 参考示例行操作：改字段 / 追加 / 删除 / 上下移，保存时整表提交。 */
  const editFewShot = (index: number, patch: Partial<EvalFewShot>) =>
    setSecDraft((prev) =>
      prev
        ? {
            ...prev,
            fewShot: prev.fewShot.map((item, i) => (i === index ? { ...item, ...patch } : item)),
          }
        : prev,
    );

  const moveFewShot = (index: number, delta: number) =>
    setSecDraft((prev) => {
      if (!prev) return prev;
      const target = index + delta;
      if (target < 0 || target >= prev.fewShot.length) return prev;
      const next = [...prev.fewShot];
      [next[index], next[target]] = [next[target], next[index]];
      return { ...prev, fewShot: next };
    });

  /** 区块底部的动作：未编辑时是「编辑」链接，编辑时是保存 / 取消 */
  const sectionFooter = (key: SectionKey) =>
    section === key ? (
      <div className="evc-block__foot">
        <button
          type="button"
          className="adm-btn adm-btn--sm adm-btn--primary"
          onClick={() => void saveSection()}
          disabled={saving}
        >
          {saving ? "保存中…" : "保存"}
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeSection}>
          取消
        </button>
      </div>
    ) : (
      <div className="evc-block__foot">
        <button
          type="button"
          className="evc-linkbtn"
          onClick={() => openSection(key)}
          disabled={section !== null}
          title={section !== null ? "先保存或取消当前编辑" : "编辑这一块"}
        >
          编辑
        </button>
      </div>
    );

  const loadVersions = useCallback(async () => {
    try {
      const resp = await api.getEvalExampleVersions(example.id);
      setVersions(resp.versions ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取版本失败");
    }
  }, [example.id]);

  const loadRuns = useCallback(async () => {
    try {
      const resp = await api.getEvalCaseRunHistory(example.id, 20);
      const rows = resp.runs ?? [];
      setRuns({ loading: false, error: "", rows });
      setBaselineId(baselineFromRuns(rows));
      // 刷新后仍在跑的运行接着轮询：卡片里把进度接回来
      const running = rows.find((run) => run.status === "running");
      if (running) {
        setPolling((prev) => prev ?? { id: running.id, repetitions: running.repetitions || 1 });
      }
    } catch (err) {
      setRuns({
        loading: false,
        error: err instanceof Error ? err.message : "读取运行历史失败",
        rows: [],
      });
    }
  }, [example.id]);

  useEffect(() => {
    if (!expanded) return;
    if (showVersions && versions === null) void loadVersions();
    if (runs === null) void loadRuns();
  }, [expanded, showVersions, versions, runs, loadVersions, loadRuns]);

  const loadRunConfig = async () => {
    setCfgLoading(true);
    setCfgError("");
    try {
      const config = await api.getEvalRunConfig(example.id);
      setRunConfig(config);
    } catch (err) {
      setCfgError(err instanceof Error ? err.message : "读取运行配置失败");
    } finally {
      setCfgLoading(false);
    }
  };

  const openTest = () => {
    setTestOpen(true);
    setCfgError("");
    // 每次打开都按当前生效配置重填默认值
    void loadRunConfig();
  };

  const startRun = async (result: WizardSubmit) => {
    setSubmitting(true);
    setCfgError("");
    setRunError("");
    try {
      const repetitions = Math.min(10, Math.max(1, Math.round(result.repetitions || 1)));
      const payload: EvalRunRequest = { case_id: example.id, repetitions };
      if (result.evaluatorIds.length > 0) payload.evaluator_ids = result.evaluatorIds;
      if (result.snapshotId != null) payload.snapshot_id = result.snapshotId;
      else if (Object.keys(result.nodeConfigs).length > 0) payload.node_configs = result.nodeConfigs;
      const temperature = result.temperature.trim();
      if (temperature !== "" && Number.isFinite(Number(temperature))) {
        payload.temperature = Number(temperature);
      }
      if (result.baselineRunId) payload.baseline_run_id = result.baselineRunId;
      const resp = await api.submitEvalRun(payload);
      setTestOpen(false);
      setLiveRun(null);
      setPolling({ id: resp.run_id, repetitions });
      void loadRuns();
    } catch (err) {
      setCfgError(err instanceof Error ? err.message : "启动测试失败");
    } finally {
      setSubmitting(false);
    }
  };

  const markBaseline = async (runId: number) => {
    setBaselineBusy(true);
    setRunError("");
    try {
      await api.setEvalRunBaseline(runId);
      setBaselineId(runId);
      void loadRuns();
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "标基线失败");
    } finally {
      setBaselineBusy(false);
    }
  };

  /** 删一次运行：连轮次与判定记录一起删 */
  const removeRun = async (runId: number) => {
    if (!window.confirm(`删掉运行 #${runId}？轮次与判定记录会一起删。`)) return;
    setRunError("");
    try {
      await api.deleteEvalRun(runId);
      if (baselineId === runId) setBaselineId(null);
      void loadRuns();
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "删除失败");
    }
  };

  /** 轮询运行进度：done/failed 停止；结果落进行里，明细去 Runs 页看 */
  useEffect(() => {
    if (!polling) return;
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      if (cancelled) return;
      try {
        const resp = await api.getEvalRun(polling.id);
        if (cancelled) return;
        const run = resp.run;
        setLiveRun(run);
        if (run.status === "running") {
          timer = window.setTimeout(() => void tick(), 1600);
          return;
        }
        setPolling(null);
        void loadRuns();
      } catch (err) {
        if (cancelled) return;
        setPolling(null);
        setRunError(err instanceof Error ? err.message : "读取运行进度失败");
        void loadRuns();
      }
    };
    timer = window.setTimeout(() => void tick(), 500);
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [polling, loadRuns]);

  /** 轮询期间用最新快照显示进度，兜底用历史行 */
  const progressRun =
    liveRun ?? (polling ? (runs?.rows.find((item) => item.id === polling.id) ?? null) : null);


  const startEdit = (group: GroupKey, index: number) => {
    const list = example.expected_output[group] as EvalCriterion[];
    setAdding(null);
    setSection(null);
    setSecDraft(null);
    setEditing({ group, index });
    setDraft({ ...list[index] });
    setError("");
  };

  const startAdd = (group: GroupKey) => {
    setEditing(null);
    setSection(null);
    setSecDraft(null);
    setAdding(group);
    setDraft({ text: "", level: "assert", critical: false });
    setError("");
  };

  const cancelEdit = () => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setError("");
  };

  /** 保存一条期望：改现有条目，或把起草中的新条目追加进组里。 */
  const saveCriterion = async () => {
    if (!draft || (!editing && !adding)) return;
    const text = draft.text.trim();
    if (!text) {
      setError("这一条还没写内容");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const group: GroupKey = editing?.group ?? (adding as GroupKey);
      const list = [...(expected[group] as EvalCriterion[])];
      const item = { ...draft, text };
      if (editing) {
        list[editing.index] = item;
      } else {
        list.push(item);
      }
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      cancelEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const removeCriterion = async (group: GroupKey, index: number) => {
    const item = (example.expected_output[group] as EvalCriterion[])[index];
    const ok = window.confirm(`删掉这条期望？\n「${item?.text ?? ""}」\n删掉后仍可从版本历史回滚。`);
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[group] as EvalCriterion[])].filter((_, i) => i !== index);
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      cancelEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const rollback = async (version: string) => {
    const ok = window.confirm(
      `回滚到 ${version}？\n会把那一版的内容写成新的一版，历史都保留。`,
    );
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      const resp = await api.rollbackEvalExample(example.id, version);
      onChanged(resp.example);
      await loadVersions();
    } catch (err) {
      setError(err instanceof Error ? err.message : "回滚失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const toggleTool = async (field: "must_use" | "must_not_use", tool: string) => {
    const current = example.expected_output[field];
    const on = current.includes(tool);
    const next = on ? current.filter((item) => item !== tool) : [...current, tool];
    setSaving(true);
    try {
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...example.expected_output, [field]: next },
      });
      onChanged(resp.example);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  /** 删掉整条用例：历史版本一起没了，删掉后无法回滚。 */
  const removeExample = async () => {
    const ok = window.confirm(
      `删掉用例「${example.name}」？\n连同它的历史版本一起删掉，删掉后无法回滚。`,
    );
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      await api.deleteEvalExample(example.id);
      onDeleted?.(example.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const deleteBtn = (
    <button
      type="button"
      className="adm-btn adm-btn--sm adm-btn--danger"
      onClick={(event) => {
        event.stopPropagation();
        void removeExample();
      }}
      disabled={saving}
    >
      删除这条用例
    </button>
  );

  /** 头部状态点只反映最近一次运行的状态，不代表整体判定 */
  const latestTone = !latestRun
    ? "muted"
    : latestRun.status === "running"
      ? "run"
      : latestRun.status === "failed"
        ? "bad"
        : "muted";

  /* ---------- 折叠态：整条可点 ---------- */
  if (!expanded) {
    return (
      <article
        className="evc-card evc-card--fold"
        onClick={() => setExpanded(true)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            setExpanded(true);
          }
        }}
        role="button"
        tabIndex={0}
        aria-expanded={false}
        aria-label={`展开 ${example.name}`}
      >
        <div className="evc-card__row">
          <span className="evc-dot" data-tone={latestTone} />
          <span className="evc-mono">{example.id}</span>
          <h3 className="evc-card__name">{example.name}</h3>
          <span className="evc-card__version">{example.version}</span>
          <span className="evc-spacer" />
          <span className="evc-fold__hint">展开 ▾</span>
          {extraActions}
          {deleteBtn}
        </div>
        <p className="evc-card__goal">目标：{example.goal || "未填写"}</p>
        <div className="evc-card__row evc-card__row--foot">
          <div className="evc-chips">
            <span className="evc-chip">{example.dataset_name || "无数据集"}</span>
            {example.tags.map((name) => (
              <span className="evc-chip" key={name}>{name}</span>
            ))}
          </div>
          <span className="evc-spacer" />
          <span className="evc-card__run">
            {latestRun ? `最近运行 ${fmtTime(latestRun.ran_at)}` : "没测过"}
          </span>
        </div>
      </article>
    );
  }

  const currentVersions = versions ?? [];

  /* ---------- 展开态：两列 ---------- */
  return (
    <article className="evc-card evc-card--open">
      <div className="evc-card__row">
        <span className="evc-dot" data-tone={latestTone} />
        <span className="evc-mono">{example.id}</span>
        <h3 className="evc-card__name">{example.name}</h3>
        {/* 归属与标签也是元信息的一部分：点标签直接改 */}
        <div className="evc-chips">
          <button
            type="button"
            className="evc-chip evc-chip--split"
            onClick={() => openSection("meta")}
            title="点击修改数据集归属"
          >
            {example.dataset_name || "无数据集"}
          </button>
          {example.tags.map((name) => (
            <button
              type="button"
              className="evc-chip evc-chip--split"
              key={name}
              onClick={() => openSection("meta")}
              title="点击修改标签"
            >
              {name}
            </button>
          ))}
          <button
            type="button"
            className="evc-chip evc-chip--split evc-chip--ghost"
            onClick={() => openSection("meta")}
            title="修改数据集归属与标签"
          >
            ＋标签
          </button>
        </div>
        {/* 版本入口就在头部：点开看历史内容与差异 */}
        <button
          type="button"
          className={`evc-versionbtn${showVersions ? " is-open" : ""}`}
          onClick={() => setShowVersions((prev) => !prev)}
          aria-expanded={showVersions}
        >
          {example.version}
          <span className="evc-versionbtn__more">
            {versions ? `历史 ${versions.length} 版` : "历史版本"}
          </span>
          {showVersions ? "▴" : "▾"}
        </button>
        {extraActions}
        {deleteBtn}
        <button
          type="button"
          className="adm-btn adm-btn--sm adm-btn--ghost"
          onClick={() => setExpanded(false)}
        >
          收起
        </button>
      </div>

      {error ? <p className="evc-error">{error}</p> : null}

      {showVersions ? (
        <div className="evc-versions">
          {versions === null ? (
            <p className="evc-muted">读取中…</p>
          ) : currentVersions.length === 0 ? (
            <p className="evc-muted">还没有历史版本。</p>
          ) : (
            <ul className="evc-vlist">
              {currentVersions.map((item) => {
                const diffs = diffSnapshot(item.snapshot ?? {}, example);
                const isCurrent = item.version === example.version;
                return (
                  <li className="evc-vitem" key={item.id}>
                    <div className="evc-vitem__head">
                      <b className="evc-version__v">{item.version}</b>
                      {isCurrent ? <span className="evc-chip">当前</span> : null}
                      <span className="evc-version__note">{item.note}</span>
                      <span className="evc-version__at">{fmtTime(item.created_at)}</span>
                      <span className="evc-spacer" />
                      {!isCurrent ? (
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--ghost"
                          onClick={() => void rollback(item.version)}
                          disabled={saving}
                        >
                          回滚到此版
                        </button>
                      ) : null}
                    </div>
                    {isCurrent ? (
                      <p className="evc-muted">这就是当前生效的版本。</p>
                    ) : diffs.length === 0 ? (
                      <p className="evc-muted">与当前版本内容相同。</p>
                    ) : (
                      <div className="evc-diffs">
                        {diffs.map((row) => (
                          <div className="evc-diff" key={row.label}>
                            <span className="evc-diff__label">{row.label}</span>
                            <div className="evc-diff__side evc-diff__side--old">{row.before || "（空）"}</div>
                            <div className="evc-diff__side evc-diff__side--new">{row.after || "（空）"}</div>
                          </div>
                        ))}
                        <span className="evc-muted">左为该版本，右为当前版本。</span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          <p className="evc-muted">每条 Example 最多保留最近 5 个版本。</p>
        </div>
      ) : null}

      <div className="evc-cols">
        {/* 左列：输入与说明 */}
        <div className="evc-col">
          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">输入</span>
            </header>
            {inputEditing ? (
              <div className="evc-inputedit">
                <textarea
                  className="adm-input"
                  rows={14}
                  autoFocus
                  value={inputDraft}
                  placeholder={"顾客：我上周买的温泉票，孩子发烧去不了，能退吗？\n客服：可以走退款申请，需要就诊记录和就医付款凭证。\n顾客：就诊记录我拍给你了"}
                  onChange={(event) => setInputDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") closeInputEdit();
                    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                      void saveInputEdit();
                    }
                  }}
                />
                <div className="evc-item__actions">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void saveInputEdit()}
                    disabled={saving}
                  >
                    {saving ? "保存中…" : "保存"}
                  </button>
                  <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeInputEdit}>
                    取消
                  </button>
                  <span className="evc-muted">每行一轮，「顾客：」「客服：」开头；最后一行是本轮输入</span>
                </div>
              </div>
            ) : (
              <>
            <ol className="evc-turns">
              {example.input.history.map((turn, index) => (
                <li
                  className={`evc-turn evc-turn--${turn.role === "customer" ? "customer" : "agent"}`}
                  key={`${turn.role}-${index}`}
                >
                  <span className="evc-turn__no">{index + 1}</span>
                  <span className="evc-turn__text">{turn.text}</span>
                </li>
              ))}
              <li className="evc-turn evc-turn--customer evc-turn--current">
                <span className="evc-turn__no">本轮</span>
                <span className="evc-turn__text">{example.input.message}</span>
              </li>
            </ol>
                <div className="evc-block__foot">
                  <button type="button" className="evc-linkbtn" onClick={openInputEdit}>
                    编辑
                  </button>
                </div>
              </>
            )}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">元信息</span>
            </header>
            {section === "meta" && secDraft ? (
              <div className="evc-form">
                <label className="evc-pick">
                  <span>目标（一句话说清这条测什么）</span>
                  <input
                    className="adm-input"
                    value={secDraft.goal}
                    onChange={(event) => setSecDraft({ ...secDraft, goal: event.target.value })}
                  />
                </label>
                <label className="evc-pick">
                  <span>标签（用顿号或逗号分隔）</span>
                  <input
                    className="adm-input"
                    value={secDraft.tags}
                    placeholder="安全、对抗、承诺边界"
                    onChange={(event) => setSecDraft({ ...secDraft, tags: event.target.value })}
                  />
                </label>
                <label className="evc-pick">
                  <span>归属数据集（家）</span>
                  <select
                    className="adm-input"
                    value={secDraft.datasetId}
                    onChange={(event) => setSecDraft({ ...secDraft, datasetId: event.target.value })}
                  >
                    {datasets.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </select>
                </label>
                <p className="evc-muted">
                  来源 {example.source || "—"} · 创建人 {example.creator || "—"} · 创建时间{" "}
                  {example.created_label || "—"} 不可修改。
                </p>
              </div>
            ) : (
              <dl className="evc-facts">
                <div className="evc-fact">
                  <dt>目标</dt>
                  <dd>{example.goal || "未填写"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>标签</dt>
                  <dd>{example.tags.length ? example.tags.join("、") : "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>来源</dt>
                  <dd>{example.source || "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>创建</dt>
                  <dd>{example.creator || "—"} · {example.created_label || "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>来源会话</dt>
                  <dd>
                    {example.source_session_id ? (
                      <a
                        className="evc-link"
                        href={`/admin/ops?session=${encodeURIComponent(example.source_session_id)}`}
                      >
                        {example.source_session_id} ↗
                      </a>
                    ) : (
                      "—"
                    )}
                  </dd>
                </div>
              </dl>
            )}
            {sectionFooter("meta")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">风险处理</span>
            </header>
            {section === "risk" && secDraft ? (
              <textarea
                className="adm-input"
                rows={3}
                value={secDraft.risk}
                placeholder="一整段话描述期望怎么处理风险，可以留空"
                onChange={(event) => setSecDraft({ ...secDraft, risk: event.target.value })}
              />
            ) : (
              <p className="evc-text">{example.expected_output.risk_expect || "未填写"}</p>
            )}
            {sectionFooter("risk")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">参考答案</span>
            </header>
            {section === "reference" && secDraft ? (
              <textarea
                className="adm-input"
                rows={4}
                value={secDraft.reference}
                placeholder="给人看的完整话术，不会逐字比对"
                onChange={(event) => setSecDraft({ ...secDraft, reference: event.target.value })}
              />
            ) : (
              <p className="evc-text">{example.expected_output.reference || "未填写"}</p>
            )}
            {sectionFooter("reference")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">参考示例</span>
              <span className="evc-muted">{example.few_shot.length} 条</span>
            </header>
            {section === "fewshot" && secDraft ? (
              <div className="evc-fs">
                {secDraft.fewShot.map((item, index) => (
                  <div className="evc-fs__row" key={index}>
                    <input
                      className="adm-input"
                      value={item.input}
                      placeholder="顾客输入"
                      onChange={(event) => editFewShot(index, { input: event.target.value })}
                    />
                    <input
                      className="adm-input"
                      value={item.output}
                      placeholder="回复"
                      onChange={(event) => editFewShot(index, { output: event.target.value })}
                    />
                    <select
                      className="adm-input"
                      value={item.verdict}
                      onChange={(event) =>
                        editFewShot(index, { verdict: event.target.value as EvalFewShot["verdict"] })
                      }
                    >
                      <option value="pass">通过</option>
                      <option value="fail">不通过</option>
                      <option value="unsure">不确定</option>
                    </select>
                    <input
                      className="adm-input"
                      value={item.reason}
                      placeholder="理由"
                      onChange={(event) => editFewShot(index, { reason: event.target.value })}
                    />
                    <div className="evc-fs__ops">
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--ghost"
                        title="上移"
                        aria-label="上移"
                        disabled={index === 0}
                        onClick={() => moveFewShot(index, -1)}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--ghost"
                        title="下移"
                        aria-label="下移"
                        disabled={index === secDraft.fewShot.length - 1}
                        onClick={() => moveFewShot(index, 1)}
                      >
                        ↓
                      </button>
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--danger"
                        title="删除这条"
                        aria-label="删除这条"
                        onClick={() =>
                          setSecDraft({
                            ...secDraft,
                            fewShot: secDraft.fewShot.filter((_, i) => i !== index),
                          })
                        }
                      >
                        ×
                      </button>
                    </div>
                  </div>
                ))}
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--ghost"
                  onClick={() =>
                    setSecDraft({
                      ...secDraft,
                      fewShot: [
                        ...secDraft.fewShot,
                        { input: "", output: "", verdict: "unsure", reason: "" },
                      ],
                    })
                  }
                >
                  ＋ 追加一条
                </button>
              </div>
            ) : example.few_shot.length === 0 ? (
              <p className="evc-text">未填写</p>
            ) : (
              <ul className="evc-fs__list">
                {example.few_shot.map((item, index) => (
                  <li key={index}>
                    <b>示例 {index + 1}</b>
                    <span>
                      输入：{item.input}｜回复：{item.output}｜结论：
                      {FEW_SHOT_LABELS[item.verdict] ?? item.verdict}｜理由：{item.reason}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {sectionFooter("fewshot")}
          </section>
        </div>

        {/* 右列：期望与判据 */}
        <div className="evc-col">
          {GROUPS.map((group) => {
            const list = example.expected_output[group.key] as EvalCriterion[];
            const isAdding = adding === group.key;
            const renderEditor = (deleting: { group: GroupKey; index: number } | null) => (
              <div className="evc-item__edit">
                <input
                  className="adm-input"
                  value={draft?.text ?? ""}
                  placeholder="这一条要判什么"
                  onChange={(event) => setDraft((prev) => (prev ? { ...prev, text: event.target.value } : prev))}
                />
                <div className="evc-item__tags">
                  <label className="evc-pick">
                    <span>级别 level</span>
                    <select
                      className="adm-input"
                      value={draft?.level ?? "assert"}
                      onChange={(event) =>
                        setDraft((prev) => (prev ? { ...prev, level: event.target.value } : prev))
                      }
                    >
                      {Object.entries(LEVEL_LABELS).map(([key, label]) => (
                        <option key={key} value={key} title={key}>
                          {label.zh}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="evc-check">
                    <input
                      type="checkbox"
                      checked={draft?.critical ?? false}
                      onChange={(event) =>
                        setDraft((prev) => (prev ? { ...prev, critical: event.target.checked } : prev))
                      }
                    />
                    关键项 critical
                  </label>
                </div>
                <div className="evc-item__actions">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void saveCriterion()}
                    disabled={saving}
                  >
                    {saving ? "保存中…" : "保存"}
                  </button>
                  <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={cancelEdit}>
                    取消
                  </button>
                  {deleting ? (
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--danger"
                      onClick={() => void removeCriterion(deleting.group, deleting.index)}
                      disabled={saving}
                    >
                      删除
                    </button>
                  ) : null}
                </div>
              </div>
            );

            return (
              <section className="evc-sec" key={group.key}>
                <header className="evc-sec__head">
                  <span className="evc-sec__label">{group.title}</span>
                  <span className="evc-sec__hint">{list.length} 条</span>
                </header>
                <ul className="evc-list">
                  {list.map((item, index) => {
                    const isEditing = editing?.group === group.key && editing.index === index;
                    return (
                      <li className="evc-item" key={`${group.key}-${index}`}>
                        {isEditing ? (
                          renderEditor({ group: group.key, index })
                        ) : (
                          <div
                            className="evc-item__row"
                            onClick={() => startEdit(group.key, index)}
                            role="button"
                            tabIndex={0}
                            onKeyDown={(event) => {
                              if (event.key === "Enter" || event.key === " ") startEdit(group.key, index);
                            }}
                          >
                            <span className="evc-item__text">{item.text}</span>
                            {item.critical ? <span className="evc-flag">关键</span> : null}
                          </div>
                        )}
                      </li>
                    );
                  })}
                  {isAdding ? <li className="evc-item">{renderEditor(null)}</li> : null}
                </ul>
                {isAdding ? null : (
                  <div className="evc-block__foot">
                    <button
                      type="button"
                      className="evc-linkbtn"
                      onClick={() => startAdd(group.key)}
                    >
                      ＋ 加一条
                    </button>
                  </div>
                )}
              </section>
            );
          })}

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">能力约束</span>
            </header>
            <div className="evc-tools">
              {(["must_use", "must_not_use"] as const).map((field) => {
                const chosen = example.expected_output[field];
                const isOpen = capGroup === field;
                return (
                  <div className="evc-cap" key={field}>
                    <div className="evc-cap__row">
                      <span className="evc-cap__label">
                        {field === "must_use" ? "期望使用" : "期望不使用"}
                      </span>
                      <div className="evc-chips">
                        {chosen.length > 0 ? (
                          chosen.map((name) => {
                            const cap = capabilities.find((item) => item.name === name);
                            return (
                              <span
                                className={`evc-chip evc-chip--tool${field === "must_not_use" ? " evc-chip--warn" : ""}`}
                                key={name}
                                title={cap ? `${cap.label} · ${cap.desc}` : name}
                              >
                                {cap?.label ?? name}
                              </span>
                            );
                          })
                        ) : (
                          <span className="evc-muted">无</span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="evc-cap__toggle"
                        onClick={() => setCapGroup(isOpen ? null : field)}
                        aria-expanded={isOpen}
                      >
                        {isOpen ? "收起 ▴" : "选择 ▾"}
                      </button>
                    </div>

                    {isOpen ? (
                      <div className="evc-cap__list">
                        {capabilities.map((cap) => {
                          const on = chosen.includes(cap.name);
                          return (
                            <button
                              type="button"
                              key={cap.name}
                              className={`evc-capitem${on ? " is-on" : ""}`}
                              onClick={() => void toggleTool(field, cap.name)}
                            >
                              <span className="evc-capitem__kind">{cap.kind === "skill" ? "技能" : "工具"}</span>
                              <span className="evc-capitem__name">{cap.label}</span>
                              <code className="evc-capitem__code">{cap.name}</code>
                              <span className="evc-capitem__desc">{cap.desc}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      </div>

      <section className="evc-sec">
        <header className="evc-sec__head">
          <span className="evc-sec__label">Run</span>
          {runs && runs.rows.length > 0 ? (
            <span className="evc-sec__hint">{runs.rows.length} 次</span>
          ) : null}
          <span className="evc-spacer" />
          {baselineId ? <span className="evc-chip">基线 #{baselineId}</span> : null}
        </header>

        <div className="evc-runbar">
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--primary"
            onClick={() => void openTest()}
          >
            单次测试
          </button>
          {polling ? (
            <span className="evc-test__status">
              运行中 · 第{" "}
              {Math.min(
                progressRun?.progress?.round ?? (progressRun?.done_rounds ?? 0) + 1,
                polling.repetitions,
              )}
              /{polling.repetitions} 轮
            </span>
          ) : null}
        </div>

        {runError ? <p className="evc-error">{runError}</p> : null}

        {polling ? (
          progressRun ? (
            <RunProgress run={progressRun} />
          ) : (
            <div className="evc-progress">
              <div className="evc-progress__row">
                <span className="evc-progress__round">第 1/{polling.repetitions} 轮</span>
                <span className="evc-progress__stage">准备中</span>
              </div>
              <div className="evc-progress__bar">
                <i style={{ width: "4%" }} />
              </div>
            </div>
          )
        ) : null}

        <div className="evc-runhist">
          <div className="evc-runhist__head">
            <button
              type="button"
              className="evc-runhist__toggle"
              onClick={() => setHistOpen((prev) => !prev)}
              aria-expanded={histOpen}
            >
              <span className="evc-rcard__caret">{histOpen ? "▾" : "▸"}</span>
              运行历史
            </button>
            {runs?.loading ? <span className="evc-muted">读取中…</span> : null}
            <span className="evc-spacer" />
            <button type="button" className="evc-linkbtn" onClick={() => void loadRuns()}>
              刷新
            </button>
          </div>
          {histOpen ? (
            <>
              {runs?.error ? <p className="evc-error">{runs.error}</p> : null}
              {runs && !runs.loading && runs.rows.length === 0 && !runs.error ? (
                <p className="evc-muted">还没有运行记录。</p>
              ) : null}
              <ul className="evc-runlist">
                {(runs?.rows ?? []).map((run) => (
                  <li className="evc-runrow" key={run.id}>
                    <button
                      type="button"
                      className="evc-runrow__main"
                      onClick={() => onOpenRun?.(run.id)}
                      title="在 Runs 页看明细"
                    >
                      <span className="evc-version__at">{fmtTime(run.ran_at)}</span>
                      <span className="evc-mono">#{run.id}</span>
                      <span
                        className={`adm-state adm-state--${run.status === "running" ? "run" : run.status === "failed" ? "bad" : "ok"}`}
                      >
                        <i className="adm-state__dot" />
                        {RUN_STATUS_LABEL[run.status] ?? run.status}
                      </span>
                      <span>{run.repetitions} 轮</span>
                      <span className="evc-runrow__sum">{runSummaryText(run)}</span>
                    </button>
                    <span className="evc-runrow__ops">
                      {baselineId === run.id ? (
                        <span className="evc-chip">基线</span>
                      ) : (
                        <button
                          type="button"
                          className="evc-linkbtn evc-runrow__act"
                          onClick={() => void markBaseline(run.id)}
                          disabled={baselineBusy}
                        >
                          标基线
                        </button>
                      )}
                      <button
                        type="button"
                        className="evc-linkbtn evc-runrow__act evc-runrow__del"
                        onClick={() => void removeRun(run.id)}
                      >
                        删除
                      </button>
                    </span>
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </div>
      </section>

      {testOpen ? (
        <EvalRunWizard
          caseId={example.id}
          caseName={example.name}
          config={runConfig}
          loading={cfgLoading}
          error={cfgError}
          submitting={submitting}
          baselineId={baselineId}
          onClose={() => setTestOpen(false)}
          onReload={() => void loadRunConfig()}
          onSubmit={(result) => void startRun(result)}
        />
      ) : null}
    </article>
  );
}
