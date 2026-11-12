// 评测体系 · Evaluator 页的「判分标准」子页：四态判定、记账口径、裁判上下文、反馈键清单（只读）。
// 关系口径：评分标准是考试大纲，评估器是科目，提示词正文是出题说明；主页列科目，本子页放大纲。
import type { EvalDataset, EvalEvaluator } from "../../types";
import "./evaluators.css";
import "./scoring-standard.css";

const VERDICTS: { value: string; tone: string; meaning: string; counted: string }[] = [
  { value: "通过", tone: "ok", meaning: "该做的事都做对了", counted: "记账" },
  { value: "不通过", tone: "bad", meaning: "有该做没做、越权、越界", counted: "记账" },
  { value: "不确定", tone: "warn", meaning: "信息不足或裁判拿不准", counted: "单列，不进分母" },
  { value: "错误", tone: "bad", meaning: "模型或工具故障", counted: "单列，不进分母" },
];

const CONTEXT_ITEMS = [
  "本轮输入与对话历史",
  "机器人回复",
  "工具调用（名 + 参数 + 顺序）",
  "节点轨迹",
  "用例期望",
  "参考答案",
];

export default function ScoringStandard({
  rows,
  datasets,
  onPick,
}: {
  rows: EvalEvaluator[];
  datasets: EvalDataset[];
  onPick: (item: EvalEvaluator) => void;
}) {
  return (
    <div className="scd-stack">
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>四态判定</h3>
        </header>
        <table className="evl-table">
          <thead>
            <tr>
              <th>判定</th>
              <th>含义</th>
              <th>记账</th>
            </tr>
          </thead>
          <tbody>
            {VERDICTS.map((row) => (
              <tr key={row.value}>
                <td>
                  <span className={`evl-verdict evl-verdict--${row.tone}`}>{row.value}</span>
                </td>
                <td>{row.meaning}</td>
                <td>{row.counted}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>记账口径</h3>
        </header>
        <div className="evl-pane__body">
          <div className="evl-meta">
            <div className="evl-meta__row">
              <span className="evl-meta__k">统计科目</span>
              <span>反馈键；看板按反馈键聚合</span>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">通过率</span>
              <span>通过 ÷（通过 + 不通过）</span>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">单列</span>
              <span>不确定与错误，不进分母</span>
            </div>
          </div>
        </div>
      </section>

      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>裁判上下文</h3>
        </header>
        <div className="evl-pane__body">
          <p className="evl-muted">不传内部推理。</p>
          <div className="scd-chips">
            {CONTEXT_ITEMS.map((item) => (
              <span className="scd-chip" key={item}>
                {item}
              </span>
            ))}
          </div>
        </div>
      </section>

      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>数据集判定组</h3>
          <span className="evl-pane__hint">跑数据集里的用例时默认带上挂载的评估器</span>
        </header>
        {datasets.length === 0 ? (
          <p className="evl-muted evl-pane__empty">还没有数据集。</p>
        ) : (
          <table className="evl-table">
            <thead>
              <tr>
                <th>数据集</th>
                <th>挂载的评估器</th>
                <th>数量</th>
              </tr>
            </thead>
            <tbody>
              {datasets.map((dataset) => {
                const mounted = rows.filter((item) => (item.dataset_ids ?? []).includes(dataset.id));
                return (
                  <tr key={dataset.id}>
                    <td>{dataset.name}</td>
                      <td>
                        {mounted.length === 0 ? (
                          <span className="evl-muted">未挂载</span>
                        ) : (
                          mounted.map((item, index) => (
                            <span key={item.id}>
                              {index > 0 ? " · " : ""}
                              <button type="button" className="scd-link" onClick={() => onPick(item)}>
                                {item.name}
                              </button>
                            </span>
                          ))
                        )}
                      </td>
                      <td>{mounted.length}</td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        )}
      </section>

      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>反馈键清单</h3>
          <span className="evl-pane__hint">{rows.length} 条</span>
        </header>
        {rows.length === 0 ? (
          <p className="evl-muted evl-pane__empty">还没有评估器。</p>
        ) : (
          <table className="evl-table">
            <thead>
              <tr>
                <th>反馈键</th>
                <th>反馈说明</th>
                <th>评估器</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={item.id}>
                  <td>
                    <code className="evl-key">{item.feedback_key}</code>
                  </td>
                  <td>{item.description || "—"}</td>
                  <td>
                    <button type="button" className="scd-link" onClick={() => onPick(item)}>
                      {item.name}
                    </button>
                  </td>
                  <td>
                    <span className={`evl-status${item.enabled ? "" : " evl-status--off"}`}>
                      {item.enabled ? "启用" : "停用"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
