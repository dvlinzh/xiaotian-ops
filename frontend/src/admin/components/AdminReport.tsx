// 评测中心、评测集与数据与反馈共用的右侧报告窗；数据全部来自 evaldata.ts 的 EVAL_REPORTS。
import { useEffect } from "react";
import { Link } from "react-router-dom";
import { EVAL_REPORTS } from "../data/evaldata";
import type { EvalReportStatus } from "../data/evaldata";

const STATUS_LABEL: Record<EvalReportStatus, string> = {
  PASS: "通过",
  FAIL: "失败",
  REVIEW: "待人工",
  ERROR: "工程异常",
};

const STATUS_TONE: Record<EvalReportStatus, string> = {
  PASS: "ok",
  FAIL: "bad",
  REVIEW: "warn",
  ERROR: "muted",
};

type Props = {
  reportId: string | null;
  onClose: () => void;
};

function Keywords({ items }: { items: string[] }) {
  if (items.length === 0) return <span className="adm-report__none">无</span>;
  return (
    <>
      {items.map((item) => (
        <span className="adm-report__kw" key={item}>
          {item}
        </span>
      ))}
    </>
  );
}

export default function AdminReport({ reportId, onClose }: Props) {
  // 遮罩点击之外再支持 ESC，键盘用户不必去找关闭按钮
  useEffect(() => {
    if (!reportId) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [reportId, onClose]);

  if (!reportId) return null;

  const report = EVAL_REPORTS[reportId];
  if (!report) return null;

  return (
    <div className="adm-report">
      <button className="adm-report__backdrop" type="button" aria-label="关闭报告" onClick={onClose} />
      <aside
        className="adm-report__panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="admin-report-title"
      >
        <header className="adm-report__head">
          <div>
            <div className="adm-report__crumb">{report.group}</div>
            <h3 className="adm-report__title" id="admin-report-title">
              {report.name}
            </h3>
          </div>
          <button className="adm-report__close" type="button" aria-label="关闭报告" onClick={onClose}>
            ×
          </button>
        </header>

        <div className="adm-report__body">
          <div className="adm-report__verdict">
            <span className={`adm-state adm-state--${STATUS_TONE[report.status]}`}>
              <i className="adm-state__dot" />
              {STATUS_LABEL[report.status]}
            </span>
            <span className="adm-report__reason">{report.reason}</span>
          </div>

          <section className="adm-report__sec">
            <h4>用例</h4>
            <p className="adm-report__q">{report.question}</p>
          </section>

          <section className="adm-report__sec">
            <h4>实际回复</h4>
            <p className="adm-report__a">{report.reply}</p>
          </section>

          <section className="adm-report__sec">
            <h4>判定证据</h4>
            <dl className="adm-report__kv">
              <dt>命中关键词</dt>
              <dd>
                <Keywords items={report.hits} />
              </dd>
              <dt>缺失关键词</dt>
              <dd>
                <Keywords items={report.misses} />
              </dd>
              <dt>命中禁词</dt>
              <dd>
                <Keywords items={report.forbidden} />
              </dd>
              <dt>价格核验</dt>
              <dd>{report.price}</dd>
              <dt>风险判断</dt>
              <dd>{report.risk}</dd>
              <dt>能力路径</dt>
              <dd className="adm-report__mono">{report.caps}</dd>
              <dt>耗时</dt>
              <dd>{report.ms}</dd>
            </dl>
          </section>

          <section className="adm-report__sec">
            <h4>这次运行</h4>
            <div className="adm-report__run">
              <span className="adm-report__mono">{report.runId}</span>
              <span className="adm-report__dim">{report.batch}</span>
            </div>
          </section>
        </div>

        <footer className="adm-report__foot">
          <span className="adm-report__note">{report.judge}</span>
          <Link className="adm-btn adm-btn--sm adm-btn--ghost" to="/admin/eval" onClick={onClose}>
            回到评测中心
          </Link>
        </footer>
      </aside>
    </div>
  );
}
