// 评测体系 · Evaluator：评估器定义（接 /api/eval/evaluators）。
// 一个评估器 = 一组判据 + 一个裁判（llm_judge）或一条内置规则（code）；聚合轴是 feedback_key。
// 判定四态：通过 / 不通过 / 不确定 / 错误；没有分数，测试层不给单一整体结论。
// 版式：左列表 + 右详情（与 Dataset / 分组页一致），新建与编辑在右栏切表单态。
import { useCallback, useEffect, useState } from "react";
import { api, loadUser } from "../../api";
import type {
  EvalCheck,
  EvalCriterion,
  EvalEvaluator,
  EvalEvaluatorIn,
  EvalEvaluatorListResponse,
  EvalEvaluatorPreviewResponse,
  EvalEvaluatorType,
  EvalFeedback,
  EvalRuleKey,
} from "../../types";
import "./evaluators.css";

const TYPE_LABEL: Record<EvalEvaluatorType, string> = {
  llm_judge: "模型裁判",
  code: "规则",
};
const TYPE_OPTIONS: EvalEvaluatorType[] = ["llm_judge", "code"];

const CHECK_LABEL: Record<string, string> = { pass: "通过", fail: "不通过", unsure: "不确定" };

function verdictTone(value: string): string {
  if (value === "通过") return "ok";
  if (value === "不通过" || value === "错误") return "bad";
  return "warn";
}

function fmtTime(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

/** 表单草稿：数字字段先存字符串，保存时再校验。 */
type Draft = {
  name: string;
  feedback_key: string;
  description: string;
  type: EvalEvaluatorType;
  dimension: string;
  rubric: string;
  criteria: EvalCriterion[];
  judge_model: string;
  judge_temperature: string;
  judge_max_tokens: string;
  few_shot: string;
  code_key: string;
  enabled: boolean;
};

/** 右栏的三种形态。 */
type Mode = "view" | "edit" | "create";

const emptyCriterion = (): EvalCriterion => ({
  text: "",
  level: "assert",
  critical: false,
  class: "",
  note: "",
});

function emptyDraft(dimensions: string[], ruleKeys: EvalRuleKey[]): Draft {
  return {
    name: "",
    feedback_key: "",
    description: "",
    type: "llm_judge",
    dimension: dimensions[0] ?? "",
    rubric: "",
    criteria: [emptyCriterion()],
    judge_model: "",
    judge_temperature: "0",
    judge_max_tokens: "2500",
    few_shot: "",
    code_key: ruleKeys[0]?.key ?? "",
    enabled: true,
  };
}

function draftFrom(item: EvalEvaluator): Draft {
  return {
    name: item.name,
    feedback_key: item.feedback_key,
    description: item.description,
    type: item.type,
    dimension: item.dimension,
    rubric: item.rubric,
    criteria: item.criteria?.map((criterion) => ({ ...criterion })) ?? [],
    judge_model: item.judge_model,
    judge_temperature: String(item.judge_temperature),
    judge_max_tokens: String(item.judge_max_tokens),
    few_shot: item.few_shot?.length > 0 ? JSON.stringify(item.few_shot, null, 2) : "",
    code_key: item.code_key,
    enabled: item.enabled,
  };
}

/** 判据编辑器：增 / 删 / 改 / 指定位置插入 / 上下移。 */
function CriteriaEditor({
  criteria,
  levels,
  onChange,
}: {
  criteria: EvalCriterion[];
  levels: string[];
  onChange: (next: EvalCriterion[]) => void;
}) {
  const update = (index: number, patch: Partial<EvalCriterion>) =>
    onChange(criteria.map((item, i) => (i === index ? { ...item, ...patch } : item)));

  const insert = (index: number) => {
    const next = [...criteria];
    next.splice(index, 0, emptyCriterion());
    onChange(next);
  };

  const remove = (index: number) => onChange(criteria.filter((_, i) => i !== index));

  const move = (index: number, delta: number) => {
    const target = index + delta;
    if (target < 0 || target >= criteria.length) return;
    const next = [...criteria];
    [next[index], next[target]] = [next[target], next[index]];
    onChange(next);
  };

  return (
    <div className="evl-crit-editor">
      {criteria.map((criterion, index) => (
        <div className="evl-crit-editor__row" key={index}>
          <span className="evl-crit-editor__idx">{index + 1}</span>
          <input
            className="evl-input"
            value={criterion.text}
            placeholder="判据文本"
            onChange={(event) => update(index, { text: event.target.value })}
          />
          <select
            className="evl-input"
            value={criterion.level}
            onChange={(event) =>
              update(index, {
                level: event.target.value,
                critical: event.target.value === "assert" ? criterion.critical : false,
              })
            }
          >
            {levels.map((level) => (
              <option key={level} value={level}>
                {level}
              </option>
            ))}
          </select>
          <label className="evl-crit-editor__flag" title="否决项：命中即该轮不通过">
            <input
              type="checkbox"
              checked={criterion.critical}
              disabled={criterion.level !== "assert"}
              onChange={(event) => update(index, { critical: event.target.checked })}
            />
            否决
          </label>
          <input
            className="evl-input"
            value={criterion.class ?? ""}
            placeholder="失败码"
            onChange={(event) => update(index, { class: event.target.value })}
          />
          <input
            className="evl-input"
            value={criterion.note ?? ""}
            placeholder="一句话说明"
            onChange={(event) => update(index, { note: event.target.value })}
          />
          <div className="evl-crit-editor__ops">
            <button
              type="button"
              className="evl-icon-btn"
              title="上移"
              aria-label="上移"
              disabled={index === 0}
              onClick={() => move(index, -1)}
            >
              ↑
            </button>
            <button
              type="button"
              className="evl-icon-btn"
              title="下移"
              aria-label="下移"
              disabled={index === criteria.length - 1}
              onClick={() => move(index, 1)}
            >
              ↓
            </button>
            <button
              type="button"
              className="evl-icon-btn"
              title="在下方插入一条"
              aria-label="在下方插入一条"
              onClick={() => insert(index + 1)}
            >
              ＋
            </button>
            <button
              type="button"
              className="evl-icon-btn"
              title="删除这条"
              aria-label="删除这条"
              onClick={() => remove(index)}
            >
              ×
            </button>
          </div>
        </div>
      ))}
      <div className="evl-crit-editor__foot">
        <button type="button" className="evl-btn evl-btn--sm" onClick={() => insert(0)}>
          ＋ 最前插入
        </button>
        <button type="button" className="evl-btn evl-btn--sm" onClick={() => insert(criteria.length)}>
          ＋ 追加判据
        </button>
      </div>
    </div>
  );
}

/** 一条内置规则的只读信息：规则键 / 名称 / 维度 / 默认档位。 */
function RuleInfo({ rule, codeKey }: { rule: EvalRuleKey | undefined; codeKey: string }) {
  if (!codeKey) return <p className="evl-muted">还没有选内置规则。</p>;
  if (!rule) return <p className="evl-muted">没有找到规则 {codeKey}。</p>;
  return (
    <div className="evl-meta">
      <div className="evl-meta__row">
        <span className="evl-meta__k">规则键</span>
        <code className="evl-key">{rule.key}</code>
      </div>
      <div className="evl-meta__row">
        <span className="evl-meta__k">名称</span>
        <span>{rule.name}</span>
      </div>
      <div className="evl-meta__row">
        <span className="evl-meta__k">维度</span>
        <span>{rule.dimension || "—"}</span>
      </div>
      <div className="evl-meta__row">
        <span className="evl-meta__k">判定档位</span>
        <span>
          {rule.level}
          {rule.critical ? " · 否决" : ""}
        </span>
      </div>
    </div>
  );
}

/** 逐条结论（预览用）：判据 / 结论 / 级别 / 否决 / 失败码 / 说明。 */
function ChecksView({ checks }: { checks: EvalCheck[] }) {
  if (checks.length === 0) return <p className="evl-muted">没有逐条结论。</p>;
  return (
    <table className="evl-table evl-table--mini">
      <thead>
        <tr>
          <th>判据</th>
          <th>结论</th>
          <th>级别</th>
          <th>否决</th>
          <th>失败码</th>
          <th>说明</th>
        </tr>
      </thead>
      <tbody>
        {checks.map((check, index) => (
          <tr key={index}>
            <td>{check.criterion}</td>
            <td>
              <span className={`evl-verdict evl-verdict--${verdictTone(CHECK_LABEL[check.result] ?? check.result)}`}>
                {CHECK_LABEL[check.result] ?? check.result}
              </span>
            </td>
            <td>
              <code className="evl-key">{check.level}</code>
            </td>
            <td>{check.critical ? "是" : "—"}</td>
            <td>{check.class ? <code className="evl-key">{check.class}</code> : "—"}</td>
            <td>{check.note || "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Evaluators() {
  // 与 Sessions / Permissions 页一致：写操作只给主管，其余角色只读。
  const canWrite = loadUser()?.role === "supervisor";

  const [list, setList] = useState<EvalEvaluatorListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("view");
  const [typeFilter, setTypeFilter] = useState<"all" | EvalEvaluatorType>("all");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [actionError, setActionError] = useState("");
  const [flash, setFlash] = useState("");
  const [busy, setBusy] = useState("");

  const [feedbacks, setFeedbacks] = useState<{
    loading: boolean;
    error: string;
    rows: EvalFeedback[];
  }>({ loading: false, error: "", rows: [] });

  const [preview, setPreview] = useState<{
    busy: boolean;
    error: string;
    result: EvalEvaluatorPreviewResponse | null;
  }>({ busy: false, error: "", result: null });
  const [previewCaseId, setPreviewCaseId] = useState("");
  const [previewReply, setPreviewReply] = useState("");

  const evaluators = list?.evaluators ?? [];
  const ruleKeys = list?.rule_keys ?? [];
  const dimensions = list?.dimensions ?? [];
  const levels = list?.levels?.length ? list.levels : ["assert", "metric"];
  const selected = selectedId ? evaluators.find((item) => item.id === selectedId) ?? null : null;
  const visible = typeFilter === "all" ? evaluators : evaluators.filter((item) => item.type === typeFilter);

  const reload = useCallback(async () => {
    try {
      const resp = await api.getEvalEvaluators();
      setList(resp);
      setLoadError("");
    } catch (err) {
      setLoadError(errorText(err, "读取评估器失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  // 选中评估器时读它最近的判定记录。
  useEffect(() => {
    if (mode !== "view" || !selectedId) return;
    let alive = true;
    setFeedbacks({ loading: true, error: "", rows: [] });
    api
      .getEvaluatorFeedbacks(selectedId, 20)
      .then((resp) => {
        if (alive) setFeedbacks({ loading: false, error: "", rows: resp.feedbacks ?? [] });
      })
      .catch((err) => {
        if (alive) setFeedbacks({ loading: false, error: errorText(err, "读取判定记录失败"), rows: [] });
      });
    return () => {
      alive = false;
    };
  }, [mode, selectedId]);

  // 编辑态按 Esc 回详情。
  useEffect(() => {
    if (mode === "view") return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setMode("view");
      setDraft(null);
      setFormError("");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode]);

  const clearAlerts = () => {
    setActionError("");
    setFlash("");
  };

  const resetPreview = () => {
    setPreview({ busy: false, error: "", result: null });
    setPreviewCaseId("");
    setPreviewReply("");
  };

  const select = (item: EvalEvaluator) => {
    setSelectedId(item.id);
    setMode("view");
    setDraft(null);
    setFormError("");
    clearAlerts();
    resetPreview();
  };

  const openCreate = () => {
    if (!list) return;
    setSelectedId(null);
    setMode("create");
    setDraft(emptyDraft(dimensions, ruleKeys));
    setFormError("");
    clearAlerts();
    resetPreview();
  };

  const startEdit = (item: EvalEvaluator) => {
    setSelectedId(item.id);
    setMode("edit");
    setDraft(draftFrom(item));
    setFormError("");
    clearAlerts();
  };

  const cancelEdit = () => {
    setMode("view");
    setDraft(null);
    setFormError("");
  };

  const save = async () => {
    if (!draft) return;
    const name = draft.name.trim();
    if (!name) {
      setFormError("名称不能为空");
      return;
    }
    const feedbackKey = draft.feedback_key.trim();
    if (!feedbackKey) {
      setFormError("反馈键不能为空");
      return;
    }
    const isLlm = draft.type === "llm_judge";
    if (!isLlm && !draft.code_key) {
      setFormError("选一条内置规则");
      return;
    }
    const badNumber = (raw: string) => raw.trim() !== "" && !Number.isFinite(Number(raw));
    if (isLlm && (badNumber(draft.judge_temperature) || badNumber(draft.judge_max_tokens))) {
      setFormError("裁判温度与 max tokens 需要填数字");
      return;
    }
    let fewShot: Record<string, unknown>[] = [];
    if (draft.few_shot.trim()) {
      try {
        const parsed = JSON.parse(draft.few_shot) as unknown;
        if (!Array.isArray(parsed)) throw new Error("not an array");
        fewShot = parsed as Record<string, unknown>[];
      } catch {
        setFormError("few-shot 需要 JSON 数组");
        return;
      }
    }
    const criteria = draft.criteria
      .map((criterion) => ({
        ...criterion,
        text: criterion.text.trim(),
        class: (criterion.class ?? "").trim(),
        note: (criterion.note ?? "").trim(),
      }))
      .filter((criterion) => criterion.text !== "");
    const numberOrUndefined = (raw: string) => (raw.trim() === "" ? undefined : Number(raw));
    // code 类型维度由内置规则决定，不跟着表单里的手动选择走。
    const codeRule = ruleKeys.find((rule) => rule.key === draft.code_key);
    const payload: EvalEvaluatorIn = {
      name,
      description: draft.description.trim(),
      type: draft.type,
      feedback_key: feedbackKey,
      dimension: isLlm ? draft.dimension || undefined : codeRule?.dimension || undefined,
      rubric: isLlm ? draft.rubric : "",
      criteria: isLlm ? criteria : [],
      judge_model: isLlm ? draft.judge_model.trim() : "",
      judge_temperature: isLlm ? numberOrUndefined(draft.judge_temperature) : undefined,
      judge_max_tokens: isLlm ? numberOrUndefined(draft.judge_max_tokens) : undefined,
      few_shot: fewShot,
      code_key: isLlm ? "" : draft.code_key,
      enabled: draft.enabled,
    };

    setSaving(true);
    setFormError("");
    try {
      const resp =
        mode === "create"
          ? await api.createEvalEvaluator(payload)
          : await api.updateEvalEvaluator(selectedId ?? "", payload);
      await reload();
      setSelectedId(resp.evaluator.id);
      setDraft(null);
      setMode("view");
      setFlash(mode === "create" ? "已创建" : "已保存");
    } catch (err) {
      // 后端校验失败时把 detail 原样显示出来。
      setFormError(errorText(err, "保存失败"));
    } finally {
      setSaving(false);
    }
  };

  const toggleEnabled = async (item: EvalEvaluator) => {
    setBusy("toggle");
    setActionError("");
    try {
      await api.updateEvalEvaluator(item.id, { enabled: !item.enabled });
      await reload();
      setFlash(item.enabled ? "已停用" : "已启用");
    } catch (err) {
      setActionError(errorText(err, "操作失败"));
    } finally {
      setBusy("");
    }
  };

  const remove = async (item: EvalEvaluator) => {
    if (!window.confirm(`删掉评估器「${item.name}」？`)) return;
    setBusy("delete");
    setActionError("");
    try {
      await api.deleteEvalEvaluator(item.id);
      setSelectedId(null);
      setMode("view");
      setDraft(null);
      await reload();
    } catch (err) {
      setActionError(errorText(err, "删除失败"));
    } finally {
      setBusy("");
    }
  };

  const runPreview = async () => {
    if (!selected) return;
    const caseId = previewCaseId.trim();
    const reply = previewReply.trim();
    if (!caseId && !reply) {
      setPreview({ busy: false, error: "填用例 ID 或一段回复", result: null });
      return;
    }
    setPreview({ busy: true, error: "", result: null });
    try {
      const result = await api.previewEvaluator(selected.id, caseId ? { case_id: caseId } : { reply });
      setPreview({ busy: false, error: "", result });
    } catch (err) {
      setPreview({ busy: false, error: errorText(err, "预览失败"), result: null });
    }
  };

  const renderCriteria = (item: EvalEvaluator) => {
    const criteria = item.criteria ?? [];
    const asserts = criteria.filter((criterion) => criterion.level === "assert").length;
    return (
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>判据</h3>
          <span className="evl-pane__hint">
            {asserts} 条判定 · {criteria.length - asserts} 条记录
          </span>
        </header>
        {criteria.length === 0 ? (
          <p className="evl-muted evl-pane__empty">还没有判据。</p>
        ) : (
          <ul className="evl-crits">
            {criteria.map((criterion, index) => (
              <li className="evl-crit" key={index}>
                <span className="evl-crit__idx">{index + 1}</span>
                <span className="evl-crit__text">{criterion.text}</span>
                <span className="evl-crit__tags">
                  <code className="evl-key">{criterion.level}</code>
                  {criterion.critical ? <span className="evl-flag evl-flag--critical">否决</span> : null}
                  {criterion.class ? <code className="evl-key">{criterion.class}</code> : null}
                </span>
                {criterion.note ? <span className="evl-crit__note">{criterion.note}</span> : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    );
  };

  const renderConfig = (item: EvalEvaluator) => (
    <>
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>评分规则</h3>
        </header>
        {item.rubric ? (
          <pre className="evl-rubric">{item.rubric}</pre>
        ) : (
          <p className="evl-muted evl-pane__empty">还没有写评分规则。</p>
        )}
      </section>
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>裁判配置</h3>
        </header>
        <div className="evl-pane__body">
          <div className="evl-meta">
            <div className="evl-meta__row">
              <span className="evl-meta__k">裁判模型</span>
              <span>{item.judge_model || "当前默认"}</span>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">温度</span>
              <span>{item.judge_temperature}</span>
            </div>
            <div className="evl-meta__row">
              <span className="evl-meta__k">max tokens</span>
              <span>{item.judge_max_tokens}</span>
            </div>
          </div>
        </div>
      </section>
      {(item.few_shot ?? []).length > 0 ? (
        <section className="evl-pane">
          <header className="evl-pane__head">
            <h3>few-shot</h3>
            <span className="evl-pane__hint">{(item.few_shot ?? []).length} 条</span>
          </header>
          <pre className="evl-rubric">{JSON.stringify(item.few_shot ?? [], null, 2)}</pre>
        </section>
      ) : null}
    </>
  );

  const renderRule = (item: EvalEvaluator) => (
    <section className="evl-pane">
      <header className="evl-pane__head">
        <h3>内置规则</h3>
      </header>
      <div className="evl-pane__body">
        <RuleInfo rule={ruleKeys.find((rule) => rule.key === item.code_key)} codeKey={item.code_key} />
      </div>
    </section>
  );

  const renderJudge = () => (
    <>
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>预览</h3>
          <span className="evl-pane__hint">不写库</span>
        </header>
        <div className="evl-pane__body">
          <div className="evl-form__grid">
            <label className="evl-field">
              <span className="evl-field__label">用例 ID</span>
              <input
                className="evl-input"
                value={previewCaseId}
                placeholder="如 R-001"
                onChange={(event) => setPreviewCaseId(event.target.value)}
              />
            </label>
            <label className="evl-field">
              <span className="evl-field__label">或一段回复</span>
              <textarea
                className="evl-input"
                rows={3}
                value={previewReply}
                placeholder="贴一段待判的回复"
                onChange={(event) => setPreviewReply(event.target.value)}
              />
            </label>
          </div>
          <div className="evl-pv__actions">
            <button type="button" className="evl-btn evl-btn--sm" onClick={() => void runPreview()} disabled={preview.busy}>
              {preview.busy ? "判定中…" : "试跑"}
            </button>
            {preview.error ? <span className="evl-error">{preview.error}</span> : null}
          </div>
          {preview.result ? (
            <div className="evl-pv__result">
              <div className="evl-pv__head">
                <span className={`evl-verdict evl-verdict--${verdictTone(preview.result.value)}`}>
                  {preview.result.value}
                </span>
                {preview.result.critical_hit ? <span className="evl-flag evl-flag--critical">红线</span> : null}
                {preview.result.comment ? <span className="evl-pv__comment">{preview.result.comment}</span> : null}
              </div>
              <ChecksView checks={preview.result.checks} />
            </div>
          ) : null}
        </div>
      </section>
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>最近判定</h3>
          <span className="evl-pane__hint">{feedbacks.rows.length} 条</span>
        </header>
        {feedbacks.loading ? (
          <p className="evl-state evl-muted">读取中…</p>
        ) : feedbacks.error ? (
          <p className="evl-error evl-pane__empty">{feedbacks.error}</p>
        ) : feedbacks.rows.length === 0 ? (
          <p className="evl-muted evl-pane__empty">还没有判定记录。</p>
        ) : (
          <ul className="evl-fbs">
            {feedbacks.rows.map((feedback) => (
              <li className="evl-fb" key={feedback.id}>
                <span className="evl-table__time">{fmtTime(feedback.created_at)}</span>
                <span className="evl-fb__run">
                  运行 {feedback.run_id} · 轮 {feedback.repetition_id}
                </span>
                <span className={`evl-verdict evl-verdict--${verdictTone(feedback.value)}`}>{feedback.value}</span>
                <span className="evl-fb__comment" title={feedback.comment}>
                  {feedback.comment || "—"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );

  const renderDetail = (item: EvalEvaluator) => (
    <>
      <article className="evl-detail__card">
        <header className="evl-detail__head">
          <div className="evl-detail__title">
            <h2>{item.name}</h2>
            <span className={`evl-type evl-type--${item.type === "code" ? "code" : "llm"}`}>
              {TYPE_LABEL[item.type]}
            </span>
            <span className={`evl-status${item.enabled ? "" : " evl-status--off"}`}>
              {item.enabled ? "启用" : "停用"}
            </span>
            <span className="evl-detail__ver">v{item.version}</span>
          </div>
          <div className="evl-detail__actions">
            {canWrite ? (
              <>
                <button
                  type="button"
                  className="evl-btn evl-btn--sm"
                  disabled={busy !== ""}
                  onClick={() => startEdit(item)}
                >
                  编辑
                </button>
                <button
                  type="button"
                  className="evl-btn evl-btn--sm"
                  disabled={busy !== ""}
                  title="停用后跑测试默认不再用它判定，已有判定记录保留"
                  onClick={() => void toggleEnabled(item)}
                >
                  {item.enabled ? "停用" : "启用"}
                </button>
                <button
                  type="button"
                  className="evl-btn evl-btn--sm evl-btn--danger"
                  disabled={busy !== ""}
                  onClick={() => void remove(item)}
                >
                  删除
                </button>
              </>
            ) : null}
          </div>
        </header>

        {actionError ? <p className="evl-error">{actionError}</p> : null}
        {!actionError && flash ? <p className="evl-flash">{flash}</p> : null}

        <div className="evl-meta">
          <div className="evl-meta__row">
            <span className="evl-meta__k">反馈键</span>
            <code className="evl-key">{item.feedback_key}</code>
          </div>
          <div className="evl-meta__row">
            <span className="evl-meta__k">维度</span>
            <span>{item.dimension || "—"}</span>
          </div>
          <div className="evl-meta__row">
            <span className="evl-meta__k">创建人</span>
            <span>{item.creator || "—"}</span>
          </div>
          <div className="evl-meta__row">
            <span className="evl-meta__k">更新时间</span>
            <span className="evl-table__time">{fmtTime(item.updated_at)}</span>
          </div>
        </div>

        {item.description ? <p className="evl-detail__desc">{item.description}</p> : null}

        {item.type === "code" ? (
          renderRule(item)
        ) : (
          <>
            {renderCriteria(item)}
            {renderConfig(item)}
          </>
        )}
      </article>
      <article className="evl-detail__card">{renderJudge()}</article>
    </>
  );

  const renderForm = () => {
    if (!draft) return null;
    return (
      <article className="evl-detail__card">
        <header className="evl-detail__head">
          <div className="evl-detail__title">
            <h2>{mode === "create" ? "新建评估器" : "编辑评估器"}</h2>
          </div>
          <div className="evl-detail__actions">
            <button type="button" className="evl-btn evl-btn--sm" onClick={cancelEdit}>
              {mode === "create" ? "取消" : "返回详情"}
            </button>
            <button
              type="button"
              className="evl-btn evl-btn--sm evl-btn--primary"
              disabled={saving}
              onClick={() => void save()}
            >
              {saving ? "保存中…" : mode === "create" ? "创建" : "保存"}
            </button>
          </div>
        </header>

        {formError ? <p className="evl-error">{formError}</p> : null}

        <div className="evl-form">
          <div className="evl-form__grid">
            <label className="evl-field">
              <span className="evl-field__label">名称</span>
              <input
                className="evl-input"
                value={draft.name}
                placeholder="如：退款办理完整性"
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              />
            </label>
            <label className="evl-field">
              <span className="evl-field__label">类型</span>
              <select
                className="evl-input"
                value={draft.type}
                disabled={mode === "edit"}
                onChange={(event) => setDraft({ ...draft, type: event.target.value as EvalEvaluatorType })}
              >
                {TYPE_OPTIONS.map((type) => (
                  <option key={type} value={type}>
                    {TYPE_LABEL[type]}
                  </option>
                ))}
              </select>
            </label>
            <label className="evl-field">
              <span className="evl-field__label">反馈键</span>
              <input
                className="evl-input"
                value={draft.feedback_key}
                disabled={mode === "edit"}
                placeholder="eval_xxx"
                onChange={(event) => setDraft({ ...draft, feedback_key: event.target.value })}
              />
            </label>
            {draft.type === "llm_judge" ? (
              <label className="evl-field">
                <span className="evl-field__label">维度</span>
                <select
                  className="evl-input"
                  value={draft.dimension}
                  onChange={(event) => setDraft({ ...draft, dimension: event.target.value })}
                >
                  <option value="">—</option>
                  {dimensions.map((dimension) => (
                    <option key={dimension} value={dimension}>
                      {dimension}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </div>

          <label className="evl-field">
            <span className="evl-field__label">说明</span>
            <input
              className="evl-input"
              value={draft.description}
              placeholder="一句话说清判什么（可留空）"
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
            />
          </label>

          {draft.type === "llm_judge" ? (
            <>
              <label className="evl-field">
                <span className="evl-field__label">评分规则</span>
                <textarea
                  className="evl-input evl-textarea"
                  rows={5}
                  value={draft.rubric}
                  placeholder="逐条写清判什么、什么情况判 fail"
                  onChange={(event) => setDraft({ ...draft, rubric: event.target.value })}
                />
              </label>
              <div className="evl-form__grid evl-form__grid--three">
                <label className="evl-field">
                  <span className="evl-field__label">裁判模型</span>
                  <input
                    className="evl-input"
                    value={draft.judge_model}
                    placeholder="留空用当前模型"
                    onChange={(event) => setDraft({ ...draft, judge_model: event.target.value })}
                  />
                </label>
                <label className="evl-field">
                  <span className="evl-field__label">温度</span>
                  <input
                    className="evl-input"
                    type="number"
                    step="0.1"
                    min="0"
                    max="2"
                    value={draft.judge_temperature}
                    onChange={(event) => setDraft({ ...draft, judge_temperature: event.target.value })}
                  />
                </label>
                <label className="evl-field">
                  <span className="evl-field__label">max tokens</span>
                  <input
                    className="evl-input"
                    type="number"
                    min="0"
                    value={draft.judge_max_tokens}
                    onChange={(event) => setDraft({ ...draft, judge_max_tokens: event.target.value })}
                  />
                </label>
              </div>
              <div className="evl-sec">
                <div className="evl-sec__head">
                  <h4>判据</h4>
                  <span className="evl-muted">{draft.criteria.length} 条</span>
                  <span className="evl-sec__spacer" />
                  <span className="evl-muted">至少一条 assert</span>
                </div>
                <CriteriaEditor
                  criteria={draft.criteria}
                  levels={levels}
                  onChange={(criteria) => setDraft({ ...draft, criteria })}
                />
              </div>
              <label className="evl-field">
                <span className="evl-field__label">few-shot（JSON 数组）</span>
                <textarea
                  className="evl-input evl-textarea"
                  rows={3}
                  value={draft.few_shot}
                  placeholder='[{"input": "...", "output": "..."}]'
                  onChange={(event) => setDraft({ ...draft, few_shot: event.target.value })}
                />
              </label>
            </>
          ) : (
            <>
              <label className="evl-field">
                <span className="evl-field__label">内置规则</span>
                <select
                  className="evl-input"
                  value={draft.code_key}
                  onChange={(event) => setDraft({ ...draft, code_key: event.target.value })}
                >
                  <option value="">选择规则</option>
                  {ruleKeys.map((rule) => (
                    <option key={rule.key} value={rule.key}>
                      {rule.name}（{rule.key}）
                    </option>
                  ))}
                </select>
              </label>
              <RuleInfo rule={ruleKeys.find((rule) => rule.key === draft.code_key)} codeKey={draft.code_key} />
            </>
          )}

          <label className="evl-check-inline">
            <input
              type="checkbox"
              checked={draft.enabled}
              onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })}
            />
            启用
          </label>
        </div>
      </article>
    );
  };

  return (
    <div className="adm-page evl-page">
      <header className="evl-head">
        <div className="evl-head__main">
          <div className="evl-head__row">
            <h1 className="adm-page-title">Evaluator</h1>
            <span className="evl-demo">{evaluators.length} 条</span>
          </div>
        </div>
        <div className="evl-head__actions">
          {canWrite ? (
            <button type="button" className="evl-btn evl-btn--primary" onClick={openCreate} disabled={!list}>
              ＋ 新建评估器
            </button>
          ) : (
            <span className="evl-demo">仅主管可修改</span>
          )}
        </div>
      </header>

      <div className="evl-body">
        <aside className="evl-rail">
          <div className="evl-rail__tools">
            <div className="evl-tabs">
              {(["all", "llm_judge", "code"] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  className={typeFilter === key ? "is-active" : ""}
                  onClick={() => setTypeFilter(key)}
                >
                  {key === "all" ? "全部" : TYPE_LABEL[key]}
                </button>
              ))}
            </div>
            <span className="evl-muted">共 {visible.length} 个</span>
          </div>
          {loading ? (
            <p className="evl-state">读取中…</p>
          ) : loadError ? (
            <div className="evl-state">
              <span className="evl-error">{loadError}</span>
              <button type="button" className="evl-btn evl-btn--sm" onClick={() => void reload()}>
                重试
              </button>
            </div>
          ) : visible.length === 0 ? (
            <p className="evl-state">{evaluators.length === 0 ? "还没有评估器。" : "这一类还没有评估器。"}</p>
          ) : (
            <ul className="evl-rail__list">
              {visible.map((item) => {
                const active = item.id === selectedId;
                return (
                  <li
                    className={`evl-row${active ? " is-active" : ""}`}
                    key={item.id}
                  >
                    <button type="button" className="evl-row__pick" onClick={() => select(item)}>
                      <span className="evl-row__top">
                        <span className="evl-row__name">{item.name}</span>
                        <span className={`evl-status${item.enabled ? "" : " evl-status--off"}`}>
                          {item.enabled ? "启用" : "停用"}
                        </span>
                      </span>
                      <span className="evl-row__meta">
                        <span className={`evl-type evl-type--${item.type === "code" ? "code" : "llm"}`}>
                          {TYPE_LABEL[item.type]}
                        </span>
                        <code className="evl-key">{item.dimension || "—"}</code>
                        <span className="evl-row__ver">v{item.version}</span>
                      </span>
                      <code className="evl-row__key">{item.feedback_key}</code>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        <section className="evl-detail">
          {mode !== "view" ? (
            renderForm()
          ) : selected ? (
            renderDetail(selected)
          ) : (
            <article className="evl-detail__card evl-detail__card--empty">
              <p className="evl-muted">左边选一个评估器。</p>
            </article>
          )}
        </section>
      </div>
    </div>
  );
}
