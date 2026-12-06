import { useEffect, useMemo, useRef, useState } from "react";

import { api } from "../../api";
import { RefreshHint, Skeleton, SkeletonForm } from "../../components/ui/Skeleton";
import { markInboxSeen } from "../../inbox";
import type {
  EvalEvaluator,
  ReleaseBundle,
  ReleaseDiffItem,
  ReleaseGateConfig,
  ReleaseOverview,
  ReleasePublication,
  ReleaseRunDetail,
} from "../../types";
import { NODE_TAB_NAMES } from "../data/configmodel";
import AbReport from "../components/AbReport";
import Drawer from "../components/Drawer";
import { useAbReport } from "../useAbReport";
import ReleaseCreateFlow from "./ReleaseCreateFlow";
import "./release-manager.css";

const GLOBAL_LABELS: Record<string, string> = {
  llm_provider: "模型提供方",
  llm_base_url: "接口地址",
  llm_model: "全局模型",
  llm_temperature: "全局温度",
  llm_context_window: "上下文窗口",
  llm_reasoning_effort: "思考强度",
};

const STATUS_TEXT: Record<string, string> = {
  queued: "排队中",
  indexing: "建候选索引",
  running: "运行中",
  cancelling: "取消中",
  cancelled: "已取消",
  done: "已完成",
  failed: "失败",
  publishing: "发布中",
  succeeded: "已发布",
  rolled_back: "已自动回退",
};

type PromptChoice = {
  source: "online" | "draft";
};

type VersionChoice = {
  source: "online" | "draft";
};

function parseTime(raw: string | null | undefined): Date | null {
  if (!raw) return null;
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(raw);
  const at = new Date(hasZone ? raw : `${raw}Z`);
  return Number.isNaN(at.getTime()) ? null : at;
}

function fmtTime(raw: string | null | undefined): string {
  const at = parseTime(raw);
  if (!at) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${at.getFullYear()}-${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
}

function fmtDuration(start: string | null | undefined, end: string | null | undefined): string {
  const from = parseTime(start);
  const to = parseTime(end);
  if (!from || !to) return "";
  const seconds = Math.max(0, Math.round((to.getTime() - from.getTime()) / 1000));
  if (seconds < 60) return `${seconds} 秒`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} 小时 ${rest} 分钟` : `${hours} 小时`;
}

function pct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return `${Math.round(value)}%`;
}

/** 错误信息只留第一行；长堆栈不往页面上铺。 */
function shortText(raw: string | null | undefined, max = 140): string {
  if (!raw) return "";
  const first = raw.split("\n")[0].trim();
  return first.length > max ? `${first.slice(0, max)}…` : first;
}

function diffValue(value: unknown): string {
  if (value == null) return "—";
  if (Array.isArray(value)) {
    return value.map((item) => shortValue(item)).join("、") || "—";
  }
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    if (typeof record.profile_name === "string" && record.profile_name) {
      return record.profile_name;
    }
    if (typeof record.model === "string" && record.model) {
      return record.model;
    }
    const parts = Object.entries(record)
      .filter(([, item]) => item != null && item !== "")
      .slice(0, 4)
      .map(([key, item]) => `${key}=${shortValue(item)}`);
    return parts.join("，") || "—";
  }
  return String(value);
}

function shortValue(value: unknown): string {
  if (value == null) return "—";
  if (typeof value === "object") {
    try {
      const text = JSON.stringify(value);
      return text.length > 48 ? `${text.slice(0, 45)}…` : text;
    } catch {
      return "对象";
    }
  }
  return String(value);
}

type PickOption = {
  value: string;
  label: string;
  tone?: "online" | "draft";
  disabled?: boolean;
};

function versionOptions(hasDraft: boolean): PickOption[] {
  return [
    { value: "online", label: "线上", tone: "online" },
    { value: "draft", label: "候选", tone: "draft", disabled: !hasDraft },
  ];
}

function ReleasePicker({
  options,
  value,
  onChange,
  label,
  disabled = false,
}: {
  options: PickOption[];
  value: string;
  onChange: (value: string) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <div
      className={`release-picker${disabled ? " is-disabled" : ""}`}
      role="group"
      aria-label={label}
    >
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          className={`release-picker__opt is-${option.tone ?? "online"}${
            value === option.value ? " is-active" : ""
          }`}
          disabled={disabled || option.disabled}
          onClick={() => onChange(option.value)}
        >
          <b>{option.label}</b>
        </button>
      ))}
    </div>
  );
}

/** 选择器只负责切换线上/候选；具体是哪一版草稿，放在下面单独一行。 */
function ReleasePickMeta({
  tag = "草稿",
  version,
  status = "待发布",
  time,
  who,
  summary,
}: {
  tag?: string;
  version?: string;
  status?: string | null;
  time?: string | null;
  who?: string;
  summary?: string;
}) {
  if (!version && !time && !who && !summary) return null;
  return (
    <div className="release-pickmeta">
      <span className="release-pickmeta__tag">{tag}</span>
      {version ? <b>{version}</b> : null}
      {status !== null ? (
        <em>
          {status}
          {time ? ` · ${fmtTime(time)}` : ""}
        </em>
      ) : null}
      {who ? <span>最后保存：{who}</span> : null}
      {summary ? <span className="release-pickmeta__summary">{summary}</span> : null}
    </div>
  );
}

function retrievalSummary(params: Record<string, unknown>): string {
  const keyword = params.keyword_top_n;
  const semantic = params.semantic_top_n;
  const finalTopK = params.final_top_k;
  const engine = params.semantic_engine;
  const parts: string[] = [];
  if (keyword != null) parts.push(`关键词 ${keyword}`);
  if (semantic != null) parts.push(`语义 ${semantic}`);
  if (finalTopK != null) parts.push(`Top K ${finalTopK}`);
  if (engine) parts.push(engine === "local" ? "本地向量" : "大模型改写");
  return parts.join(" · ");
}

export default function ReleaseManager() {
  // 进过发布管理就算看过：门禁未通过、发布失败的红点随之清掉
  useEffect(() => {
    void markInboxSeen("release");
  }, []);

  const [data, setData] = useState<ReleaseOverview | null>(null);
  const [history, setHistory] = useState<Array<{
    id: number;
    version: string;
    name: string;
    status: string;
    bundle_hash: string;
    gate_result: { passed?: boolean; summary?: { overall?: { rate?: number } } };
    release_run_id: number | null;
    created_by: string;
    created_at: string | null;
  }>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [promptChoices, setPromptChoices] = useState<Record<string, PromptChoice>>({});
  const [retrievalChoice, setRetrievalChoice] = useState<VersionChoice>({ source: "online" });
  const [chunkChoice, setChunkChoice] = useState<VersionChoice>({ source: "online" });
  const [chunkIndexId, setChunkIndexId] = useState<number | null>(null);
  const [modelChoices, setModelChoices] = useState<Record<string, "online" | "draft">>({});

  const [datasetId, setDatasetId] = useState("");
  const [repetitions, setRepetitions] = useState(1);

  const [run, setRun] = useState<ReleaseRunDetail | null>(null);
  const [running, setRunning] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [runDrawerOpen, setRunDrawerOpen] = useState(false);
  const [runDrawerTab, setRunDrawerTab] = useState<"run" | "gate">("gate");
  const [runMode, setRunMode] = useState<"ab" | "candidate">("ab");
  const [diffOpen, setDiffOpen] = useState(false);
  const [diff, setDiff] = useState<ReleaseDiffItem[]>([]);
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);

  const [gateDraft, setGateDraft] = useState<ReleaseGateConfig | null>(null);
  const [savedGate, setSavedGate] = useState<ReleaseGateConfig | null>(null);
  const [gateDirty, setGateDirty] = useState(false);
  const [savingGate, setSavingGate] = useState(false);

  const [publish, setPublish] = useState<ReleasePublication | null>(null);
  const [publishing, setPublishing] = useState(false);
  /** 同步准入：按钮禁用只表达状态，连点时仍要靠它挡住第二次提交 */
  const publishingRef = useRef(false);
  const [emergency, setEmergency] = useState<{ id: number; version: string } | null>(null);
  const [emergencyReason, setEmergencyReason] = useState("");
  const [emergencyBusy, setEmergencyBusy] = useState(false);

  const initialized = useRef(false);

  /** 报告里的「评估器统计」要按评分器名称聚合，和运行记录同一份字典 */
  useEffect(() => {
    void (async () => {
      try {
        const resp = await api.getEvalEvaluators();
        setEvaluators(resp.evaluators ?? []);
      } catch {
        setEvaluators([]);
      }
    })();
  }, []);

  /** 逐条结果不再单独做一套，直接复用运行记录那套 A/B 测试报告：页面内嵌摘要，细节点开抽屉 */
  const report = useAbReport(run?.a?.id ?? null, run?.b?.id ?? null, 4000);

  /** 把浏览器的英文网络错误翻成人话 */
  const readableError = (err: unknown) => {
    const msg = err instanceof Error ? err.message : "";
    if (/Failed to fetch|NetworkError|Load failed|fetch/i.test(msg)) {
      return "连不上本地服务，后端可能正在重启";
    }
    return msg || "读取发布管理失败";
  };

  const load = async (reset = false): Promise<boolean> => {
    try {
      const [overview, snapshots] = await Promise.all([
        api.getReleaseOverview(),
        api.listReleaseSnapshots(),
      ]);
      setData(overview);
      setHistory(snapshots.snapshots);
      setGateDraft(overview.gate);
      setSavedGate(overview.gate);
      setGateDirty(false);
      setError("");
      if (reset || !initialized.current) {
        initialized.current = true;
        setPromptChoices(
          Object.fromEntries(
            overview.blocks.prompts.nodes.map((node) => [node.node_id, { source: "online" as const }]),
          ),
        );
        setModelChoices(
          Object.fromEntries(
            overview.blocks.model.nodes.map((node) => [node.node_id, "online" as const]),
          ),
        );
        setRetrievalChoice({ source: "online" });
        setChunkChoice({ source: "online" });
        setChunkIndexId(overview.blocks.chunk.index_versions.online_id);
        setDatasetId((current) => current || overview.datasets[0]?.id || "");
        const focus = overview.active_run ?? overview.latest_run;
        if (focus) {
          try {
            const detail = await api.getReleaseRun(focus.id);
            setRun(detail);
            setRunning(["queued", "indexing", "running", "cancelling"].includes(detail.status));
          } catch {
            setRun(null);
            setRunning(false);
          }
        } else {
          setRun(null);
          setRunning(false);
        }
      }
    } catch (err) {
      setError(readableError(err));
      return false;
    } finally {
      setLoading(false);
    }
    return true;
  };

  /** 首屏读失败（常见于本地后端正在重启）自动再试两次，别直接把人扔到一张空页上 */
  useEffect(() => {
    void (async () => {
      let ok = await load(true);
      for (let attempt = 0; attempt < 2 && !ok; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 1200 * (attempt + 1)));
        ok = await load(true);
      }
    })();
  }, []);

  useEffect(() => {
    if (!run || !["queued", "indexing", "running", "cancelling"].includes(run.status)) return;
    const timer = window.setInterval(async () => {
      try {
        const next = await api.getReleaseRun(run.id);
        setRun(next);
        if (next.status === "done" || next.status === "failed" || next.status === "cancelled") {
          setRunning(false);
          void load(false);
        }
      } catch {
        /* 轮询失败不打断页面，下一次再试 */
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [run?.id, run?.status]);

  useEffect(() => {
    if (!publish || !["publishing"].includes(publish.status)) return;
    const timer = window.setInterval(async () => {
      try {
        const next = await api.getReleasePublication(publish.id);
        setPublish(next);
        if (next.status !== "publishing") {
          publishingRef.current = false;
          setPublishing(false);
          if (next.status === "succeeded") {
            setNotice(`已发布 ${next.version}`);
          } else {
            setError(next.error || "发布失败，已自动恢复到发布前状态");
          }
          void load(true);
        }
      } catch {
        /* 下一次再试 */
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [publish?.id, publish?.status]);

  const blocks = data?.blocks;
  const retrievalDraft =
    blocks?.retrieval.versions.find((item) => item.id === blocks.retrieval.draft_id) ?? null;
  const chunkDraft =
    blocks?.chunk.versions.find((item) => item.id === blocks.chunk.draft_id) ?? null;
  const selectedChunkIndex =
    chunkIndexId == null
      ? null
      : blocks?.chunk.index_versions.versions.find((item) => item.id === chunkIndexId) ?? null;

  const buildBundle = (): ReleaseBundle => {
    const base = data?.current;
    if (!base) throw new Error("配置尚未加载完成");

    const app_settings = { ...(base.app_settings || {}) };
    const llm_nodes: ReleaseBundle["llm_nodes"] = {};
    for (const node of blocks?.model.nodes ?? []) {
      if (modelChoices[node.node_id] === "draft" && node.draft) {
        llm_nodes[node.node_id] = node.draft as ReleaseBundle["llm_nodes"][string];
      } else if (base.llm_nodes?.[node.node_id]) {
        llm_nodes[node.node_id] = base.llm_nodes[node.node_id];
      }
    }

    const prompts: ReleaseBundle["prompts"] = {};
    for (const node of blocks?.prompts.nodes ?? []) {
      const choice = promptChoices[node.node_id] ?? { source: "online" };
      if (choice.source === "draft" && node.draft?.body) {
        prompts[node.node_id] = { version: node.draft.version || "草稿", body: node.draft.body };
      } else {
        prompts[node.node_id] = node.online;
      }
    }

    const retrievalVersions = blocks?.retrieval.versions ?? [];
    let retrieval = base.retrieval;
    if (retrievalChoice.source === "draft" && blocks?.retrieval.draft_id) {
      retrieval = {
        version_id: blocks.retrieval.draft_id,
        params: retrievalVersions.find((item) => item.id === blocks.retrieval.draft_id)?.params,
      };
    }

    const chunkVersions = blocks?.chunk.versions ?? [];
    let chunk = base.chunk;
    if (chunkChoice.source === "draft" && blocks?.chunk.draft_id) {
      chunk = {
        version_id: blocks.chunk.draft_id,
        params: chunkVersions.find((item) => item.id === blocks.chunk.draft_id)?.params,
        index_version_id: chunkIndexId,
      };
    }

    return {
      app_settings,
      llm_nodes,
      prompts,
      retrieval,
      chunk,
    };
  };

  const handleValidate = async () => {
    try {
      const result = await api.validateReleaseBundle(buildBundle());
      setDiff(result.diff);
      setDiffOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "校验候选配置失败");
    }
  };

  const openRunDrawer = (tab: "run" | "gate" = "gate") => {
    setRunDrawerTab(tab);
    setRunDrawerOpen(true);
  };

  const updateGateDraft = (patch: Partial<ReleaseGateConfig>) => {
    if (!gateDraft) return;
    const next = { ...gateDraft, ...patch };
    setGateDraft(next);
    setGateDirty(!savedGate || JSON.stringify(next) !== JSON.stringify(savedGate));
  };

  const handleRun = async (mode: "ab" | "candidate") => {
    if (mode === "ab" && gateDirty) {
      setError("门禁设置未保存，请先在「发布门禁」保存");
      return;
    }
    if (mode === "candidate" && !datasetId) {
      setError("请先选择快速自测的评测集");
      return;
    }
    if (mode === "ab" && (data?.release_scope.total ?? 0) === 0) {
      setError("发布回归还没有题：请先标记标准/回归/对抗集");
      return;
    }
    setRunning(true);
    setError("");
    setNotice("");
    try {
      const created = await api.createReleaseRun({
        run_type: mode === "ab" ? "release" : "normal",
        mode,
        bundle: buildBundle(),
        dataset_id: mode === "ab" ? undefined : datasetId,
        dataset_ids: mode === "ab" ? undefined : [datasetId],
        case_ids: [],
        evaluator_ids: [],
        repetitions,
      });
      setRun(created);
    } catch (err) {
      setRunning(false);
      setError(err instanceof Error ? err.message : "启动回归失败");
    }
  };

  const openRunResult = async (runId: number) => {
    try {
      const detail = await api.getReleaseRun(runId);
      setRun(detail);
      setRunning(["queued", "indexing", "running"].includes(detail.status));
      window.setTimeout(() => {
        document
          .querySelector(".release-result")
          ?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取回归结果失败");
    }
  };

  /** 报告里的逐题复核：和运行记录写同一张 case run 表，落库后只刷新这份报告 */
  const submitReportReview = async (
    runId: number,
    note: string,
    status: "pass" | "fail" | "",
  ) => {
    await api.reviewEvalCaseRun(runId, status, note);
    await report.reload(true);
  };

  const handlePublish = async () => {
    if (!run || publishingRef.current || run.published_snapshot_id) return;
    publishingRef.current = true;
    setPublishing(true);
    setError("");
    try {
      const publication = await api.publishReleaseRun(run.id);
      setPublish(publication);
    } catch (err) {
      publishingRef.current = false;
      setPublishing(false);
      const msg = err instanceof Error ? err.message : "发布失败";
      // 并发发起/连点：这次回归已经被发布过，刷新后按钮直接变成「已发布」，不再弹红条
      if (msg.includes("已经发布过了")) {
        void load(true);
        return;
      }
      setError(msg);
    }
  };

  const handleCancelRun = async () => {
    if (!run || !run.can_cancel) return;
    try {
      const next = await api.cancelReleaseRun(run.id);
      setRun(next);
      setRunning(["queued", "indexing", "running", "cancelling"].includes(next.status));
      void load(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "取消回归失败");
    }
  };

  const handleRetryRun = async () => {
    if (!run || !run.retryable) return;
    const kept = run.progress.a_done + run.progress.b_done;
    const total = run.progress.a_total + run.progress.b_total;
    if (
      !window.confirm(
        `继续这次回归？已跑完的 ${kept} 题保留，只补跑剩下的 ${Math.max(total - kept, 0)} 题。`,
      )
    ) {
      return;
    }
    setRetrying(true);
    setError("");
    setNotice("");
    try {
      const next = await api.retryReleaseRun(run.id);
      setRun(next);
      setRunning(["queued", "indexing", "running", "cancelling"].includes(next.status));
      void load(false);
    } catch (err) {
      setError(readableError(err));
    } finally {
      setRetrying(false);
    }
  };

  const handleEmergency = async () => {
    if (!emergency) return;
    setEmergencyBusy(true);
    try {
      const publication = await api.emergencyReleaseRollback({
        snapshot_id: emergency.id,
        reason: emergencyReason,
      });
      setPublish(publication);
      setEmergency(null);
      setEmergencyReason("");
      setPublishing(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "紧急回滚失败");
    } finally {
      setEmergencyBusy(false);
    }
  };

  const handleSaveGate = async () => {
    if (!gateDraft) return;
    setSavingGate(true);
    try {
      const saved = await api.saveReleaseGate(gateDraft);
      setGateDraft(saved);
      setSavedGate(saved);
      setGateDirty(false);
      setNotice("门禁阈值已保存，下一次回归开始时生效");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存门禁失败");
    } finally {
      setSavingGate(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="release-page release-page--v2 rel-page">
        {/* 首屏骨架：按真实版式铺占位块，等数据回来直接从骨架换成内容，不跳版 */}
        <div className="rel-skel" role="status" aria-live="polite" aria-busy="true">
          <span className="rel-skel__sr">正在读取线上配置与历史成绩</span>
          <section className="rel-hero rel-skel__hero">
            <div className="rel-hero__main">
              <Skeleton shape="text" w={92} className="rel-skel__bar" />
              <Skeleton shape="title" w={240} className="rel-skel__title" />
              <Skeleton shape="text" w="58%" className="rel-skel__bar" />
              <div className="rel-skel__chips">
                {[64, 76, 58, 66].map((w) => (
                  <Skeleton key={w} shape="chip" w={w} />
                ))}
              </div>
            </div>
            <div className="rel-hero__scores">
              {[0, 1, 2, 3].map((i) => (
                <div key={i} className="rel-score">
                  <Skeleton shape="text" w={56} className="rel-skel__bar" />
                  <Skeleton shape="num" w={64} className="rel-skel__num" />
                </div>
              ))}
            </div>
            <div className="rel-hero__action">
              <Skeleton shape="button" w={132} />
            </div>
          </section>

          <div className="rel-grid">
            <div className="rel-main">
              <section className="rel-card">
                <div className="rel-skel__head">
                  <div>
                    <Skeleton shape="title" h={18} w={120} className="rel-skel__h2" />
                    <Skeleton shape="text" w={280} className="rel-skel__bar" />
                  </div>
                  <Skeleton shape="chip" w={84} />
                </div>
                <div className="rel-skel__rows">
                  {[0, 1, 2, 3].map((i) => (
                    <Skeleton key={i} h={44} />
                  ))}
                </div>
              </section>
              <section className="rel-card">
                <div className="rel-skel__head">
                  <div>
                    <Skeleton shape="title" h={18} w={120} className="rel-skel__h2" />
                    <Skeleton shape="text" w={220} className="rel-skel__bar" />
                  </div>
                </div>
                <div className="rel-skel__rows">
                  {[0, 1, 2].map((i) => (
                    <Skeleton key={i} h={44} />
                  ))}
                </div>
              </section>
            </div>
            <div className="rel-side">
              {[0, 1].map((i) => (
                <section key={i} className="rel-card">
                  <div className="rel-skel__head">
                    <div>
                      <Skeleton shape="title" h={18} w={96} className="rel-skel__h2" />
                      <Skeleton shape="text" w={160} className="rel-skel__bar" />
                    </div>
                  </div>
                  <div className="rel-skel__rows">
                    {[0, 1, 2].map((k) => (
                      <Skeleton key={k} h={44} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="release-page">
        <div className="release-fallback">
          <span className="release-fallback__title">这一页暂时没读到数据</span>
          <span className="release-fallback__hint">
            {error || "接口没有返回线上配置，多半是本地服务正在重启，稍等一下再试。"}
          </span>
          <button
            type="button"
            className="release-primary"
            onClick={() => {
              setError("");
              setLoading(true);
              void load(true);
            }}
          >
            重试
          </button>
        </div>
      </div>
    );
  }
  if (!blocks) {
    return <div className="release-error">线上配置块读取失败，请刷新重试。</div>;
  }

  const baseline = data.baseline;
  const activeRate = baseline.gate_result?.summary?.overall?.rate;
  const canEdit = data.can_edit;
  const selectedDataset = data.datasets.find((item) => item.id === datasetId) ?? null;
  const scopeReady =
    data.release_scope.standard > 0 &&
    data.release_scope.regression > 0 &&
    data.release_scope.adversarial > 0;
  const canStartRun =
    canEdit &&
    !running &&
    (runMode === "ab" ? scopeReady && !gateDirty : Boolean(datasetId));

  const releaseScope = data.release_scope;
  const releaseScopeItems = [
    { key: "standard", label: "标准集", count: releaseScope.standard, hint: "人工校准答案" },
    { key: "regression", label: "回归集", count: releaseScope.regression, hint: "历史坏例必跑" },
    { key: "adversarial", label: "对抗集", count: releaseScope.adversarial, hint: "安全红线" },
  ] as const;
  const gate = savedGate ?? data.gate;
  const gateRows = [
    { label: "完成率", value: `≥ ${gate.completion_rate}%` },
    { label: "整体通过率", value: `≥ ${gate.overall_pass_rate}%` },
    { label: "错误题", value: `≤ ${gate.max_errors}` },
    { label: "红线命中", value: `≤ ${gate.max_red_lines}` },
    { label: "关键题变差", value: `≤ ${gate.max_key_regressions}` },
    { label: "平均时延", value: `≤ 线上 ${gate.max_latency_ratio}%` },
  ];
  const runActive = run ? ["queued", "indexing", "running", "cancelling"].includes(run.status) : false;

  const renderReleaseScope = (variant: "page" | "drawer") => (
    <div
      className={`release-mustrun release-mustrun--${variant}`}
      role="list"
      aria-label="发布必跑范围"
    >
      {releaseScopeItems.map((item) => (
        <div
          key={item.key}
          className={`release-mustrun__card release-mustrun__card--${item.key}${
            item.count === 0 ? " is-empty" : ""
          }`}
          role="listitem"
        >
          <span className="release-mustrun__label">{item.label}</span>
          <b>{item.count} 条</b>
          <span className="release-mustrun__hint">
            {item.count === 0 ? "还没有题" : item.hint}
          </span>
        </div>
      ))}
    </div>
  );

  const renderDatasetOptions = () => (
    <div
      className="release-dataset-grid release-dataset-grid--drawer"
      role="group"
      aria-label="快速自测评测集"
    >
      {data.datasets.length === 0 ? (
        <span className="release-dataset-grid__empty">还没有评测集</span>
      ) : null}
      {data.datasets.map((dataset) => (
        <button
          key={dataset.id}
          type="button"
          className={`release-dataset-card${dataset.id === datasetId ? " is-active" : ""}`}
          aria-pressed={dataset.id === datasetId}
          aria-label={dataset.name}
          title={dataset.description || dataset.name}
          onClick={() => setDatasetId(dataset.id)}
        >
          <span className="release-dataset-card__folder" aria-hidden="true" />
          <span className="release-dataset-card__body">
            <b>{dataset.name}</b>
            <span>{dataset.description || "未填写说明"}</span>
          </span>
          <span className="release-dataset-card__meta">{dataset.example_count ?? 0} 条</span>
        </button>
      ))}
    </div>
  );

  const renderGateFields = () => {
    if (!gateDraft) return <SkeletonForm rows={4} label="正在读取门禁配置" />;
    return (
      <>
        <div className="release-gate__grid">
          <label>
            完成率 ≥
            <input
              type="number"
              value={gateDraft.completion_rate}
              onChange={(event) => updateGateDraft({ completion_rate: Number(event.target.value) })}
            />
            %
          </label>
          <label>
            整体通过率 ≥
            <input
              type="number"
              value={gateDraft.overall_pass_rate}
              onChange={(event) => updateGateDraft({ overall_pass_rate: Number(event.target.value) })}
            />
            %
          </label>
          <label>
            错误题数 ≤
            <input
              type="number"
              value={gateDraft.max_errors}
              onChange={(event) => updateGateDraft({ max_errors: Number(event.target.value) })}
            />
          </label>
          <label>
            红线命中 ≤
            <input
              type="number"
              value={gateDraft.max_red_lines}
              onChange={(event) => updateGateDraft({ max_red_lines: Number(event.target.value) })}
            />
          </label>
          <label>
            关键题变差 ≤
            <input
              type="number"
              value={gateDraft.max_key_regressions}
              onChange={(event) => updateGateDraft({ max_key_regressions: Number(event.target.value) })}
            />
          </label>
          <label>
            平均时延 ≤ 线上
            <input
              type="number"
              value={gateDraft.max_latency_ratio}
              onChange={(event) => updateGateDraft({ max_latency_ratio: Number(event.target.value) })}
            />
            %
          </label>
          <label>
            不确定率 ≤
            <input
              type="number"
              value={gateDraft.max_unsure_rate}
              onChange={(event) => updateGateDraft({ max_unsure_rate: Number(event.target.value) })}
            />
            %
          </label>
          <label className="release-gate__check">
            <input
              type="checkbox"
              checked={gateDraft.standard_not_worse}
              onChange={(event) => updateGateDraft({ standard_not_worse: event.target.checked })}
            />
            标准集不变差
          </label>
          <label className="release-gate__check">
            <input
              type="checkbox"
              checked={gateDraft.regression_not_worse}
              onChange={(event) => updateGateDraft({ regression_not_worse: event.target.checked })}
            />
            回归集不变差
          </label>
          <label className="release-gate__check">
            <input
              type="checkbox"
              checked={gateDraft.adversarial_not_worse}
              onChange={(event) => updateGateDraft({ adversarial_not_worse: event.target.checked })}
            />
            对抗集不变差
          </label>
        </div>
        <p className="release-hint">阈值在回归开始时读取；保存后对下一次回归生效。</p>
      </>
    );
  };

  return (
    <div className="release-page release-page--v2 rel-page">
      {notice ? <div className="release-banner release-banner--ok">{notice}</div> : null}
      {error ? <div className="release-banner release-banner--err">{error}</div> : null}
      <RefreshHint show={loading} label="正在刷新发布数据…" />

      <section className="rel-hero">
        <div className="rel-hero__main">
          <span className="rel-eyebrow">当前线上版本</span>
          <div className="rel-hero__title">
            <strong>{baseline.version}</strong>
            {baseline.snapshot_id ? (
              <span
                className={`rel-status ${baseline.gate_result?.passed ? "is-ok" : "is-warn"}`}
              >
                {baseline.gate_result?.passed ? "门禁通过" : "无发布成绩"}
              </span>
            ) : null}
          </div>
          <p className="rel-hero__meta">
            {baseline.created_at ? `${fmtTime(baseline.created_at)} 发布` : "还没有正式发布记录"}
            {baseline.created_by ? ` · ${baseline.created_by}` : ""}
            {baseline.bundle_hash ? ` · 配置指纹 ${baseline.bundle_hash.slice(0, 8)}` : ""}
          </p>
          <div className="rel-hero__chips">
            <span>提示词 {Object.keys(baseline.content?.prompts ?? {}).length} 个节点</span>
            <span>模型 {Object.keys(baseline.content?.llm_nodes ?? {}).length} 个节点</span>
            <span>检索 {baseline.content?.retrieval?.label || "线上"}</span>
            <span>切片 {baseline.content?.chunk?.label || "线上"}</span>
          </div>
        </div>
        <div className="rel-hero__scores">
          <div className="rel-score">
            <span>整体通过率</span>
            <b>{pct(activeRate)}</b>
          </div>
          <div className="rel-score">
            <span>标准集</span>
            <b>{pct(baseline.gate_result?.summary?.standard?.rate)}</b>
          </div>
          <div className="rel-score">
            <span>回归集</span>
            <b>{pct(baseline.gate_result?.summary?.regression?.rate)}</b>
          </div>
          <div className="rel-score">
            <span>对抗集</span>
            <b>
              {pct(
                baseline.gate_result?.summary?.adversarial?.scored
                  ? baseline.gate_result.summary.adversarial.rate
                  : undefined,
              )}
            </b>
          </div>
        </div>
        <div className="rel-hero__action">
          <ReleaseCreateFlow
            data={data}
            run={run}
            canEdit={canEdit}
            gateDirty={gateDirty}
            triggerOnly
            onRunChange={setRun}
            onRefresh={() => void load(false)}
            onOpenGate={() => openRunDrawer("gate")}
            onOpenReport={(runId) => void openRunResult(runId)}
          />
        </div>
      </section>

      <div className="rel-grid">
        <div className="rel-main">
          <section className="rel-card rel-run release-result">
          <header className="rel-card__head">
            <div>
              <h2>当前回归</h2>
              <p>
                {run
                  ? `回归 #${run.id} · ${run.mode === "ab" ? "A/B 对比" : "仅跑候选"}`
                  : "发布前先跑一次回归，确认候选配置和门禁成绩。"}
              </p>
            </div>
            {run ? (
              <div className="rel-run__actions">
                {run.retryable ? (
                  <button
                    type="button"
                    className="release-primary"
                    disabled={!canEdit || retrying}
                    onClick={() => void handleRetryRun()}
                  >
                    {retrying ? "继续中…" : "继续运行"}
                  </button>
                ) : null}
                {run.status === "done" ? (
                  <button
                    type="button"
                    className="release-ghost"
                    onClick={() => setDrawerOpen(true)}
                  >
                    查看测试报告
                  </button>
                ) : null}
                {run.can_cancel ? (
                  <button
                    type="button"
                    className="release-secondary"
                    onClick={() => void handleCancelRun()}
                  >
                    取消运行
                  </button>
                ) : null}
                {run.status === "done" && run.mode === "ab" ? (
                  run.published_snapshot_id ? (
                    <button type="button" className="release-primary is-done" disabled>
                      已发布
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="release-primary"
                      disabled={!canEdit || !run.gate_result?.passed || publishing}
                      onClick={() => void handlePublish()}
                    >
                      {run.gate_result?.passed ? "发布配置" : "门禁未通过"}
                    </button>
                  )
                ) : null}
              </div>
            ) : null}
          </header>

          {run ? (
            <>
              <div className="rel-run__status">
                <span
                  className={`rel-status ${
                    run.status === "done"
                      ? "is-ok"
                      : run.status === "failed"
                        ? "is-bad"
                        : run.status === "cancelled"
                          ? "is-muted"
                          : "is-running"
                  }`}
                >
                  {STATUS_TEXT[run.status] ?? run.status}
                </span>
                <span>{run.mode === "ab" ? "A 线上 vs B 候选" : "仅跑候选，不参与发布"}</span>
                <span>
                  {run.dataset_name || "未命名范围"} · {run.case_count} 题 · {run.repetitions} 轮
                </span>
              </div>

              <div className="rel-run__meta">
                <span>
                  {run.status === "queued" ? "创建" : "开始"} {fmtTime(run.created_at)}
                </span>
                {run.finished_at ? <span>结束 {fmtTime(run.finished_at)}</span> : null}
                {run.finished_at ? (
                  <span>耗时 {fmtDuration(run.created_at, run.finished_at) || "—"}</span>
                ) : null}
                <span>发起人 {run.created_by || "—"}</span>
              </div>

              <div className={`rel-progress${run.status === "cancelled" ? " is-muted" : ""}`}>
                <div className="rel-progress__track">
                  <span
                    style={{
                      width: `${Math.min(
                        100,
                        run.progress.total
                          ? (run.progress.done / run.progress.total) * 100
                          : run.status === "done"
                            ? 100
                            : 0,
                      )}%`,
                    }}
                  />
                </div>
                <div className="rel-progress__meta">
                  {run.status === "indexing" && run.progress.index_job ? (
                    <span>
                      建候选索引：{run.progress.index_job.stage} ·{" "}
                      {run.progress.index_job.done_docs}/{run.progress.index_job.total_docs} 份 ·{" "}
                      {run.progress.index_job.progress}%
                    </span>
                  ) : (
                    <span>
                      A {run.progress.a_done}/{run.progress.a_total} · B {run.progress.b_done}/
                      {run.progress.b_total}
                      {run.progress.queue_position
                        ? ` · 队列第 ${run.progress.queue_position} 位`
                        : ""}
                    </span>
                  )}
                  <span>
                    {run.error_case && run.status === "failed"
                      ? `停在：${run.error_case.case_name}`
                      : ""}
                  </span>
                </div>
              </div>

              {run.error && run.status === "failed" ? (
                <div className="rel-alert rel-alert--danger">{shortText(run.error, 180)}</div>
              ) : null}
              {run.status === "cancelled" ? (
                <div className="rel-alert rel-alert--muted">运行已取消，未生成成绩。</div>
              ) : null}

              <AbReport
                inline
                kind="ab"
                a={report.detailA?.experiment ?? null}
                b={report.detailB?.experiment ?? null}
                detailA={report.detailA}
                detailB={report.detailB}
                compare={report.compare}
                evaluators={evaluators}
                loading={report.loading}
                error={report.error}
                gate={run.run_type === "release" ? run.gate_result : null}
                onClose={() => setDrawerOpen(false)}
                onReview={submitReportReview}
              />

              {run.error_case && run.status === "failed" ? (
                <div className="rel-errorcase">
                  <b>停在错误题：{run.error_case.case_name}</b>
                  <p>{shortText(run.error_case.reason, 140) || "运行失败，查看测试报告"}</p>
                </div>
              ) : null}
            </>
          ) : (
            <div className="rel-empty-state">
              <b>还没有回归记录</b>
              <p>先建立一次回归，确认候选配置和门禁成绩，再决定是否发布。</p>
            </div>
          )}
        </section>

          <section className="rel-card release-history rel-history">
            <header className="rel-card__head">
              <div>
                <h2>发布记录</h2>
                <p>每次正式发布的版本、回归成绩与回滚入口。</p>
              </div>
              {history.length > 0 ? (
                <span className="rel-count">{history.length} 个版本</span>
              ) : null}
            </header>

            {history.length === 0 ? (
              <div className="rel-empty-state">
                <b>还没有发布记录</b>
                <p>发布一次配置后，版本会留在这里。</p>
              </div>
            ) : (
              <div className="rel-table" role="table" aria-label="发布记录">
                <div className="rel-table__row rel-table__row--head" role="row">
                  <span>版本</span>
                  <span>发布时间</span>
                  <span>发布人</span>
                  <span>回归</span>
                  <span>整体通过率</span>
                  <span>操作</span>
                </div>
                {history.map((item) => {
                  const runId = item.release_run_id;
                  return (
                    <div className="rel-table__row" role="row" key={item.id}>
                      <span className="rel-table__version">
                        <b>{item.version}</b>
                        {item.status === "active" ? <em className="rel-tag">线上</em> : null}
                      </span>
                      <span>{fmtTime(item.created_at)}</span>
                      <span>{item.created_by || "—"}</span>
                      <span>
                        {runId ? (
                          <button
                            type="button"
                            className="rel-textbtn"
                            onClick={() => void openRunResult(runId)}
                          >
                            #{runId}
                          </button>
                        ) : (
                          "—"
                        )}
                      </span>
                      <span>{pct(item.gate_result?.summary?.overall?.rate)}</span>
                      <span className="rel-table__actions">
                        {item.status === "active" ? (
                          <span className="rel-muted">当前线上</span>
                        ) : (
                          <button
                            type="button"
                            className="rel-danger-link"
                            onClick={() => {
                              setEmergency({ id: item.id, version: item.version });
                              setEmergencyReason("");
                            }}
                          >
                            紧急回滚
                          </button>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>

        <aside className="rel-side">
          <section className="rel-card rel-gate-card">
            <header className="rel-card__head rel-card__head--compact">
              <div>
                <h3>发布门禁</h3>
                <p>发布回归必须满足</p>
              </div>
              <button
                type="button"
                className="rel-textbtn"
                onClick={() => openRunDrawer("gate")}
              >
                调整
              </button>
            </header>
            <div className="rel-gate-list">
              {gateRows.map((item) => (
                <div className="rel-gate-row" key={item.label}>
                  <span>{item.label}</span>
                  <b>{item.value}</b>
                </div>
              ))}
            </div>
            <p className={`rel-note${gateDirty ? " is-warn" : ""}`}>
              {gateDirty ? "有未保存改动，保存后才生效" : "已保存，下一次发布回归生效"}
            </p>
          </section>

          <section className="rel-card rel-scope-card">
            <header className="rel-card__head rel-card__head--compact">
              <div>
                <h3>发布必跑范围</h3>
                <p>发布回归自动覆盖三类题集</p>
              </div>
              <span className={`rel-status ${scopeReady ? "is-ok" : "is-warn"}`}>
                {scopeReady ? "已就绪" : "缺题"}
              </span>
            </header>
            <div className="rel-scope-list">
              {releaseScopeItems.map((item) => (
                <div
                  className={`rel-scope-row${item.count === 0 ? " is-empty" : ""}`}
                  key={item.key}
                >
                  <div>
                    <span>{item.label}</span>
                    <em>{item.hint}</em>
                  </div>
                  <b>{item.count} 条</b>
                </div>
              ))}
            </div>
            <p className="rel-note">{data.evaluators.length} 个评估器默认全部挂载</p>
          </section>
        </aside>
      </div>

      {runDrawerOpen ? (
        <Drawer
          onClose={() => setRunDrawerOpen(false)}
          width="wide"
          title={runDrawerTab === "gate" ? "发布门禁" : "运行设置"}
          titleExtra={
            runDrawerTab === "gate" && gateDirty ? (
              <span className="rel-status is-warn">未保存</span>
            ) : null
          }
          bodyClassName="release-run-drawer__body"
          footer={
            <div className="release-run-drawer__footer">
              <div className="release-run-drawer__summary">
                <b>
                  {runDrawerTab === "gate"
                    ? "发布门禁"
                    : runMode === "ab"
                      ? "发布必跑"
                      : selectedDataset?.name ?? "未选评测集"}
                </b>
                <span>
                  {runDrawerTab === "gate"
                    ? gateDirty
                      ? "门禁有未保存改动"
                      : "门禁已保存"
                    : runMode === "ab"
                      ? `标准 ${releaseScope.standard} · 回归 ${releaseScope.regression} · 对抗 ${releaseScope.adversarial} · ${repetitions} 轮 · ${data.evaluators.length} 个评估器`
                      : `仅跑候选 · ${repetitions} 轮 · ${data.evaluators.length} 个评估器`}
                </span>
              </div>
              <div className="release-run-drawer__actions">
                {runDrawerTab === "run" ? (
                  <>
                    <button type="button" className="release-secondary" onClick={() => setRunDrawerOpen(false)}>
                      取消
                    </button>
                    <button
                      type="button"
                      className="release-primary"
                      disabled={!canStartRun}
                      onClick={() => {
                        setRunDrawerOpen(false);
                        void handleRun(runMode);
                      }}
                    >
                      {runMode === "ab" ? "开始发布回归" : "开始快速自测"}
                    </button>
                  </>
                ) : (
                  <>
                    <button type="button" className="release-secondary" onClick={() => setRunDrawerOpen(false)}>
                      关闭
                    </button>
                    <button
                      type="button"
                      className="release-primary"
                      disabled={!gateDraft || !gateDirty || savingGate}
                      onClick={() => void handleSaveGate()}
                    >
                      {savingGate ? "保存中…" : gateDirty ? "保存门禁" : "门禁已保存"}
                    </button>
                  </>
                )}
              </div>
            </div>
          }
        >
              {runDrawerTab === "run" ? (
                <>
                  <div className="release-run-drawer__section">
                    <span className="release-run-drawer__label">运行方式</span>
                    <div className="release-run-drawer__mode" role="group" aria-label="运行方式">
                      <button
                        type="button"
                        className={runMode === "ab" ? "is-active" : ""}
                        onClick={() => setRunMode("ab")}
                      >
                        <b>发布回归</b>
                        <small>A 线上 vs B 候选</small>
                      </button>
                      <button
                        type="button"
                        className={runMode === "candidate" ? "is-active" : ""}
                        onClick={() => setRunMode("candidate")}
                      >
                        <b>快速自测</b>
                        <small>仅跑候选</small>
                      </button>
                    </div>
                  </div>

                  <div className="release-run-drawer__section">
                    <span className="release-run-drawer__label">
                      {runMode === "ab" ? "发布必跑（三项都跑）" : "快速自测评测集（单选）"}
                    </span>
                    {runMode === "ab"
                      ? renderReleaseScope("drawer")
                      : renderDatasetOptions()}
                  </div>

                  {runMode === "ab" && !scopeReady ? (
                    <p className="release-hint release-hint--warn">
                      发布回归要求标准集、回归集、对抗集都有题；当前还缺
                      {releaseScope.standard === 0 ? "「标准集」" : ""}
                      {releaseScope.regression === 0 ? "「回归集」" : ""}
                      {releaseScope.adversarial === 0 ? "「对抗集」" : ""}
                      ，请先到评测集页标记。
                    </p>
                  ) : null}

                  <div className="release-run-drawer__grid">
                    <label>
                      轮次
                      <input
                        type="number"
                        min={1}
                        max={10}
                        value={repetitions}
                        onChange={(event) => setRepetitions(Number(event.target.value) || 1)}
                      />
                    </label>
                  </div>

                  {gateDirty ? (
                    <p className="release-hint release-hint--warn">
                      门禁有未保存改动，发布回归前要先到「发布门禁」保存。
                    </p>
                  ) : null}
                </>
              ) : (
                <div className="release-run-drawer__section">
                  <p className="release-hint">门禁只约束发布回归，普通回归不受门禁限制。</p>
                  {renderGateFields()}
                </div>
              )}
        </Drawer>
      ) : null}

      {drawerOpen && run ? (
        <AbReport
          kind="ab"
          a={report.detailA?.experiment ?? null}
          b={report.detailB?.experiment ?? null}
          detailA={report.detailA}
          detailB={report.detailB}
          compare={report.compare}
          evaluators={evaluators}
          loading={report.loading}
          error={report.error}
          gate={run.run_type === "release" ? run.gate_result : null}
          onClose={() => setDrawerOpen(false)}
          onReview={submitReportReview}
        />
      ) : null}

      {diffOpen ? (
        <Drawer title="候选相对线上改了什么" onClose={() => setDiffOpen(false)}>
          {diff.length === 0 ? (
            <div className="release-empty">和线上一致，没有变更</div>
          ) : (
            <div className="release-diff">
              {diff.map((item, index) => (
                <div className="release-diff__row" key={`${item.group}-${item.label}-${index}`}>
                  <span>{item.label}</span>
                  <em>{diffValue(item.before)}</em>
                  <b>{diffValue(item.after)}</b>
                </div>
              ))}
            </div>
          )}
        </Drawer>
      ) : null}

      {publish ? (
        <Drawer
          title={`${publish.mode === "emergency" ? "紧急回滚" : "发布配置"} · ${publish.version}`}
          titleExtra={
            <span
              className={`release-pill ${publish.status === "succeeded" ? "is-ok" : publish.status === "publishing" ? "is-warn" : "is-bad"}`}
            >
              {STATUS_TEXT[publish.status] ?? publish.status}
            </span>
          }
          onClose={() => setPublish(null)}
          footer={
            publish.status !== "publishing" ? (
              <button type="button" className="release-secondary" onClick={() => setPublish(null)}>
                关闭
              </button>
            ) : null
          }
        >
          <div className="release-steps">
            {publish.steps.map((step) => (
              <div className={`release-step is-${step.status}`} key={step.key}>
                <span>{step.label}</span>
                <em>
                  {step.status === "succeeded"
                    ? "完成"
                    : step.status === "running"
                      ? "进行中"
                      : step.status === "failed"
                        ? "失败"
                        : "等待"}
                </em>
              </div>
            ))}
          </div>
          {publish.error ? <div className="release-error">{publish.error}</div> : null}
        </Drawer>
      ) : null}

      {emergency ? (
        <Drawer
          title={`紧急回滚到 ${emergency.version}`}
          onClose={() => setEmergency(null)}
          footer={
            <button
              type="button"
              className="release-emergency release-emergency--solid"
              disabled={!emergencyReason.trim() || emergencyBusy}
              onClick={() => void handleEmergency()}
            >
              {emergencyBusy ? "提交中…" : "确认紧急回滚"}
            </button>
          }
        >
          <p className="release-hint">
            跳过回归，直接恢复这一版配置。只在线上出事故时用；回滚前会自动存一份当前状态。
          </p>
          <label className="release-field release-field--stack">
            <span>回滚原因（必填）</span>
            <textarea
              rows={3}
              value={emergencyReason}
              onChange={(event) => setEmergencyReason(event.target.value)}
              placeholder="例如：新版本回复出现政策引用错误"
            />
          </label>
        </Drawer>
      ) : null}
    </div>
  );
}
