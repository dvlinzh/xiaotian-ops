// 评测体系 · 评分器：评估器定义（接 /api/eval/evaluators）。
// 一个评估器 = 一段裁判提示词 + 单一 verdict（LangSmith 式）；
// 模型裁判（llm_judge）出 verdict+comment，规则裁判（code）另有 checks 明细。
// 版式：挂在「评测集」页文件夹网格下方——两组紧凑小卡（规则 / 模型），
// 卡上直接标类型，点卡片从右侧抽屉看详情；编辑与新建也在抽屉里。
// 判分标准（四态、记账口径）只以 docs/eval-scoring-standard.md 为准，界面不单列子页。
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, loadUser } from "../../api";
import { SkeletonCards } from "../../components/ui/Skeleton";
import type {
  EvalEvaluator,
  EvalEvaluatorIn,
  EvalEvaluatorListResponse,
  EvalEvaluatorType,
  EvalRuleKey,
  JudgeModelSettings,
  ModelProvider,
} from "../../types";
import Drawer from "../components/Drawer";
import "./evaluators.css";
import { canEditPath } from "../page-roles";

const TYPE_LABEL: Record<EvalEvaluatorType, string> = {
  llm_judge: "模型评分器",
  code: "规则评分器",
};

/** 卡上的短标签：一眼分清规则裁判和模型裁判。 */
const TYPE_SHORT: Record<EvalEvaluatorType, string> = {
  llm_judge: "模型",
  code: "规则",
};

const contextTokens = (raw: string): string => {
  const text = (raw || "").trim().toLowerCase();
  const match = /^(\d+(?:\.\d+)?)\s*([km]?)$/.exec(text);
  if (!match) return "";
  const number = Number(match[1]);
  const unit = match[2];
  return String(Math.round(number * (unit === "m" ? 1_000_000 : unit === "k" ? 1000 : 1)));
};

/** 图标：花括号打勾 = 规则裁判，气泡加星 = 模型裁判。 */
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

/** 分组顺序：先规则评分器，再模型评分器。 */
const GROUPS: EvalEvaluatorType[] = ["code", "llm_judge"];

/** 裁判上下文说明，表单与详情共用一行文案。 */
const CONTEXT_HINT =
  "裁判上下文：本轮输入与对话历史 · 机器人回复 · 工具调用 · 节点轨迹 · 只读本条需要的用例字段与参考回复";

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

/** 提示词正文按句断行，避免一整段糊在一个框里。 */
function rubricLines(text: string): string[] {
  return text
    .replace(/\s*([①②③④⑤⑥⑦⑧⑨⑩])/g, "\n$1")
    .split(/\n+/)
    .flatMap((line) => line.match(/[^。]+。?/g) ?? [line])
    .map((line) => line.trim())
    .filter(Boolean);
}

/** 表单草稿：数字字段先存字符串，保存时再校验。 */
type Draft = {
  name: string;
  feedback_key: string;
  description: string;
  type: EvalEvaluatorType;
  rubric: string;
  judge_model: string;
  judge_model_profile_id: number;
  judge_temperature: string;
  judge_max_tokens: string;
  judge_context_window: string;
  judge_top_k: string;
  judge_reasoning_effort: string;
  code_key: string;
  dataset_ids: string[];
  level: "assert" | "metric";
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
    judge_model_profile_id: 0,
    judge_temperature: "0",
    judge_max_tokens: "2500",
    judge_context_window: "",
    judge_top_k: "",
    judge_reasoning_effort: "",
    code_key: ruleKeys[0]?.key ?? "",
    dataset_ids: [],
    level: "assert",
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
    judge_model_profile_id: item.judge_model_profile_id ?? 0,
    judge_temperature: String(item.judge_temperature),
    judge_max_tokens: String(item.judge_max_tokens),
    judge_context_window:
      item.judge_context_window == null ? "" : String(item.judge_context_window),
    judge_top_k: item.judge_top_k == null ? "" : String(item.judge_top_k),
    judge_reasoning_effort: item.judge_reasoning_effort ?? "",
    code_key: item.code_key,
    dataset_ids: [...(item.dataset_ids ?? [])],
    level: item.level,
  };
}

/** 规则详情用的人话说明；不把内部规则键和 assert/metric 直接露给用户。 */
const RULE_WHAT: Record<string, string> = {
  rule_tool_usage: "用例要求必用的工具，是否都调用了；要求禁用的工具，是否都没调用。",
  rule_cite_policies: "回复是否引用了用例配置的制度。",
  rule_keywords: "回复是否包含用例配置的关键词。",
};

const RULE_WHEN: Record<string, string> = {
  rule_cite_policies: "用例配了制度才判，没配就跳过。",
  rule_keywords: "用例配了关键词才判，没配就跳过。",
};

/** 一条内置规则的只读说明：具体判什么 / 什么时候判。 */
function RuleFacts({ rule, codeKey }: { rule: EvalRuleKey | undefined; codeKey: string }) {
  if (!codeKey) return <p className="evl-muted">还没有选内置规则。</p>;
  if (!rule) return <p className="evl-muted">这条规则暂时没有说明。</p>;
  return (
    <div className="evl-rule">
      <p className="evl-rule__what">{RULE_WHAT[rule.key] ?? rule.name}</p>
      <p className="evl-rule__when">
        <span>什么时候判</span>
        {RULE_WHEN[rule.key] ?? "每轮都判。"}
      </p>
    </div>
  );
}

export default function Evaluators({ embedded = false }: { embedded?: boolean }) {
  // 按「评测体系」的编辑权限判断；只看权限的账号不出现新建、编辑、停用、删除。
  const canWrite = canEditPath(loadUser(), "/admin/evaluators");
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

  // 判分口径：全部启用的评分器都参与每一道题，不按评测集挂载。
  const [providers, setProviders] = useState<ModelProvider[]>([]);

  // 默认裁判模型：不在页头单独设置；每条评估器没填时按这里显示的默认值运行。
  const [judgeModel, setJudgeModel] = useState<JudgeModelSettings | null>(null);

  const evaluators = list?.evaluators ?? [];
  const ruleKeys = list?.rule_keys ?? [];
  const selected = selectedId ? evaluators.find((item) => item.id === selectedId) ?? null : null;
  // 抽屉开着：选中了评估器（详情 / 编辑），或正在新建。
  const modalOpen = selectedId !== null || mode === "create";

  const reload = useCallback(async () => {
    try {
      const resp = await api.getEvalEvaluators();
      setList(resp);
      setLoadError("");
    } catch (err) {
      setLoadError(errorText(err, "读取评分器失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    api
      .getModelProviders()
      .then(setProviders)
      .catch(() => setProviders([]));
  }, []);

  // 默认裁判模型（只读展示）：每条评估器没填时按它运行。
  useEffect(() => {
    api
      .getJudgeModelSettings()
      .then(setJudgeModel)
      .catch(() => setJudgeModel(null));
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

  // 抽屉按 Esc 关闭：编辑态先回详情，其余直接关。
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

  /** 点卡片：开右侧抽屉看详情。 */
  const show = (id: string) => {
    setSelectedId(id);
    setMode("view");
    setDraft(null);
    setFormError("");
    clearAlerts();
  };

  /** 关抽屉，回卡片网格。 */
  const closeModal = () => {
    setSelectedId(null);
    setMode("view");
    setDraft(null);
    setFormError("");
    clearAlerts();
  };

  /** 从某组的新建入口进入：类型按所在组定。 */
  const openCreate = (type: EvalEvaluatorType) => {
    if (!list) return;
    setSelectedId(null);
    setMode("create");
    setDraft({ ...emptyDraft(ruleKeys), type });
    setFormError("");
    clearAlerts();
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
    // 指标是内部唯一标识，不再让用户填；新建时自动生成，编辑时沿用原值。
    const feedbackKey =
      draft.feedback_key.trim() ||
      `eval_${draft.type}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
    const isLlm = draft.type === "llm_judge";
    if (!isLlm && !draft.code_key) {
      setFormError("选一条内置规则");
      return;
    }
    const badNumber = (raw: string) => raw.trim() !== "" && !Number.isFinite(Number(raw));
    if (
      isLlm &&
      (badNumber(draft.judge_temperature) ||
        badNumber(draft.judge_max_tokens) ||
        badNumber(draft.judge_context_window) ||
        badNumber(draft.judge_top_k))
    ) {
      setFormError("裁判温度、max tokens、上下文窗口和 top_k 需要填数字");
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
      judge_model_profile_id: isLlm ? draft.judge_model_profile_id || 0 : null,
      judge_temperature: isLlm ? numberOrUndefined(draft.judge_temperature) : undefined,
      judge_max_tokens: isLlm ? numberOrUndefined(draft.judge_max_tokens) : undefined,
      judge_context_window: isLlm
        ? numberOrUndefined(draft.judge_context_window)
        : undefined,
      judge_top_k: isLlm ? numberOrUndefined(draft.judge_top_k) : undefined,
      judge_reasoning_effort: isLlm
        ? ((draft.judge_reasoning_effort || null) as EvalEvaluatorIn["judge_reasoning_effort"])
        : undefined,
      code_key: isLlm ? "" : draft.code_key,
      dataset_ids: draft.dataset_ids,
      level: draft.level,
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
    if (!window.confirm(`删掉评分器「${item.name}」？`)) return;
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

  /** 紧凑卡片网格：两组分开，卡上带类型标签，名称和版本/档位两行说完。 */
  const renderGrid = () => {
    if (loading) return <SkeletonCards count={6} label="正在读取评分器" />;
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
    if (evaluators.length === 0 && !canWrite) return <p className="evl-state">还没有评分器。</p>;
    return (
      <>
        {GROUPS.map((group) => {
          const rows = evaluators.filter((item) => item.type === group);
          if (rows.length === 0 && !canWrite) return null;
          return (
            <section className={`evl-group evl-group--${group === "code" ? "code" : "llm"}`} key={group}>
              <div className="evl-group__head">
                <span className="evl-group__icon" aria-hidden="true">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.7"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    {TYPE_ICON[group]}
                  </svg>
                </span>
                <h2 className="evl-group__title">{TYPE_LABEL[group]}</h2>
                <span className="evl-group__count">{rows.length}</span>
                {canWrite ? (
                  <button type="button" className="evl-group__new" onClick={() => openCreate(group)}>
                    ＋ 新建
                  </button>
                ) : null}
              </div>
              <div className="evl-cards">
                {rows.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`evl-mini evl-mini--${item.type === "code" ? "code" : "llm"}${
                      item.enabled ? "" : " is-off"
                    }`}
                    title={item.description || item.name}
                    onClick={() => show(item.id)}
                  >
                    <span className="evl-mini__glyph" aria-hidden="true">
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
                    <span className="evl-mini__text">
                      <span className="evl-mini__name">{item.name}</span>
                      <span className="evl-mini__meta">
                        <span className={`evl-kind evl-kind--${item.type === "code" ? "code" : "llm"}`}>
                          {TYPE_SHORT[item.type]}
                        </span>
                        <span className="evl-num">v{item.version}</span>
                        <span aria-hidden="true">·</span>
                        <span className={item.level === "metric" ? "" : "evl-mini__gate"}>
                          {item.level === "metric" ? "记录项" : "门禁"}
                        </span>
                        {item.enabled ? null : (
                          <>
                            <span aria-hidden="true">·</span>
                            <span className="evl-mini__off">停用</span>
                          </>
                        )}
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          );
        })}
      </>
    );
  };

  const renderDetail = (item: EvalEvaluator) => {
    return (
      <>
        {actionError ? <p className="evl-error">{actionError}</p> : null}
        {!actionError && flash ? <p className="evl-flash">{flash}</p> : null}

        {item.description ? <p className="evl-desc">{item.description}</p> : null}

        <dl className="evl-facts">
          <div className="evl-fact">
            <dt>创建人</dt>
            <dd>{item.creator || "—"}</dd>
          </div>
          <div className="evl-fact">
            <dt>更新于</dt>
            <dd className="evl-num">{fmtTime(item.updated_at)}</dd>
          </div>
          <div className="evl-fact">
            <dt>判定档位</dt>
            <dd>{item.level === "metric" ? "记录项（不影响通过）" : "门禁（影响通过）"}</dd>
          </div>
          <div className="evl-fact">
            <dt>判分范围</dt>
            <dd>{item.enabled ? "全部评测集" : "停用中，不参与判分"}</dd>
          </div>
          {item.type === "llm_judge" ? (
            <div className="evl-fact evl-fact--wide">
              <dt>裁判参数</dt>
              <dd>
                {item.judge_model_profile_id
                  ? `${item.judge_model || "模型配置"} · 本条覆盖`
                  : item.judge_model
                    ? `${item.judge_model} · 本条覆盖`
                    : `${judgeModel?.effective_model || "默认模型"} · 未单独配置`}
                {" · "}温度 {item.judge_temperature} · {item.judge_max_tokens} tokens
              </dd>
            </div>
          ) : null}
        </dl>

        <section className="evl-sec">
          <h3 className="evl-sec__title">判什么</h3>
          {item.type === "code" ? (
            <RuleFacts rule={ruleKeys.find((rule) => rule.key === item.code_key)} codeKey={item.code_key} />
          ) : (
            <>
              {item.rubric ? (
                <div className="evl-rubric">
                  {rubricLines(item.rubric).map((line, index) => (
                    <p key={index}>{line}</p>
                  ))}
                </div>
              ) : (
                <p className="evl-muted">还没有写提示词。</p>
              )}
            </>
          )}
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
            {isLlm ? (
              <label className="adm-field">
                <span className="adm-field__label">判定档位</span>
                <select
                  className="adm-input"
                  value={draft.level}
                  onChange={(event) =>
                    setDraft({ ...draft, level: event.target.value as Draft["level"] })
                  }
                >
                  <option value="assert">门禁（影响通过）</option>
                  <option value="metric">记录项（只记录）</option>
                </select>
              </label>
            ) : null}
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
                <span className="adm-field__label">模型配置</span>
                <select
                  className="adm-input"
                  value={draft.judge_model_profile_id}
                  onChange={(event) => {
                    const id = Number(event.target.value) || 0;
                    const owner = providers.find((item) =>
                      item.models.some((entry) => entry.id === id),
                    );
                    const entry = owner?.models.find((item) => item.id === id);
                    setDraft({
                      ...draft,
                      judge_model_profile_id: id,
                      judge_model: entry?.model ?? draft.judge_model,
                      judge_context_window: entry?.context_window
                        ? contextTokens(entry.context_window)
                        : draft.judge_context_window,
                      judge_top_k: entry?.top_k == null ? "" : String(entry.top_k),
                      judge_reasoning_effort: entry?.reasoning_effort ?? "",
                    });
                  }}
                >
                  <option value={0}>手动填写模型名</option>
                  {providers.map((owner) =>
                    owner.models.length ? (
                      <optgroup key={owner.id} label={owner.name}>
                        {owner.models.map((entry) => (
                          <option key={entry.id} value={entry.id}>
                            {entry.name === entry.model
                              ? entry.model
                              : `${entry.name} · ${entry.model}`}
                          </option>
                        ))}
                      </optgroup>
                    ) : null,
                  )}
                </select>
              </label>
              <label className="adm-field">
                <span className="adm-field__label">裁判模型</span>
                <input
                  className="adm-input"
                  value={draft.judge_model}
                  disabled={draft.judge_model_profile_id > 0}
                  placeholder={`留空使用默认模型（${judgeModel?.effective_model || "当前默认"}）`}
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
              <label className="adm-field">
                <span className="adm-field__label">上下文窗口</span>
                <input
                  className="adm-input"
                  type="number"
                  min="0"
                  placeholder="留空跟随全局"
                  value={draft.judge_context_window}
                  onChange={(event) =>
                    setDraft({ ...draft, judge_context_window: event.target.value })
                  }
                />
              </label>
              <label className="adm-field">
                <span className="adm-field__label">top_k</span>
                <input
                  className="adm-input"
                  type="number"
                  min="0"
                  max="1000"
                  placeholder="留空默认"
                  value={draft.judge_top_k}
                  onChange={(event) => setDraft({ ...draft, judge_top_k: event.target.value })}
                />
              </label>
              <label className="adm-field">
                <span className="adm-field__label">思考强度</span>
                <select
                  className="adm-input"
                  value={draft.judge_reasoning_effort}
                  onChange={(event) =>
                    setDraft({ ...draft, judge_reasoning_effort: event.target.value })
                  }
                >
                  <option value="">跟随全局</option>
                  <option value="off">关闭</option>
                  <option value="low">低</option>
                  <option value="medium">中</option>
                  <option value="high">高</option>
                </select>
              </label>
            </div>
          </section>
        ) : null}

      </>
    );
  };

  /** 抽屉：详情 / 表单都收在这里，卡片网格留在底层。 */
  const renderModal = () => {
    if (!selected && mode !== "create") return null;
    const isForm = mode === "create" || mode === "edit";
    return (
      <Drawer
        onClose={closeModal}
        width="wide"
        closeOnEsc={false}
        className="evl-drawer"
        bodyClassName="evl-modal__body"
        title={mode === "create" ? "新建评分器" : mode === "edit" ? "编辑评分器" : selected?.name}
        titleExtra={
          selected ? (
            <div className="evl-modal__tags">
              <span className={`evl-type evl-type--${selected.type === "code" ? "code" : "llm"}`}>
                {TYPE_LABEL[selected.type]}
              </span>
              <span className={`evl-status${selected.enabled ? "" : " evl-status--off"}`}>
                {selected.enabled ? "启用" : "停用"}
              </span>
              <span className="evl-num">v{selected.version}</span>
            </div>
          ) : null
        }
        footer={
          isForm ? (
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
          ) : null
        }
      >
        {isForm ? renderForm() : selected ? renderDetail(selected) : null}
      </Drawer>
    );
  };

  return (
    <section className={`evl-block${embedded ? " evl-block--embedded" : ""}`}>
      {embedded ? null : (
        <header className="adm-page-head adm-page-head--rule">
          <div className="evl-head__copy">
            <h1 className="adm-page-title">评分器</h1>
          </div>
        </header>
      )}

      {renderGrid()}
      {renderModal()}
    </section>
  );
}
