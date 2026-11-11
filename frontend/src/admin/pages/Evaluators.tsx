// 评测体系 · Evaluator：评估器定义（接 /api/eval/evaluators）。
// 一个评估器 = 一组判据 + 一个裁判（llm_judge）或一条内置规则（code）；挂到 Split（分组），聚合轴是 feedback_key。
// 判定四态：通过 / 不通过 / 不确定 / 错误；没有分数，测试层不给单一整体结论。
import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, loadUser } from "../../api";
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
  EvalSplit,
} from "../../types";
import "./evaluators.css";

const TYPE_LABEL: Record<EvalEvaluatorType, string> = {
  llm_judge: "LLM 裁判",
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
  split_ids: string[];
};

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
    split_ids: [],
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
    split_ids: item.bindings?.map((binding) => binding.split_id) ?? [],
  };
}

/** 后端字段缺失时按空数组兜底，避免页面整体崩掉。 */
const bindingsOf = (item: EvalEvaluator) => item.bindings ?? [];
const criteriaOf = (item: EvalEvaluator) => item.criteria ?? [];
const fewShotOf = (item: EvalEvaluator) => item.few_shot ?? [];

/** 判据行编辑器：增 / 删 / 改 / 指定位置插入 / 上下移。 */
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
  const [splits, setSplits] = useState<EvalSplit[]>([]);
  const [splitsError, setSplitsError] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<"view" | "edit" | "create">("view");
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
  const drawerOpen = mode !== "view" || selected !== null;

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
    api
      .getEvalSplits()
      .then((resp) => {
        setSplits(resp.splits ?? []);
        setSplitsError("");
      })
      .catch((err) => {
        setSplits([]);
        setSplitsError(errorText(err, "读取分组失败"));
      });
  }, [reload]);

  // 详情打开时读该评估器最近的判定记录。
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

  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setSelectedId(null);
      setMode("view");
      setDraft(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  const resetDrawerState = () => {
    setFormError("");
    setActionError("");
    setFlash("");
    setPreview({ busy: false, error: "", result: null });
    setPreviewCaseId("");
    setPreviewReply("");
  };

  const openView = (item: EvalEvaluator) => {
    setSelectedId(item.id);
    setMode("view");
    setDraft(null);
    resetDrawerState();
  };

  const openCreate = () => {
    if (!list) return;
    setSelectedId(null);
    setMode("create");
    setDraft(emptyDraft(dimensions, ruleKeys));
    resetDrawerState();
  };

  const startEdit = (item: EvalEvaluator) => {
    setMode("edit");
    setDraft(draftFrom(item));
    setFormError("");
    setActionError("");
  };

  const closeDrawer = () => {
    setSelectedId(null);
    setMode("view");
    setDraft(null);
    resetDrawerState();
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
          ? await api.createEvalEvaluator({ ...payload, split_ids: draft.split_ids })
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

  const toggleBinding = async (item: EvalEvaluator, splitId: string) => {
    const bound = bindingsOf(item).some((binding) => binding.split_id === splitId);
    setBusy(`bind:${splitId}`);
    setActionError("");
    try {
      if (bound) await api.detachEvaluator(item.id, splitId);
      else await api.attachEvaluator(item.id, [...bindingsOf(item).map((binding) => binding.split_id), splitId]);
      await reload();
    } catch (err) {
      setActionError(errorText(err, "挂载失败"));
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
      if (err instanceof ApiError && err.status === 409) {
        setActionError("还挂着分组：先在「挂载分组」里取消全部勾选，再删除。");
      } else {
        setActionError(errorText(err, "删除失败"));
      }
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

  const bindCount = (item: EvalEvaluator) => bindingsOf(item).length;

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

      <section className="evl-card">
        <div className="evl-tablewrap">
          <table className="evl-table">
            <thead>
              <tr>
                <th>名称</th>
                <th>类型</th>
                <th>维度</th>
                <th>反馈键</th>
                <th>挂载分组</th>
                <th>版本</th>
                <th>状态</th>
                <th>更新时间</th>
              </tr>
            </thead>
            <tbody>
              {evaluators.map((item) => (
                <tr
                  key={item.id}
                  className={item.id === selectedId ? "is-active" : ""}
                  onClick={() => openView(item)}
                >
                  <td>
                    <span className="evl-table__name">{item.name}</span>
                  </td>
                  <td>
                    <span className={`evl-type evl-type--${item.type === "code" ? "code" : "llm"}`}>
                      {TYPE_LABEL[item.type]}
                    </span>
                  </td>
                  <td>
                    <code className="evl-key">{item.dimension || "—"}</code>
                  </td>
                  <td>
                    <code className="evl-key">{item.feedback_key}</code>
                  </td>
                  <td>
                    {bindCount(item) > 0 ? (
                      <span className="evl-dschips">
                        {bindingsOf(item).map((binding) => (
                          <span className="evl-chip" key={binding.split_id}>
                            {binding.split_name || binding.split_id}
                          </span>
                        ))}
                      </span>
                    ) : (
                      <span className="evl-muted">—</span>
                    )}
                  </td>
                  <td className="evl-table__time">v{item.version}</td>
                  <td>
                    <span className={`evl-status${item.enabled ? "" : " evl-status--off"}`}>
                      {item.enabled ? "启用" : "停用"}
                    </span>
                  </td>
                  <td className="evl-table__time">{fmtTime(item.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {loading ? <p className="evl-state">读取中…</p> : null}
        {!loading && loadError ? (
          <div className="evl-state">
            <span className="evl-error">{loadError}</span>
            <button type="button" className="evl-btn evl-btn--sm" onClick={() => void reload()}>
              重试
            </button>
          </div>
        ) : null}
        {!loading && !loadError && evaluators.length === 0 ? (
          <p className="evl-state evl-muted">还没有评估器。</p>
        ) : null}
      </section>

      {drawerOpen
        ? createPortal(
            <div
              className="evl-root evl-drawer"
              role="dialog"
              aria-modal="true"
              aria-label={mode === "create" ? "新建评估器" : mode === "edit" ? "编辑评估器" : selected?.name}
            >
              <div className="evl-drawer__mask" onClick={closeDrawer} />
              <aside className={`evl-drawer__panel${mode === "view" ? "" : " evl-drawer__panel--wide"}`}>
                <header className="evl-drawer__head">
                  <div className="evl-drawer__title">
                    <h3>{mode === "create" ? "新建评估器" : mode === "edit" ? "编辑评估器" : selected?.name}</h3>
                    {mode === "view" && selected ? (
                      <>
                        <span className={`evl-type evl-type--${selected.type === "code" ? "code" : "llm"}`}>
                          {TYPE_LABEL[selected.type]}
                        </span>
                        <span className={`evl-status${selected.enabled ? "" : " evl-status--off"}`}>
                          {selected.enabled ? "启用" : "停用"}
                        </span>
                        <span className="evl-drawer__version">v{selected.version}</span>
                      </>
                    ) : null}
                  </div>
                  <button type="button" className="evl-icon-btn" onClick={closeDrawer} aria-label="关闭">
                    ×
                  </button>
                </header>

                <div className="evl-drawer__body">
                  {mode === "view" && selected ? (
                    <>
                      <div className="evl-meta">
                        <div className="evl-meta__row">
                          <span className="evl-meta__k">反馈键</span>
                          <code className="evl-key">{selected.feedback_key}</code>
                        </div>
                        <div className="evl-meta__row">
                          <span className="evl-meta__k">维度</span>
                          <span>{selected.dimension || "—"}</span>
                        </div>
                        <div className="evl-meta__row">
                          <span className="evl-meta__k">创建人</span>
                          <span>{selected.creator || "—"}</span>
                        </div>
                        <div className="evl-meta__row">
                          <span className="evl-meta__k">更新时间</span>
                          <span className="evl-table__time">{fmtTime(selected.updated_at)}</span>
                        </div>
                        {selected.description ? (
                          <div className="evl-meta__row evl-meta__row--wide">
                            <span className="evl-meta__k">说明</span>
                            <span>{selected.description}</span>
                          </div>
                        ) : null}
                      </div>

                      <section className="evl-pane">
                        <header className="evl-pane__head">
                          <h3>{selected.type === "code" ? "规则判定" : "评分规则"}</h3>
                        </header>
                        {selected.type === "code" ? (
                          <div className="evl-pane__body">
                            <RuleInfo
                              rule={ruleKeys.find((rule) => rule.key === selected.code_key)}
                              codeKey={selected.code_key}
                            />
                          </div>
                        ) : (
                          <>
                            {selected.rubric ? (
                              <pre className="evl-rubric">{selected.rubric}</pre>
                            ) : (
                              <p className="evl-muted evl-pane__empty">还没有写评分规则。</p>
                            )}
                            <div className="evl-judge">
                              <span>
                                裁判模型 <b>{selected.judge_model || "当前默认"}</b>
                              </span>
                              <span>
                                温度 <b>{selected.judge_temperature}</b>
                              </span>
                              <span>
                                max tokens <b>{selected.judge_max_tokens}</b>
                              </span>
                            </div>
                          </>
                        )}
                      </section>

                      {selected.type === "llm_judge" ? (
                        <section className="evl-pane">
                          <header className="evl-pane__head">
                            <h3>判据</h3>
                            <span className="evl-pane__hint">
                              {criteriaOf(selected).filter((criterion) => criterion.level === "assert").length} 条判定 ·{" "}
                              {criteriaOf(selected).filter((criterion) => criterion.level !== "assert").length} 条记录
                            </span>
                          </header>
                          {criteriaOf(selected).length === 0 ? (
                            <p className="evl-muted evl-pane__empty">还没有判据。</p>
                          ) : (
                            <ul className="evl-crits">
                              {criteriaOf(selected).map((criterion, index) => (
                                <li className="evl-crit" key={index}>
                                  <span className="evl-crit__idx">{index + 1}</span>
                                  <span className="evl-crit__text">{criterion.text}</span>
                                  <span className="evl-crit__tags">
                                    <code className="evl-key">{criterion.level}</code>
                                    {criterion.critical ? (
                                      <span className="evl-flag evl-flag--critical">否决</span>
                                    ) : null}
                                    {criterion.class ? <code className="evl-key">{criterion.class}</code> : null}
                                  </span>
                                  {criterion.note ? <span className="evl-crit__note">{criterion.note}</span> : null}
                                </li>
                              ))}
                            </ul>
                          )}
                        </section>
                      ) : null}

                      {fewShotOf(selected).length > 0 ? (
                        <section className="evl-pane">
                          <header className="evl-pane__head">
                            <h3>few-shot</h3>
                            <span className="evl-pane__hint">{fewShotOf(selected).length} 条</span>
                          </header>
                          <pre className="evl-rubric">{JSON.stringify(fewShotOf(selected), null, 2)}</pre>
                        </section>
                      ) : null}

                      <section className="evl-pane">
                        <header className="evl-pane__head">
                          <h3>挂载分组</h3>
                          <span className="evl-pane__hint">{bindingsOf(selected).length} 个</span>
                          <span className="evl-pane__spacer" />
                          {canWrite ? null : <span className="evl-pane__hint">仅主管可修改</span>}
                        </header>
                        {splitsError ? <p className="evl-error evl-pane__empty">{splitsError}</p> : null}
                        {!splitsError && splits.length === 0 ? (
                          <p className="evl-muted evl-pane__empty">还没有分组。</p>
                        ) : null}
                        {splits.length > 0 ? (
                          <ul className="evl-checks">
                            {splits.map((split) => {
                              const bound = bindingsOf(selected).some(
                                (binding) => binding.split_id === split.id,
                              );
                              return (
                                <li key={split.id}>
                                  <label className={`evl-check${canWrite ? "" : " is-readonly"}`}>
                                    <input
                                      type="checkbox"
                                      checked={bound}
                                      disabled={!canWrite || busy !== ""}
                                      onChange={() => void toggleBinding(selected, split.id)}
                                    />
                                    <span className="evl-check__name">{split.name}</span>
                                    <span className="evl-muted">{split.example_count} 条</span>
                                  </label>
                                </li>
                              );
                            })}
                          </ul>
                        ) : null}
                      </section>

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
                            <button
                              type="button"
                              className="evl-btn evl-btn--sm"
                              onClick={() => void runPreview()}
                              disabled={preview.busy}
                            >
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
                                {preview.result.critical_hit ? (
                                  <span className="evl-flag evl-flag--critical">红线</span>
                                ) : null}
                                {preview.result.comment ? (
                                  <span className="evl-pv__comment">{preview.result.comment}</span>
                                ) : null}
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
                                <span className={`evl-verdict evl-verdict--${verdictTone(feedback.value)}`}>
                                  {feedback.value}
                                </span>
                                <span className="evl-fb__comment" title={feedback.comment}>
                                  {feedback.comment || "—"}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </section>
                    </>
                  ) : draft ? (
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
                            onChange={(event) =>
                              setDraft({ ...draft, type: event.target.value as EvalEvaluatorType })
                            }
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
                          <RuleInfo
                            rule={ruleKeys.find((rule) => rule.key === draft.code_key)}
                            codeKey={draft.code_key}
                          />
                        </>
                      )}

                      {mode === "create" ? (
                        <div className="evl-sec">
                          <div className="evl-sec__head">
                            <h4>挂载分组</h4>
                            <span className="evl-muted">{draft.split_ids.length} 个</span>
                          </div>
                          {splitsError ? <p className="evl-error">{splitsError}</p> : null}
                          {!splitsError && splits.length === 0 ? (
                            <p className="evl-muted">还没有分组。</p>
                          ) : null}
                          {splits.length > 0 ? (
                            <ul className="evl-checks">
                              {splits.map((split) => {
                                const checked = draft.split_ids.includes(split.id);
                                return (
                                  <li key={split.id}>
                                    <label className="evl-check">
                                      <input
                                        type="checkbox"
                                        checked={checked}
                                        onChange={() =>
                                          setDraft({
                                            ...draft,
                                            split_ids: checked
                                              ? draft.split_ids.filter((id) => id !== split.id)
                                              : [...draft.split_ids, split.id],
                                          })
                                        }
                                      />
                                      <span className="evl-check__name">{split.name}</span>
                                      <span className="evl-muted">{split.example_count} 条</span>
                                    </label>
                                  </li>
                                );
                              })}
                            </ul>
                          ) : null}
                        </div>
                      ) : null}

                      <label className="evl-check-inline">
                        <input
                          type="checkbox"
                          checked={draft.enabled}
                          onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })}
                        />
                        启用
                      </label>
                    </div>
                  ) : null}
                </div>

                <footer className="evl-drawer__foot">
                  {mode === "view" && selected ? (
                    <>
                      {actionError ? (
                        <span className="evl-error">{actionError}</span>
                      ) : flash ? (
                        <span className="evl-flash">{flash}</span>
                      ) : (
                        <span className="evl-drawer__foot-hint">更新于 {fmtTime(selected.updated_at)}</span>
                      )}
                      <span className="evl-drawer__spacer" />
                      {canWrite ? (
                        <>
                          <button
                            type="button"
                            className="evl-btn evl-btn--sm"
                            disabled={busy !== ""}
                            onClick={() => void toggleEnabled(selected)}
                          >
                            {selected.enabled ? "停用" : "启用"}
                          </button>
                          <button
                            type="button"
                            className="evl-btn evl-btn--sm"
                            disabled={busy !== ""}
                            onClick={() => startEdit(selected)}
                          >
                            编辑
                          </button>
                          <button
                            type="button"
                            className="evl-btn evl-btn--sm evl-btn--danger"
                            disabled={busy !== ""}
                            onClick={() => void remove(selected)}
                          >
                            删除
                          </button>
                        </>
                      ) : null}
                      <button type="button" className="evl-btn evl-btn--sm" onClick={closeDrawer}>
                        关闭
                      </button>
                    </>
                  ) : (
                    <>
                      {formError ? <span className="evl-error">{formError}</span> : null}
                      <span className="evl-drawer__spacer" />
                      <button type="button" className="evl-btn evl-btn--sm" onClick={closeDrawer}>
                        取消
                      </button>
                      <button
                        type="button"
                        className="evl-btn evl-btn--sm evl-btn--primary"
                        disabled={saving}
                        onClick={() => void save()}
                      >
                        {saving ? "保存中…" : mode === "create" ? "创建" : "保存"}
                      </button>
                    </>
                  )}
                </footer>
              </aside>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
