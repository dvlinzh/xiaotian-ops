// 开发者后台 · 提示词配置：线上版本 / 唯一草稿 / Prompt A/B。
// 布局对齐「检索策略」「切片管理」：左栏版本与操作，右栏正文与测试结果。
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api, loadUser } from "../../api";
import { Skeleton, SkeletonText } from "../../components/ui/Skeleton";
import type {
  EvalDataset,
  EvalEvaluator,
  EvalExample,
  LLMNodePromptListResponse,
  PromptAbLatest,
} from "../../types";
import { passStatsLine } from "../evalReport";
import { LLM_NODES, NODE_TAB_NAMES, promptVersionLabel as versionLabel } from "../data/configmodel";
import { canEditPath, levelOf } from "../page-roles";
import AbReport from "../components/AbReport";
import VersionHistoryCard from "../components/VersionHistoryCard";
import { useAbReport } from "../useAbReport";
import "./developer-console.css";

type PromptTab = "online" | "draft" | "diff";

/** 历史只留最近 5 个上线过的版本 */
const HISTORY_LIMIT = 5;

/** A/B 下拉里两个跨评测集的范围：标准集 / 回归集是题目标记，不是数据集。 */
const AB_SUBSET_STANDARD = "__standard__";
const AB_SUBSET_REGRESSION = "__regression__";

/** 后端时间不带时区，按 UTC 解析；页面显示本机时间。 */
const fmtAt = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const at = new Date(/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(at.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
};

const pct = (value: number | null | undefined) =>
  value == null ? "—" : `${Math.round(value * 1000) / 10}%`;

const rateOf = (experiment: PromptAbLatest["a"] | undefined) =>
  experiment?.pass_stats?.overall.rate ?? null;

const charsOf = (text: string) => text.length;

type DiffLine = {
  kind: "same" | "add" | "del";
  text: string;
  a?: number;
  b?: number;
};

/** 行级 diff：线上 → 草稿。提示词不长，直接 LCS。 */
function diffLines(base: string, next: string): DiffLine[] {
  const a = base.split("\n");
  const b = next.split("\n");
  const n = a.length;
  const m = b.length;
  const dp = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  let an = 1;
  let bn = 1;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      out.push({ kind: "same", text: a[i], a: an, b: bn });
      i += 1;
      j += 1;
      an += 1;
      bn += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ kind: "del", text: a[i], a: an });
      i += 1;
      an += 1;
    } else {
      out.push({ kind: "add", text: b[j], b: bn });
      j += 1;
      bn += 1;
    }
  }
  while (i < n) {
    out.push({ kind: "del", text: a[i], a: an });
    i += 1;
    an += 1;
  }
  while (j < m) {
    out.push({ kind: "add", text: b[j], b: bn });
    j += 1;
    bn += 1;
  }
  return out;
}

type DiffChunk = { kind: "same" | "add" | "del"; text: string };

/** 行内字级对比：改动精确到字，供荧光笔与删除线渲染。 */
function diffChars(base: string, next: string): DiffChunk[] {
  const a = Array.from(base);
  const b = Array.from(next);
  const n = a.length;
  const m = b.length;
  // 单行太长时退化为整行删改，避免平方级内存开销。
  if (n * m > 60000) {
    return [
      ...(base ? [{ kind: "del" as const, text: base }] : []),
      ...(next ? [{ kind: "add" as const, text: next }] : []),
    ];
  }
  const dp = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i -= 1) {
    for (let j = m - 1; j >= 0; j -= 1) {
      dp[i][j] =
        a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out: DiffChunk[] = [];
  const push = (kind: DiffChunk["kind"], text: string) => {
    const last = out[out.length - 1];
    if (last && last.kind === kind) last.text += text;
    else out.push({ kind, text });
  };
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      push("same", a[i]);
      i += 1;
      j += 1;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push("del", a[i]);
      i += 1;
    } else {
      push("add", b[j]);
      j += 1;
    }
  }
  while (i < n) {
    push("del", a[i]);
    i += 1;
  }
  while (j < m) {
    push("add", b[j]);
    j += 1;
  }
  return out;
}

type ChangeItem =
  | { type: "replace"; parts: DiffChunk[] }
  | { type: "add"; text: string }
  | { type: "del"; text: string };

/** 只保留改动：相同行不显示，成对的删改并成一行做字级对比。 */
function buildChanges(base: string, next: string): ChangeItem[] {
  const items: ChangeItem[] = [];
  let dels: string[] = [];
  let adds: string[] = [];

  const flush = () => {
    const count = Math.max(dels.length, adds.length);
    for (let index = 0; index < count; index += 1) {
      const removed = dels[index];
      const added = adds[index];
      if (removed !== undefined && added !== undefined) {
        const parts = diffChars(removed, added);
        if (parts.some((part) => part.kind !== "same" && part.text.trim())) {
          items.push({ type: "replace", parts });
        }
      } else if (removed !== undefined) {
        if (removed.trim()) items.push({ type: "del", text: removed });
      } else if (added !== undefined) {
        if (added.trim()) items.push({ type: "add", text: added });
      }
    }
    dels = [];
    adds = [];
  };

  for (const line of diffLines(base, next)) {
    if (line.kind === "del") {
      dels.push(line.text);
    } else if (line.kind === "add") {
      adds.push(line.text);
    } else {
      flush();
    }
  }
  flush();
  return items;
}

const deltaText = (delta: number | null) => {  if (delta == null) return "—";
  const pp = Math.round(delta * 1000) / 10;
  return `${pp > 0 ? "+" : ""}${pp}pp`;
};

const deltaTone = (delta: number | null) =>
  delta == null || Math.abs(delta) < 0.0005 ? "flat" : delta > 0 ? "ok" : "bad";

export default function DeveloperPrompts({
  onOpenRuns,
  onOpenEvalset,
}: {
  onOpenRuns?: (experimentId?: number) => void;
  onOpenEvalset?: () => void;
}) {
  const user = loadUser();
  const canWrite = canEditPath(user, "/admin/config/llm");
  const canEval = levelOf(user, "evaluation") !== null;
  const canTest = canWrite && canEval;

  const [nodeKey, setNodeKey] = useState(LLM_NODES[0].key);
  const node = LLM_NODES.find((item) => item.key === nodeKey) ?? LLM_NODES[0];

  const [data, setData] = useState<LLMNodePromptListResponse | null>(null);
  const [nodeVersions, setNodeVersions] = useState<Record<string, string>>({});
  /** 4 个节点的线上 / 草稿快照，用于打包批次和判断是否有改动 */
  const [nodePromptData, setNodePromptData] = useState<
    Record<string, LLMNodePromptListResponse>
  >({});
  const [body, setBody] = useState("");
  const [tab, setTab] = useState<PromptTab>("online");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedFlash, setSavedFlash] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loadingHistoryVersion, setLoadingHistoryVersion] = useState<string | null>(null);
  const [historyNotice, setHistoryNotice] = useState("");
  const [historyError, setHistoryError] = useState("");

  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);
  const [datasetChoice, setDatasetChoice] = useState("");
  const [ab, setAb] = useState<PromptAbLatest | null>(null);
  const [abLoading, setAbLoading] = useState(true);
  const [abStarting, setAbStarting] = useState(false);
  const [abError, setAbError] = useState("");
  /** 结果不占左栏，收进右侧抽屉 */
  const [resultOpen, setResultOpen] = useState(false);

  /** A/B 报告统一走共享取数：两份实验详情 + 实验对比 */
  const report = useAbReport(
    resultOpen ? (ab?.a?.id ?? null) : null,
    resultOpen ? (ab?.b?.id ?? null) : null,
  );

  const online = data?.online ?? null;
  const draft = data?.draft ?? null;
  const baseline = draft?.body ?? online?.body ?? "";
  const dirty = Boolean(data) && body !== baseline;
  const liveChars = charsOf(online?.body ?? "");
  const draftChars = charsOf(body);
  const charDelta = draftChars - liveChars;

  /** 提示词旧版本不物理删除（A/B、评测按版本号引用），界面只展示最近 5 个上线版本 */
  const historyVersions = useMemo(
    () =>
      (data?.prompts ?? [])
        .filter((item) => !item.is_current && item.published_at)
        .sort((a, b) =>
          (b.published_at ?? b.created_at ?? "").localeCompare(
            a.published_at ?? a.created_at ?? "",
          ),
        )
        .slice(0, HISTORY_LIMIT),
    [data?.prompts],
  );

  const changes = useMemo(
    () => (tab === "diff" && online ? buildChanges(online.body, body) : []),
    [tab, online, body],
  );
  const diffRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (tab !== "diff") return;
    const firstChange = diffRef.current?.querySelector<HTMLElement>("mark, del");
    firstChange?.scrollIntoView({ block: "center" });
  }, [tab, changes]);

  const loadPrompts = useCallback(
    async (resetBody = false) => {
      try {
        const resp = await api.getLlmNodePrompts(nodeKey);
        setData(resp);
        setNodePromptData((prev) => ({ ...prev, [nodeKey]: resp }));
        setNodeVersions((prev) => ({
          ...prev,
          [nodeKey]: resp.online?.version ?? prev[nodeKey] ?? "",
        }));
        if (resetBody) {
          setBody(resp.draft?.body ?? resp.online.body);
          setTab(resp.draft ? "draft" : "online");
        }
        setError("");
      } catch (err) {
        setError(err instanceof Error ? err.message : "读取提示词失败");
      } finally {
        setLoading(false);
      }
    },
    [nodeKey],
  );

  const loadAb = useCallback(async () => {
    try {
      const resp = await api.getPromptAbLatest();
      setAb(resp.status === "idle" ? null : resp);
      setAbError("");
    } catch (err) {
      setAbError(err instanceof Error ? err.message : "读取测试结果失败");
    } finally {
      setAbLoading(false);
    }
  }, []);

  useEffect(() => {
    setData(null);
    setBody("");
    setLoading(true);
    setNotice("");
    setError("");
    setResultOpen(false);
    void loadPrompts(true);
  }, [nodeKey, loadPrompts]);

  /** A/B 结果按批次记录，与当前选中的节点无关；进页面拉一次即可。 */
  useEffect(() => {
    void loadAb();
  }, [loadAb]);

  /** 左栏节点列表要显示各节点当前版本；批测也要一次拿到 4 个节点的草稿。 */
  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        const entries = await Promise.all(
          LLM_NODES.map(async (item) => {
            const resp = await api.getLlmNodePrompts(item.key);
            return [item.key, resp] as const;
          }),
        );
        if (!alive) return;
        const snapshots = Object.fromEntries(entries);
        setNodePromptData(snapshots);
        setNodeVersions(
          Object.fromEntries(
            entries.map(([key, resp]) => [key, resp.online?.version ?? ""]),
          ),
        );
      } catch {
        /* 拿不到就不显示版本，不影响正文 */
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!canTest) return;
    void (async () => {
      try {
        const [dsResp, evResp, exResp] = await Promise.all([
          api.getEvalDatasets(),
          api.getEvalEvaluators(),
          api.getEvalExamples().catch(() => ({ examples: [] as EvalExample[] })),
        ]);
        const list = dsResp.datasets ?? [];
        setDatasets(list);
        setExamples(exResp.examples ?? []);
        setEvaluators(evResp.evaluators ?? []);
        setDatasetChoice((current) => {
          if (
            current &&
            (current === AB_SUBSET_STANDARD ||
              current === AB_SUBSET_REGRESSION ||
              list.some((item) => item.id === current && item.example_count > 0))
          ) {
            return current;
          }
          return list.find((item) => item.example_count > 0)?.id ?? "";
        });
      } catch {
        setDatasets([]);
      }
    })();
  }, [canTest]);

  /** 排队/运行中每 1.5 秒拉一次进度；跑完自动停。 */
  useEffect(() => {
    if (!ab || (ab.status !== "queued" && ab.status !== "running")) return;
    let alive = true;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const next = await api.getPromptAbLatest();
          if (alive) setAb(next.status === "idle" ? null : next);
        } catch {
          /* 轮询失败下一轮再试 */
        }
      })();
    }, 1500);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [ab?.status, ab?.group]);

  const switchNode = (key: (typeof LLM_NODES)[number]["key"]) => {
    if (key === nodeKey) return;
    if (dirty && !window.confirm("当前草稿有未保存的改动，切换节点会丢失，继续？")) {
      return;
    }
    setNodeKey(key);
  };

  const flashSaved = () => {
    setSavedFlash(true);
    window.setTimeout(() => setSavedFlash(false), 2000);
  };

  const saveDraft = async () => {
    if (!online) return;
    if (!body.trim()) {
      setError("提示词正文不能为空");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api.saveLlmNodePromptDraft(nodeKey, {
        body,
        base_version: online.version,
      });
      await loadPrompts(false);
      flashSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存草稿失败");
    } finally {
      setSaving(false);
    }
  };

  const discardDraft = async () => {
    if (!draft) return;
    if (!window.confirm("重置草稿？会丢弃当前草稿，正文回到线上版本。")) return;
    setSaving(true);
    setError("");
    try {
      await api.discardLlmNodePromptDraft(nodeKey);
      await loadPrompts(true);
      setNotice("草稿已重置，正文回到线上版本");
    } catch (err) {
      setError(err instanceof Error ? err.message : "重置草稿失败");
    } finally {
      setSaving(false);
    }
  };

  const loadVersionAsDraft = async (version: string, versionBody: string) => {
    if (!online) return;
    if (
      (draft || dirty) &&
      !window.confirm(
        `用 ${versionLabel(version)} 覆盖当前草稿？线上版本不受影响。`,
      )
    ) {
      return;
    }
    setLoadingHistoryVersion(version);
    setHistoryNotice("");
    setHistoryError("");
    try {
      await api.saveLlmNodePromptDraft(nodeKey, {
        body: versionBody,
        base_version: version,
      });
      await loadPrompts(false);
      setBody(versionBody);
      setTab("draft");
      flashSaved();
      setHistoryNotice(
        `已把 ${versionLabel(version)} 存成草稿，发布后才会生效。`,
      );
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "存为草稿失败");
    } finally {
      setLoadingHistoryVersion(null);
    }
  };

  const startAb = async () => {
    if (!datasetChoice) {
      setAbError("先选一个评测集");
      return;
    }
    if (dirty) {
      setAbError("当前草稿有改动没保存，先保存再测");
      return;
    }
    if (noBatchChanges) {
      setAbError("4 个节点的草稿都和线上一致，改一个节点再测");
      return;
    }
    setAbStarting(true);
    setAbError("");
    try {
      await api.startPromptAb({
        dataset_id: dataset ? dataset.id : "",
        case_ids: subsetCases?.map((item) => item.id),
        repetitions: 1,
      });
      await loadAb();
    } catch (err) {
      setAbError(err instanceof Error ? err.message : "发起 A/B 测试失败");
    } finally {
      setAbStarting(false);
    }
  };

  /** 按这次 A/B 的题目和轮次重跑；提示词重新取 4 个节点的当前草稿。 */
  const rerunAb = async () => {
    if (!ab) return;
    if (dirty) {
      setAbError("草稿有改动没保存，先保存草稿再重跑");
      return;
    }
    if (noBatchChanges) {
      setAbError("4 个节点的草稿都和线上一致，没法重跑");
      return;
    }
    setAbStarting(true);
    setAbError("");
    try {
      await api.startPromptAb({
        dataset_id: ab.dataset_id,
        case_ids: ab.case_ids ?? [],
        repetitions: ab.a?.repetitions ?? 1,
      });
      setResultOpen(false);
      await loadAb();
    } catch (err) {
      setAbError(err instanceof Error ? err.message : "重跑 A/B 测试失败");
    } finally {
      setAbStarting(false);
    }
  };

  /** 共享报告的人工复核：落库后重新拉同一份报告数据 */
  const reviewAb = async (
    runId: number,
    note: string,
    status: "pass" | "fail" | "",
  ) => {
    await api.reviewEvalCaseRun(runId, status, note);
    await report.reload(true);
  };

  const dataset = datasets.find((item) => item.id === datasetChoice) ?? null;
  /** 选了「标准集 / 回归集」时，跨评测集取所有打了该标记的题 */
  const subsetCases = useMemo(() => {
    if (datasetChoice === AB_SUBSET_STANDARD) {
      return examples.filter((item) => item.is_standard);
    }
    if (datasetChoice === AB_SUBSET_REGRESSION) {
      return examples.filter((item) => item.is_regression);
    }
    return null;
  }, [datasetChoice, examples]);
  const subsetCounts = useMemo(
    () => ({
      standard: examples.filter((item) => item.is_standard).length,
      regression: examples.filter((item) => item.is_regression).length,
    }),
    [examples],
  );
  const abCaseCount = subsetCases ? subsetCases.length : (dataset?.example_count ?? 0);
  const runnableDatasets = useMemo(
    () => datasets.filter((item) => (item.example_count ?? 0) > 0),
    [datasets],
  );
  const datasetEvaluators = useMemo(
    () =>
      dataset
        ? evaluators.filter(
            (item) => item.enabled && (item.dataset_ids ?? []).includes(dataset.id),
          )
        : [],
    [dataset, evaluators],
  );
  /** 当前 4 个节点的线上 / 草稿，用来预览这次批次会打包哪些版本。 */
  const batchDraftNodes = useMemo(
    () =>
      LLM_NODES.map((item) => {
        const snapshot = nodePromptData[item.key];
        const onlineVersion =
          snapshot?.online?.version || nodeVersions[item.key] || "";
        const changed = Boolean(
          snapshot?.draft &&
            snapshot.online &&
            snapshot.draft.body.trim() !== snapshot.online.body.trim(),
        );
        return {
          key: item.key,
          name: item.name,
          onlineVersion,
          targetVersion: changed
            ? `${onlineVersion}·草稿`
            : onlineVersion,
          changed,
        };
      }),
    [nodePromptData, nodeVersions],
  );
  const changedBatchNodes = batchDraftNodes.filter((item) => item.changed);
  const batchStateReady = LLM_NODES.every((item) =>
    Boolean(nodePromptData[item.key]),
  );
  const noBatchChanges = batchStateReady && changedBatchNodes.length === 0;
  const batchLastDraftAt = useMemo(() => {
    const stamps = Object.values(nodePromptData)
      .map((item) => item.draft?.updated_at ?? "")
      .filter(Boolean)
      .sort();
    return stamps[stamps.length - 1] ?? "";
  }, [nodePromptData]);
  const abTotal = ab?.progress?.total ?? 0;
  const abDone = ab?.progress?.done ?? 0;
  const abPercent = abTotal ? Math.round((abDone / abTotal) * 100) : 0;
  const runningSide =
    ab?.a && ab.a.status !== "done" && ab.a.status !== "failed" ? "A · 线上" : "B · 草稿";

  const aRate = rateOf(ab?.a);
  const bRate = rateOf(ab?.b);
  const abDelta = aRate != null && bRate != null ? bRate - aRate : null;
  const abBatchNodes = ab?.batch_nodes?.length
    ? ab.batch_nodes
    : LLM_NODES.map((item) => {
        const base = ab?.a?.config?.prompt_versions?.[item.key] ?? "";
        const target = ab?.b?.config?.prompt_versions?.[item.key] ?? base;
        return {
          node_id: item.key,
          name: item.name,
          base_version: base,
          target_version: target,
          base_label: versionLabel(base),
          target_label: versionLabel(target),
          changed: target !== base,
        };
      });
  const abBatchNo = ab?.batch_no || ab?.a?.ab_batch_no || 0;
  const abChangedNodes = abBatchNodes.filter((item) => item.changed);
  const abBatchText = abBatchNodes
    .map((item) =>
      item.changed
        ? `${item.name} ${versionLabel(item.base_version)}→${versionLabel(item.target_version)}`
        : `${item.name} ${versionLabel(item.base_version)}`,
    )
    .join(" · ");
  const abScope = subsetCases
    ? {
        name:
          datasetChoice === AB_SUBSET_STANDARD ? "标准集" : "回归集",
        questions: `${subsetCases.length} 题`,
        evaluators: "跨评测集",
      }
    : dataset
      ? {
          name: dataset.name,
          questions: `${dataset.example_count} 题`,
          evaluators: datasetEvaluators.length
            ? `${datasetEvaluators.length} 个评估器`
            : "默认评估器",
        }
      : null;
  const abSetupHint = dirty
    ? "当前草稿有改动没保存，先点「保存草稿」再测。"
    : !batchStateReady
      ? "正在读取 4 个节点的提示词版本…"
      : noBatchChanges
        ? "4 个节点的草稿都和线上一致，改一个节点再测。"
        : !abScope
          ? runnableDatasets.length
            ? "选一个评测集，会按整个批次跑 A 线上、B 草稿两遍。"
            : "还没有有题的评测集。先去「评测集」建题，再回来跑 A/B。"
          : "";
  const abStatusLabel =
    ab == null
      ? "还没测过"
      : ab.status === "queued"
        ? `排队中${
            ab.queue_position === 1
              ? " · 下一个开始"
              : ab.queue_position
                ? ` · 前面还有 ${Math.max(0, ab.queue_position - 1)} 个`
                : ""
          }`
        : ab.status === "running"
          ? "测试中"
          : ab.status === "done"
            ? "已完成"
            : ab.status === "failed"
              ? "测试失败"
              : ab.status === "cancelled"
                ? "已取消"
                : "—";

  const stale =
    ab?.status === "done" &&
    Boolean(batchLastDraftAt && ab.created_at) &&
    new Date(`${batchLastDraftAt}Z`) > new Date(`${ab.created_at}Z`);

  const rerunHint = !canTest
    ? "没有评测权限"
    : dirty
      ? "草稿有改动没保存，先保存草稿再重跑"
      : !batchStateReady
        ? "正在读取 4 个节点的草稿"
        : noBatchChanges
          ? "4 个节点的草稿都和线上一致，没法重跑"
          : "按当前评测集挂载的评估器重跑批次 A/B";

  return (
    <div className="dev-prompts">
      <div className="dev-work">
        <aside className="dev-rail">
          <section className="adm-card dev-params">
            <h2 className="dev-section-title">提示词版本</h2>

            <div className="dev-node-list" role="tablist" aria-label="提示词节点">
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
                <span className="dev-param-block__tag">线上运行</span>
                <em>
                  {online?.source === "code" ? "代码基线" : fmtAt(online?.published_at)}
                  {online?.published_by ? ` · ${online.published_by}` : ""}
                </em>
              </div>
              {online ? (
                <>
                  <div className="dev-read-grid">
                    <div className="dev-read-field">
                      <span>版本号</span>
                      <b title={online.version}>{versionLabel(online.version)}</b>
                    </div>
                    <div className="dev-read-field">
                      <span>发布时间</span>
                      <b>{online.published_at ? fmtAt(online.published_at) : "未发布"}</b>
                    </div>
                    <div className="dev-read-field">
                      <span>发布人</span>
                      <b title={online.published_by}>
                        {online.published_by || (online.source === "code" ? "系统内置" : "—")}
                      </b>
                    </div>
                    <div className="dev-read-field">
                      <span>正文规模</span>
                      <b>
                        {liveChars} 字 · {online.body.split("\n").length} 行
                      </b>
                    </div>
                  </div>
                </>
              ) : (
                <div className="dev-read-grid" role="status" aria-busy="true">
                  <span className="skl-sr">正在读取提示词版本</span>
                  {[0, 1, 2, 3].map((index) => (
                    <div className="dev-read-field" key={index}>
                      <Skeleton shape="text" w={48} />
                      <Skeleton shape="text" w={96} />
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="dev-param-block">
              <div className="dev-param-block__head">
                <span className="dev-param-block__tag">草稿</span>
                <em className={dirty ? "is-dirty" : ""}>
                  {dirty ? "有改动未保存" : draft ? "草稿" : "与线上一致"}
                  {draft ? ` · ${fmtAt(draft.updated_at)}` : ""}
                </em>
              </div>
              <p className="dev-param-block__vals">
                <b>{draftChars}</b> 字
                {draft ? (
                  <em>
                    基于 {versionLabel(draft.base_version || online?.version)}
                    {liveChars && draftChars !== liveChars
                      ? ` · 较线上 ${charDelta > 0 ? "+" : ""}${charDelta} 字`
                      : ""}
                  </em>
                ) : null}
              </p>
              {draft?.updated_by ? (
                <p className="dev-param-block__caption">最后保存：{draft.updated_by}</p>
              ) : null}

              <div className="dev-params__ops">
                <button
                  type="button"
                  className={`adm-btn adm-btn--primary adm-btn--block dev-params__save${
                    savedFlash ? " is-saved" : ""
                  }`}
                  disabled={!canWrite || !dirty || saving}
                  onClick={() => void saveDraft()}
                >
                  {saving ? "保存中…" : dirty ? "保存草稿" : draft ? "草稿已保存" : "保存草稿"}
                </button>
                <div className="dev-params__subops">
                  {draft ? (
                    <button
                      type="button"
                      className="evc-linkbtn"
                      disabled={saving}
                      onClick={() => void discardDraft()}
                    >
                      重置草稿
                    </button>
                  ) : null}
                </div>
              </div>
            </div>

            {notice ? <p className="dev-notice">{notice}</p> : null}
            {error ? <p className="dev-error">{error}</p> : null}
          </section>

          <section className="adm-card dev-ab dev-ab--rail">
            <div className="dev-ab-head">
              <div className="dev-ab-head__left">
                <h2 className="dev-section-title">Prompt A/B 测试</h2>
                <p className="dev-ab-batchline">
                  {ab
                    ? `批次 ${abBatchNo || "—"} · ${abBatchNodes.length} 个节点${
                        abChangedNodes.length
                          ? ` · ${abChangedNodes.length} 个有改动`
                          : ""
                      }`
                    : "按 4 个节点整批测试"}
                </p>
              </div>
              <span
                className={`dev-status dev-status--${
                  ab?.status === "done"
                    ? "succeeded"
                    : ab?.status === "failed"
                      ? "failed"
                      : ab?.status === "running"
                        ? "running"
                        : "queued"
                }`}
              >
                {abStatusLabel}
              </span>
            </div>

            {abError ? <p className="dev-error">{abError}</p> : null}

            {ab?.status === "queued" || ab?.status === "running" ? (
              <div className="dev-ab-progress">
                <div className="dev-progress">
                  <span style={{ width: `${abPercent}%` }} />
                </div>
                <div className="dev-progress-row">
                  <span>
                    {abDone}/{abTotal} 条运行 ·{" "}
                    {ab.status === "queued" ? "等待开始" : `正在跑 ${runningSide}`}
                  </span>
                  <span>{abPercent}%</span>
                </div>
                <p className="dev-hint">
                  {ab.status === "queued"
                    ? ab.queue_position === 1
                      ? "排在第 1 位，轮到就自动开始。"
                      : `前面还有 ${Math.max(0, (ab.queue_position || 1) - 1)} 个任务，轮到你自动开始。`
                    : ab.progress.current_case
                      ? `当前：${ab.progress.current_case}`
                      : "正在创建用例运行…"}
                  {" "}结果会自动存进「运行记录」。
                </p>
              </div>
            ) : null}

            {ab?.status === "failed" ? (
              <p className="dev-error">
                测试失败：{ab.a?.progress?.error || ab.b?.progress?.error || "查看运行记录里的错误"}
              </p>
            ) : null}

            {ab?.status === "done" ? (
              <div className="dev-ab-summary">
                <div className="dev-ab-summary__rates">
                  <span>
                    A 线上批次 <b>{pct(aRate)}</b>
                  </span>
                  <em className={`is-${deltaTone(abDelta)}`}>
                    {abDelta == null ? "—" : deltaText(abDelta)}
                  </em>
                  <span>
                    B 草稿批次 <b>{pct(bRate)}</b>
                  </span>
                </div>
                <button
                  type="button"
                  className="adm-btn adm-btn--primary"
                  onClick={() => setResultOpen(true)}
                >
                  查看测试结果
                </button>
              </div>
            ) : null}

            <div className="dev-ab-setup">
              {!canTest ? (
                <p className="dev-hint">
                  {canWrite ? "没有评测权限，不能发起 A/B 测试。" : "只读账号不能发起测试。"}
                </p>
              ) : (
                  <>
                    <div className="dev-ab-setup__row">
                      <label className="dev-field dev-ab-pick">
                        <select
                          className="adm-select"
                          aria-label="评测集"
                          value={datasetChoice}
                          onChange={(event) => setDatasetChoice(event.target.value)}
                        >
                          <option value="">选评测集</option>
                          <optgroup label="按标记（跨评测集）">
                            <option value={AB_SUBSET_STANDARD}>
                              标准集 · {subsetCounts.standard} 题
                            </option>
                            <option value={AB_SUBSET_REGRESSION}>
                              回归集 · {subsetCounts.regression} 题
                            </option>
                          </optgroup>
                          {runnableDatasets.length ? (
                            <optgroup label="按评测集">
                              {runnableDatasets.map((item) => (
                                <option key={item.id} value={item.id}>
                                  {item.name} · {item.example_count} 题
                                </option>
                              ))}
                            </optgroup>
                          ) : null}
                        </select>
                      </label>
                      <button
                        type="button"
                        className="adm-btn adm-btn--primary dev-ab-run"
                        disabled={
                          abStarting ||
                          !abCaseCount ||
                          dirty ||
                          !batchStateReady ||
                          noBatchChanges
                        }
                        onClick={() => void startAb()}
                      >
                        {abStarting ? "提交中…" : "开始 A/B 测试"}
                      </button>
                    </div>

                    <div className="dev-ab-brief">
                      {batchStateReady ? (
                        <section
                          className="dev-ab-batchcard"
                          aria-label="待测批次"
                        >
                          <div className="dev-ab-batchcard__head">
                            <span className="dev-ab-card__eyebrow">
                              待测批次
                            </span>
                            <span className="dev-ab-batchcard__count">
                              {batchDraftNodes.length} 个节点
                            </span>
                          </div>
                          <div className="dev-ab-batchcard__list">
                            {batchDraftNodes.map((item) => (
                              <div
                                key={item.key}
                                className={`dev-ab-batchcard__node${
                                  item.changed ? " is-changed" : ""
                                }`}
                              >
                                <span className="dev-ab-batchcard__name">
                                  {item.name}
                                </span>
                                <span className="dev-ab-batchcard__versions">
                                  <b>{versionLabel(item.onlineVersion)}</b>
                                  {item.changed ? (
                                    <>
                                      <i aria-hidden="true">→</i>
                                      <b className="is-draft">
                                        {versionLabel(item.targetVersion)}
                                      </b>
                                    </>
                                  ) : (
                                    <em>沿用</em>
                                  )}
                                </span>
                              </div>
                            ))}
                          </div>
                        </section>
                      ) : null}
                    </div>

                    {abSetupHint ? (
                      <p className="dev-ab-note">{abSetupHint}</p>
                    ) : null}

                    {!runnableDatasets.length && onOpenEvalset ? (
                      <button type="button" className="evc-linkbtn" onClick={onOpenEvalset}>
                        去评测集建题 →
                      </button>
                    ) : null}
                  </>
                )}
            </div>
          </section>

          <VersionHistoryCard
            limit={HISTORY_LIMIT}
            subtitle="只保留上线过的提示词版本，按最近上线时间排序。不能直接切回线上，先存为草稿，发布后才会生效。"
            empty="还没有上线记录。发布新版本后，上一版会留在这里。"
            notice={historyNotice}
            error={historyError}
            items={historyVersions.map((item, index) => {
              const text = item.body.replace(/\s+/g, " ").trim();
              return {
                key: item.version,
                time: fmtAt(item.published_at ?? item.created_at),
                version: versionLabel(item.version),
                badge: index === 0 ? "上一版" : undefined,
                summary: (
                  <>
                    <span>{charsOf(item.body)} 字</span>
                    <p>{text.length > 72 ? `${text.slice(0, 72)}…` : text}</p>
                  </>
                ),
                who: item.published_by || item.created_by || "—",
                actionLoading: loadingHistoryVersion === item.version,
                actionDisabled: !canWrite || loadingHistoryVersion !== null,
                actionTitle: `把 ${versionLabel(item.version)} 存成草稿，发布后才会生效`,
                onAction: () => void loadVersionAsDraft(item.version, item.body),
              };
            })}
          />
        </aside>

        <div className="dev-panel">
          <section className="adm-card dev-prompt-card">
            <div className="dev-prompt-head">
              <div>
                <h2 className="dev-section-title">提示词正文</h2>
              </div>
              <div className="dev-prompt-head__side">
                {tab === "diff" ? (
                  <span className="dev-prompt-head__meta">{changes.length} 处改动</span>
                ) : null}
                <div className="dev-prompt-tabs" role="tablist" aria-label="提示词视图">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "online"}
                    className={tab === "online" ? "is-active" : ""}
                    onClick={() => setTab("online")}
                  >
                    线上版本
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "draft"}
                    className={tab === "draft" ? "is-active" : ""}
                    onClick={() => setTab("draft")}
                  >
                    草稿
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "diff"}
                    className={tab === "diff" ? "is-active" : ""}
                    onClick={() => setTab("diff")}
                  >
                    diff
                  </button>
                </div>
              </div>
            </div>

            {loading && !data ? (
              <div className="dev-prompt-view" role="status" aria-busy="true">
                <span className="skl-sr">正在读取提示词</span>
                <SkeletonText lines={10} />
              </div>
            ) : tab === "online" ? (
              <pre className="dev-prompt-view">{online?.body || "（空）"}</pre>
            ) : tab === "draft" ? (
              <>
                <textarea
                  className="adm-textarea dev-prompt-editor"
                  value={body}
                  disabled={!canWrite}
                  spellCheck={false}
                  aria-label="草稿正文"
                  onChange={(event) => {
                    setBody(event.target.value);
                    setNotice("");
                  }}
                />
                <div className="dev-prompt-editorfoot">
                  <span>
                    {draft
                      ? `草稿最后保存于 ${fmtAt(draft.updated_at)}${draft.updated_by ? ` · ${draft.updated_by}` : ""}`
                      : "还没保存过草稿；点左侧「保存草稿」才会落库"}
                  </span>
                </div>
              </>
            ) : changes.length === 0 ? (
              <p className="dev-empty-line">草稿和线上完全一致，没有改动。</p>
            ) : (
              <div className="dev-prompt-diff dev-prompt-diff--marks" ref={diffRef}>
                {changes.map((item, index) => (
                  <p key={index} className="dev-mark-line">
                    {item.type === "replace"
                      ? item.parts.map((part, partIndex) =>
                          part.kind === "same" ? (
                            <span key={partIndex}>{part.text}</span>
                          ) : part.kind === "del" ? (
                            <del key={partIndex}>{part.text}</del>
                          ) : (
                            <mark key={partIndex}>{part.text}</mark>
                          ),
                        )
                      : item.type === "add" ? (
                        <mark>{item.text}</mark>
                      ) : (
                        <del>{item.text}</del>
                      )}
                  </p>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      {resultOpen && ab?.status === "done" ? (
        <AbReport
            a={ab.a}
            b={ab.b}
            detailA={report.detailA}
            detailB={report.detailB}
            compare={report.compare}
            evaluators={evaluators}
            loading={report.loading}
            error={report.error}
            stale={stale}
            actions={
              canTest ? (
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--ghost"
                  disabled={
                    dirty || !batchStateReady || noBatchChanges || abStarting
                  }
                  title={rerunHint}
                  onClick={() => void rerunAb()}
                >
                  {abStarting ? "提交中…" : "重跑一次"}
                </button>
              ) : null
            }
            onClose={() => setResultOpen(false)}
            onReview={reviewAb}
          />
      ) : null}

    </div>
  );
}
