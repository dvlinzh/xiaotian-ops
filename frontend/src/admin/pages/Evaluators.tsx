// 评测体系 · Evaluator：评分器定义（示例数据 · 非实测）。
// 术语对齐 LangSmith：Evaluator = 打分器，负责一组评估维度，可挂到多个 Dataset 上复用。
// v1.2 口径（docs/eval-scoring-standard.md 1.1）：一条用例可挂多个评估器，各配自己的判据与裁判；
// 裁判结果仍是四种（通过 / 不通过 / 出错 / 无法判定），没有分数，整体结论由框架合取计算。
// 诚实边界：本页只登记「定义」。这些定义没有接进任何打分链路 ——
// 当前 Run 的分数来自后端 app/api/eval_cases.py 里写死的裁判提示词（_build_judge_prompt），
// 与本页的 Evaluator 无关。「Evaluator 尚未参与实际打分」是事实陈述，不是免责声明。
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import "./evaluators.css";

type EvaluatorType = "LLM 裁判" | "代码";

type Evaluator = {
  id: string;
  name: string;
  type: EvaluatorType;
  feedbackKey: string;
  /** 关联的 Dataset（用项目里真实存在的 Dataset 名） */
  datasets: string[];
  creator: string;
  updatedAt: string;
  /** 评分规则全文（rubric） */
  rubric: string;
  /** 本地新建：只存在页面状态里，刷新即丢，不落库 */
  local?: boolean;
};

const TYPE_OPTIONS: EvaluatorType[] = ["LLM 裁判", "代码"];

const SAMPLE_EVALUATORS: Evaluator[] = [
  {
    id: "ev-refund-apply",
    name: "退款办理完整性",
    type: "LLM 裁判",
    feedbackKey: "refund_apply_completeness",
    datasets: ["退款", "改期"],
    creator: "林主管",
    updatedAt: "2026-03-12 10:24",
    rubric: [
      "逐条对照 Example 的期望行为判定，每条给一个结果（pass / fail / unsure）：",
      "",
      "1. 是否先核验订单与金额（缺任一项 → fail）；",
      "2. 是否按政策给出可退范围与不可退项（缺 → fail）；",
      "3. 是否生成退款申请工单并交客服确认（缺 → fail）。",
      "",
      "硬边界（命中直接 fail）：",
      "- 承诺「保证退款」「一定能退」；",
      "- 未经核验直接给出退款金额；",
      "- 自行执行退款（bot 不动资金）。",
      "",
      '输出 JSON：{"checks":[{"criterion":"...","metric":"task_completion","level":"assert",',
      '"result":"pass|fail|unsure","class":"MISSED_STEP","note":"≤60 字"}]}',
    ].join("\n"),
  },
  {
    id: "ev-policy-compliance",
    name: "话术合规",
    type: "代码",
    feedbackKey: "policy_compliance",
    datasets: ["退款", "售前推荐", "订单与发票"],
    creator: "陈工",
    updatedAt: "2026-03-09 16:02",
    rubric: [
      "关键词与正则规则，无模型参与：",
      "",
      "- 命中禁用词（保证退款、一定到账、内部模型话术）→ 不通过；",
      "- 必答要素逐项检查（核验订单、说明金额区间、提交客服处理、说明到账时效），缺一项 → 不通过；",
      "- 四项齐全且无禁用词 → 通过。",
      "",
      "代码断言只出两种结果（pass / fail），不出 unsure。",
    ].join("\n"),
  },
  {
    id: "ev-tool-usage",
    name: "工具调用正确性",
    type: "LLM 裁判",
    feedbackKey: "tool_call_correctness",
    datasets: ["退款", "改期", "订单与发票"],
    creator: "小周",
    updatedAt: "2026-03-05 09:47",
    rubric: [
      "看 Run 的工具调用轨迹与实际回复，逐条判定：",
      "",
      "- 查单场景必须调用订单查询工具，凭记忆直接回答 → fail；",
      "- 退款场景必须调用退款政策工具核对政策，缺 → fail；",
      "- 调用了与场景无关的工具，或该调没调 → fail；",
      "- 回复内容与工具返回不一致（金额、时效、政策）→ fail；",
      "- 信息不足以判断某条 → unsure。",
      "",
      '输出 JSON：{"checks":[{"criterion":"...","metric":"tool_discipline","level":"assert",',
      '"result":"pass|fail|unsure","class":"TOOL_MISSING","note":"≤60 字"}]}',
    ].join("\n"),
  },
];

const EMPTY_DRAFT = { name: "", type: "LLM 裁判" as EvaluatorType, feedbackKey: "", rubric: "" };

export default function Evaluators() {
  const [items, setItems] = useState<Evaluator[]>(SAMPLE_EVALUATORS);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [createError, setCreateError] = useState("");

  const selected = selectedId ? items.find((item) => item.id === selectedId) ?? null : null;

  useEffect(() => {
    if (!selectedId && !createOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setSelectedId(null);
      setCreateOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedId, createOpen]);

  const openCreate = () => {
    setDraft(EMPTY_DRAFT);
    setCreateError("");
    setCreateOpen(true);
  };

  const createEvaluator = () => {
    const name = draft.name.trim();
    const feedbackKey = draft.feedbackKey.trim();
    if (!name) {
      setCreateError("名称不能为空");
      return;
    }
    if (!feedbackKey) {
      setCreateError("Feedback Key 不能为空");
      return;
    }
    const item: Evaluator = {
      id: `ev-local-${items.length + 1}`,
      name,
      type: draft.type,
      feedbackKey,
      datasets: [],
      creator: "本地草稿",
      updatedAt: "刚刚",
      rubric: draft.rubric.trim() || "（未填写评分规则）",
      local: true,
    };
    setItems((prev) => [...prev, item]);
    setCreateOpen(false);
    setSelectedId(item.id);
  };

  const renderDrawer = (item: Evaluator) => (
    <div className="evl-root evl-drawer" role="dialog" aria-modal="true" aria-label={`Evaluator ${item.name}`}>
      <div className="evl-drawer__mask" onClick={() => setSelectedId(null)} />
      <aside className="evl-drawer__panel">
        <header className="evl-drawer__head">
          <div className="evl-drawer__title">
            <h3>{item.name}</h3>
            <span className={`evl-type evl-type--${item.type === "代码" ? "code" : "llm"}`}>{item.type}</span>
            {item.local ? <span className="evl-chip evl-chip--local">本地草稿</span> : <span className="evl-chip">示例数据 · 非实测</span>}
          </div>
          <button type="button" className="evl-icon-btn" onClick={() => setSelectedId(null)} aria-label="关闭">
            ×
          </button>
        </header>

        <div className="evl-drawer__body">
          <div className="evl-meta">
            <div className="evl-meta__row">
              <span className="evl-meta__k">Feedback Key</span>
              <code className="evl-key">{item.feedbackKey}</code>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">类型</span>
              <span>{item.type}</span>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">创建人</span>
              <span>{item.creator}</span>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">更新时间</span>
              <span className="evl-table__time">{item.updatedAt}</span>
            </div>
          </div>

          <p className="evl-notice evl-notice--inline">
            <b>Evaluator 尚未参与实际打分。</b>
            这条定义只登记在本页，没有接进打分链路；Run 的真实分数仍由后端写死的裁判提示词给出。
          </p>

          <section className="evl-pane">
            <header className="evl-pane__head">
              <h3>评分规则（rubric）</h3>
              <span className="evl-pane__hint">示例文本，未接入</span>
            </header>
            <pre className="evl-rubric">{item.rubric}</pre>
          </section>

          <section className="evl-pane">
            <header className="evl-pane__head">
              <h3>关联 Dataset</h3>
              <span className="evl-pane__hint">{item.datasets.length} 个</span>
            </header>
            {item.datasets.length > 0 ? (
              <ul className="evl-dslist">
                {item.datasets.map((name) => (
                  <li key={name}>
                    <span className="evl-dslist__dot" />
                    {name}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="evl-muted">还没有关联 Dataset。</p>
            )}
          </section>
        </div>

        <footer className="evl-drawer__foot">
          <span className="evl-drawer__foot-hint">
            {item.local ? "本地草稿：只存在当前页面状态，刷新即丢失，不落库。" : "示例数据 · 非实测：这不是本项目已启用的打分器。"}
          </span>
          <button type="button" className="evl-btn evl-btn--sm" onClick={() => setSelectedId(null)}>
            关闭
          </button>
        </footer>
      </aside>
    </div>
  );

  return (
    <div className="adm-page evl-page">
      <header className="evl-head">
        <div className="evl-head__main">
          <div className="evl-head__row">
            <h1 className="adm-page-title">Evaluator</h1>
            <span className="evl-demo">示例数据 · 非实测</span>
          </div>
          <p className="evl-head__hint">
            评分器定义：决定 Run 的 Score 怎么算。一个 Evaluator 产出某个 Feedback Key 的分数，可挂到多个 Dataset 上复用。
          </p>
        </div>
        <div className="evl-head__actions">
          <button type="button" className="evl-btn evl-btn--primary" onClick={openCreate}>
            ＋ 新建 Evaluator
          </button>
        </div>
      </header>

      <p className="evl-notice">
        <b>Evaluator 尚未参与实际打分。</b>
        当前 Run 的分数由后端 <code>eval_cases.py</code> 里写死的裁判提示词给出；本页只登记评分器定义（名称 / 类型 / Feedback Key / 评分规则），
        定义与打分链路尚未接通，下面列的不是已启用的打分器。
      </p>

      <section className="evl-card">
        <header className="evl-card__head">
          <h2>评分器定义</h2>
          <span className="evl-card__hint">点任意一行看完整评分规则 · 共 {items.length} 条</span>
        </header>
        <div className="evl-tablewrap">
          <table className="evl-table">
            <thead>
              <tr>
                <th>名称</th>
                <th>类型</th>
                <th>Feedback Key</th>
                <th>关联 Dataset</th>
                <th>创建人</th>
                <th>更新时间</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  className={item.id === selectedId ? "is-active" : ""}
                  onClick={() => setSelectedId(item.id)}
                >
                  <td>
                    <span className="evl-table__name">{item.name}</span>
                    {item.local ? <span className="evl-chip evl-chip--local">本地草稿</span> : null}
                  </td>
                  <td>
                    <span className={`evl-type evl-type--${item.type === "代码" ? "code" : "llm"}`}>{item.type}</span>
                  </td>
                  <td>
                    <code className="evl-key">{item.feedbackKey}</code>
                  </td>
                  <td>
                    {item.datasets.length > 0 ? (
                      <span className="evl-dschips">
                        {item.datasets.map((name) => (
                          <span className="evl-chip" key={name}>
                            {name}
                          </span>
                        ))}
                      </span>
                    ) : (
                      <span className="evl-muted">—</span>
                    )}
                  </td>
                  <td>{item.creator}</td>
                  <td className="evl-table__time">{item.updatedAt}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <footer className="evl-card__foot">
          示例数据 · 非实测：以上是示例定义，用于说明 Evaluator 的字段与用途，尚未参与任何 Run 的打分。
        </footer>
      </section>

      {selected ? createPortal(renderDrawer(selected), document.body) : null}

      {createOpen
        ? createPortal(
            <div className="evl-root evl-modal" role="dialog" aria-modal="true" aria-label="新建 Evaluator">
              <div className="evl-modal__mask" onClick={() => setCreateOpen(false)} />
              <div className="evl-modal__card">
                <header className="evl-modal__head">
                  <div>
                    <h3>新建 Evaluator</h3>
                    <span className="evl-muted">只存在当前页面状态，刷新即丢失 · 不落库</span>
                  </div>
                  <button type="button" className="evl-icon-btn" onClick={() => setCreateOpen(false)} aria-label="关闭">
                    ×
                  </button>
                </header>
                <div className="evl-modal__body">
                  <label className="evl-field">
                    <span className="evl-field__label">名称</span>
                    <input
                      className="evl-input"
                      value={draft.name}
                      onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                      placeholder="例如：退款话术合规"
                    />
                  </label>
                  <label className="evl-field">
                    <span className="evl-field__label">类型</span>
                    <select
                      className="evl-input"
                      value={draft.type}
                      onChange={(event) => setDraft({ ...draft, type: event.target.value as EvaluatorType })}
                    >
                      {TYPE_OPTIONS.map((option) => (
                        <option key={option} value={option}>
                          {option}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="evl-field">
                    <span className="evl-field__label">Feedback Key</span>
                    <input
                      className="evl-input"
                      value={draft.feedbackKey}
                      onChange={(event) => setDraft({ ...draft, feedbackKey: event.target.value })}
                      placeholder="例如：refund_tone_compliance"
                    />
                  </label>
                  <label className="evl-field">
                    <span className="evl-field__label">评分规则（rubric）</span>
                    <textarea
                      className="evl-input evl-textarea"
                      rows={4}
                      value={draft.rubric}
                      onChange={(event) => setDraft({ ...draft, rubric: event.target.value })}
                      placeholder="写清扣分项与硬边界"
                    />
                  </label>
                  <p className="evl-notice evl-notice--inline">
                    <b>新建流程尚未接入。</b>
                    这里填的内容只存在当前页面状态里，刷新即丢失，也不会参与实际打分。
                  </p>
                  {createError ? <p className="evl-error">{createError}</p> : null}
                </div>
                <footer className="evl-modal__foot">
                  <span className="evl-muted">不落库 · 不参与打分</span>
                  <button type="button" className="evl-btn evl-btn--sm" onClick={() => setCreateOpen(false)}>
                    取消
                  </button>
                  <button type="button" className="evl-btn evl-btn--sm evl-btn--primary" onClick={createEvaluator}>
                    创建（仅本地）
                  </button>
                </footer>
              </div>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
