// 评测体系 · 右栏的「运行」：两个入口——跑单条（当前选中的 Example 单次测试）和跑整批（整个数据集）。
// 运行历史去 Runs 页签看；这里放下手动作、本次进度和上次结果。
import { useEffect, useState } from "react";
import { api } from "../../api";
import type { EvalRun, EvalRunConfig, EvalRunRequest } from "../../types";
import EvalRunWizard from "./EvalRunWizard";
import type { WizardSubmit } from "./EvalRunWizard";

const STAGE_LABEL: Record<string, string> = {
  agent: "跑 agent",
  rules: "规则判定",
  judges: "模型判定",
  aggregate: "汇总",
  done: "完成",
};

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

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

/** 上次结果：通过 / 不通过 / 不确定 / 错误 四态，附通过率；点「看这次运行」去 Runs 页展开明细。 */
function RunResult({ run, onOpen }: { run: EvalRun; onOpen?: () => void }) {
  const summary = run.summary;
  return (
    <div className="evs-runresult">
      <div className="evs-runresult__head">
        <span className="evs-runresult__label">上次运行</span>
        <span className="evc-spacer" />
        <span className="evc-muted">{fmtTime(run.ran_at)}</span>
      </div>
      {run.status === "failed" ? (
        <p className="evc-error">{run.error || "运行失败"}</p>
      ) : summary ? (
        <>
          <div className="evs-runresult__chips">
            <span className="adm-state adm-state--pass">
              <i className="adm-state__dot" />
              通过 {summary.passed}
            </span>
            <span className="adm-state adm-state--fail">
              <i className="adm-state__dot" />
              不通过 {summary.failed}
            </span>
            {summary.unsure > 0 ? (
              <span className="adm-state adm-state--unsure">
                <i className="adm-state__dot" />
                不确定 {summary.unsure}
              </span>
            ) : null}
            {summary.errors > 0 ? (
              <span className="adm-state adm-state--error">
                <i className="adm-state__dot" />
                错误 {summary.errors}
              </span>
            ) : null}
          </div>
          <div className="evs-runresult__foot">
            <span className="evc-muted">
              通过 {summary.passed}/{summary.scored_rounds} · 共 {run.done_rounds}/{run.repetitions} 轮
            </span>
            {onOpen ? (
              <button type="button" className="evc-linkbtn" onClick={onOpen}>
                看这次运行
              </button>
            ) : null}
          </div>
        </>
      ) : (
        <p className="evc-muted">这次运行没有判定结果。</p>
      )}
    </div>
  );
}

type Props = {
  exampleId: string;
  exampleName: string;
  /** 跑整批：去 Studio 发起一次整集实验 */
  onBatchRun: () => void;
  /** 看某次运行：跳到 Runs 页并展开那次 */
  onOpenRuns?: (runId: number) => void;
};

export default function ExampleRunPanel({
  exampleId,
  exampleName,
  onBatchRun,
  onOpenRuns,
}: Props) {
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
  /** 最近一次运行（不在跑的时候拿它当「上次结果」） */
  const [lastRun, setLastRun] = useState<EvalRun | null>(null);
  const [runError, setRunError] = useState("");

  /** 只读最近运行：接回仍在跑的进度；读不到不影响跑单条。 */
  const loadRecentRuns = async () => {
    try {
      const resp = await api.getEvalCaseRunHistory(exampleId, 20);
      const rows = resp.runs ?? [];
      // 接口按时间倒序，第一条就是上次
      setLastRun(rows[0] ?? null);
      // 刷新后仍在跑的运行接着轮询：把进度接回来
      const running = rows.find((run) => run.status === "running");
      if (running) {
        setPolling((prev) => prev ?? { id: running.id, repetitions: running.repetitions || 1 });
      }
    } catch {
      /* 历史读不到不影响跑单条 */
    }
  };

  useEffect(() => {
    void loadRecentRuns();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exampleId]);

  useEffect(() => {
    if (!testOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setTestOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [testOpen]);

  const loadRunConfig = async () => {
    setCfgLoading(true);
    setCfgError("");
    try {
      const config = await api.getEvalRunConfig(exampleId);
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
      const payload: EvalRunRequest = { case_id: exampleId, repetitions };
      if (result.evaluatorIds.length > 0) payload.evaluator_ids = result.evaluatorIds;
      if (result.snapshotId != null) payload.snapshot_id = result.snapshotId;
      else if (Object.keys(result.nodeConfigs).length > 0) payload.node_configs = result.nodeConfigs;
      const temperature = result.temperature.trim();
      if (temperature !== "" && Number.isFinite(Number(temperature))) {
        payload.temperature = Number(temperature);
      }
      const resp = await api.submitEvalRun(payload);
      setTestOpen(false);
      setLiveRun(null);
      setPolling({ id: resp.run_id, repetitions });
    } catch (err) {
      setCfgError(err instanceof Error ? err.message : "启动测试失败");
    } finally {
      setSubmitting(false);
    }
  };

  /** 轮询运行进度：done/failed 停止 */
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
        setLastRun(run);
      } catch (err) {
        if (cancelled) return;
        setPolling(null);
        setRunError(err instanceof Error ? err.message : "读取运行进度失败");
      }
    };
    timer = window.setTimeout(() => void tick(), 500);
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [polling]);

  /** 轮询期间用最新快照显示进度 */
  const progressRun = liveRun;
  /** 空闲时显示上次结果：刚跑完的那次优先 */
  const shownRun = liveRun ?? lastRun;

  return (
    <section className="evs-dspanel evs-runpanel">
      <div className="evs-dspanel__head">
        <h4 className="evs-dspanel__title">运行</h4>
        <span className="evc-spacer" />
        {polling ? (
          <span className="evs-dspanel__meta">
            第{" "}
            {Math.min(
              progressRun?.progress?.round ?? (progressRun?.done_rounds ?? 0) + 1,
              polling.repetitions,
            )}
            /{polling.repetitions} 轮
          </span>
        ) : null}
      </div>

      <div className="evs-dspanel__body">
        <div className="evc-runbar">
          <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={() => void openTest()}>
            跑单条
          </button>
          <button type="button" className="adm-btn adm-btn--sm" onClick={onBatchRun}>
            跑整批
          </button>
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
        ) : shownRun ? (
          <RunResult
            run={shownRun}
            onOpen={onOpenRuns ? () => onOpenRuns(shownRun.id) : undefined}
          />
        ) : null}
      </div>

      {testOpen ? (
        <EvalRunWizard
          caseId={exampleId}
          caseName={exampleName}
          config={runConfig}
          loading={cfgLoading}
          error={cfgError}
          submitting={submitting}
          onClose={() => setTestOpen(false)}
          onReload={() => void loadRunConfig()}
          onSubmit={(result) => void startRun(result)}
        />
      ) : null}
    </section>
  );
}
