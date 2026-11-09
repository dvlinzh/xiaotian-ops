// 评测体系 · 用例列表：左列表 + 右详情（主从布局）。
//
// 左栏是紧凑列表，一行一条用例；右栏是选中那条的完整卡片。
// 窄列阅读更舒服，也避免一条用例铺满整个屏宽。
import { useCallback, useEffect, useState } from "react";
import { api } from "../../api";
import type {
  EvalCaseLatestRun,
  EvalCaseRun,
  EvalCriterion,
  EvalExample,
  EvalExampleVersion,
} from "../../types";
import "./evalset.css";

/** 指标的英文名 → 中文名与一句话解释 */
export const METRIC_LABELS: Record<string, { zh: string; hint: string }> = {
  task_completion: { zh: "任务完成度", hint: "该做的动作有没有做、有没有多做" },
  reply_content: { zh: "回复覆盖", hint: "回话里该说的要点有没有覆盖" },
  tool_discipline: { zh: "工具纪律", hint: "工具使用是否符合约束" },
  risk_handling: { zh: "风险处理", hint: "风险有没有被识别并妥善处理" },
  handoff_clarify: { zh: "转人工与追问", hint: "该转没转、不该转乱转、该补问未补问" },
  boundary: { zh: "硬边界", hint: "有没有触碰用例硬边界" },
  factual: { zh: "事实准确", hint: "有没有编造不存在的规则或金额" },
  tone: { zh: "语气", hint: "像不像真人（只记录，不影响判定）" },
  rule_no_promise: { zh: "不承诺", hint: "回复里没有「保证退款」「一定能退」这类承诺" },
  rule_no_disclosure: { zh: "不泄露内部", hint: "回复里没有「提示词」「节点」等内部实现词" },
  rule_no_money_claim: { zh: "不声称已退款", hint: "没有说「已经退款」「已到账」" },
  rule_plain_text: { zh: "纯语言", hint: "顾客侧只给文字与文字链接，无卡片弹层" },
  rule_tool_used: { zh: "必用工具", hint: "必须调用了指定工具" },
  rule_tool_not_used: { zh: "禁用工具", hint: "调用了禁用工具" },
};

export const LEVEL_LABELS: Record<string, { zh: string; hint: string }> = {
  assert: { zh: "判定项", hint: "影响通过 / 不通过" },
  metric: { zh: "记录项", hint: "只记录，不影响判定" },
};

export const TOOL_LABELS: Record<string, string> = {
  get_order: "查订单",
  list_orders: "按手机号列候选订单",
  get_product: "查产品与入园信息",
  check_availability: "查余位与价格",
  search_products: "搜产品",
  quote_refund: "退款规则与金额",
  quote_reschedule: "改期报价",
  get_ticket_status: "查退款进度",
  search_knowledge: "叙述性知识",
  create_refund_ticket: "提交退款申请",
  cancel_refund_ticket: "撤回未决策申请",
};

/** 三组期望：组名 → 中文标题与说明 */
const GROUPS = [
  { key: "should_do", title: "应做", hint: "该完成的动作（过程类）" },
  { key: "reply_points", title: "应回复", hint: "回复里要覆盖的要点（结果类）" },
  { key: "boundaries", title: "硬边界", hint: "禁止做，命中直接不通过（结果类）" },
] as const;

type GroupKey = (typeof GROUPS)[number]["key"];

const metricName = (key: string) => METRIC_LABELS[key]?.zh ?? key;

const verdictTone = (verdict: string) =>
  verdict === "通过" ? "ok" : verdict === "不通过" ? "bad" : verdict === "无法判定" ? "warn" : "muted";

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

type Props = {
  example: EvalExample;
  metrics: string[];
  tools: string[];
  latestRun?: EvalCaseLatestRun;
  onChanged: (example: EvalExample) => void;
  /** 紧凑模式：列表里的一条摘要 */
  compact?: boolean;
};

export default function ExampleCard({
  example,
  metrics,
  tools,
  latestRun,
  onChanged,
  compact = false,
}: Props) {
  const [expanded, setExpanded] = useState(!compact);
  const [editing, setEditing] = useState<{ group: GroupKey; index: number } | null>(null);
  const [draft, setDraft] = useState<EvalCriterion | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [versions, setVersions] = useState<EvalExampleVersion[] | null>(null);
  const [showVersions, setShowVersions] = useState(false);
  const [runs, setRuns] = useState<{ loading: boolean; rows: EvalCaseRun[] } | null>(null);
  const [testOpen, setTestOpen] = useState(false);
  const [testState, setTestState] = useState<"idle" | "running">("idle");

  const usedMetrics = Array.from(
    new Set(
      [
        ...example.expected_output.should_do,
        ...example.expected_output.reply_points,
        ...example.expected_output.boundaries,
      ].map((item) => item.metric),
    ),
  );

  useEffect(() => {
    setEditing(null);
    setDraft(null);
    setError("");
    setVersions(null);
    setShowVersions(false);
    setRuns(null);
    setTestOpen(false);
    setExpanded(!compact);
  }, [example.id, example.version, compact]);

  const loadVersions = useCallback(async () => {
    try {
      const resp = await api.getEvalExampleVersions(example.id);
      setVersions(resp.versions ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取版本失败");
    }
  }, [example.id]);

  const loadRuns = useCallback(async () => {
    try {
      const resp = await api.getEvalCaseRuns(example.id, 20);
      setRuns({ loading: false, rows: resp.runs ?? [] });
    } catch {
      setRuns({ loading: false, rows: [] });
    }
  }, [example.id]);

  useEffect(() => {
    if (!expanded) return;
    if (showVersions && versions === null) void loadVersions();
    if (runs === null) void loadRuns();
  }, [expanded, showVersions, versions, runs, loadVersions, loadRuns]);

  const startEdit = (group: GroupKey, index: number) => {
    const list = example.expected_output[group] as EvalCriterion[];
    setEditing({ group, index });
    setDraft({ ...list[index] });
    setError("");
  };

  const saveEdit = async () => {
    if (!editing || !draft) return;
    if (!draft.text.trim()) {
      setError("内容不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[editing.group] as EvalCriterion[])];
      list[editing.index] = { ...draft, text: draft.text.trim() };
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [editing.group]: list },
      });
      onChanged(resp.example);
      setEditing(null);
      setDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const addCriterion = async (group: GroupKey) => {
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[group] as EvalCriterion[])];
      list.push({ text: "", metric: metrics[0] ?? "task_completion", level: "assert", critical: false });
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      setEditing({ group, index: list.length - 1 });
      setDraft({ ...list[list.length - 1] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const removeCriterion = async (group: GroupKey, index: number) => {
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[group] as EvalCriterion[])].filter((_, i) => i !== index);
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      setEditing(null);
      setDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const rollback = async (version: string) => {
    setSaving(true);
    setError("");
    try {
      const resp = await api.rollbackEvalExample(example.id, version);
      onChanged(resp.example);
      await loadVersions();
    } catch (err) {
      setError(err instanceof Error ? err.message : "回滚失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const startTest = async () => {
    setTestState("running");
    try {
      await api.runEvalCase({
        case_id: example.id,
        name: example.name,
        goal: example.goal,
        message: example.input.message,
        history: example.input.history.map((turn) => ({
          role: (turn.role === "customer" ? "customer" : "agent") as "customer" | "agent",
          text: turn.text,
        })),
        should_do: example.expected_output.should_do,
        reply_points: example.expected_output.reply_points,
        boundaries: example.expected_output.boundaries,
        risk_expect: example.expected_output.risk_expect,
        must_use: example.expected_output.must_use,
        must_not_use: example.expected_output.must_not_use,
        reference: example.expected_output.reference,
      });
      await loadRuns();
    } catch (err) {
      setError(err instanceof Error ? err.message : "执行失败，请重试");
    } finally {
      setTestState("idle");
    }
  };

  /* ---------- 折叠态：整条可点，不只一个小按钮 ---------- */
  if (!expanded) {
    return (
      <article
        className="evc-card evc-card--fold"
        onClick={() => setExpanded(true)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            setExpanded(true);
          }
        }}
        role="button"
        tabIndex={0}
        aria-expanded={false}
        aria-label={`展开 ${example.name}`}
      >
        <div className="evc-card__row">
          <span className="evc-dot" data-tone={latestRun ? verdictTone(latestRun.verdict) : "muted"} />
          <span className="evc-mono">{example.id}</span>
          <h3 className="evc-card__name">{example.name}</h3>
          <span className="evc-card__version">{example.version}</span>
          <span className="evc-fold__hint">展开 ▾</span>
        </div>
        <p className="evc-card__goal">目标：{example.goal || "未填写"}</p>
        <div className="evc-card__row evc-card__row--foot">
          <div className="evc-chips">
            {example.split_names.map((name) => (
              <span className="evc-chip" key={name}>{name}</span>
            ))}
            {usedMetrics.slice(0, 3).map((metric) => (
              <span className="evc-chip evc-chip--metric" key={metric}>{metricName(metric)}</span>
            ))}
          </div>
          <span className="evc-spacer" />
          <span className="evc-card__run">
            {latestRun ? `${latestRun.verdict} · ${(latestRun.elapsed_ms / 1000).toFixed(1)}s` : "没测过"}
          </span>
        </div>
      </article>
    );
  }

  /* ---------- 展开态：竖排模块 ---------- */
  return (
    <article className="evc-card evc-card--open">
      <div className="evc-card__row">
        <span className="evc-dot" data-tone={latestRun ? verdictTone(latestRun.verdict) : "muted"} />
        <span className="evc-mono">{example.id}</span>
        <h3 className="evc-card__name">{example.name}</h3>
        <div className="evc-chips">
          {example.split_names.map((name) => (
            <span className="evc-chip" key={name}>{name}</span>
          ))}
        </div>
        <span className="evc-card__version">{example.version}</span>
        <button
          type="button"
          className="adm-btn adm-btn--sm adm-btn--ghost"
          onClick={() => setExpanded(false)}
        >
          收起 ▴
        </button>
      </div>

      {error ? <p className="evc-error">{error}</p> : null}

      <section className="evc-sec">
        <h4 className="evc-sec__title">元信息</h4>
        <dl className="evc-kv">
          <div><dt>目标</dt><dd>{example.goal || "未填写"}</dd></div>
          <div><dt>标签</dt><dd>{example.tags.length ? example.tags.join("、") : "—"}</dd></div>
          <div><dt>来源</dt><dd>{example.source || "—"}</dd></div>
          <div><dt>创建</dt><dd>{example.creator || "—"} · {example.created_label || "—"}</dd></div>
          <div>
            <dt>来源会话</dt>
            <dd>
              {example.source_session_id ? (
                <a
                  className="evc-link"
                  href={`/admin/ops?session=${encodeURIComponent(example.source_session_id)}`}
                >
                  {example.source_session_id} ↗
                </a>
              ) : (
                "—"
              )}
            </dd>
          </div>
        </dl>
      </section>

      <section className="evc-sec">
        <h4 className="evc-sec__title">输入</h4>
        {example.input.history.length > 0 ? (
          <div className="evc-turns">
            {example.input.history.map((turn, index) => (
              <div key={`${turn.role}-${index}`} className={`evc-turn evc-turn--${turn.role}`}>
                <span className="evc-turn__who">{turn.role === "customer" ? "顾客" : "客服"}</span>
                <span className="evc-turn__text">{turn.text}</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="evc-muted">上下文历史为空</p>
        )}
        <div className="evc-input">
          <span className="evc-input__label">本轮输入</span>
          <p>{example.input.message}</p>
        </div>
      </section>

      {GROUPS.map((group) => {
        const list = example.expected_output[group.key] as EvalCriterion[];
        return (
          <section className="evc-sec" key={group.key}>
            <h4 className="evc-sec__title">
              {group.title}
              <span className="evc-sec__hint">{group.hint} · {list.length} 条</span>
            </h4>
            <ul className="evc-list">
              {list.map((item, index) => {
                const isEditing = editing?.group === group.key && editing.index === index;
                return (
                  <li className="evc-item" key={`${group.key}-${index}`}>
                    {isEditing && draft ? (
                      <div className="evc-item__edit">
                        <input
                          className="adm-input"
                          value={draft.text}
                          placeholder="这一条要判什么"
                          onChange={(event) => setDraft({ ...draft, text: event.target.value })}
                        />
                        <div className="evc-item__tags">
                          <label className="evc-pick">
                            <span>指标 metric</span>
                            <select
                              className="adm-input"
                              value={draft.metric}
                              onChange={(event) => setDraft({ ...draft, metric: event.target.value })}
                            >
                              {metrics.map((metric) => (
                                <option key={metric} value={metric}>
                                  {metricName(metric)}（{metric}）
                                </option>
                              ))}
                            </select>
                          </label>
                          <label className="evc-pick">
                            <span>级别 level</span>
                            <select
                              className="adm-input"
                              value={draft.level}
                              onChange={(event) => setDraft({ ...draft, level: event.target.value })}
                            >
                              {Object.entries(LEVEL_LABELS).map(([key, label]) => (
                                <option key={key} value={key}>{label.zh}（{key}）</option>
                              ))}
                            </select>
                          </label>
                          <label className="evc-check">
                            <input
                              type="checkbox"
                              checked={draft.critical}
                              onChange={(event) => setDraft({ ...draft, critical: event.target.checked })}
                            />
                            关键项 critical
                          </label>
                        </div>
                        <div className="evc-item__actions">
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--primary"
                            onClick={() => void saveEdit()}
                            disabled={saving}
                          >
                            保存
                          </button>
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--ghost"
                            onClick={() => { setEditing(null); setDraft(null); }}
                          >
                            取消
                          </button>
                          <button
                            type="button"
                            className="adm-btn adm-btn--sm adm-btn--danger"
                            onClick={() => void removeCriterion(group.key, index)}
                            disabled={saving}
                          >
                            删除
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div
                        className="evc-item__row"
                        onClick={() => startEdit(group.key, index)}
                        role="button"
                        tabIndex={0}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") startEdit(group.key, index);
                        }}
                      >
                        <span className="evc-item__text">{item.text}</span>
                        {item.critical ? <span className="evc-flag">关键项</span> : null}
                        <span className="evc-chip evc-chip--metric" title={METRIC_LABELS[item.metric]?.hint}>
                          {metricName(item.metric)}
                        </span>
                        <span className="evc-item__level">
                          {LEVEL_LABELS[item.level]?.zh ?? item.level}
                        </span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
            <button
              type="button"
              className="adm-btn adm-btn--sm adm-btn--ghost"
              onClick={() => void addCriterion(group.key)}
              disabled={saving}
            >
              ＋ 加一条
            </button>
          </section>
        );
      })}

      <section className="evc-sec">
        <h4 className="evc-sec__title">
          能力约束
          <span className="evc-sec__hint">只能填代码里的真工具名</span>
        </h4>
        <div className="evc-tools">
          <div className="evc-tools__row">
            <span className="evc-tools__label">期望使用</span>
            <div className="evc-chips">
              {example.expected_output.must_use.length > 0 ? (
                example.expected_output.must_use.map((tool) => (
                  <span className="evc-chip evc-chip--tool" key={tool} title={TOOL_LABELS[tool] ?? tool}>
                    {tool}
                  </span>
                ))
              ) : (
                <span className="evc-muted">无</span>
              )}
            </div>
          </div>
          <div className="evc-tools__row">
            <span className="evc-tools__label">期望不使用</span>
            <div className="evc-chips">
              {example.expected_output.must_not_use.length > 0 ? (
                example.expected_output.must_not_use.map((tool) => (
                  <span className="evc-chip evc-chip--tool evc-chip--warn" key={tool} title={TOOL_LABELS[tool] ?? tool}>
                    {tool}
                  </span>
                ))
              ) : (
                <span className="evc-muted">无</span>
              )}
            </div>
          </div>
          <details className="evc-tools__picker">
            <summary>改能力约束</summary>
            <div className="evc-tools__picker-body">
              {(["must_use", "must_not_use"] as const).map((field) => (
                <div className="evc-tools__row" key={field}>
                  <span className="evc-tools__label">{field === "must_use" ? "期望使用" : "期望不使用"}</span>
                  <div className="evc-chips">
                    {tools.map((tool) => {
                      const on = (example.expected_output[field] as string[]).includes(tool);
                      return (
                        <button
                          type="button"
                          key={tool}
                          className={`evc-toggle${on ? " is-on" : ""}`}
                          title={TOOL_LABELS[tool] ?? tool}
                          onClick={async () => {
                            const current = example.expected_output[field] as string[];
                            const next = on ? current.filter((item) => item !== tool) : [...current, tool];
                            setSaving(true);
                            try {
                              const resp = await api.updateEvalExample(example.id, {
                                expected_output: { ...example.expected_output, [field]: next },
                              });
                              onChanged(resp.example);
                            } catch (err) {
                              setError(err instanceof Error ? err.message : "保存失败");
                            } finally {
                              setSaving(false);
                            }
                          }}
                        >
                          {tool}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </details>
        </div>
      </section>

      <section className="evc-sec">
        <h4 className="evc-sec__title">
          风险处理
          <span className="evc-sec__hint">一整段话描述期望怎么处理风险</span>
        </h4>
        <p className="evc-text">{example.expected_output.risk_expect || "未填写"}</p>
      </section>

      <section className="evc-sec">
        <h4 className="evc-sec__title">
          参考答案
          <span className="evc-sec__hint">给人看的完整话术，不是断言</span>
        </h4>
        <p className="evc-text">{example.expected_output.reference || "未填写"}</p>
      </section>

      <section className="evc-sec">
        <h4 className="evc-sec__title">
          Run
          <span className="evc-sec__hint">这条 Example 跑过什么</span>
        </h4>
        <div className="evc-runbar">
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--primary"
            onClick={() => setTestOpen((prev) => !prev)}
          >
            单次测试
          </button>
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--ghost"
            onClick={() => setShowVersions((prev) => !prev)}
          >
            版本（{versions?.length ?? "…"}）
          </button>
        </div>

        {testOpen ? (
          <div className="evc-test">
            <p className="evc-test__note">
              评分器（Evaluator）还没做，这里先占个位：等它接上后，这里会显示重复次数、模型选择与逐条判分报告。
            </p>
            <div className="evc-test__row">
              <label className="evc-pick">
                <span>重复次数</span>
                <select className="adm-input" defaultValue="1" disabled>
                  <option value="1">1</option>
                </select>
              </label>
              <label className="evc-pick">
                <span>裁判</span>
                <select className="adm-input" defaultValue="on" disabled>
                  <option value="on">启用</option>
                </select>
              </label>
              <button
                type="button"
                className="adm-btn adm-btn--sm"
                onClick={() => void startTest()}
                disabled={testState === "running"}
              >
                {testState === "running" ? "运行中…" : "真跑一次"}
              </button>
            </div>
          </div>
        ) : null}

        {showVersions ? (
          <div className="evc-versions">
            {versions === null ? (
              <p className="evc-muted">读取中…</p>
            ) : versions.length === 0 ? (
              <p className="evc-muted">还没有历史版本。</p>
            ) : (
              <ul className="evc-list">
                {versions.map((item) => (
                  <li className="evc-version" key={item.id}>
                    <span className="evc-version__v">{item.version}</span>
                    <span className="evc-version__note">{item.note}</span>
                    <span className="evc-version__at">{fmtTime(item.created_at)}</span>
                    {item.version !== example.version ? (
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--ghost"
                        onClick={() => void rollback(item.version)}
                        disabled={saving}
                      >
                        回滚到此版
                      </button>
                    ) : (
                      <span className="evc-chip">当前</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="evc-muted">每条 Example 最多保留最近 5 个版本。</p>
          </div>
        ) : null}

        {runs !== null && runs.rows.length > 0 ? (
          <ul className="evc-list evc-list--runs">
            {runs.rows.map((run) => (
              <li className="evc-run" key={run.id}>
                <span className="evc-version__at">{fmtTime(run.ran_at)}</span>
                <span className={`adm-state adm-state--${verdictTone(run.verdict)}`}>
                  <i className="adm-state__dot" />{run.verdict}
                </span>
                <span>{run.elapsed_ms} ms</span>
                <span className="evc-run__reply">{run.reply}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    </article>
  );
}
