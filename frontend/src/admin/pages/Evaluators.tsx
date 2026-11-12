// 评测体系 · Evaluator：评估器定义（接 /api/eval/evaluators）。
// 一个评估器 = 一个反馈键 + 一段裁判提示词 + 单一 verdict（LangSmith 式）；
// 模型裁判（llm_judge）出 verdict+comment，规则裁判（code）另有 checks 明细。
// 版式：左列表 + 右详情（与 Dataset 页一致），新建与编辑在右栏切表单态。
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, loadUser } from "../../api";
import ScoringStandard from "./ScoringStandard";
import type {
  EvalCheck,
  EvalEvaluator,
  EvalEvaluatorIn,
  EvalEvaluatorListResponse,
  EvalEvaluatorPreviewResponse,
  EvalEvaluatorType,
  EvalExample,
  EvalFeedback,
  EvalRuleKey,
  EvalDataset,
} from "../../types";
import "./evaluators.css";

const TYPE_LABEL: Record<EvalEvaluatorType, string> = {
  llm_judge: "模型裁判",
  code: "规则",
};
const TYPE_OPTIONS: EvalEvaluatorType[] = ["llm_judge", "code"];

const CHECK_LABEL: Record<string, string> = { pass: "通过", fail: "不通过", unsure: "不确定" };

/** 裁判上下文说明，表单与详情共用一行文案。 */
const CONTEXT_HINT =
  "裁判上下文：本轮输入与对话历史 · 机器人回复 · 工具调用 · 节点轨迹 · 用例期望 · 参考答案";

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
  rubric: string;
  judge_model: string;
  judge_temperature: string;
  judge_max_tokens: string;
  code_key: string;
  dataset_ids: string[];
};

/** 右栏的三种形态。 */
type Mode = "view" | "edit" | "create";

function emptyDraft(ruleKeys: EvalRuleKey[]): Draft {
  return {
    name: "",
    feedback_key: "",
    description: "",
    type: "llm_judge",
    rubric: "",
    judge_model: "",
    judge_temperature: "0",
    judge_max_tokens: "2500",
    code_key: ruleKeys[0]?.key ?? "",
    dataset_ids: [],
  };
}

function draftFrom(item: EvalEvaluator): Draft {
  return {
    name: item.name,
    feedback_key: item.feedback_key,
    description: item.description,
    type: item.type,
    rubric: item.rubric,
    judge_model: item.judge_model,
    judge_temperature: String(item.judge_temperature),
    judge_max_tokens: String(item.judge_max_tokens),
    code_key: item.code_key,
    dataset_ids: [...(item.dataset_ids ?? [])],
  };
}

/** 一条内置规则的只读信息：规则键 / 名称 / 默认档位。 */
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
        <span className="evl-meta__k">判定档位</span>
        <span>
          {rule.level}
          {rule.critical ? " · 否决" : ""}
        </span>
      </div>
    </div>
  );
}

/** 逐条结论（预览用，规则裁判的 checks 明细）：判据 / 结论 / 级别 / 否决 / 失败码 / 说明。 */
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
  const [searchParams] = useSearchParams();

  const [list, setList] = useState<EvalEvaluatorListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("view");
  // 子页：评估器（科目清单）/ 判分标准（共用大纲）。
  const [view, setView] = useState<"evaluators" | "standard">("evaluators");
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
  const [cases, setCases] = useState<EvalExample[]>([]);
  // 挂载数据集清单：表单多选挂载，详情显示挂到哪。
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);

  const evaluators = list?.evaluators ?? [];
  const ruleKeys = list?.rule_keys ?? [];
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

  // 预览用例下拉的选项（读失败就只留「不选，手动贴回复」）。
  useEffect(() => {
    api
      .getEvalExamples()
      .then((resp) => setCases(resp.examples ?? []))
      .catch(() => setCases([]));
  }, []);

  // 挂载数据集清单（读失败就只剩空清单，不影响其余表单）。
  useEffect(() => {
    api
      .getEvalDatasets()
      .then((resp) => setDatasets(resp.datasets ?? []))
      .catch(() => setDatasets([]));
  }, []);

  // 从别的页深链进来（?evaluator=<id>）时自动选中。
  useEffect(() => {
    const want = searchParams.get("evaluator");
    if (!want || !list || selectedId) return;
    const item = list.evaluators.find((row) => row.id === want);
    if (item) select(item);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list, searchParams]);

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
    setDraft(emptyDraft(ruleKeys));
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
    const numberOrUndefined = (raw: string) => (raw.trim() === "" ? undefined : Number(raw));
    const payload: EvalEvaluatorIn = {
      name,
      description: draft.description.trim(),
      type: draft.type,
      feedback_key: feedbackKey,
      rubric: draft.rubric,
      judge_model: isLlm ? draft.judge_model.trim() : "",
      judge_temperature: isLlm ? numberOrUndefined(draft.judge_temperature) : undefined,
      judge_max_tokens: isLlm ? numberOrUndefined(draft.judge_max_tokens) : undefined,
      code_key: isLlm ? "" : draft.code_key,
      dataset_ids: draft.dataset_ids,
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

  const renderConfig = (item: EvalEvaluator) => (
    <>
      <section className="evl-pane">
        <header className="evl-pane__head">
          <h3>判什么</h3>
          <span className="evl-pane__hint">提示词正文</span>
        </header>
        {item.rubric ? (
          <pre className="evl-rubric">{item.rubric}</pre>
        ) : (
          <p className="evl-muted evl-pane__empty">还没有写提示词。</p>
        )}
      </section>
      <p className="evl-muted evl-howline">
        怎么判：裁判 {item.judge_model || "当前默认模型"} · 温度 {item.judge_temperature} · max tokens{" "}
        {item.judge_max_tokens}
      </p>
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
              <span className="evl-field__label">用例</span>
              <select
                className="evl-input"
                value={previewCaseId}
                onChange={(event) => setPreviewCaseId(event.target.value)}
              >
                <option value="">不选，手动贴回复</option>
                {cases.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.id} · {item.name}
                  </option>
                ))}
              </select>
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
                <span
                  className="evl-fb__run evl-muted"
                  title={`运行 ${feedback.run_id} · 轮 ${feedback.repetition_id} · 批次 ${feedback.batch}`}
                >
                  第 {feedback.batch} 批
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

        {item.description ? <p className="evl-detail__desc">{item.description}</p> : null}

        <div className="evl-identity">
          <code className="evl-key">反馈键 {item.feedback_key}</code>
          <span className="evl-muted">创建人 {item.creator || "—"}</span>
          <span className="evl-muted evl-table__time">更新于 {fmtTime(item.updated_at)}</span>
        </div>
        <p className="evl-muted">
          挂载：
          {item.dataset_ids && item.dataset_ids.length > 0
            ? item.dataset_ids
                .map((id) => datasets.find((dataset) => dataset.id === id)?.name ?? id)
                .join(" · ")
            : "—"}
        </p>

        {item.type === "code" ? (
          renderRule(item)
        ) : (
          renderConfig(item)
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
            {mode === "create" ? (
              <>
                <label className="evl-field">
                  <span className="evl-field__label">类型</span>
                  <select
                    className="evl-input"
                    value={draft.type}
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
                    placeholder="如：退款完整性，可用中文"
                    onChange={(event) => setDraft({ ...draft, feedback_key: event.target.value })}
                  />
                </label>
              </>
            ) : null}
          </div>

          <div className="evl-sec">
            <div className="evl-sec__head">
              <h4>挂载数据集</h4>
              <span className="evl-muted">跑数据集里的用例时默认带上它</span>
            </div>
            <div className="evl-mounts">
              {datasets.length === 0 ? (
                <span className="evl-muted">还没有数据集。</span>
              ) : (
                datasets.map((dataset) => {
                  const on = draft.dataset_ids.includes(dataset.id);
                  return (
                    <label className={`evl-mount${on ? " is-on" : ""}`} key={dataset.id}>
                      <input
                        type="checkbox"
                        checked={on}
                        onChange={() =>
                          setDraft({
                            ...draft,
                            dataset_ids: on
                              ? draft.dataset_ids.filter((id) => id !== dataset.id)
                              : [...draft.dataset_ids, dataset.id],
                          })
                        }
                      />
                      {dataset.name}
                    </label>
                  );
                })
              )}
            </div>
          </div>

          {draft.type === "llm_judge" ? (
            <>
              <label className="evl-field">
                <span className="evl-field__label">提示词</span>
                <textarea
                  className="evl-input evl-textarea"
                  rows={6}
                  value={draft.rubric}
                  placeholder="写清判什么、什么情况判不通过"
                  onChange={(event) => setDraft({ ...draft, rubric: event.target.value })}
                />
                <span className="evl-muted">{CONTEXT_HINT}</span>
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

          <div className="evl-sec">
            <div className="evl-sec__head">
              <h4>评分配置</h4>
            </div>
            <label className="evl-field">
              <span className="evl-field__label">反馈说明</span>
              <input
                className="evl-input"
                value={draft.description}
                placeholder="这条反馈量什么"
                onChange={(event) => setDraft({ ...draft, description: event.target.value })}
              />
            </label>
            <p className="evl-muted">类型：分类（通过 / 不通过 / 不确定）</p>
          </div>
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
            <div className="evl-tabs">
              <button
                type="button"
                className={view === "evaluators" ? "is-active" : ""}
                onClick={() => setView("evaluators")}
              >
                评估器
              </button>
              <button
                type="button"
                className={view === "standard" ? "is-active" : ""}
                onClick={() => setView("standard")}
              >
                判分标准
              </button>
            </div>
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

      {view === "standard" ? (
        <ScoringStandard
          rows={evaluators}
          datasets={datasets}
          onPick={(item) => {
            setView("evaluators");
            select(item);
          }}
        />
      ) : (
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
      )}
    </div>
  );
}
