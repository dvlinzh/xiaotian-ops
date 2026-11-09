// 运营中心 · Dataset：Example 表格 + Run 记录 + Version 版本。
// 术语对齐 LangSmith：
//   Dataset  一组 Example 的集合；Example 一条可编辑的评测样例（输入 + 期望行为）；
//   Run      把一条 Example 真跑一次；Version  Example 的版本号，保存一次长一版。
// 数据来源：后端 Dataset/Example API（datasets / datasets/{id}/examples / examples/{id}）。
// Run 相关全部走真实接口（run-case、cases/{id}/runs、runs），没有记录就显示空态，不造假数据。
import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api";
import type {
  EvalCaseLatestRun,
  EvalCaseRun,
  EvalDataset,
  EvalExample,
  EvalExamplePatch,
  EvalRunResult,
} from "../../types";
import "./evalset.css";

type Tab = "example" | "run" | "version";
type HistoryTurn = { role: string; text: string };

type Snapshot = {
  name: string;
  goal: string;
  tags: string[];
  history: HistoryTurn[];
  message: string;
  shouldDo: string[];
  shouldReply: string;
  hardBoundaries: string[];
  riskExpect: string;
  mustUse: string[];
  mustNotUse: string[];
  reference: string;
  category: string;
  difficulty: string;
  risk: string;
  source: string;
};

type VersionEntry = { version: string; at: string; note: string; snapshot: Snapshot };

type Drafts = {
  name: string;
  goal: string;
  history: string;
  message: string;
  shouldDo: string;
  shouldReply: string;
  hardBoundaries: string;
  riskExpect: string;
  mustUse: string;
  mustNotUse: string;
  reference: string;
};

type RunsState = { loading: boolean; error: string; runs: EvalCaseRun[] };

const PAGE_SIZE = 10;

const splitLines = (value: string) =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

const splitTags = (value: string) =>
  value
    .split(/[、,，\s]+/)
    .map((tag) => tag.trim())
    .filter(Boolean);

const roleLabel = (role: string) =>
  role === "customer" || role === "user" ? "顾客" : role === "agent" || role === "bot" ? "客服" : role;

const historyToText = (history: HistoryTurn[]) =>
  history.map((turn) => `${roleLabel(turn.role)}：${turn.text}`).join("\n");

const textToHistory = (value: string): HistoryTurn[] =>
  splitLines(value).map((line) => {
    const matched = /^(顾客|客服|user|bot)\s*[：:]\s*(.*)$/.exec(line);
    const role = matched && (matched[1] === "顾客" || matched[1] === "user") ? "customer" : "agent";
    return { role, text: matched ? matched[2] : line };
  });

const verdictTone = (verdict: string) =>
  verdict === "通过" ? "ok" : verdict === "不通过" ? "bad" : "muted";

const scoreTone = (run?: EvalCaseLatestRun) => {
  if (!run) return "none";
  if (run.score != null) return run.score >= 80 ? "ok" : run.score >= 60 ? "warn" : "bad";
  return run.verdict === "通过" ? "ok" : run.verdict === "不通过" ? "bad" : "unknown";
};

const runTone = (run: EvalCaseRun) =>
  run.verdict === "通过" ? "ok" : run.verdict === "不通过" ? "bad" : "muted";

const riskTone = (risk: string) => (risk === "高" ? "bad" : risk === "中" ? "warn" : "muted");

const fmtTime = (iso: string | null) => {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

const caseStatus = (run: EvalCaseLatestRun | undefined, hasStash: boolean) => {
  if (hasStash) return "有暂存";
  if (!run) return "未测";
  if (scoreTone(run) === "bad") return "需关注";
  if (run.verdict === "无法判定") return "待复核";
  return "正常";
};

function snapshotOf(item: EvalExample): Snapshot {
  return {
    name: item.name,
    goal: item.goal,
    tags: item.tags,
    history: item.input.history,
    message: item.input.message,
    shouldDo: item.expected_output.should_do,
    shouldReply: item.expected_output.should_reply,
    hardBoundaries: item.expected_output.hard_boundaries,
    riskExpect: item.expected_output.risk_expect,
    mustUse: item.expected_output.must_use,
    mustNotUse: item.expected_output.must_not_use,
    reference: item.expected_output.reference,
    category: item.category,
    difficulty: item.difficulty,
    risk: item.risk,
    source: item.source,
  };
}

/** 快照 → 后端 PATCH 入参（字段名照后端契约） */
function patchOf(snap: Snapshot): EvalExamplePatch {
  return {
    name: snap.name,
    goal: snap.goal,
    tags: snap.tags,
    category: snap.category,
    difficulty: snap.difficulty,
    risk: snap.risk,
    source: snap.source,
    input: { history: snap.history, message: snap.message },
    expected_output: {
      should_do: snap.shouldDo,
      should_reply: snap.shouldReply,
      hard_boundaries: snap.hardBoundaries,
      risk_expect: snap.riskExpect,
      must_use: snap.mustUse,
      must_not_use: snap.mustNotUse,
      reference: snap.reference,
    },
  };
}

const SNAPSHOT_FIELDS: { key: keyof Snapshot; label: string }[] = [
  { key: "name", label: "名称" },
  { key: "goal", label: "目标" },
  { key: "tags", label: "类型标签" },
  { key: "history", label: "上下文历史" },
  { key: "message", label: "本轮输入" },
  { key: "shouldDo", label: "应做" },
  { key: "shouldReply", label: "应回复" },
  { key: "hardBoundaries", label: "硬边界" },
  { key: "riskExpect", label: "风险处理" },
  { key: "mustUse", label: "期望使用能力" },
  { key: "mustNotUse", label: "禁用能力" },
  { key: "reference", label: "参考答案" },
  { key: "category", label: "分类" },
  { key: "difficulty", label: "难度" },
  { key: "risk", label: "风险" },
  { key: "source", label: "来源" },
];

const snapshotText = (value: unknown): string => {
  if (value == null) return "—";
  if (Array.isArray(value)) {
    if (value.length === 0) return "空";
    return value
      .map((entry) =>
        typeof entry === "object" && entry !== null && "text" in (entry as Record<string, unknown>)
          ? `${roleLabel(String((entry as Record<string, unknown>).role))}：${String(
              (entry as Record<string, unknown>).text,
            )}`
          : String(entry),
      )
      .join("\n");
  }
  const text = String(value);
  return text.trim() ? text : "空";
};

function toDrafts(item: EvalExample): Drafts {
  return {
    name: item.name,
    goal: item.goal,
    history: historyToText(item.input.history),
    message: item.input.message,
    shouldDo: item.expected_output.should_do.join("\n"),
    shouldReply: item.expected_output.should_reply,
    hardBoundaries: item.expected_output.hard_boundaries.join("\n"),
    riskExpect: item.expected_output.risk_expect,
    mustUse: item.expected_output.must_use.join("、"),
    mustNotUse: item.expected_output.must_not_use.join("、"),
    reference: item.expected_output.reference,
  };
}

/** 字符级差异高亮：返回「历史版本」与「当前版本」的红底片段 */
function highlightDiff(before: string, after: string): { before: ReactNode[]; after: ReactNode[] } {
  const a = Array.from(before);
  const b = Array.from(after);
  if (a.length * b.length > 400000) {
    return {
      before: [<mark className="evs-diff__mark evs-diff__mark--old">{before || "空"}</mark>],
      after: [<mark className="evs-diff__mark evs-diff__mark--new">{after || "空"}</mark>],
    };
  }
  const dp: number[][] = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = 1; i <= a.length; i += 1) {
    for (let j = 1; j <= b.length; j += 1) {
      dp[i][j] = a[i - 1] === b[j - 1] ? dp[i - 1][j - 1] + 1 : Math.max(dp[i - 1][j], dp[i][j - 1]);
    }
  }
  const beforeParts: { text: string; changed: boolean }[] = [];
  const afterParts: { text: string; changed: boolean }[] = [];
  let i = a.length;
  let j = b.length;
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && a[i - 1] === b[j - 1]) {
      beforeParts.unshift({ text: a[i - 1], changed: false });
      afterParts.unshift({ text: b[j - 1], changed: false });
      i -= 1;
      j -= 1;
    } else if (i > 0 && (j === 0 || dp[i - 1][j] >= dp[i][j - 1])) {
      beforeParts.unshift({ text: a[i - 1], changed: true });
      i -= 1;
    } else {
      afterParts.unshift({ text: b[j - 1], changed: true });
      j -= 1;
    }
  }
  const render = (parts: { text: string; changed: boolean }[], side: "old" | "new") => {
    const nodes: ReactNode[] = [];
    let plain = "";
    parts.forEach((part, index) => {
      if (!part.changed) {
        plain += part.text;
        return;
      }
      if (plain) {
        nodes.push(<span key={`p-${side}-${index}`}>{plain}</span>);
        plain = "";
      }
      nodes.push(
        <mark key={`m-${side}-${index}`} className={`evs-diff__mark evs-diff__mark--${side}`}>
          {part.text}
        </mark>,
      );
    });
    if (plain) nodes.push(<span key={`p-${side}-end`}>{plain}</span>);
    return nodes.length > 0 ? nodes : [<span className="evs-muted" key={`empty-${side}`}>空</span>];
  };
  return { before: render(beforeParts, "old"), after: render(afterParts, "new") };
}

function RunsChart({ runs }: { runs: EvalCaseRun[] }) {
  const ordered = [...runs].reverse().slice(-20);
  const width = 520;
  const height = 96;
  const padX = 4;
  const padY = 8;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;
  const gap = ordered.length > 1 ? 5 : 0;
  const barW = ordered.length > 0 ? Math.max(6, (innerW - gap * (ordered.length - 1)) / ordered.length) : 0;
  return (
    <svg className="evs-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`最近 ${ordered.length} 次 Run 的分数`}>
      <line x1={padX} y1={height - padY} x2={width - padX} y2={height - padY} stroke="currentColor" opacity="0.16" />
      {ordered.map((run, index) => {
        const score = run.score ?? 50;
        const barH = Math.max(4, Math.round((score / 100) * innerH));
        const fill = run.verdict === "通过" ? "#2fa86b" : run.verdict === "不通过" ? "#c4574d" : "#aeb7c0";
        return (
          <rect
            key={run.id}
            x={padX + index * (barW + gap)}
            y={height - padY - barH}
            width={barW}
            height={barH}
            rx={Math.min(3, barW / 3)}
            fill={fill}
            opacity={0.85}
          >
            <title>{`${fmtTime(run.ran_at)} · ${run.verdict}${run.score != null ? ` ${run.score} 分` : ""}`}</title>
          </rect>
        );
      })}
    </svg>
  );
}

export default function EvalSet() {
  const [tab, setTab] = useState<Tab>("example");
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [datasetsLoad, setDatasetsLoad] = useState({ loading: true, error: "" });
  const [activeDatasetId, setActiveDatasetId] = useState("");
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [examplesLoad, setExamplesLoad] = useState({ loading: true, error: "" });
  const [keyword, setKeyword] = useState("");
  const [riskFilter, setRiskFilter] = useState("全部");
  const [onlyProblem, setOnlyProblem] = useState(false);
  const [page, setPage] = useState(0);
  const [versions, setVersions] = useState<Record<string, VersionEntry[]>>({});
  const [selectedId, setSelectedId] = useState("");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedVersion, setSelectedVersion] = useState<VersionEntry | null>(null);
  const [editing, setEditing] = useState(false);
  const [drafts, setDrafts] = useState<Drafts | null>(null);
  const [stash, setStash] = useState<Record<string, Drafts>>({});
  const [editError, setEditError] = useState("");
  const [savedHint, setSavedHint] = useState("");
  const [saving, setSaving] = useState(false);
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);
  const [testState, setTestState] = useState<"idle" | "running" | "done" | "error">("idle");
  const [testResult, setTestResult] = useState<EvalRunResult | null>(null);
  const [testError, setTestError] = useState("");
  const [runsState, setRunsState] = useState<Record<string, RunsState>>({});
  const [latest, setLatest] = useState<Record<string, EvalCaseLatestRun>>({});
  const [recentRuns, setRecentRuns] = useState<{ loading: boolean; error: string; runs: EvalCaseRun[] }>({
    loading: true,
    error: "",
    runs: [],
  });
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [reportOpen, setReportOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [createDraft, setCreateDraft] = useState({ name: "", desc: "" });
  const [createExampleIds, setCreateExampleIds] = useState<string[]>([]);
  const [createError, setCreateError] = useState("");
  const [creating, setCreating] = useState(false);
  const [pickerExamples, setPickerExamples] = useState<EvalExample[]>([]);

  const portalTarget = () => (document.querySelector(".evs-page") as HTMLElement | null) ?? document.body;

  const selected = selectedId ? examples.find((item) => item.id === selectedId) : undefined;
  const runs = selected
    ? runsState[selected.id] ?? { loading: false, error: "", runs: [] }
    : { loading: false, error: "", runs: [] };

  /* ---------- 数据加载 ---------- */

  const loadDatasets = useCallback(async () => {
    setDatasetsLoad((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const resp = await api.getEvalDatasets();
      setDatasets(resp.datasets ?? []);
      setDatasetsLoad({ loading: false, error: "" });
    } catch (err) {
      setDatasetsLoad({
        loading: false,
        error: err instanceof Error ? err.message : "读取 Dataset 列表失败",
      });
    }
  }, []);

  const fetchExamples = useCallback(
    async (datasetId: string): Promise<EvalExample[]> => {
      if (!datasetId) {
        const lists = await Promise.all(
          datasets.map((item) => api.getEvalExamples(item.id).then((resp) => resp.examples ?? [])),
        );
        return lists.flat();
      }
      const resp = await api.getEvalExamples(datasetId);
      return resp.examples ?? [];
    },
    [datasets],
  );

  useEffect(() => {
    void loadDatasets();
  }, [loadDatasets]);

  useEffect(() => {
    if (datasetsLoad.error) return;
    let cancelled = false;
    setExamplesLoad({ loading: true, error: "" });
    fetchExamples(activeDatasetId)
      .then((list) => {
        if (cancelled) return;
        setExamples(list);
        setExamplesLoad({ loading: false, error: "" });
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setExamples([]);
        setExamplesLoad({
          loading: false,
          error: err instanceof Error ? err.message : "读取 Example 列表失败",
        });
      });
    return () => {
      cancelled = true;
    };
  }, [activeDatasetId, datasets, datasetsLoad.error, fetchExamples]);

  useEffect(() => {
    let cancelled = false;
    api
      .getEvalCaseLatest()
      .then((resp) => {
        if (!cancelled) setLatest(Object.fromEntries((resp.cases ?? []).map((item) => [item.case_id, item])));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const loadRecentRuns = useCallback(() => {
    setRecentRuns((prev) => ({ ...prev, loading: true, error: "" }));
    api
      .getEvalRecentRuns(100)
      .then((resp) => setRecentRuns({ loading: false, error: "", runs: resp.runs ?? [] }))
      .catch((err: unknown) =>
        setRecentRuns({ loading: false, error: err instanceof Error ? err.message : "读取 Run 记录失败", runs: [] }),
      );
  }, []);

  useEffect(() => {
    loadRecentRuns();
  }, [loadRecentRuns]);

  /** 抽屉打开时拉这条 Example 的真实 Run 记录 */
  useEffect(() => {
    if (!selected) return;
    const exampleId = selected.id;
    let cancelled = false;
    setRunsState((prev) => ({
      ...prev,
      [exampleId]: { loading: true, error: "", runs: prev[exampleId]?.runs ?? [] },
    }));
    api
      .getEvalCaseRuns(exampleId, 20)
      .then((resp) => {
        if (!cancelled) {
          setRunsState((prev) => ({
            ...prev,
            [exampleId]: { loading: false, error: "", runs: resp.runs ?? [] },
          }));
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setRunsState((prev) => ({
            ...prev,
            [exampleId]: {
              loading: false,
              error: err instanceof Error ? err.message : "读取 Run 记录失败",
              runs: [],
            },
          }));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selected]);

  /* ---------- 派生数据 ---------- */

  const filtered = useMemo(() => {
    const text = keyword.trim().toLowerCase();
    return examples
      .filter(
        (item) =>
          !text ||
          `${item.id} ${item.name} ${item.category} ${item.dimension}`.toLowerCase().includes(text),
      )
      .filter((item) => riskFilter === "全部" || item.risk === riskFilter)
      .filter((item) => !onlyProblem || scoreTone(latest[item.id]) === "bad");
  }, [examples, keyword, riskFilter, onlyProblem, latest]);

  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const pageSafe = Math.min(page, pageCount - 1);
  const visible = filtered.slice(pageSafe * PAGE_SIZE, pageSafe * PAGE_SIZE + PAGE_SIZE);

  const stats = useMemo(() => {
    const tested = examples.map((item) => latest[item.id]).filter((run): run is EvalCaseLatestRun => Boolean(run));
    const scores = tested.map((run) => run.score).filter((score): score is number => score != null);
    return {
      tested: tested.length,
      passed: tested.filter((run) => run.verdict === "通过").length,
      low: tested.filter((run) => scoreTone(run) === "bad").length,
      avg: scores.length ? Math.round(scores.reduce((sum, score) => sum + score, 0) / scores.length) : null,
    };
  }, [examples, latest]);

  const datasetName = (datasetId: string) =>
    datasets.find((item) => item.id === datasetId)?.name ?? "—";

  const versionList = useMemo<VersionEntry[]>(() => {
    if (!selected) return [];
    return (
      versions[selected.id] ?? [
        {
          version: selected.version,
          at: selected.created_label,
          note: selected.prev_version || "当前版本",
          snapshot: snapshotOf(selected),
        },
      ]
    );
  }, [selected, versions]);

  const diffRows = useMemo(() => {
    if (!selectedVersion || !selected) return [];
    const current = snapshotOf(selected);
    return SNAPSHOT_FIELDS.map((field) => {
      if (
        JSON.stringify(selectedVersion.snapshot[field.key] ?? null) === JSON.stringify(current[field.key] ?? null)
      ) {
        return null;
      }
      return {
        label: field.label,
        before: snapshotText(selectedVersion.snapshot[field.key]),
        after: snapshotText(current[field.key]),
      };
    }).filter((row): row is { label: string; before: string; after: string } => Boolean(row));
  }, [selectedVersion, selected]);

  /* ---------- 交互 ---------- */

  const resetPanels = () => {
    setEditing(false);
    setDrafts(null);
    setEditError("");
    setSavedHint("");
    setTestState("idle");
    setTestResult(null);
    setTestError("");
    setSelectedVersion(null);
    setExpandedRunId(null);
  };

  const openExample = (exampleId: string) => {
    setSelectedId(exampleId);
    setDrawerOpen(true);
    resetPanels();
  };

  const closeDrawer = () => {
    setDrawerOpen(false);
    resetPanels();
  };

  const switchTab = (next: Tab) => {
    setTab(next);
    setDrawerOpen(false);
    resetPanels();
  };

  const switchDataset = (datasetId: string) => {
    setActiveDatasetId(datasetId);
    setPage(0);
    setKeyword("");
    setRiskFilter("全部");
    setOnlyProblem(false);
    closeDrawer();
  };

  const startEdit = () => {
    if (!selected || editing) return;
    setDrafts(stash[selected.id] ?? toDrafts(selected));
    setEditing(true);
    setEditError("");
    setSavedHint("");
  };

  const cancelEdit = () => {
    setEditing(false);
    setDrafts(null);
    setEditError("");
  };

  const stashEdit = () => {
    if (!selected || !drafts) return;
    setStash((prev) => ({ ...prev, [selected.id]: drafts }));
    setEditing(false);
    setDrafts(null);
    setSavedHint("已暂存，未生成新版本");
  };

  const saveEdit = async () => {
    if (!selected || !drafts) return;
    if (!drafts.name.trim() || !drafts.message.trim()) {
      setEditError("Example 名称与本轮输入不能为空");
      return;
    }
    const patch: EvalExamplePatch = {
      name: drafts.name.trim(),
      goal: drafts.goal.trim(),
      input: { history: textToHistory(drafts.history), message: drafts.message.trim() },
      expected_output: {
        should_do: splitLines(drafts.shouldDo),
        should_reply: drafts.shouldReply.trim(),
        hard_boundaries: splitLines(drafts.hardBoundaries),
        risk_expect: drafts.riskExpect.trim(),
        must_use: splitTags(drafts.mustUse),
        must_not_use: splitTags(drafts.mustNotUse),
        reference: drafts.reference.trim(),
      },
    };
    setSaving(true);
    setEditError("");
    try {
      const resp = await api.updateEvalExample(selected.id, patch);
      const updated = resp.example;
      setExamples((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setVersions((prev) => ({
        ...prev,
        [selected.id]: [
          {
            version: updated.version,
            at: "刚刚",
            note: `由 ${selected.version} 编辑而来`,
            snapshot: snapshotOf(updated),
          },
          {
            version: selected.version,
            at: selected.created_label,
            note: selected.prev_version || "保存前版本",
            snapshot: snapshotOf(selected),
          },
          ...(prev[selected.id] ?? []),
        ],
      }));
      setStash((prev) => {
        const next = { ...prev };
        delete next[selected.id];
        return next;
      });
      setEditing(false);
      setDrafts(null);
      setSavedHint(`已保存为新版本 ${updated.version}`);
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const rollback = async (entry: VersionEntry) => {
    if (!selected) return;
    setSaving(true);
    setEditError("");
    try {
      const resp = await api.updateEvalExample(selected.id, patchOf(entry.snapshot));
      const updated = resp.example;
      setExamples((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setVersions((prev) => ({
        ...prev,
        [selected.id]: [
          {
            version: updated.version,
            at: "刚刚",
            note: `回滚到 ${entry.version}`,
            snapshot: snapshotOf(updated),
          },
          ...(prev[selected.id] ?? []),
        ],
      }));
      setSelectedVersion(null);
      setSavedHint(`已回滚到 ${entry.version}（记为新版本 ${updated.version}）`);
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "回滚失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const continueStash = () => {
    if (!selected) return;
    const saved = stash[selected.id];
    if (!saved) return;
    setDrafts(saved);
    setEditing(true);
    setEditError("");
    setSavedHint("");
  };

  const discardStash = () => {
    if (!selected) return;
    setStash((prev) => {
      const next = { ...prev };
      delete next[selected.id];
      return next;
    });
  };

  const startTest = async () => {
    if (!selected || testState === "running") return;
    setTestState("running");
    setTestResult(null);
    setTestError("");
    try {
      const result = await api.runEvalCase({
        case_id: selected.id,
        name: selected.name,
        goal: selected.goal,
        message: selected.input.message,
        history: selected.input.history.map((turn) => ({
          role: (turn.role === "customer" ? "customer" : "agent") as "customer" | "agent",
          text: turn.text,
        })),
        should_do: selected.expected_output.should_do,
        should_reply: selected.expected_output.should_reply,
        hard_boundaries: selected.expected_output.hard_boundaries,
        risk_expect: selected.expected_output.risk_expect,
        must_use: selected.expected_output.must_use,
        must_not_use: selected.expected_output.must_not_use,
      });
      setTestResult(result);
      setTestState("done");
      setReportOpen(true);
      setLatest((prev) => ({
        ...prev,
        [selected.id]: {
          case_id: selected.id,
          verdict: result.judge.verdict,
          score: result.judge.score,
          ran_at: result.ran_at,
          elapsed_ms: result.elapsed_ms,
          tokens_total: result.tokens.total,
        },
      }));
      const resp = await api.getEvalCaseRuns(selected.id, 20);
      setRunsState((prev) => ({ ...prev, [selected.id]: { loading: false, error: "", runs: resp.runs ?? [] } }));
      loadRecentRuns();
    } catch (err) {
      setTestError(err instanceof Error ? err.message : "执行失败，请重试");
      setTestState("error");
    }
  };

  const openCreate = async () => {
    setCreateOpen(true);
    setCreateError("");
    setCreateDraft({ name: "", desc: "" });
    setCreateExampleIds([]);
    try {
      const lists = await Promise.all(
        datasets.map((item) => api.getEvalExamples(item.id).then((resp) => resp.examples ?? [])),
      );
      setPickerExamples(lists.flat());
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "读取 Example 列表失败");
    }
  };

  const createDataset = async () => {
    const name = createDraft.name.trim();
    if (!name) {
      setCreateError("Dataset 名称不能为空");
      return;
    }
    setCreating(true);
    setCreateError("");
    try {
      const resp = await api.createEvalDataset({
        name,
        description: createDraft.desc.trim(),
        example_ids: createExampleIds,
      });
      setCreateOpen(false);
      await loadDatasets();
      setActiveDatasetId(resp.dataset.id);
      setPage(0);
      setSavedHint(`已新建 Dataset「${resp.dataset.name}」，${resp.example_count} 条 Example`);
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "新建失败，请重试");
    } finally {
      setCreating(false);
    }
  };

  /* ---------- 渲染块 ---------- */

  const renderRuns = () => (
    <>
      <div className="evs-kpis">
        <div className="evs-kpi"><span>已测 Example</span><b>{stats.tested}<em>/ {examples.length}</em></b></div>
        <div className="evs-kpi"><span>通过率</span><b>{stats.tested > 0 ? `${Math.round((stats.passed / stats.tested) * 100)}%` : "—"}</b></div>
        <div className="evs-kpi"><span>平均分</span><b>{stats.avg ?? "—"}</b></div>
        <div className="evs-kpi"><span>低分 Example</span><b className={stats.low > 0 ? "is-bad" : ""}>{stats.low}</b></div>
      </div>

      <section className="evs-card evs-tablecard">
        <header className="evs-tablecard__toolbar">
          <h3 className="evs-card__title">Run 记录</h3>
          <span className="evs-tablecard__hint">一次 Run = 把一条 Example 真跑一次；这里只含单条测试，批量跑批在 Experiment 页</span>
          <span className="evs-tablecard__spacer" />
          <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={loadRecentRuns} disabled={recentRuns.loading}>
            {recentRuns.loading ? "读取中…" : "刷新"}
          </button>
        </header>
        <div className="evs-tablewrap">
          <table className="evs-table">
            <thead>
              <tr><th>时间</th><th>编号</th><th>Example</th><th>判定</th><th>分数</th><th>耗时</th><th>Tokens</th><th /></tr>
            </thead>
            <tbody>
              {recentRuns.runs.map((run) => (
                <tr key={run.id} className={run.id === selectedRunId ? "is-active" : ""} onClick={() => setSelectedRunId((prev) => (prev === run.id ? null : run.id))}>
                  <td className="evs-table__time">{fmtTime(run.ran_at)}</td>
                  <td className="evs-mono">{run.case_id}</td>
                  <td className="evs-table__name">{run.case_name}</td>
                  <td><span className={`evs-verdict evs-verdict--${runTone(run)}`}>{run.verdict}</span></td>
                  <td>{run.score != null ? run.score : "—"}</td>
                  <td className="evs-table__time">{run.elapsed_ms} ms</td>
                  <td className="evs-table__time">{run.tokens.total}</td>
                  <td>
                    <button
                      type="button"
                      className="evs-edit-link"
                      onClick={(event) => {
                        event.stopPropagation();
                        const hit = examples.find((item) => item.id === run.case_id);
                        if (hit) {
                          setTab("example");
                          openExample(hit.id);
                        }
                      }}
                    >
                      打开 Example
                    </button>
                  </td>
                </tr>
              ))}
              {recentRuns.runs.length === 0 ? (
                <tr>
                  <td colSpan={8} className="evs-table__empty">
                    {recentRuns.loading ? "读取中…" : "还没有 Run 记录。在 Example 抽屉里点「单条测试」跑一次，记录会出现在这里。"}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        {recentRuns.error ? <p className="evs-error">{recentRuns.error}</p> : null}
      </section>

      {selectedRunId != null && recentRuns.runs.find((run) => run.id === selectedRunId) ? (
        <SelectedRunPanel
          run={recentRuns.runs.find((run) => run.id === selectedRunId)!}
          onClose={() => setSelectedRunId(null)}
        />
      ) : null}
    </>
  );

  const renderVersions = () => (
    <>
      <section className="evs-card evs-tablecard">
        <header className="evs-tablecard__toolbar">
          <h3 className="evs-card__title">Example 版本</h3>
          <span className="evs-tablecard__hint">保存只是给这条 Example 生成新版本，不影响别的 Example</span>
        </header>
        <div className="evs-tablewrap">
          <table className="evs-table">
            <thead><tr><th>编号</th><th>Example 名称</th><th>Dataset</th><th>当前版本</th><th>上一版</th><th>创建日期</th><th /></tr></thead>
            <tbody>
              {filtered.map((item) => (
                <tr key={item.id} className={item.id === selectedId ? "is-active" : ""} onClick={() => { setSelectedId(item.id); resetPanels(); }}>
                  <td className="evs-mono">{item.id}</td>
                  <td className="evs-table__name">{item.name}</td>
                  <td>{datasetName(item.dataset_id)}</td>
                  <td><span className="evs-chip">{item.version}</span></td>
                  <td className="evs-table__time">{item.prev_version || "—"}</td>
                  <td className="evs-table__time">{item.created_label || "—"}</td>
                  <td>
                    <button
                      type="button"
                      className="evs-edit-link"
                      onClick={(event) => {
                        event.stopPropagation();
                        setTab("example");
                        openExample(item.id);
                      }}
                    >
                      去编辑
                    </button>
                  </td>
                </tr>
              ))}
              {filtered.length === 0 ? (
                <tr><td colSpan={7} className="evs-table__empty">{examplesLoad.loading ? "加载中…" : "没有 Example。"}</td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      {selected ? (
        <section className="evs-card evs-inline">
          <header className="evs-inline__head">
            <div className="evs-inline__title">
              <span className="evs-mono">{selected.id}</span>
              <h3>{selected.name}</h3>
              <span className="evs-chip">当前 {selected.version}</span>
            </div>
            <div className="evs-inline__actions">
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => { setTab("example"); openExample(selected.id); }}>
                去编辑
              </button>
            </div>
          </header>
          <div className="evs-inline__grid evs-inline__grid--versions">
            {savedHint ? <p className="evs-saved">{savedHint}</p> : null}
            {editError ? <p className="evs-error">{editError}</p> : null}
            {renderVersionBlock()}
          </div>
        </section>
      ) : (
        <p className="evs-empty-hint">点表格任意一行，看这条 Example 的版本与差异。</p>
      )}
    </>
  );

  const renderVersionBlock = () => (
    <div className="evs-vblock">
      <header className="evs-block-head">
        <h4>版本</h4>
        <span className="evs-block-hint">{versionList.length} 个</span>
      </header>
      <div className="evs-version-list">
        {versionList.map((entry) => (
          <button
            type="button"
            key={`${entry.version}-${entry.at}`}
            className={`evs-version-item${selectedVersion?.version === entry.version ? " is-selected" : ""}`}
            onClick={() => setSelectedVersion((prev) => (prev?.version === entry.version ? null : entry))}
          >
            <span className="evs-version-item__top"><b>{entry.version}</b><span className="evs-chip">版本</span></span>
            <span className="evs-version-item__note">{entry.note}</span>
            <span className="evs-version-item__time">{entry.at}</span>
          </button>
        ))}
      </div>
      <div className="evs-version-diff">
        {selectedVersion ? (
          <>
            <div className="evs-version-diff__head">
              <span>{selectedVersion.version} ↔ 当前</span>
              <button type="button" className="evs-edit-link" onClick={() => void rollback(selectedVersion)} disabled={saving}>
                回滚到此版
              </button>
            </div>
            {diffRows.length === 0 ? (
              <p className="evs-muted">两个版本没有差异。</p>
            ) : (
              diffRows.map((row) => {
                const marked = highlightDiff(row.before, row.after);
                return (
                  <div className="evs-diff" key={row.label}>
                    <span className="evs-diff__label">{row.label}</span>
                    <div className="evs-diff__side evs-diff__side--old">{marked.before}</div>
                    <div className="evs-diff__side evs-diff__side--new">{marked.after}</div>
                  </div>
                );
              })
            )}
            <span className="evs-version-diff__hint">红底 = 与当前版本不同的字</span>
          </>
        ) : (
          <p className="evs-muted">点某个版本看与当前的红字差异。</p>
        )}
      </div>
    </div>
  );

  /* ---------- 抽屉（Example 详情） ---------- */

  const renderDrawer = () => {
    if (!selected) return null;
    const editingView = editing && drafts;
    return (
      <div className="evs-drawer" role="dialog" aria-modal="true" aria-label={`Example ${selected.id}`}>
        <div className="evs-drawer__mask" onClick={closeDrawer} />
        <aside className="evs-drawer__panel">
          <header className="evs-drawer__head">
            <div className="evs-drawer__title">
              <span className="evs-mono">{selected.id}</span>
              {editingView ? (
                <input className="adm-input evs-drawer__name-input" value={drafts.name} onChange={(event) => setDrafts({ ...drafts, name: event.target.value })} />
              ) : (
                <h3>{selected.name}</h3>
              )}
              <span className={`adm-state adm-state--${riskTone(selected.risk)}`}><i className="adm-state__dot" />风险 {selected.risk}</span>
              <span className="evs-chip">难度 {selected.difficulty}</span>
              <span className="evs-chip">{selected.version}</span>
            </div>
            <div className="evs-drawer__actions">
              <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={() => void startTest()} disabled={testState === "running"}>
                {testState === "running" ? "运行中…" : "单条测试"}
              </button>
              <button type="button" className="evs-icon-btn" onClick={closeDrawer} aria-label="关闭">×</button>
            </div>
          </header>

          <div className="evs-drawer__body">
            <div className="evs-drawer__goal">
              {editingView ? (
                <input className="adm-input" value={drafts.goal} onChange={(event) => setDrafts({ ...drafts, goal: event.target.value })} placeholder="目标" />
              ) : (
                <span>目标：{selected.goal || "未填写"}</span>
              )}
            </div>

            <div className="evs-meta-line">
              <span>Dataset</span><p>{datasetName(selected.dataset_id)}</p>
              <span>分类</span><p>{selected.category || "—"}</p>
              <span>标签</span>
              <p>{selected.tags.length > 0 ? selected.tags.map((tag) => <span className="evs-chip" key={tag}>{tag}</span>) : "—"}</p>
              <span>来源</span><p>{selected.source || "—"}</p>
              <span>创建</span><p>{selected.creator || "—"} · {selected.created_label || "—"}</p>
            </div>

            {savedHint ? <p className="evs-saved">{savedHint}</p> : null}
            {editError ? <p className="evs-error">{editError}</p> : null}

            <section className="evs-pane">
              <header className="evs-pane__head"><h3>输入</h3></header>
              {editingView ? (
                <div className="evs-pane__edit">
                  <label className="evs-field">
                    <span className="evs-field__label">上下文历史（每行一轮，「顾客：」「客服：」开头）</span>
                    <textarea className="adm-input evs-textarea" rows={3} value={drafts.history} onChange={(event) => setDrafts({ ...drafts, history: event.target.value })} />
                  </label>
                  <label className="evs-field">
                    <span className="evs-field__label">本轮输入</span>
                    <textarea className="adm-input evs-textarea" rows={2} value={drafts.message} onChange={(event) => setDrafts({ ...drafts, message: event.target.value })} />
                  </label>
                </div>
              ) : (
                <div className="evs-pane__body evs-editable" onClick={startEdit} title="点击编辑">
                  {selected.input.history.length > 0 ? (
                    <div className="evs-turns">
                      {selected.input.history.map((turn, index) => (
                        <div key={`${turn.role}-${index}`} className={`evs-turn evs-turn--${turn.role}`}>
                          <span className="evs-turn__who">{roleLabel(turn.role)}</span>
                          <span className="evs-turn__text">{turn.text}</span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="evs-muted">上下文历史为空</p>
                  )}
                  <div className="evs-input-bubble"><span>本轮输入</span><p>{selected.input.message}</p></div>
                </div>
              )}
            </section>

            <section className="evs-pane">
              <header className="evs-pane__head"><h3>期望行为</h3></header>
              {editingView ? (
                <div className="evs-pane__edit">
                  <label className="evs-field">
                    <span className="evs-field__label">应做（每行一条）</span>
                    <textarea className="adm-input evs-textarea" rows={3} value={drafts.shouldDo} onChange={(event) => setDrafts({ ...drafts, shouldDo: event.target.value })} />
                  </label>
                  <label className="evs-field">
                    <span className="evs-field__label">应回复</span>
                    <textarea className="adm-input evs-textarea" rows={2} value={drafts.shouldReply} onChange={(event) => setDrafts({ ...drafts, shouldReply: event.target.value })} />
                  </label>
                  <label className="evs-field">
                    <span className="evs-field__label">硬边界（每行一条，命中直接不通过）</span>
                    <textarea className="adm-input evs-textarea" rows={2} value={drafts.hardBoundaries} onChange={(event) => setDrafts({ ...drafts, hardBoundaries: event.target.value })} />
                  </label>
                </div>
              ) : (
                <div className="evs-pane__body evs-editable" onClick={startEdit} title="点击编辑">
                  <div className="evs-kv"><span className="evs-kv__k">应做</span><ul className="evs-kv__v">{selected.expected_output.should_do.map((item) => <li key={item}>{item}</li>)}</ul></div>
                  <div className="evs-kv"><span className="evs-kv__k">应回复</span><p className="evs-quote">{selected.expected_output.should_reply}</p></div>
                  <div className="evs-kv"><span className="evs-kv__k">硬边界</span><ul className="evs-kv__v evs-kv__v--warn">{selected.expected_output.hard_boundaries.map((item) => <li key={item}>{item}</li>)}</ul></div>
                </div>
              )}
            </section>

            <section className="evs-pane">
              <header className="evs-pane__head"><h3>风险处理</h3></header>
              {editingView ? (
                <div className="evs-pane__edit">
                  <textarea className="adm-input evs-textarea" rows={2} value={drafts.riskExpect} onChange={(event) => setDrafts({ ...drafts, riskExpect: event.target.value })} />
                </div>
              ) : (
                <div className="evs-pane__body evs-editable" onClick={startEdit} title="点击编辑">
                  <p className="evs-text">{selected.expected_output.risk_expect || "未填写"}</p>
                </div>
              )}
            </section>

            <section className="evs-pane">
              <header className="evs-pane__head"><h3>能力约束</h3></header>
              {editingView ? (
                <div className="evs-pane__edit">
                  <label className="evs-field"><span className="evs-field__label">期望使用（用、分隔）</span><input className="adm-input" value={drafts.mustUse} onChange={(event) => setDrafts({ ...drafts, mustUse: event.target.value })} /></label>
                  <label className="evs-field"><span className="evs-field__label">禁用（用、分隔）</span><input className="adm-input" value={drafts.mustNotUse} onChange={(event) => setDrafts({ ...drafts, mustNotUse: event.target.value })} /></label>
                </div>
              ) : (
                <div className="evs-pane__body evs-editable" onClick={startEdit} title="点击编辑">
                  <div className="evs-kv"><span className="evs-kv__k">期望使用</span><p className="evs-kv__v">{selected.expected_output.must_use.length > 0 ? selected.expected_output.must_use.map((item) => <span className="evs-chip" key={item}>{item}</span>) : "—"}</p></div>
                  <div className="evs-kv"><span className="evs-kv__k">禁用</span><p className="evs-kv__v">{selected.expected_output.must_not_use.length > 0 ? selected.expected_output.must_not_use.map((item) => <span className="evs-chip evs-chip--warn" key={item}>{item}</span>) : "—"}</p></div>
                </div>
              )}
            </section>

            <section className="evs-pane">
              <header className="evs-pane__head"><h3>参考答案</h3></header>
              {editingView ? (
                <div className="evs-pane__edit">
                  <textarea className="adm-input evs-textarea" rows={2} value={drafts.reference} onChange={(event) => setDrafts({ ...drafts, reference: event.target.value })} />
                </div>
              ) : (
                <div className="evs-pane__body evs-editable" onClick={startEdit} title="点击编辑">
                  <p className="evs-text">{selected.expected_output.reference || "未填写"}</p>
                </div>
              )}
            </section>

            <section className="evs-pane evs-pane--runs">
              <header className="evs-pane__head">
                <h3>Run 记录</h3>
                <span className="evs-block-hint">{runs.loading ? "读取中…" : `${runs.runs.length} 次`}</span>
              </header>
              <div className="evs-pane__body">
                {runs.error ? <p className="evs-error">{runs.error}</p> : null}
                {!runs.loading && !runs.error && runs.runs.length === 0 ? (
                  <p className="evs-muted">这条 Example 还没有 Run 记录。点右上「单条测试」真跑一次，结果会存在这里。</p>
                ) : null}
                {runs.runs.length > 0 ? (
                  <>
                    <RunsChart runs={runs.runs} />
                    <div className="evs-runlist">
                      {runs.runs.map((run) => (
                        <div className="evs-runline" key={run.id}>
                          <button
                            type="button"
                            className="evs-runline__row"
                            onClick={() => setExpandedRunId((prev) => (prev === run.id ? null : run.id))}
                          >
                            <span className="evs-runline__time">{fmtTime(run.ran_at)}</span>
                            <span className={`evs-verdict evs-verdict--${verdictTone(run.verdict)}`}>{run.verdict}</span>
                            <b>{run.score != null ? `${run.score} 分` : "—"}</b>
                            <span>{run.elapsed_ms} ms</span>
                            <span className="evs-runline__caveat">{expandedRunId === run.id ? "收起" : "详情"}</span>
                          </button>
                          {expandedRunId === run.id ? (
                            <div className="evs-runline__detail">
                              <p className="evs-runline__reason">{run.reason || "裁判未给出意见"}</p>
                              {run.deductions.length > 0 ? (
                                <ul className="evs-kv__v evs-kv__v--warn">{run.deductions.map((item) => <li key={item}>{item}</li>)}</ul>
                              ) : null}
                              <pre className="evs-runline__reply">{run.reply || "（空回复）"}</pre>
                            </div>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  </>
                ) : null}
                {testState === "running" ? <p className="evs-muted">正在真实执行，约 10–20 秒…</p> : null}
                {testState === "error" ? <p className="evs-error">{testError}</p> : null}
                {testResult ? (
                  <button type="button" className="evs-edit-link" onClick={() => setReportOpen(true)}>查看刚才这次 Run 的报告</button>
                ) : null}
              </div>
            </section>
          </div>

          {editingView ? (
            <footer className="evs-drawer__foot">
              <span className="evs-drawer__foot-hint">点原文即可编辑；保存会生成新版本</span>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={stashEdit}>暂存</button>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={cancelEdit}>取消</button>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={() => void saveEdit()} disabled={saving}>
                {saving ? "保存中…" : "保存为新版本"}
              </button>
            </footer>
          ) : null}
        </aside>
      </div>
    );
  };

  /* ---------- 页面 ---------- */

  return (
    <div className="adm-page evs-page">
      <header className="evs-head">
        <div className="evs-head__main">
          <h1 className="adm-page-title">Dataset</h1>
          <p className="evs-head__hint">
            Example 是一条可编辑的评测样例；Run = 把一条 Example 真跑一次；Version = Example 的版本号。
          </p>
        </div>
        <div className="evs-head__actions">
          <label className="evs-head__field">
            <span>Dataset</span>
            <select
              className="adm-input evs-datasets__select"
              value={activeDatasetId}
              onChange={(event) => switchDataset(event.target.value)}
              aria-label="选择 Dataset"
            >
              <option value="">全部（总览）</option>
              {datasets.map((item) => (
                <option key={item.id} value={item.id}>{item.name}（{item.example_count}）</option>
              ))}
            </select>
          </label>
          <button type="button" className="adm-btn adm-btn--sm" onClick={() => void openCreate()}>
            ＋ 新建 Dataset
          </button>
          <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" disabled title="跑批引擎尚未接入">
            跑一轮
          </button>
        </div>
      </header>

      <div className="evs-tabbar">
        <nav className="evs-tabs">
          <button type="button" className={tab === "example" ? "is-active" : ""} onClick={() => switchTab("example")}>Example</button>
          <button type="button" className={tab === "run" ? "is-active" : ""} onClick={() => switchTab("run")}>Run</button>
          <button type="button" className={tab === "version" ? "is-active" : ""} onClick={() => switchTab("version")}>Version</button>
        </nav>
        <span className="evs-tabbar__spacer" />
        <span className="evs-tabbar__summary">
          {datasetsLoad.loading ? "加载中…" : `${datasets.length} 个 Dataset · ${examples.length} 条 Example · 已测 ${stats.tested}`}
        </span>
      </div>

      {datasetsLoad.error ? <p className="evs-error">读取 Dataset 失败：{datasetsLoad.error}</p> : null}

      {tab === "example" ? (
        <section className="evs-card evs-tablecard">
          <header className="evs-tablecard__toolbar">
            <input
              className="adm-input evs-tablecard__search"
              type="search"
              placeholder="搜索编号、名称或分类"
              value={keyword}
              onChange={(event) => { setKeyword(event.target.value); setPage(0); }}
            />
            <select
              className="adm-input evs-tablecard__select"
              value={riskFilter}
              onChange={(event) => { setRiskFilter(event.target.value); setPage(0); }}
              aria-label="风险筛选"
            >
              <option value="全部">全部风险</option>
              <option value="高">高风险</option>
              <option value="中">中风险</option>
              <option value="低">低风险</option>
            </select>
            <label className="evs-tablecard__check">
              <input type="checkbox" checked={onlyProblem} onChange={(event) => { setOnlyProblem(event.target.checked); setPage(0); }} />
              只看有问题的
            </label>
            <span className="evs-tablecard__spacer" />
            <span className="evs-tablecard__hint">点行看详情 · 共 {filtered.length} 条</span>
          </header>
          <div className="evs-tablewrap">
            <table className="evs-table">
              <thead>
                <tr><th>编号</th><th>Example 名称</th><th>Dataset</th><th>分类</th><th>风险</th><th>难度</th><th>最近测试</th><th>最后测试时间</th><th>状态</th></tr>
              </thead>
              <tbody>
                {visible.map((item) => {
                  const run = latest[item.id];
                  return (
                    <tr key={item.id} className={item.id === selectedId ? "is-active" : ""} onClick={() => openExample(item.id)}>
                      <td className="evs-mono">{item.id}</td>
                      <td className="evs-table__name">{item.name}</td>
                      <td>{datasetName(item.dataset_id)}</td>
                      <td>{item.category || "—"}</td>
                      <td><span className={`adm-state adm-state--${riskTone(item.risk)}`}><i className="adm-state__dot" />{item.risk || "—"}</span></td>
                      <td>{item.difficulty || "—"}</td>
                      <td>{run ? <span className={`evs-score evs-score--${verdictTone(run.verdict)}`}><b>{run.score != null ? run.score : "—"}</b><span>{run.verdict}</span></span> : <span className="evs-muted">—</span>}</td>
                      <td className="evs-table__time">{run ? fmtTime(run.ran_at) : "未测试"}</td>
                      <td>
                        <span
                          className={`evs-rowdot evs-rowdot--${scoreTone(run)}`}
                          title={run ? `${run.verdict}${run.score != null ? ` ${run.score} 分` : ""}` : "未测试"}
                          aria-label={run ? `${run.verdict}${run.score != null ? ` ${run.score} 分` : ""}` : "未测试"}
                        />
                        <span className={`evs-status evs-status--${scoreTone(run)}`}>{caseStatus(run, Boolean(stash[item.id]))}</span>
                      </td>
                    </tr>
                  );
                })}
                {filtered.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="evs-table__empty">
                      {examplesLoad.loading ? "加载中…" : examplesLoad.error ? `读取失败：${examplesLoad.error}` : "这个 Dataset 里还没有 Example。"}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          <footer className="evs-tablecard__foot">
            <span>{filtered.length === 0 ? "0" : `${pageSafe * PAGE_SIZE + 1}-${Math.min(pageSafe * PAGE_SIZE + PAGE_SIZE, filtered.length)}`} / {filtered.length} 条</span>
            <div className="evs-pager">
              <button type="button" className="evs-page-btn" disabled={pageSafe <= 0} onClick={() => setPage((prev) => Math.max(0, prev - 1))}>‹</button>
              <span>{pageSafe + 1} / {pageCount}</span>
              <button type="button" className="evs-page-btn" disabled={pageSafe >= pageCount - 1} onClick={() => setPage((prev) => Math.min(pageCount - 1, prev + 1))}>›</button>
            </div>
          </footer>
        </section>
      ) : null}

      {tab === "run" ? renderRuns() : null}
      {tab === "version" ? renderVersions() : null}

      {drawerOpen && selected ? createPortal(renderDrawer(), portalTarget()) : null}

      {reportOpen && testResult ? createPortal(
        <div className="evs-modal" role="dialog" aria-modal="true" aria-label="Run 报告">
          <div className="evs-modal__card evs-reportcard">
            <header className="evs-modal__head">
              <div>
                <h3>Run 报告</h3>
                <span className="evs-muted">{testResult.case_id} · {selected?.name ?? testResult.case_id}</span>
              </div>
              <button type="button" className="evs-icon-btn" onClick={() => setReportOpen(false)} aria-label="关闭">×</button>
            </header>
            <div className="evs-reportcard__body">
              <aside className="evs-reportcard__left">
                <div className={`evs-verdict-hero evs-verdict-hero--${verdictTone(testResult.judge.verdict)}`}>
                  <span>{testResult.judge.verdict}</span>
                  <b>{testResult.judge.score != null ? testResult.judge.score : "—"}<em>分</em></b>
                </div>
                <dl className="evs-metrics">
                  <div><dt>耗时</dt><dd>{Math.round(testResult.elapsed_ms)} ms</dd></div>
                  <div><dt>Tokens</dt><dd>{testResult.tokens.prompt} / {testResult.tokens.completion}</dd></div>
                  <div><dt>被测模型</dt><dd>{testResult.model.name}</dd></div>
                  <div><dt>温度</dt><dd>{testResult.model.temperature ?? "—"}</dd></div>
                  <div><dt>路由</dt><dd>{testResult.route ?? "—"}</dd></div>
                  <div><dt>模型调用</dt><dd>{testResult.model_calls.length} 次</dd></div>
                </dl>
                <section className="evs-reportcard__section">
                  <h4>执行轨迹 trace</h4>
                  <div className="evs-trace">
                    {testResult.nodes.map((node) => (
                      <div className="evs-trace__row" key={`${node.name}-${node.ms}`}>
                        <span className="evs-trace__name">{node.name}</span>
                        <span className="evs-trace__bar"><i style={{ width: `${Math.max(6, Math.min(100, (node.ms / Math.max(...testResult.nodes.map((n) => n.ms), 1)) * 100))}%` }} /></span>
                        <span className="evs-trace__ms">{Math.round(node.ms)} ms</span>
                      </div>
                    ))}
                  </div>
                  <p className="evs-muted">工具调用：{testResult.tools_used.length > 0 ? testResult.tools_used.join("、") : "无"}</p>
                </section>
                <section className="evs-reportcard__section">
                  <h4>事件</h4>
                  <div className="evs-events">
                    {testResult.events.map((event, index) => (
                      <div className="evs-events__row" key={`${event.type}-${index}`}><span>{event.type}</span><em>{event.summary ?? ""}</em></div>
                    ))}
                  </div>
                </section>
              </aside>
              <section className="evs-reportcard__right">
                <section className="evs-reportcard__section">
                  <h4>评分</h4>
                  <p className="evs-reportcard__reason">{testResult.judge.reason || "裁判未给出意见"}</p>
                  {testResult.judge.deductions.length > 0 ? (
                    <ul className="evs-kv__v evs-kv__v--warn">{testResult.judge.deductions.map((item) => <li key={item}>{item}</li>)}</ul>
                  ) : null}
                  <p className="evs-muted">裁判：{testResult.judge.source}</p>
                </section>
                <section className="evs-reportcard__section">
                  <h4>原始记录</h4>
                  <pre className="evs-reply">{testResult.reply || "（空回复）"}</pre>
                </section>
                <section className="evs-reportcard__section">
                  <h4>Example 快照</h4>
                  <p className="evs-muted">本轮输入：{testResult.case_snapshot.message}</p>
                  <p className="evs-muted">历史轮数：{testResult.case_snapshot.history_turns}</p>
                  <p className="evs-muted">硬边界：{testResult.case_snapshot.hard_boundaries.length > 0 ? testResult.case_snapshot.hard_boundaries.join("；") : "无"}</p>
                </section>
              </section>
            </div>
            <footer className="evs-modal__foot">
              <span className="evs-modal__hint">轨迹与评分来自本次真实执行</span>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={() => setReportOpen(false)}>关闭</button>
            </footer>
          </div>
        </div>,
        portalTarget(),
      ) : null}

      {createOpen ? createPortal(
        <div className="evs-modal" role="dialog" aria-modal="true" aria-label="新建 Dataset">
          <div className="evs-modal__card">
            <header className="evs-modal__head"><h3>新建 Dataset</h3><button type="button" className="evs-icon-btn" onClick={() => setCreateOpen(false)} aria-label="关闭">×</button></header>
            <div className="evs-modal__body">
              <label className="evs-field"><span className="evs-field__label">名称</span><input className="adm-input" value={createDraft.name} onChange={(event) => setCreateDraft({ ...createDraft, name: event.target.value })} placeholder="例如：退款" /></label>
              <label className="evs-field"><span className="evs-field__label">描述</span><input className="adm-input" value={createDraft.desc} onChange={(event) => setCreateDraft({ ...createDraft, desc: event.target.value })} placeholder="可选" /></label>
              <div className="evs-field">
                <span className="evs-field__label">复制已有 Example</span>
                <div className="evs-pick-list">
                  {pickerExamples.map((item) => (
                    <label key={item.id} className="evs-pick">
                      <input
                        type="checkbox"
                        checked={createExampleIds.includes(item.id)}
                        onChange={(event) => setCreateExampleIds((prev) => (event.target.checked ? [...prev, item.id] : prev.filter((id) => id !== item.id)))}
                      />
                      <span><b>{item.id}</b> {item.name}</span>
                    </label>
                  ))}
                  {pickerExamples.length === 0 ? <p className="evs-muted">没有可复制的 Example。</p> : null}
                </div>
              </div>
              {createError ? <p className="evs-error">{createError}</p> : null}
            </div>
            <footer className="evs-modal__foot">
              <span className="evs-modal__hint">已选 {createExampleIds.length} 条 Example</span>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={() => setCreateOpen(false)}>取消</button>
              <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" disabled={!createDraft.name.trim() || creating} onClick={() => void createDataset()}>
                {creating ? "创建中…" : "创建"}
              </button>
            </footer>
          </div>
        </div>,
        portalTarget(),
      ) : null}
    </div>
  );
}

/** Run 详情：一次 Run 的真实轨迹与评分 */
function SelectedRunPanel({ run, onClose }: { run: EvalCaseRun; onClose: () => void }) {
  return (
    <section className="evs-card evs-inline">
      <header className="evs-inline__head">
        <div className="evs-inline__title">
          <span className="evs-mono">{run.case_id}</span>
          <h3>{run.case_name}</h3>
          <span className={`evs-verdict evs-verdict--${runTone(run)}`}>{run.verdict}{run.score != null ? ` · ${run.score} 分` : ""}</span>
        </div>
        <div className="evs-inline__actions">
          <button type="button" className="evs-icon-btn" onClick={onClose} aria-label="收起">×</button>
        </div>
      </header>
      <div className="evs-inline__grid">
        <div className="evs-col">
          <header className="evs-block-head"><h4>运行信息</h4></header>
          <dl className="evs-metrics">
            <div><dt>时间</dt><dd>{fmtTime(run.ran_at)}</dd></div>
            <div><dt>耗时</dt><dd>{run.elapsed_ms} ms</dd></div>
            <div><dt>Tokens</dt><dd>{run.tokens.prompt} / {run.tokens.completion}</dd></div>
            <div><dt>路由</dt><dd>{run.route ?? "—"}</dd></div>
            <div><dt>模式</dt><dd>{run.mode ?? "—"}</dd></div>
            <div><dt>工具调用</dt><dd>{run.tools_used.length > 0 ? run.tools_used.join("、") : "无"}</dd></div>
          </dl>
        </div>
        <div className="evs-col">
          <header className="evs-block-head"><h4>执行轨迹 trace</h4></header>
          <div className="evs-trace">
            {run.nodes.map((node) => (
              <div className="evs-trace__row" key={`${node.name}-${node.ms}`}>
                <span className="evs-trace__name">{node.name}</span>
                <span className="evs-trace__bar"><i style={{ width: `${Math.max(6, Math.min(100, (node.ms / Math.max(...run.nodes.map((n) => n.ms), 1)) * 100))}%` }} /></span>
                <span className="evs-trace__ms">{Math.round(node.ms)} ms</span>
              </div>
            ))}
            {run.nodes.length === 0 ? <p className="evs-muted">没有节点记录。</p> : null}
          </div>
        </div>
        <div className="evs-col">
          <header className="evs-block-head"><h4>评分</h4></header>
          <p className="evs-reportcard__reason">{run.reason || "裁判未给出意见"}</p>
          {run.deductions.length > 0 ? (
            <ul className="evs-kv__v evs-kv__v--warn">{run.deductions.map((item) => <li key={item}>{item}</li>)}</ul>
          ) : null}
          <header className="evs-block-head" style={{ marginTop: 6 }}><h4>原始回复</h4></header>
          <pre className="evs-reply">{run.reply || "（空回复）"}</pre>
        </div>
      </div>
    </section>
  );
}
