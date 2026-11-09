// 评测体系 · Experiment：把一个 Dataset 整批跑一遍的实验列表 + 成绩单（示例数据 · 非实测）。
import { useState } from "react";
import { Link } from "react-router-dom";
import type { ReactNode } from "react";
import AdminReport from "../components/AdminReport";
import { EVAL_BATCHES, EVAL_SCORES, EVAL_RESULTS, EVAL_SET_SUMMARY } from "../data/evaldata";
import "./eval.css";

export default function Eval() {
  const [selectedId, setSelectedId] = useState("baseline-v1");
  const [reportId, setReportId] = useState<string | null>(null);

  const selected = EVAL_BATCHES.find((batch) => batch.id === selectedId) ?? EVAL_BATCHES[1];
  const hasSheet = selected.id === "baseline-v1";
  const problems = EVAL_RESULTS.filter((result) => result.tone !== "ok");
  const running = EVAL_BATCHES.find((batch) => batch.status === "运行中");

  return (
    <div className="adm-page ev-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">Experiment</h1>
        <span className="ev-demo">示例数据 · 非实测</span>
        <div className="adm-page-actions">
          <button className="adm-btn adm-btn--sm adm-btn--ghost" type="button">导出成绩单</button>
          <button className="adm-btn adm-btn--sm adm-btn--primary" type="button" disabled={Boolean(running)} title={running ? `${running.label} 运行中` : "建立跑批任务"}>
            {running ? `${running.label} 运行中` : "新跑一轮"}
          </button>
        </div>
      </div>

      <div className="ev-metrics" aria-label="最近一批实验成绩">
        <div className="ev-metric"><span>Experiment</span><b>{EVAL_BATCHES.length}</b><em>近 5 次</em></div>
        <div className="ev-metric"><span>通过率</span><b>{EVAL_SCORES.passRate}</b><em>计分 {EVAL_SCORES.scored} / {EVAL_SET_SUMMARY.total} 条</em></div>
        <div className="ev-metric"><span>失败</span><b className="is-bad">{EVAL_SCORES.fail}</b><em>3 条在话术</em></div>
        <div className="ev-metric"><span>待人工 / 工程异常</span><b>{EVAL_SCORES.manual} / {EVAL_SCORES.error}</b><em>不计入通过率</em></div>
        <div className="ev-metric"><span>平均耗时</span><b>{EVAL_SCORES.avgSeconds}</b><em>最慢 {EVAL_SCORES.slowest}</em></div>
      </div>

      <section className="ev-panel" aria-label="跑批实验">
        <header className="ev-panel__head">
          <h2>Experiment 列表</h2>
          <span className="ev-panel__hint">同一份用例、同一套评分规则的结果才能比较</span>
          <Link className="ev-link" to="/admin/evalset">在 Dataset 里挑 Example</Link>
        </header>
        <div className="ev-tablewrap">
          <table className="ev-table">
            <thead>
              <tr>
                <th>Experiment</th>
                <th>状态</th>
                <th>Agent 版本</th>
                <th>用例</th>
                <th>通过率 / 进度</th>
                <th>时间</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {EVAL_BATCHES.map((batch) => (
                <tr
                  key={batch.id}
                  className={batch.id === selectedId ? "is-active" : ""}
                  onClick={() => setSelectedId(batch.id)}
                >
                  <td className="ev-table__name">{batch.label}</td>
                  <td>
                    <span className={`adm-state adm-state--${batch.tone}`}>
                      <i className="adm-state__dot" />
                      {batch.status}
                    </span>
                  </td>
                  <td>{batch.meta.split("·")[1]?.trim() ?? "—"}</td>
                  <td>{batch.meta.split("·")[2]?.trim() ?? "—"}</td>
                  <td>
                    <b>{batch.headline}</b>
                    <span className="ev-table__sub">{batch.headlineSub}</span>
                  </td>
                  <td className="ev-table__time">{batch.meta.split("·")[0]?.trim()}</td>
                  <td>
                    <button type="button" className="ev-link" onClick={(event) => { event.stopPropagation(); setSelectedId(batch.id); }}>
                      查看
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="ev-panel" aria-label="实验成绩单">
        <header className="ev-panel__head">
          <h2>成绩单 · {selected.label}</h2>
          <span className="ev-panel__hint">
            {hasSheet ? EVAL_SCORES.sheetMeta : `${selected.meta} · 规则评分`}
          </span>
          {hasSheet ? (
            <span className="ev-badges">
              <span className="adm-state adm-state--ok"><i className="adm-state__dot" />通过 {EVAL_SCORES.pass}</span>
              <span className="adm-state adm-state--bad"><i className="adm-state__dot" />失败 {EVAL_SCORES.fail}</span>
              <span className="adm-state adm-state--warn"><i className="adm-state__dot" />待人工 {EVAL_SCORES.manual}</span>
              <span className="adm-state adm-state--muted"><i className="adm-state__dot" />工程异常 {EVAL_SCORES.error}</span>
            </span>
          ) : null}
        </header>

        {hasSheet ? (
          <>
            <div className="ev-tablewrap">
              <table className="ev-table">
                <thead>
                  <tr>
                    <th>用例</th>
                    <th>状态</th>
                    <th>原因</th>
                    <th className="is-num">耗时</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {problems.map((result) => (
                    <tr key={result.id}>
                      <td>
                        <b className="ev-case-id">{result.id}</b>
                        <span className="ev-case-name">{result.name}</span>
                      </td>
                      <td>
                        <span className={`adm-state adm-state--${result.tone}`}>
                          <i className="adm-state__dot" />
                          {result.status}
                        </span>
                      </td>
                      <td className="ev-reason">{result.reason}</td>
                      <td className="is-num">{result.seconds}</td>
                      <td>
                        <button className="ev-link" type="button" onClick={() => setReportId(result.reportId)}>
                          报告
                        </button>
                      </td>
                    </tr>
                  ))}
                  <tr className="ev-pass-row">
                    <td colSpan={5}>其余 {EVAL_SCORES.pass} 条通过，详见导出成绩单。</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div className="ev-diff">
              <span className="ev-diff__k">对比 baseline-v0 · 同 82 条用例、同一评分器，可比</span>
              <span>通过率 <b>89.9% → 92.3%</b></span>
              <span>已修复 <b>3</b></span>
              <span>新增失败 <b>0</b></span>
              <span>状态不变但回复变了 <b>2</b></span>
              <Link className="ev-link" to="/admin/release">查看对比详情</Link>
            </div>
          </>
        ) : (
          <p className="ev-empty">该批次暂无逐条结果。演示数据只提供 baseline-v1 的逐条成绩，选中它可查看。</p>
        )}
      </section>

      <AdminReport reportId={reportId} onClose={() => setReportId(null)} />
    </div>
  );
}
