// 运行记录 · 一张表：批量运行与单次运行同格式混排（单次测试算 1 题）。
// 批量行 = 一次批跑实验；A/B 测试合成一条（展开左右对比）；单次行 = 一次用例运行。
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import type { KeyboardEvent, MouseEvent } from "react";

import { api } from "../../api";
import { SkeletonTable } from "../../components/ui/Skeleton";
import type {
  EvalEvaluator,
  EvalExample,
  EvalExperiment,
  EvalExperimentDetail,
  EvalExperimentRow,
  EvalRun,
} from "../../types";
import AbReport from "../components/AbReport";
import { ListFooter } from "../components/ListManager";
import { completePassRate } from "../evalReport";
import { useAbReport } from "../useAbReport";
import { useRunReport } from "../useRunReport";
import RunDetail from "./RunDetail";
import "./eval-batches.css";
import "./developer-console.css";

const PAGE_SIZES = [12, 20, 50];
const DEFAULT_PAGE_SIZE = 20;
/** 表头列数：展开行要占满整行 */
const COLUMN_COUNT = 12;
/** 批次名尾巴：「· A 线上」「· B 草稿」，合并成一条时去掉 */
const AB_SUFFIX = /\s*·\s*[AB]\s*(线上|草稿)\s*$/;

/** 后端时间不带时区，按 UTC 解析；展示成本机时间，与批量表一致。 */
const atOf = (iso: string | null) => {
  if (!iso) return null;
  const at = new Date(/[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso) ? iso : `${iso}Z`);
  return Number.isNaN(at.getTime()) ? null : at;
};

const parseTime = (iso: string | null) => atOf(iso)?.getTime() ?? 0;

const fmtTime = (iso: string | null) => {
  const at = atOf(iso);
  if (!at) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(at.getMonth() + 1)}-${pad(at.getDate())} ${pad(at.getHours())}:${pad(at.getMinutes())}`;
};

const statusText = (status: string) =>
  status === "done"
    ? "已完成"
    : status === "failed"
      ? "失败"
      : status === "queued"
        ? "排队中"
        : status === "cancelled"
          ? "已取消"
          : "进行中";

const statusTone = (status: string) =>
  status === "done"
    ? "ok"
    : status === "failed"
      ? "error"
      : status === "cancelled"
        ? "muted"
        : "warn";

const pct = (value: number | null | undefined) =>
  value == null ? "—" : `${Math.round(value * 100)}%`;

/** 测试编号：T + 运行日期 + 记录序号；同一条 A/B 记录共用组号。 */
const testNo = (iso: string | null, id: number) => {
  const at = atOf(iso);
  const day = at
    ? `${at.getFullYear()}${String(at.getMonth() + 1).padStart(2, "0")}${String(at.getDate()).padStart(2, "0")}`
    : "00000000";
  return `T-${day}-${String(id).padStart(4, "0")}`;
};

/** A/B 合成的整体状态，口径与后端 prompt-ab 一致。 */
const abStatus = (a: EvalExperiment, b: EvalExperiment) => {
  const set = new Set([a.status || "", b.status || ""]);
  const terminal = new Set(["done", "failed", "cancelled"]);
  if ([...set].every((item) => terminal.has(item))) {
    if (set.has("failed")) return "failed";
    if (set.has("cancelled")) return "cancelled";
    return "done";
  }
  // 一边还在跑优先显示运行中；都只是排队就显示排队中（重试时常出现 A 排队 / B 已完成）。
  if (set.has("running")) return "running";
  if (set.has("queued")) return "queued";
  return "running";
};

type RunRow =
  | { key: string; at: string | null; kind: "batch"; experiment: EvalExperiment }
  | { key: string; at: string | null; kind: "ab"; a: EvalExperiment; b: EvalExperiment }
  | { key: string; at: string | null; kind: "single"; run: EvalRun };

/** 逐题结论的左边框配色，口径与批跑抽屉一致。 */
const verdictTone = (row: EvalExperimentRow) => {
  if (row.status === "failed") return "error";
  if (row.status !== "done") return "todo";
  if (row.verdict === "通过") return "pass";
  if (row.verdict === "不通过") return "fail";
  if (row.verdict === "不确定") return "unsure";
  if (row.verdict === "跳过") return "todo";
  return "error";
};

export default function EvalRuns({
  focusRunId = null,
  onFocusHandled,
}: {
  /** 从用例详情跳过来时要展开的那条运行 */
  focusRunId?: number | null;
  onFocusHandled?: () => void;
}) {
  const [experiments, setExperiments] = useState<EvalExperiment[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [examples, setExamples] = useState<EvalExample[]>([]);
  const [evaluators, setEvaluators] = useState<EvalEvaluator[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [page, setPage] = useState(1);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [detail, setDetail] = useState<EvalExperimentDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [retrying, setRetrying] = useState<string | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [expResp, runResp] = await Promise.all([
        api.getEvalExperiments(),
        api.getEvalRunHistory(200),
      ]);
      setExperiments(expResp.experiments ?? []);
      setRuns(runResp.runs ?? []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取运行记录失败");
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  /** 单次行要补评测集和标准/回归标记；只在进页时读一次。 */
  const loadExamples = useCallback(async () => {
    try {
      const resp = await api.getEvalExamples();
      setExamples(resp.examples ?? []);
    } catch {
      setExamples([]);
    }
  }, []);

  useEffect(() => {
    void load();
    void loadExamples();
    void (async () => {
      try {
        const resp = await api.getEvalEvaluators();
        setEvaluators(resp.evaluators ?? []);
      } catch {
        setEvaluators([]);
      }
    })();
    const timer = window.setInterval(() => void load(true), 5000);
    return () => window.clearInterval(timer);
  }, [load, loadExamples]);

  const exampleById = useMemo(
    () => new Map(examples.map((item) => [item.id, item])),
    [examples],
  );

  const rows = useMemo<RunRow[]>(() => {
    const batchRows: RunRow[] = [];
    const abGroups = new Map<string, EvalExperiment[]>();

    for (const experiment of experiments) {
      if (!experiment.ab_group) {
        batchRows.push({
          key: `batch-${experiment.id}`,
          at: experiment.created_at,
          kind: "batch",
          experiment,
        });
        continue;
      }
      const list = abGroups.get(experiment.ab_group) ?? [];
      list.push(experiment);
      abGroups.set(experiment.ab_group, list);
    }

    // 成对的两条实验合成一条 A/B 记录；数据不全就退回逐条显示，别把记录弄丢。
    for (const list of abGroups.values()) {
      if (list.length !== 2) {
        for (const experiment of list) {
          batchRows.push({
            key: `batch-${experiment.id}`,
            at: experiment.created_at,
            kind: "batch",
            experiment,
          });
        }
        continue;
      }
      const a = list.find((item) => item.name.endsWith("· A 线上")) ?? list[0];
      const b = list.find((item) => item.id !== a.id) ?? list[1];
      const at = parseTime(a.created_at) <= parseTime(b.created_at) ? a.created_at : b.created_at;
      batchRows.push({ key: `ab-${a.id}-${b.id}`, at, kind: "ab", a, b });
    }

    // 批量成员不单独占行，并进上面那一行
    const singleRows: RunRow[] = runs
      .filter((run) => run.experiment_id == null)
      .map((run) => ({
        key: `single-${run.id}`,
        at: run.ran_at,
        kind: "single",
        run,
      }));

    return [...batchRows, ...singleRows].sort((a, b) => parseTime(b.at) - parseTime(a.at));
  }, [experiments, runs]);

  /** 用例详情跳转：A/B 成员要落到合并后的那一条，而不是单条实验 */
  const keyByExperimentId = useMemo(() => {
    const map = new Map<number, string>();
    for (const row of rows) {
      if (row.kind === "batch") map.set(row.experiment.id, row.key);
      else if (row.kind === "ab") {
        map.set(row.a.id, row.key);
        map.set(row.b.id, row.key);
      }
    }
    return map;
  }, [rows]);

  const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
  const pageRows = useMemo(
    () => rows.slice((page - 1) * pageSize, page * pageSize),
    [rows, page, pageSize],
  );

  useEffect(() => {
    if (page > pageCount) setPage(pageCount);
  }, [page, pageCount]);

  const openBatchId = openKey?.startsWith("batch-") ? Number(openKey.slice(6)) : null;
  const openSingleId = openKey?.startsWith("single-") ? Number(openKey.slice(7)) : null;
  const openAbIds = useMemo(() => {
    if (!openKey?.startsWith("ab-")) return null;
    const [aId, bId] = openKey
      .slice(3)
      .split("-")
      .map((part) => Number(part));
    if (!Number.isFinite(aId) || !Number.isFinite(bId)) return null;
    return { a: aId, b: bId };
  }, [openKey]);
  const openAbA = openAbIds?.a ?? null;
  const openAbB = openAbIds?.b ?? null;

  /** 当前展开的那一行：详情统一从右侧抽屉出，不再在表格里往下撑 */
  const openRow = useMemo(
    () => pageRows.find((row) => row.key === openKey) ?? null,
    [pageRows, openKey],
  );

  /** A/B 报告统一走共享取数：两份实验详情 + 实验对比；运行中继续轮询 */
  const report = useAbReport(openAbA, openAbB, 4000);
  /** 单次运行也按实验详情取：报告模板和批跑 / A/B 完全一致 */
  const singleReport = useRunReport(openSingleId, 4000);

  const loadDetail = useCallback(async (id: number) => {
    try {
      const data = await api.getEvalExperiment(id);
      setDetail(data);
      setDetailError("");
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "读取逐题结果失败");
    }
  }, []);

  useEffect(() => {
    if (openBatchId == null) {
      setDetail(null);
      return;
    }
    // 换一条批次时先清掉上一条的逐题结果，别闪一下别人的题
    setDetail(null);
    setDetailError("");
    void loadDetail(openBatchId);
    const timer = window.setInterval(() => {
      void loadDetail(openBatchId);
      void load(true);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [openBatchId, loadDetail, load]);

  // 从用例详情跳过来：定位到那一条，翻到它所在页并展开
  useEffect(() => {
    if (focusRunId == null || loading) return;
    const run = runs.find((item) => item.id === focusRunId);
    if (!run) {
      onFocusHandled?.();
      return;
    }
    const key =
      run.experiment_id == null
        ? `single-${run.id}`
        : (keyByExperimentId.get(run.experiment_id) ?? null);
    if (!key) {
      onFocusHandled?.();
      return;
    }
    const index = rows.findIndex((row) => row.key === key);
    if (index >= 0) setPage(Math.floor(index / pageSize) + 1);
    setOpenKey(key);
    onFocusHandled?.();
  }, [focusRunId, loading, runs, rows, pageSize, keyByExperimentId, onFocusHandled]);

  // 翻页/改页大小后展开的那一行不在眼前了，顺手收起，别在背后继续轮询
  const changePage = (next: number) => {
    setPage(next);
    setOpenKey(null);
  };

  const changePageSize = (size: number) => {
    setPageSize(size);
    setPage(1);
    setOpenKey(null);
  };

  /** 整行可点：点一次展开，再点同一行收起；拖选/双击选词时不误触。 */
  const toggleRow = useCallback((key: string, event?: MouseEvent<HTMLTableRowElement>) => {
    if (event && event.detail > 1) return;
    if (window.getSelection()?.toString()) return;
    setDetailError("");
    setOpenKey((prev) => (prev === key ? null : key));
  }, []);

  const rowKeyDown = (key: string) => (event: KeyboardEvent<HTMLTableRowElement>) => {
    // 只认 Enter：Space 留给页面滚动
    if (event.key !== "Enter") return;
    event.preventDefault();
    setDetailError("");
    setOpenKey((prev) => (prev === key ? null : key));
  };

  /** 三种运行记录共用一套复核：落库后只刷新当前这份报告 */
  const submitReportReview = async (
    runId: number,
    note: string,
    status: "pass" | "fail" | "",
  ) => {
    await api.reviewEvalCaseRun(runId, status, note);
    if (openRow?.kind === "ab") {
      await report.reload(true);
    } else if (openRow?.kind === "batch" && openBatchId != null) {
      await loadDetail(openBatchId);
    } else if (openRow?.kind === "single") {
      await singleReport.reload(true);
    }
    await load(true);
  };

  const removeRun = async (runId: number) => {
    if (!window.confirm(`删掉运行 #${runId}？轮次与判定记录会一起删。`)) return;
    try {
      await api.deleteEvalRun(runId);
      setOpenKey((prev) => (prev === `single-${runId}` ? null : prev));
      void load(true);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : "删除失败");
    }
  };

  /** 取消排队中的批跑：A/B 成对提交，别只取消一半。 */
  const cancelRun = async (row: RunRow) => {
    if (row.kind === "single") return;
    const ids = row.kind === "ab" ? [row.a.id, row.b.id] : [row.experiment.id];
    if (!window.confirm("取消这次排队中的运行？轮到它时会直接跳过，不会执行。")) return;
    setCancelling(row.key);
    setError("");
    try {
      await Promise.all(ids.map((id) => api.cancelEvalExperiment(id)));
      if (openKey === row.key) setOpenKey(null);
      await load(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "取消失败");
    } finally {
      setCancelling(null);
    }
  };

  /** 重试失败 / 已取消的批跑：原地接着跑，已完成的题保留不重跑。 */
  const retryRun = async (row: RunRow) => {
    if (row.kind === "single") return;
    const targets = row.kind === "ab" ? [row.a, row.b] : [row.experiment];
    const active = targets.filter(
      (item) => item.status === "failed" || item.status === "cancelled",
    );
    if (!active.length) return;
    const kept = targets.reduce((sum, item) => sum + (item.done_cases || 0), 0);
    const total = targets.reduce((sum, item) => sum + (item.case_count || 0), 0);
    const text = `重试这次运行？已跑完的 ${kept} 条保留，只补跑剩下的 ${Math.max(
      total - kept,
      0,
    )} 条。`;
    if (!window.confirm(text)) return;
    setRetrying(row.key);
    setError("");
    try {
      // A/B 必须按 A→B 顺序提交：并行时后端可能先收到 B，候选会抢在线上前面跑。
      for (const item of active) {
        await api.retryEvalExperiment(item.id);
      }
      if (openKey === row.key) setOpenKey(null);
      await load(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "重试失败");
    } finally {
      setRetrying(null);
    }
  };

  /** 状态格：排队中给取消，失败 / 已取消给重试，已结束的不给入口。 */
  const statusCell = (status: string, key: string, row: RunRow) => (
    <td>
      <span className={`adm-state adm-state--${statusTone(status)}`}>
        <i className="adm-state__dot" />
        {statusText(status)}
      </span>
      {status === "queued" ? (
        <button
          type="button"
          className="evb__cancel"
          disabled={cancelling === key}
          onClick={(event) => {
            event.stopPropagation();
            void cancelRun(row);
          }}
        >
          {cancelling === key ? "取消中…" : "取消"}
        </button>
      ) : null}
      {status === "failed" || status === "cancelled" ? (
        <button
          type="button"
          className="evb__retry"
          disabled={retrying === key}
          onClick={(event) => {
            event.stopPropagation();
            void retryRun(row);
          }}
        >
          {retrying === key ? "重试中…" : "重试"}
        </button>
      ) : null}
    </td>
  );


  return (
    <section className="evb" aria-label="运行记录">
      <div className="evb__bar">
        <strong>运行记录</strong>
        <p className="evc-muted">
          一次运行 = 选好的题 × 一份配置；A/B 合成一条，点一行在右侧看详情。
        </p>
        <span className="evc-spacer" />
        <button type="button" className="evc-linkbtn" onClick={() => void load()}>
          刷新
        </button>
      </div>
      {error ? <p className="evc-error">{error}</p> : null}
      {loading && !rows.length ? <SkeletonTable rows={6} cols={10} /> : null}
      {rows.length > 0 ? (
        <div className="adm-table-wrap">
          <table className="adm-table evb__table">
            <thead>
              <tr>
                <th>测试ID</th>
                <th>时间</th>
                <th>操作人</th>
                <th>运行备注</th>
                <th>评测集</th>
                <th>总题数</th>
                <th>进度</th>
                <th>整体</th>
                <th>状态</th>
                <th>复核</th>
              </tr>
            </thead>
            <tbody>
              {pageRows.map((row) => {
                const isOpen = openKey === row.key;

                if (row.kind === "ab") {
                  const { a, b } = row;
                  const status = abStatus(a, b);
                  const bothReview = a.review_progress && b.review_progress;
                  const reviewText = bothReview
                    ? `${a.review_progress!.done + b.review_progress!.done}/${a.review_progress!.total + b.review_progress!.total}`
                    : "—";
                  const dual = (
                    aRate: number | null | undefined,
                    bRate: number | null | undefined,
                    strong = false,
                  ) => (
                    <td className={`evb__num evb__dual${strong ? " evb__overall" : ""}`}>
                      {aRate == null && bRate == null ? (
                        "—"
                      ) : (
                        <>
                          <span>
                            <i>A</i>
                            {pct(aRate)}
                          </span>
                          <span>
                            <i>B</i>
                            {pct(bRate)}
                          </span>
                        </>
                      )}
                    </td>
                  );
                  return (
                    <Fragment key={row.key}>
                      <tr
                        className={isOpen ? "is-open" : ""}
                        onClick={(event) => toggleRow(row.key, event)}
                        onKeyDown={rowKeyDown(row.key)}
                        tabIndex={0}
                        aria-expanded={isOpen}
                      >
                        <td
                          className="evb__id"
                          title={`A 测试 #${a.id} / B 测试 #${b.id}`}
                        >
                          {testNo(a.created_at || b.created_at, Math.min(a.id, b.id))}
                        </td>
                        <td className="evb__num">{fmtTime(row.at)}</td>
                        <td>{a.operator || b.operator || "—"}</td>
                        <td
                          className="evb__note"
                          title={`${a.name} / ${b.name}`}
                        >
                          {a.note ? (
                            <span>
                              {a.note}
                              {a.ab_batch_no ? ` · 批次 ${a.ab_batch_no}` : ""}
                            </span>
                          ) : (
                            "—"
                          )}
                          <em className="evb__ab evb__ab--pair">A+B</em>
                        </td>
                        <td className="evb__dataset" title={a.dataset_name}>
                          {a.dataset_name || a.dataset_id}
                        </td>
                        <td
                          className="evb__num"
                          title={`每组 ${a.case_count} 题，A/B 各跑一遍`}
                        >
                          {a.case_count} × 2
                        </td>
                        <td className="evb__num">
                          {a.done_cases + b.done_cases}/{a.case_count + b.case_count}
                        </td>
                        {dual(
                          completePassRate(a.pass_stats),
                          completePassRate(b.pass_stats),
                          true,
                        )}
                        {statusCell(status, row.key, row)}
                        <td className="evb__num">{reviewText}</td>
                      </tr>
                    </Fragment>
                  );
                }

                if (row.kind === "batch") {
                  const item = row.experiment;
                  return (
                    <Fragment key={row.key}>
                      <tr
                        className={isOpen ? "is-open" : ""}
                        onClick={(event) => toggleRow(row.key, event)}
                        onKeyDown={rowKeyDown(row.key)}
                        tabIndex={0}
                        aria-expanded={isOpen}
                      >
                        <td className="evb__id">{testNo(item.created_at, item.id)}</td>
                        <td className="evb__num">{fmtTime(item.created_at)}</td>
                        <td>{item.operator || "—"}</td>
                        <td className="evb__note" title={item.name}>
                          {item.note ? <span>{item.note}</span> : "—"}
                        </td>
                        <td className="evb__dataset" title={item.dataset_name}>
                          {item.dataset_name || item.dataset_id}
                        </td>
                        <td className="evb__num">{item.case_count}</td>
                        <td className="evb__num">
                          {item.done_cases}/{item.case_count}
                        </td>
                        <td className="evb__num evb__overall">
                          {pct(completePassRate(item.pass_stats))}
                        </td>
                        {statusCell(item.status, row.key, row)}
                        <td className="evb__num">
                          {item.review_progress
                            ? `${item.review_progress.done}/${item.review_progress.total}`
                            : "—"}
                        </td>
                      </tr>
                    </Fragment>
                  );
                }

                const run = row.run;
                const example = exampleById.get(run.case_id);
                const overall = pct(run.summary?.pass_rate);
                return (
                  <Fragment key={row.key}>
                    <tr
                      className={isOpen ? "is-open" : ""}
                      onClick={(event) => toggleRow(row.key, event)}
                      onKeyDown={rowKeyDown(row.key)}
                      tabIndex={0}
                      aria-expanded={isOpen}
                    >
                      <td className="evb__id">{testNo(run.ran_at, run.id)}</td>
                      <td className="evb__num">{fmtTime(run.ran_at)}</td>
                      <td>—</td>
                      <td className="evb__note">—</td>
                      <td className="evb__dataset" title={example?.dataset_name}>
                        {example?.dataset_name || "—"}
                      </td>
                      <td className="evb__num">1</td>
                      <td className="evb__num">{run.status === "running" ? "0/1" : "1/1"}</td>
                      <td className="evb__num evb__overall">{overall}</td>
                      <td>
                        <span className={`adm-state adm-state--${statusTone(run.status)}`}>
                          <i className="adm-state__dot" />
                          {statusText(run.status)}
                        </span>
                      </td>
                      <td className="evb__num">
                        {run.status === "done" ? (run.review?.status ? "1/1" : "0/1") : "—"}
                      </td>
                    </tr>
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {rows.length > 0 ? (
        <ListFooter
          total={rows.length}
          page={page}
          pageCount={pageCount}
          onPage={changePage}
          pageSize={pageSize}
          pageSizeOptions={PAGE_SIZES}
          onPageSize={changePageSize}
          unit="条"
        />
      ) : null}
      {!loading && !rows.length && !error ? (
        <p className="evc-muted">还没有运行记录。在用例详情里点「单次测试」，或去「运行评测」开一次。</p>
      ) : null}

      {openRow ? (
        <>
          {openRow.kind === "ab" ? (
            <AbReport
              kind="ab"
              a={report.detailA?.experiment ?? openRow.a}
              b={report.detailB?.experiment ?? openRow.b}
              detailA={report.detailA}
              detailB={report.detailB}
              compare={report.compare}
              evaluators={evaluators}
              loading={report.loading}
              error={report.error}
              onClose={() => setOpenKey(null)}
              onReview={submitReportReview}
            />
          ) : openRow.kind === "batch" ? (
            <AbReport
              kind="batch"
              a={detail?.experiment ?? openRow.experiment}
              b={null}
              detailA={detail}
              detailB={null}
              compare={null}
              evaluators={evaluators}
              loading={!detail}
              error={detailError}
              onClose={() => setOpenKey(null)}
              onReview={submitReportReview}
            />
          ) : (
            <AbReport
              kind="single"
              a={singleReport.report?.experiment ?? null}
              b={null}
              detailA={singleReport.report}
              detailB={null}
              compare={null}
              evaluators={evaluators}
              loading={singleReport.loading}
              error={singleReport.error || detailError}
              runDetail={<RunDetail run={openRow.run} />}
              actions={
                <button
                  type="button"
                  className="evc-linkbtn evc-runrow__del"
                  onClick={() => void removeRun(openRow.run.id)}
                >
                  删除
                </button>
              }
              onClose={() => setOpenKey(null)}
              onReview={submitReportReview}
            />
          )}
        </>
      ) : null}
    </section>
  );
}
