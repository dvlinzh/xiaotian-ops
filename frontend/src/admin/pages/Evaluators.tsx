// 评测体系 · Evaluator：评估器定义（接 /api/eval/evaluators）。
// 一个评估器 = 一个反馈键 + 一段裁判提示词 + 单一 verdict（LangSmith 式）；
// 模型裁判（llm_judge）出 verdict+comment，规则裁判（code）另有 checks 明细。
// 版式：页头 → 封面卡片分组平铺（规则裁判 / 模型裁判），每组头一张「＋ 新建」卡，点卡片弹浮窗看详情；编辑与新建也在浮窗里。
// 判分标准（四态、记账口径、反馈键清单）只以 docs/eval-scoring-standard.md 为准，界面不单列子页。
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, loadUser } from "../../api";
import type {
  EvalCheck,
  EvalEvaluator,
  EvalEvaluatorIn,
  EvalEvaluatorListResponse,
  EvalEvaluatorPreviewResponse,
  EvalEvaluatorType,
  EvalExample,
  EvalRuleKey,
  EvalDataset,
} from "../../types";
import "./evaluators.css";

const TYPE_LABEL: Record<EvalEvaluatorType, string> = {
  llm_judge: "模型裁判",
  code: "规则裁判",
};

/** 封面图标：花括号打勾 = 规则裁判，气泡加星 = 模型裁判。 */
const TYPE_ICON: Record<EvalEvaluatorType, ReactNode> = {
  code: (
    <>
      <path d="M9 4H7.5A1.5 1.5 0 0 0 6 5.5V9" />
      <path d="M15 4h1.5A1.5 1.5 0 0 1 18 5.5V9" />
      <path d="M9 20H7.5A1.5 1.5 0 0 1 6 18.5V15" />
      <path d="M15 20h1.5a1.5 1.5 0 0 0 1.5-1.5V15" />
      <path d="m9.8 12 1.7 1.7 3-3.4" />
    </>
  ),
  llm_judge: (
    <>
      <path d="M4 5h16v11H8l-4 3V5Z" />
      <path d="M12 7.9l1 2.1 2.1 1-2.1 1-1 2.1-1-2.1-2.1-1 2.1-1 1-2.1Z" />
    </>
  ),
};

/** 分组顺序：先规则裁判，再模型裁判。 */
const GROUPS: EvalEvaluatorType[] = ["code", "llm_judge"];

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

/** 一条内置规则的只读信息：规则键 / 名称 / 判定档位。 */
function RuleFacts({ rule, codeKey }: { rule: EvalRuleKey | undefined; codeKey: string }) {
  if (!codeKey) return <p className="evl-muted">还没有选内置规则。</p>;
  if (!rule) return <p className="evl-muted">没有找到规则 {codeKey}。</p>;
  return (
    <dl className="evl-facts">
      <div className="evl-fact">
        <dt>规则键</dt>
        <dd>
          <code className="evl-key">{rule.key}</code>
        </dd>
      </div>
      <div className="evl-fact">
        <dt>名称</dt>
        <dd>{rule.name}</dd>
      </div>
      <div className="evl-fact">
        <dt>判定档位</dt>
        <dd>
          {rule.level}
          {rule.critical ? " · 否决" : ""}
        </dd>
      </div>
    </dl>
  );
}

/** 逐条结论（预览用，规则裁判的 checks 明细）：判据 / 结论 / 级别 / 否决 / 失败码 / 说明。 */
function ChecksView({ checks }: { checks: EvalCheck[] }) {
  if (checks.length === 0) return <p className="evl-muted">没有逐条结论。</p>;
  return (
    <table className="adm-table">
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
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [actionError, setActionError] = useState("");
  const [flash, setFlash] = useState("");
  const [busy, setBusy] = useState("");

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
  // 浮窗开着：选中了评估器（详情 / 编辑），或正在新建。
  const modalOpen = selectedId !== null || mode === "create";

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

  // 从别的页深链进来（?evaluator=<id>）时自动弹一次详情。
  const deepLinked = useRef(false);
  useEffect(() => {
    const want = searchParams.get("evaluator");
    if (!want || !list || deepLinked.current) return;
    const item = list.evaluators.find((row) => row.id === want);
    if (item) {
      deepLinked.current = true;
      show(item.id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list, searchParams]);

  // 浮窗按 Esc 关闭：编辑态先回详情，其余直接关。
  useEffect(() => {
    if (!modalOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (mode === "edit") {
        setMode("view");
        setDraft(null);
        setFormError("");
        return;
      }
      closeModal();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [modalOpen, mode]);

  const clearAlerts = () => {
    setActionError("");
    setFlash("");
  };

  const resetPreview = () => {
    setPreview({ busy: false, error: "", result: null });
    setPreviewCaseId("");
    setPreviewReply("");
  };

  /** 点卡片：开浮窗看详情。 */
  const show = (id: string) => {
    setSelectedId(id);
    setMode("view");
    setDraft(null);
    setFormError("");
    clearAlerts();
    resetPreview();
  };

  /** 关浮窗，回封面平铺层。 */
  const closeModal = () => {
    setSelectedId(null);
    setMode("view");
    setDraft(null);
    setFormError("");
    clearAlerts();
    resetPreview();
  };

  /** 从某组的新建卡进入：类型按所在组定。 */
  const openCreate = (type: EvalEvaluatorType) => {
    if (!list) return;
    setSelectedId(null);
    setMode("create");
    setDraft({ ...emptyDraft(ruleKeys), type });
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
    if (mode === "create") {
      closeModal();
      return;
    }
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

  /** 封面平铺层：按裁判类型分组，一张卡一个评估器，封面图标分出规则裁判 / 模型裁判。 */
  const renderGrid = () => {
    if (loading) return <p className="evl-state">读取中…</p>;
    if (loadError) {
      return (
        <div className="evl-state">
          <span className="evl-error">{loadError}</span>
          <button type="button" className="adm-btn adm-btn--sm" onClick={() => void reload()}>
            重试
          </button>
        </div>
      );
    }
    if (evaluators.length === 0 && !canWrite) return <p className="evl-state">还没有评估器。</p>;
    return (
      <>
        {GROUPS.map((group) => {
          const rows = evaluators.filter((item) => item.type === group);
          if (rows.length === 0 && !canWrite) return null;
          return (
            <section className={`evl-group evl-group--${group === "code" ? "code" : "llm"}`} key={group}>
              <h2 className="evl-group__title">
                <svg
                  className="evl-group__icon"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  {TYPE_ICON[group]}
                </svg>
                {TYPE_LABEL[group]}
                <span className="evl-group__count">{rows.length}</span>
              </h2>
              <div className="evl-cards">
                {canWrite ? (
                  <button type="button" className="evl-card evl-card--new" onClick={() => openCreate(group)}>
                    <span className="evl-card__plus" aria-hidden="true">
                      ＋
                    </span>
                    <span className="evl-card__newlabel">新建{TYPE_LABEL[group]}</span>
                  </button>
                ) : null}
                {rows.map((item) => {
                  const mountedCount = (item.dataset_ids ?? []).length;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`evl-card evl-card--${item.type === "code" ? "code" : "llm"}${item.enabled ? "" : " is-off"}`}
                      onClick={() => show(item.id)}
                    >
                      <span className="evl-card__cover">
                        <span className="evl-card__glyph" aria-hidden="true">
                          <svg
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.7"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                          >
                            {TYPE_ICON[item.type]}
                          </svg>
                        </span>
                        {!item.enabled ? <span className="evl-status evl-status--off">停用</span> : null}
                      </span>
                      <span className="evl-card__name">{item.name}</span>
                      <span className="evl-card__desc">
                        {item.description ||
                          (mountedCount > 0 ? `挂载 ${mountedCount} 个数据集` : "未挂载数据集")}
                      </span>
                      <span className="evl-card__meta">
                        v{item.version} · {item.feedback_key}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })}
      </>
    );
  };

  const renderDetail = (item: EvalEvaluator) => {
    const mounted = (item.dataset_ids ?? [])
      .map((id) => datasets.find((dataset) => dataset.id === id)?.name ?? id)
      .join(" · ");
    return (
      <>
        {actionError ? <p className="evl-error">{actionError}</p> : null}
        {!actionError && flash ? <p className="evl-flash">{flash}</p> : null}

        {item.description ? <p className="evl-desc">{item.description}</p> : null}

        <dl className="evl-facts">
          <div className="evl-fact">
            <dt>反馈键</dt>
            <dd>
              <code className="evl-key">{item.feedback_key}</code>
            </dd>
          </div>
          <div className="evl-fact">
            <dt>创建人</dt>
            <dd>{item.creator || "—"}</dd>
          </div>
          <div className="evl-fact">
            <dt>更新于</dt>
            <dd className="evl-num">{fmtTime(item.updated_at)}</dd>
          </div>
          <div className="evl-fact">
            <dt>挂载数据集</dt>
            <dd>{mounted || "—"}</dd>
          </div>
        </dl>

        <section className="evl-sec">
          <h3 className="evl-sec__title">判什么</h3>
          {item.type === "code" ? (
            <RuleFacts rule={ruleKeys.find((rule) => rule.key === item.code_key)} codeKey={item.code_key} />
          ) : (
            <>
              {item.rubric ? (
                <pre className="evl-rubric">{item.rubric}</pre>
              ) : (
                <p className="evl-muted">还没有写提示词。</p>
              )}
              <p className="evl-muted">
                裁判 {item.judge_model || "当前默认模型"} · 温度 {item.judge_temperature} · max tokens{" "}
                {item.judge_max_tokens}
              </p>
            </>
          )}
        </section>

        <section className="evl-sec">
          <div className="evl-sec__head">
            <h3 className="evl-sec__title">试跑</h3>
            <span className="evl-sec__hint">不写库</span>
          </div>
          <div className="evl-grid2">
            <label className="adm-field">
              <span className="adm-field__label">用例</span>
              <select
                className="adm-input"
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
            <label className="adm-field">
              <span className="adm-field__label">或一段回复</span>
              <textarea
                className="adm-input"
                rows={3}
                value={previewReply}
                placeholder="贴一段待判的回复"
                onChange={(event) => setPreviewReply(event.target.value)}
              />
            </label>
          </div>
          <div className="evl-row">
            <button type="button" className="adm-btn adm-btn--sm" onClick={() => void runPreview()} disabled={preview.busy}>
              {preview.busy ? "判定中…" : "试跑"}
            </button>
            {preview.error ? <span className="evl-error">{preview.error}</span> : null}
          </div>
          {preview.result ? (
            <div className="evl-result">
              <div className="evl-row">
                <span className={`evl-verdict evl-verdict--${verdictTone(preview.result.value)}`}>
                  {preview.result.value}
                </span>
                {preview.result.critical_hit ? <span className="evl-flag">红线</span> : null}
                {preview.result.comment ? <span className="evl-result__comment">{preview.result.comment}</span> : null}
              </div>
              <ChecksView checks={preview.result.checks} />
            </div>
          ) : null}
        </section>
      </>
    );
  };

  const renderForm = () => {
    if (!draft) return null;
    const isLlm = draft.type === "llm_judge";
    return (
      <>
        {formError ? <p className="evl-error">{formError}</p> : null}

        <section className="evl-sec">
          <h3 className="evl-sec__title">基本</h3>
          <div className="evl-grid2">
            <label className="adm-field">
              <span className="adm-field__label">名称</span>
              <input
                className="adm-input"
                value={draft.name}
                placeholder="如：退款办理完整性"
                onChange={(event) => setDraft({ ...draft, name: event.target.value })}
              />
            </label>
            {mode === "create" ? (
              <label className="adm-field">
                <span className="adm-field__label">反馈键</span>
                <input
                  className="adm-input"
                  value={draft.feedback_key}
                  placeholder="如：退款完整性，可用中文"
                  onChange={(event) => setDraft({ ...draft, feedback_key: event.target.value })}
                />
              </label>
            ) : null}
            {mode === "create" ? (
              <div className="adm-field">
                <span className="adm-field__label">类型</span>
                <span className={`evl-type evl-type--${draft.type === "code" ? "code" : "llm"}`}>
                  {TYPE_LABEL[draft.type]}
                </span>
              </div>
            ) : null}
            <label className="adm-field">
              <span className="adm-field__label">反馈说明</span>
              <input
                className="adm-input"
                value={draft.description}
                placeholder="这条反馈量什么"
                onChange={(event) => setDraft({ ...draft, description: event.target.value })}
              />
            </label>
          </div>
        </section>

        <section className="evl-sec">
          <h3 className="evl-sec__title">{isLlm ? "提示词" : "内置规则"}</h3>
          {isLlm ? (
            <>
              <textarea
                className="adm-input evl-textarea"
                rows={7}
                value={draft.rubric}
                placeholder="写清判什么、什么情况判不通过"
                onChange={(event) => setDraft({ ...draft, rubric: event.target.value })}
              />
              <p className="evl-muted">{CONTEXT_HINT}</p>
            </>
          ) : (
            <>
              <select
                className="adm-input"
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
              <RuleFacts rule={ruleKeys.find((rule) => rule.key === draft.code_key)} codeKey={draft.code_key} />
            </>
          )}
        </section>

        {isLlm ? (
          <section className="evl-sec">
            <h3 className="evl-sec__title">裁判参数</h3>
            <div className="evl-grid3">
              <label className="adm-field">
                <span className="adm-field__label">裁判模型</span>
                <input
                  className="adm-input"
                  value={draft.judge_model}
                  placeholder="留空用当前模型"
                  onChange={(event) => setDraft({ ...draft, judge_model: event.target.value })}
                />
              </label>
              <label className="adm-field">
                <span className="adm-field__label">温度</span>
                <input
                  className="adm-input"
                  type="number"
                  step="0.1"
                  min="0"
                  max="2"
                  value={draft.judge_temperature}
                  onChange={(event) => setDraft({ ...draft, judge_temperature: event.target.value })}
                />
              </label>
              <label className="adm-field">
                <span className="adm-field__label">max tokens</span>
                <input
                  className="adm-input"
                  type="number"
                  min="0"
                  value={draft.judge_max_tokens}
                  onChange={(event) => setDraft({ ...draft, judge_max_tokens: event.target.value })}
                />
              </label>
            </div>
          </section>
        ) : null}

        <section className="evl-sec">
          <div className="evl-sec__head">
            <h3 className="evl-sec__title">挂载数据集</h3>
            <span className="evl-sec__hint">跑这些集里的用例时默认带上它</span>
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
        </section>
      </>
    );
  };

  /** 浮窗：详情 / 表单都收在这里，封面平铺留在底层。 */
  const renderModal = () => {
    if (!selected && mode !== "create") return null;
    const isForm = mode === "create" || mode === "edit";
    return (
      <div className="evl-modal" role="dialog" aria-modal="true" aria-label="评估器详情">
        <div className="evl-modal__mask" onClick={closeModal} />
        <div className="evl-modal__card">
          <header className="evl-modal__head">
            <div className="evl-modal__title">
              <h3>{mode === "create" ? "新建评估器" : mode === "edit" ? "编辑评估器" : selected?.name}</h3>
              {selected ? (
                <div className="evl-modal__tags">
                  <span className={`evl-type evl-type--${selected.type === "code" ? "code" : "llm"}`}>
                    {TYPE_LABEL[selected.type]}
                  </span>
                  <span className={`evl-status${selected.enabled ? "" : " evl-status--off"}`}>
                    {selected.enabled ? "启用" : "停用"}
                  </span>
                  <span className="evl-num">v{selected.version}</span>
                </div>
              ) : null}
            </div>
            <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeModal}>
              关闭
            </button>
          </header>

          <div className="evl-modal__body">
            {isForm ? renderForm() : selected ? renderDetail(selected) : null}
          </div>

          <footer className="evl-modal__foot">
            {isForm ? (
              <>
                <button type="button" className="adm-btn adm-btn--sm" onClick={cancelEdit}>
                  {mode === "create" ? "取消" : "返回详情"}
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--primary"
                  disabled={saving}
                  onClick={() => void save()}
                >
                  {saving ? "保存中…" : mode === "create" ? "创建" : "保存"}
                </button>
              </>
            ) : selected && canWrite ? (
              <>
                <button type="button" className="adm-btn adm-btn--sm" disabled={busy !== ""} onClick={() => startEdit(selected)}>
                  编辑
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm"
                  disabled={busy !== ""}
                  title="停用后跑测试默认不再用它判定，已有判定记录保留"
                  onClick={() => void toggleEnabled(selected)}
                >
                  {selected.enabled ? "停用" : "启用"}
                </button>
                <button
                  type="button"
                  className="adm-btn adm-btn--sm adm-btn--danger"
                  disabled={busy !== ""}
                  onClick={() => void remove(selected)}
                >
                  删除
                </button>
              </>
            ) : null}
          </footer>
        </div>
      </div>
    );
  };

  return (
    <div className="adm-page evl-page">
      <header className="adm-page-head">
        <div className="evl-head__main">
          <h1 className="adm-page-title">Evaluator</h1>
          <p className="adm-page-sub">一个反馈键 + 一段提示词 = 一个评估器；判定四态，没有分数。</p>
        </div>
        {!canWrite ? (
          <div className="adm-page-actions">
            <span className="adm-badge">仅主管可修改</span>
          </div>
        ) : null}
      </header>

      {renderGrid()}
      {renderModal()}
    </div>
  );
}
