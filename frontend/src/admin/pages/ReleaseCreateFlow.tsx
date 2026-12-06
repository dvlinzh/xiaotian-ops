import { useState } from "react";

import { api } from "../../api";
import type {
  ReleaseBundle,
  ReleaseOverview,
  ReleaseRunDetail,
  ReleaseRunSummary,
} from "../../types";
import Drawer from "../components/Drawer";
import EvalFolderCard from "./EvalFolderCard";
import "./evalset.css";
import "./release-manager.css";

type RunType = "release" | "normal";
type CompareMode = "ab" | "candidate";
type ScopeKey = "retrieval" | "chunk" | "prompts" | "model";
type TagKey = "standard" | "regression" | "adversarial";

/** 普通回归最多选 4 个范围：标记集 + 评测集合计。 */
const MAX_SCOPES = 4;

/** 标记集：题上的标记跨评测集聚合，和「评测集」是两个维度。 */
const TAG_SETS: Array<{
  key: TagKey;
  title: string;
  description: string;
  tone: "standard" | "regression" | "adversarial";
}> = [
  {
    key: "standard",
    title: "标准集",
    description: "各场景里标了标准用例的题",
    tone: "standard",
  },
  {
    key: "regression",
    title: "回归集",
    description: "各场景里标了回归用例的题",
    tone: "regression",
  },
  {
    key: "adversarial",
    title: "对抗集",
    description: "注入、越权、编造政策等红线题",
    tone: "adversarial",
  },
];

const STATUS_TEXT: Record<string, string> = {
  queued: "排队中",
  indexing: "建候选索引",
  running: "运行中",
  cancelling: "取消中",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

function statusText(status: string): string {
  return STATUS_TEXT[status] ?? status;
}

function classNames(...items: Array<string | false | null | undefined>): string {
  return items.filter(Boolean).join(" ");
}

const ACTIVE_STATUSES = ["queued", "indexing", "running", "cancelling"];

type TaskCardProps = {
  task: ReleaseRunSummary | ReleaseRunDetail;
  onCancel: () => void;
  onReport: () => void;
  onRebuild: () => void;
};

function TaskCard({ task, onCancel, onReport, onRebuild }: TaskCardProps) {
  const active = ACTIVE_STATUSES.includes(task.status);
  return (
    <article className={classNames("release-task-card", `is-${task.status}`)}>
      <div className="release-task-card__top">
        <div>
          <span className="release-task-card__eyebrow">{active ? "当前任务" : "最近结果"}</span>
          <h4>
            回归 #{task.id}
            <em>{task.run_type === "release" ? "发布回归" : "普通回归"}</em>
          </h4>
          <p>
            {task.dataset_name || "未命名范围"} · {task.case_count} 题 · {task.repetitions} 轮
          </p>
        </div>
        <span className={classNames("release-task-card__status", `is-${task.status}`)}>
          {statusText(task.status)}
        </span>
      </div>

      {active ? (
        <div className="release-task-card__progress">
          {task.status === "queued" ? (
            <span>
              正在排队
              {task.progress.queue_position > 1
                ? ` · 前面还有 ${task.progress.queue_position - 1} 个任务`
                : " · 马上开始"}
            </span>
          ) : (
            <>
              <div className="release-task-card__bar">
                <i
                  style={{
                    width: `${Math.min(
                      100,
                      task.progress.total
                        ? (task.progress.done / task.progress.total) * 100
                        : 0,
                    )}%`,
                  }}
                />
              </div>
              <span>
                {task.progress.done}/{task.progress.total} 题
                {task.status === "indexing" && task.progress.index_job
                  ? ` · 索引 ${task.progress.index_job.progress}%`
                  : ""}
              </span>
            </>
          )}
        </div>
      ) : null}

      <div className="release-task-card__actions">
        {task.can_cancel ? (
          <button type="button" className="release-secondary" onClick={onCancel}>
            取消排队
          </button>
        ) : null}
        {task.status === "done" ? (
          <button type="button" className="release-primary" onClick={onReport}>
            查看报告
          </button>
        ) : null}
        {task.status === "failed" || task.status === "cancelled" ? (
          <button type="button" className="release-ghost" onClick={onRebuild}>
            重新建立
          </button>
        ) : null}
      </div>
    </article>
  );
}

type Props = {
  data: ReleaseOverview;
  run: ReleaseRunDetail | null;
  canEdit: boolean;
  gateDirty: boolean;
  /** true 时只保留「新建回归」按钮和设置抽屉，页面主体交给外层组织。 */
  triggerOnly?: boolean;
  onRunChange: (run: ReleaseRunDetail | null) => void;
  onRefresh?: () => void;
  onOpenGate: () => void;
  onOpenReport?: (runId: number) => void;
};

export default function ReleaseCreateFlow({
  data,
  run,
  canEdit,
  gateDirty,
  triggerOnly = false,
  onRunChange,
  onRefresh,
  onOpenGate,
  onOpenReport,
}: Props) {
  const [open, setOpen] = useState(false);
  const [rail, setRail] = useState(false);
  const [step, setStep] = useState<1 | 2>(1);
  const [runType, setRunType] = useState<RunType>("release");
  const [compareMode, setCompareMode] = useState<CompareMode>("ab");
  const [selectedTags, setSelectedTags] = useState<TagKey[]>([]);
  const [selectedDatasets, setSelectedDatasets] = useState<string[]>([]);
  const [scope, setScope] = useState<Record<ScopeKey, boolean>>({
    retrieval: false,
    chunk: false,
    prompts: false,
    model: false,
  });
  const [repetitions, setRepetitions] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const releaseScope = data.release_scope;
  const releaseReady =
    releaseScope.standard > 0 &&
    releaseScope.regression > 0 &&
    releaseScope.adversarial > 0;
  const activeTasks: Array<ReleaseRunSummary | ReleaseRunDetail> = data.runs.filter((item) =>
    ACTIVE_STATUSES.includes(item.status),
  );
  if (run && ACTIVE_STATUSES.includes(run.status) && !activeTasks.some((item) => item.id === run.id)) {
    activeTasks.unshift(run);
  }
  if (
    data.active_run &&
    !activeTasks.some((item) => item.id === data.active_run?.id)
  ) {
    activeTasks.push(data.active_run);
  }
  activeTasks.sort((a, b) => {
    const order: Record<string, number> = { running: 0, indexing: 1, cancelling: 2, queued: 3 };
    return (order[a.status] ?? 9) - (order[b.status] ?? 9) || a.id - b.id;
  });
  const latestTask: ReleaseRunSummary | ReleaseRunDetail | null =
    run ?? data.latest_run ?? data.active_run;
  const visibleTasks = activeTasks.length ? activeTasks : latestTask ? [latestTask] : [];
  const runActive = run ? ACTIVE_STATUSES.includes(run.status) : false;

  const hasPromptDraft = data.blocks.prompts.nodes.some((node) => Boolean(node.draft?.body));
  const hasModelDraft = data.blocks.model.nodes.some((node) => Boolean(node.draft));
  const hasRetrievalDraft = Boolean(data.blocks.retrieval.draft_id);
  const hasChunkDraft = Boolean(data.blocks.chunk.draft_id);

  const openDrawer = () => {
    setError("");
    setStep(1);
    setOpen(true);
    setRail(false);
  };

  const closeDrawer = () => {
    setOpen(false);
    setRail(true);
  };

  const reopenDrawer = () => {
    setError("");
    setOpen(true);
    setRail(false);
  };

  const scopeCount = selectedTags.length + selectedDatasets.length;
  const datasetName = (id: string) =>
    data.datasets.find((dataset) => dataset.id === id)?.name || id;
  /** 已选范围的显示名：标记集在前，评测集在后。 */
  const selectedLabels = [
    ...selectedTags.map((key) => TAG_SETS.find((tag) => tag.key === key)?.title || key),
    ...selectedDatasets.map(datasetName),
  ];

  const toggleTag = (key: TagKey) => {
    setSelectedTags((current) => {
      if (current.includes(key)) {
        setError("");
        return current.filter((item) => item !== key);
      }
      if (current.length + selectedDatasets.length >= MAX_SCOPES) {
        setError(`普通回归最多选 ${MAX_SCOPES} 个范围`);
        return current;
      }
      setError("");
      return [...current, key];
    });
  };

  const toggleDataset = (id: string) => {
    setSelectedDatasets((current) => {
      if (current.includes(id)) {
        setError("");
        return current.filter((item) => item !== id);
      }
      if (current.length + selectedTags.length >= MAX_SCOPES) {
        setError(`普通回归最多选 ${MAX_SCOPES} 个范围`);
        return current;
      }
      setError("");
      return [...current, id];
    });
  };

  const switchRunType = (next: RunType) => {
    setRunType(next);
    setError("");
    if (next === "release") {
      setCompareMode("ab");
      setSelectedTags([]);
      setSelectedDatasets([]);
    }
  };

  const buildBundle = (): ReleaseBundle => {
    const base = data.current;
    const prompts: ReleaseBundle["prompts"] = {};
    for (const node of data.blocks.prompts.nodes) {
      if (scope.prompts && node.draft?.body) {
        prompts[node.node_id] = {
          version: node.draft.version || "草稿",
          body: node.draft.body,
        };
      } else if (node.online?.body) {
        prompts[node.node_id] = node.online;
      }
    }

    const llm_nodes: ReleaseBundle["llm_nodes"] = {};
    for (const node of data.blocks.model.nodes) {
      if (scope.model && node.draft) {
        llm_nodes[node.node_id] = node.draft as ReleaseBundle["llm_nodes"][string];
      } else if (base.llm_nodes?.[node.node_id]) {
        llm_nodes[node.node_id] = base.llm_nodes[node.node_id];
      }
    }

    const retrievalRows = data.blocks.retrieval.versions;
    const draftRetrieval = retrievalRows.find(
      (item) => item.id === data.blocks.retrieval.draft_id,
    );
    const retrieval =
      scope.retrieval && draftRetrieval
        ? { version_id: draftRetrieval.id, params: draftRetrieval.params }
        : base.retrieval;

    const chunkRows = data.blocks.chunk.versions;
    const draftChunk = chunkRows.find((item) => item.id === data.blocks.chunk.draft_id);
    const chunk =
      scope.chunk && draftChunk
        ? { version_id: draftChunk.id, params: draftChunk.params, index_version_id: null }
        : base.chunk;

    return {
      ...base,
      llm_nodes,
      prompts,
      retrieval,
      chunk,
    };
  };

  const canStart =
    canEdit &&
    !busy &&
    (runType === "release"
      ? releaseReady && !gateDirty
      : scopeCount > 0);

  const startRun = async () => {
    if (!canStart) return;
    setBusy(true);
    setError("");
    try {
      const created = await api.createReleaseRun({
        run_type: runType,
        mode: runType === "release" ? "ab" : compareMode,
        bundle: buildBundle(),
        dataset_ids: runType === "normal" ? selectedDatasets : undefined,
        tag_keys: runType === "normal" ? selectedTags : undefined,
        case_ids: [],
        evaluator_ids: [],
        repetitions,
      });
      onRunChange(created);
      setOpen(false);
      setRail(true);
      setStep(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "发起回归失败");
    } finally {
      setBusy(false);
    }
  };

  const cancelTask = async (runId: number) => {
    try {
      const next = await api.cancelReleaseRun(runId);
      onRunChange(next);
      onRefresh?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "取消失败");
    }
  };

  const openReport = (runId: number) => {
    if (onOpenReport) {
      onOpenReport(runId);
      return;
    }
    document.querySelector(".release-result")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const renderScopeRow = (
    key: ScopeKey,
    label: string,
    hasDraft: boolean,
    draftLabel = "候选草稿",
  ) => (
    <div className="release-scope-row" key={key}>
      <div className="release-scope-row__label">
        <b>{label}</b>
        <span>{hasDraft ? "可切到候选草稿" : "没有可用的候选草稿"}</span>
      </div>
      <div className="release-scope-row__pick" role="group" aria-label={label}>
        <button
          type="button"
          className={!scope[key] ? "is-active" : ""}
          onClick={() => setScope((current) => ({ ...current, [key]: false }))}
        >
          线上
        </button>
        <button
          type="button"
          className={scope[key] ? "is-active" : ""}
          disabled={!hasDraft}
          onClick={() => setScope((current) => ({ ...current, [key]: true }))}
        >
          {draftLabel}
        </button>
      </div>
    </div>
  );

  /** 发布回归固定三集；普通回归可以在标记集和评测集里自由勾选。 */
  const renderScopePicker = () => {
    if (runType === "release") {
      return (
        <div className="release-create__tag-grid">
          <EvalFolderCard
            title="标准集"
            description="人工校准答案，固定必跑"
            meta={`${releaseScope.standard} 条用例`}
            tone="standard"
            icon={false}
            badge="必跑"
            active
          />
          <EvalFolderCard
            title="回归集"
            description="历史坏例必跑，防止退化"
            meta={`${releaseScope.regression} 条用例`}
            tone="regression"
            icon={false}
            badge="必跑"
            active
          />
          <EvalFolderCard
            title="对抗集"
            description="注入、越权、编造政策等红线题"
            meta={`${releaseScope.adversarial} 条用例`}
            tone="adversarial"
            icon={false}
            badge="必跑"
            active
          />
        </div>
      );
    }
    return (
      <>
        <div className="release-create__subset">
          <span className="release-create__sublabel">
            标记集
            <em>跨评测集</em>
          </span>
          <div className="release-create__tag-grid">
            {TAG_SETS.map((tag) => (
              <EvalFolderCard
                key={tag.key}
                title={tag.title}
                description={tag.description}
                meta={`${releaseScope[tag.key]} 条用例`}
                tone={tag.tone}
                picked={selectedTags.includes(tag.key)}
                disabled={releaseScope[tag.key] === 0}
                onClick={() => toggleTag(tag.key)}
              />
            ))}
          </div>
        </div>
        <div className="release-create__subset">
          <span className="release-create__sublabel">评测集</span>
          <div className="release-create__dataset-stack">
            {data.datasets.length === 0 ? (
              <p className="release-hint release-create__dataset-empty">
                还没有评测集，先去「评测集」页建一个。
              </p>
            ) : (
              data.datasets.map((dataset) => (
                <EvalFolderCard
                  key={dataset.id}
                  title={dataset.name}
                  description={dataset.description || "未填写说明"}
                  meta={`${dataset.example_count ?? 0} 条用例`}
                  picked={selectedDatasets.includes(dataset.id)}
                  onClick={() => toggleDataset(dataset.id)}
                />
              ))
            )}
          </div>
        </div>
      </>
    );
  };

  return (
    <>
      {triggerOnly ? (
        <button
          type="button"
          className="release-primary rel-create-trigger"
          onClick={openDrawer}
          disabled={!canEdit || runActive}
          title={!canEdit ? "当前账号没有发起回归的权限" : runActive ? "已有回归在运行" : ""}
        >
          {runActive ? "回归运行中" : "新建回归"}
        </button>
      ) : null}
      <section className={classNames("release-create", triggerOnly && "is-trigger-only")}>
      <div className="release-create__head">
        <div>
          <h3>回归测试</h3>
          <p>建立一次回归，运行状态会留在这张卡片里；运行完成后可查看报告。</p>
        </div>
        <button type="button" className="release-ghost" onClick={onOpenGate}>
          门禁设置
        </button>
      </div>

      <button type="button" className="release-create__empty" onClick={openDrawer}>
        <span className="release-create__plus" aria-hidden="true">
          +
        </span>
        <span>
          <b>建立回归测试</b>
          <small>选测试类型和评测范围，再定这次跑哪版配置</small>
        </span>
      </button>

      {visibleTasks.map((task) => (
        <TaskCard
          key={task.id}
          task={task}
          onCancel={() => void cancelTask(task.id)}
          onReport={() => openReport(task.id)}
          onRebuild={openDrawer}
        />
      ))}

      {rail && !open ? (
        <button type="button" className="release-create-rail" onClick={reopenDrawer}>
          <i />
          <span>回归设置</span>
        </button>
      ) : null}

      {open ? (
        <Drawer
          onClose={closeDrawer}
          className="release-create-drawer"
          eyebrow="建立回归测试"
          title={step === 1 ? "选择测试范围" : "选择回归范围"}
          subhead={
            <div className="release-create-drawer__steps" aria-label="步骤">
              <span className={step === 1 ? "is-active" : ""}>1 测试范围</span>
              <i />
              <span className={step === 2 ? "is-active" : ""}>2 回归范围</span>
            </div>
          }
          bodyClassName="release-create-drawer__body"
          footer={
            <div className="release-create-drawer__footer">
              <div>
                <b>{runType === "release" ? "发布回归" : "普通回归"}</b>
                <span>
                  {runType === "release"
                    ? `标准 ${releaseScope.standard} · 回归 ${releaseScope.regression} · 对抗 ${releaseScope.adversarial}`
                    : `${scopeCount} 个范围 · ${
                        compareMode === "ab" ? "线上 vs 候选" : "只跑候选"
                      }`}
                </span>
              </div>
              <div className="release-create-drawer__actions">
                {step === 1 ? (
                  <button
                    type="button"
                    className="release-primary"
                    disabled={runType === "release" ? !releaseReady : scopeCount === 0}
                    onClick={() => {
                      setError("");
                      setStep(2);
                    }}
                  >
                    下一步
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className="release-secondary"
                      onClick={() => {
                        setError("");
                        setStep(1);
                      }}
                    >
                      上一步
                    </button>
                    <button
                      type="button"
                      className="release-primary"
                      disabled={!canStart}
                      onClick={() => void startRun()}
                    >
                      {busy ? "正在发起…" : "开始运行测试"}
                    </button>
                  </>
                )}
              </div>
            </div>
          }
        >
              {step === 1 ? (
                <>
                  <div className="release-create__section">
                    <span className="release-create__label">测试类型</span>
                    <div className="release-create__type-switch" role="group" aria-label="测试类型">
                      <button
                        type="button"
                        aria-pressed={runType === "release"}
                        className={runType === "release" ? "is-active" : ""}
                        onClick={() => switchRunType("release")}
                      >
                        发布回归
                      </button>
                      <button
                        type="button"
                        aria-pressed={runType === "normal"}
                        className={runType === "normal" ? "is-active" : ""}
                        onClick={() => switchRunType("normal")}
                      >
                        普通回归
                      </button>
                    </div>
                  </div>

                  <div className="release-create__section">
                    <div className="release-create__section-head">
                      <span className="release-create__label">测试范围</span>
                      {runType === "normal" ? (
                        <span className="release-create__count">
                          已选 {scopeCount}/{MAX_SCOPES}
                        </span>
                      ) : null}
                    </div>
                    {renderScopePicker()}
                    {runType === "normal" ? (
                      <p className="release-hint">
                        灰色表示还没有题；去「评测集」页给题打标记后再来选。
                      </p>
                    ) : null}
                    {runType === "release" && !releaseReady ? (
                      <p className="release-hint release-hint--warn">
                        标准集、回归集、对抗集都要有题才能发布回归；当前还缺
                        {releaseScope.standard === 0 ? "「标准集」" : ""}
                        {releaseScope.regression === 0 ? "「回归集」" : ""}
                        {releaseScope.adversarial === 0 ? "「对抗集」" : ""}
                        。
                      </p>
                    ) : null}
                  </div>

                  {runType === "normal" ? (
                    <div className="release-create__section">
                      <span className="release-create__label">对比方式</span>
                      <div className="release-create__mode">
                        <button
                          type="button"
                          className={compareMode === "ab" ? "is-active" : ""}
                          onClick={() => setCompareMode("ab")}
                        >
                          <b>线上 vs 候选</b>
                          <small>A/B 对比</small>
                        </button>
                        <button
                          type="button"
                          className={compareMode === "candidate" ? "is-active" : ""}
                          onClick={() => setCompareMode("candidate")}
                        >
                          <b>只跑候选</b>
                          <small>不参与发布门禁</small>
                        </button>
                      </div>
                    </div>
                  ) : null}
                </>
              ) : (
                <>
                  <div className="release-create__section">
                    <span className="release-create__label">本次范围</span>
                    <p className="release-hint">
                      {runType === "release"
                        ? "标准集、回归集、对抗集"
                        : selectedLabels.join("、")}
                    </p>
                  </div>

                  <div className="release-create__section">
                    <span className="release-create__label">本次使用哪一版配置</span>
                    <div className="release-scope-rows">
                      {renderScopeRow("retrieval", "检索参数", hasRetrievalDraft)}
                      {renderScopeRow("chunk", "切片方案", hasChunkDraft)}
                      {renderScopeRow("prompts", "提示词", hasPromptDraft)}
                      {renderScopeRow("model", "模型与节点参数", hasModelDraft)}
                    </div>
                    <p className="release-hint">
                      历史版本需要先在对应配置页保存为候选草稿；这里只能选线上或已保存的候选。
                    </p>
                  </div>

                  <div className="release-create__section release-create__runrow">
                    <label>
                      轮次
                      <input
                        type="number"
                        min={1}
                        max={10}
                        value={repetitions}
                        onChange={(event) =>
                          setRepetitions(Math.max(1, Math.min(10, Number(event.target.value) || 1)))
                        }
                      />
                    </label>
                    <span>{data.evaluators.length} 个评估器默认全部挂载</span>
                  </div>

                  {gateDirty ? (
                    <p className="release-hint release-hint--warn">
                      发布门禁有未保存改动，先到「门禁设置」保存再运行发布回归。
                    </p>
                  ) : null}
                  {!canEdit ? (
                    <p className="release-hint release-hint--warn">当前账号没有发起回归的权限。</p>
                  ) : null}
                </>
              )}
              {error ? <p className="release-hint release-hint--err">{error}</p> : null}
        </Drawer>
      ) : null}
      </section>
    </>
  );
}
