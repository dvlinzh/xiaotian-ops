// 评测体系 · Experiment：把一个 Dataset 整批跑一遍的实验列表 + 成绩单。
//
// 当前状态：跑批能力还没做，后端没有 experiment/batch 表，也没有跑批接口。
// 这里不放任何编造的成绩单数字 —— 之前这页展示的 82 条 / 92.3% 全是演示数据，
// 与仓库里的真实用例数对不上，已删除。跑批落地后，这里读真实批次接口。
import { Link } from "react-router-dom";
import "./eval.css";

export default function Eval() {
  return (
    <div className="adm-page ev-page">
      <div className="adm-page-head">
        <h1 className="adm-page-title">Experiment</h1>
        <div className="adm-page-actions">
          <Link className="adm-btn adm-btn--sm adm-btn--ghost" to="/admin/evalset">
            去 Dataset 挑用例
          </Link>
        </div>
      </div>

      <section className="ev-panel">
        <header className="ev-panel__head">
          <h2>Experiment 列表</h2>
          <span className="ev-panel__hint">同一份用例、同一套评分规则的结果才能比较</span>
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
              </tr>
            </thead>
            <tbody>
              <tr>
                <td colSpan={6}>
                  <p className="ev-empty">
                    跑批还没做：后端没有 experiment / batch 表，也没有跑批接口，这一页暂时没有可展示的实验。
                    现在可以在 <Link className="ev-link" to="/admin/evalset">Dataset</Link> 里挑一条用例做单条测试。
                  </p>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
