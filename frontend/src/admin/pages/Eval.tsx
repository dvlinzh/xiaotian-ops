// 评测体系 · Experiment：批跑实验 = 一份配置 × 一个数据集全量跑一遍，成员是单条运行。
//
// 列表可展开看成员单条运行、与同数据集的批跑做基线对比、删除（连成员一起删）；
// 在 Dataset 页数据集卡上点「跑批测」发起，批跑起名 = 版本名。
import { Fragment, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import type { EvalDataset, EvalExperiment, EvalExperimentCompare, EvalRun } from "../../types";
import { deltaTone, fmtTime, passRateText } from "./EvalSet";
import "./evalset.css";

export default function Eval() {
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [experiments, setExperiments] = useState<{
    loading: boolean;
    error: string;
    rows: EvalExperiment[];
  }>({ loading: true, error: "", rows: [] });
  const [experimentMembers, setExperimentMembers] = useState<Record<number, EvalRun[]>>({});
  const [compareFor, setCompareFor] = useState<number | null>(null);
  const [compareBaseline, setCompareBaseline] = useState<number | null>(null);
  const [compare, setCompare] = useState<{
    loading: boolean;
    error: string;
    data: EvalExperimentCompare | null;
  }>({ loading: false, error: "", data: null });

  const loadExperiments = useCallback(async () => {
    setExperiments((prev) => ({ ...prev, loading: true, error: "" }));
    try {
      const resp = await api.getEvalExperiments();
      setExperiments({ loading: false, error: "", rows: resp.experiments ?? [] });
    } catch (err) {
      setExperiments({
        loading: false,
        error: err instanceof Error ? err.message : "读取实验失败",
        rows: [],
      });
    }
  }, []);

  useEffect(() => {
    void loadExperiments();
    api
      .getEvalDatasets()
      .then((resp) => setDatasets(resp.datasets ?? []))
      .catch(() => undefined);
  }, [loadExperiments]);

  /** 展开实验看成员单条运行（懒加载，再点收起）。 */
  const expandExperiment = async (experiment: EvalExperiment) => {
    if (experimentMembers[experiment.id]) {
      setExperimentMembers((prev) => {
        const next = { ...prev };
        delete next[experiment.id];
        return next;
      });
      return;
    }
    try {
      const resp = await api.getEvalExperiment(experiment.id);
      setExperimentMembers((prev) => ({ ...prev, [experiment.id]: resp.members ?? [] }));
    } catch (err) {
      setExperiments((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "读取成员失败",
      }));
    }
  };

  const openCompare = (experiment: EvalExperiment) => {
    setCompareFor(experiment.id);
    setCompareBaseline(null);
    setCompare({ loading: false, error: "", data: null });
  };

  useEffect(() => {
    if (!compareFor || !compareBaseline) return;
    setCompare((prev) => ({ ...prev, loading: true, error: "" }));
    api
      .compareEvalExperiments(compareFor, compareBaseline)
      .then((data) => setCompare({ loading: false, error: "", data }))
      .catch((err) =>
        setCompare({
          loading: false,
          error: err instanceof Error ? err.message : "对比失败",
          data: null,
        }),
      );
  }, [compareFor, compareBaseline]);

  const removeExperiment = async (experiment: EvalExperiment) => {
    if (!window.confirm(`删掉批跑「${experiment.name}」？\n成员单条运行与判定记录一起删。`)) {
      return;
    }
    try {
      await api.deleteEvalExperiment(experiment.id);
      setExperimentMembers({});
      setCompareFor((prev) => (prev === experiment.id ? null : prev));
      void loadExperiments();
    } catch (err) {
      setExperiments((prev) => ({
        ...prev,
        error: err instanceof Error ? err.message : "删除失败",
      }));
    }
  };

  return (
    <div className="adm-page evs-page">
      <header className="adm-page-head">
        <div>
          <h1 className="adm-page-title">Experiment</h1>
          <p className="adm-page-sub">一份配置 × 一个数据集全量跑一遍；批跑起名 = 版本名。</p>
        </div>
        <div className="adm-page-actions">
          <Link className="adm-btn adm-btn--sm adm-btn--ghost" to="/admin/evalset">
            去 Dataset 跑批测
          </Link>
        </div>
      </header>

      <section className="evs-detail">
        <div className="evs-runs__bar">
          <strong>批跑实验</strong>
          <span className="evc-spacer" />
          <button type="button" className="evc-linkbtn" onClick={() => void loadExperiments()}>
            刷新
          </button>
        </div>
        {experiments.error ? <p className="evc-error">{experiments.error}</p> : null}
        {experiments.loading ? <p className="evc-muted">读取中…</p> : null}
        {experiments.rows.length > 0 ? (
          <div className="adm-table-wrap">
            <table className="adm-table">
              <thead>
                <tr>
                  <th aria-label="展开" />
                  <th>版本名</th>
                  <th>数据集</th>
                  <th>时间</th>
                  <th>状态 / 进度</th>
                  <th>汇总</th>
                  <th aria-label="操作" />
                </tr>
              </thead>
              <tbody>
                {experiments.rows.map((experiment) => {
                  const open = experiment.id in experimentMembers;
                  const datasetName =
                    datasets.find((item) => item.id === experiment.dataset_id)?.name ?? "—";
                  return (
                    <Fragment key={experiment.id}>
                      <tr
                        className={`evs-runs__row${open ? " is-open" : ""}`}
                        onClick={() => void expandExperiment(experiment)}
                      >
                        <td className="evs-runs__caret">
                          <span className="evc-rcard__caret">{open ? "▾" : "▸"}</span>
                        </td>
                        <td>{experiment.name}</td>
                        <td>{datasetName}</td>
                        <td>{fmtTime(experiment.created_at)}</td>
                        <td>
                          {experiment.status === "running"
                            ? `运行中 · ${experiment.done_cases}/${experiment.case_count}${
                                experiment.progress.current_case
                                  ? ` · ${experiment.progress.current_case}`
                                  : ""
                              }`
                            : experiment.status === "failed"
                              ? `失败${experiment.progress.error ? `：${experiment.progress.error}` : ""}`
                              : `${experiment.done_cases}/${experiment.case_count} 完成`}
                        </td>
                        <td>{passRateText(experiment.summary)}</td>
                        <td>
                          <button
                            type="button"
                            className="evc-linkbtn"
                            onClick={(event) => {
                              event.stopPropagation();
                              openCompare(experiment);
                            }}
                          >
                            对比
                          </button>
                          <button
                            type="button"
                            className="evc-linkbtn evc-runrow__del"
                            onClick={(event) => {
                              event.stopPropagation();
                              void removeExperiment(experiment);
                            }}
                          >
                            删除
                          </button>
                        </td>
                      </tr>
                      {open ? (
                        <tr className="evs-runs__detail">
                          <td colSpan={7}>
                            {(experimentMembers[experiment.id] ?? []).map((member) => (
                              <div className="evs-mountrow" key={member.id}>
                                <span className="evc-mono">{member.case_id}</span>
                                <span className="evs-mountrow__name">{member.case_name}</span>
                                <span className="evc-muted">
                                  {member.status === "running"
                                    ? "运行中"
                                    : member.status === "failed"
                                      ? `失败${member.error ? `：${member.error}` : ""}`
                                      : "完成"}
                                </span>
                                <span>{member.summary ? passRateText(member.summary) : "—"}</span>
                                <span className="evc-muted">
                                  {member.done_rounds}/{member.repetitions} 轮
                                </span>
                              </div>
                            ))}
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        {!experiments.loading && experiments.rows.length === 0 && !experiments.error ? (
          <p className="evc-muted">还没有批跑。在数据集卡上点「跑批测」。</p>
        ) : null}

        {compareFor ? (
          <div className="evs-compare">
            <div className="evs-runs__bar">
              <strong>基线对比</strong>
              <select
                className="adm-input"
                value={compareBaseline ? String(compareBaseline) : ""}
                aria-label="选基线实验"
                onChange={(event) => setCompareBaseline(Number(event.target.value) || null)}
              >
                <option value="">选基线实验</option>
                {experiments.rows
                  .filter(
                    (item) =>
                      item.id !== compareFor &&
                      item.dataset_id ===
                        (experiments.rows.find((row) => row.id === compareFor)?.dataset_id ?? ""),
                  )
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
              </select>
              <span className="evc-spacer" />
              <button type="button" className="evc-linkbtn" onClick={() => setCompareFor(null)}>
                收起
              </button>
            </div>
            {compare.error ? <p className="evc-error">{compare.error}</p> : null}
            {compare.loading ? <p className="evc-muted">对比中…</p> : null}
            {compare.data ? (
              <>
                <div className="evs-mountrow">
                  {Object.entries(compare.data.summary).map(([key, count]) => (
                    <span key={key} className={`evl-verdict evl-verdict--${deltaTone(key)}`}>
                      {key} {count}
                    </span>
                  ))}
                </div>
                <div className="adm-table-wrap">
                  <table className="adm-table">
                    <thead>
                      <tr>
                        <th>用例</th>
                        <th>基线结论</th>
                        <th>新结论</th>
                        <th>变化</th>
                      </tr>
                    </thead>
                    <tbody>
                      {compare.data.rows.map((row) => (
                        <tr key={row.case_id}>
                          <td>
                            <span className="evc-mono">{row.case_id}</span>
                            <span className="evc-run__name"> {row.case_name}</span>
                          </td>
                          <td>{row.base_verdict}</td>
                          <td>{row.new_verdict}</td>
                          <td>
                            <span className={`evl-verdict evl-verdict--${deltaTone(row.delta)}`}>
                              {row.delta}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : null}
          </div>
        ) : null}
      </section>
    </div>
  );
}
