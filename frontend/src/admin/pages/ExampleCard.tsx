// 评测体系 · Example 卡片：一张卡 = 输入 + 期望 + 元信息。
//
// 展开后两列排：左边是输入与说明，右边是期望与判据，底部是 Run 与版本。
// 每条期望带三个标签：指标 metric（归哪个指标）、级别 level（影不影响判定）、
// 关键项 critical（是否否决项）。点条目就地改；「加一条」先在本页起草，
// 保存时才落库，不会给库里留下空条目。
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../../api";
import type {
  EvalCaseLatestRun,
  EvalCaseRun,
  EvalCapability,
  EvalCriterion,
  EvalExample,
  EvalExampleVersion,
  EvalSplit,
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

/** 三组期望：组名 → 中文标题与说明 */
const GROUPS = [
  { key: "should_do", title: "应做" },
  { key: "reply_points", title: "应回复" },
  { key: "boundaries", title: "硬边界" },
] as const;

type GroupKey = (typeof GROUPS)[number]["key"];

const metricName = (key: string) => METRIC_LABELS[key]?.zh ?? key;

const verdictTone = (verdict: string) =>
  verdict === "通过" ? "ok" : verdict === "不通过" ? "bad" : verdict === "无法判定" ? "warn" : "muted";

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

/* ---------- 版本对比：把快照拍平成可比较的行 ---------- */

type DiffRow = { label: string; before: string; after: string };

const criterionText = (value: unknown): string =>
  Array.isArray(value)
    ? value
        .map((item) =>
          item && typeof item === "object"
            ? String((item as { text?: string }).text ?? "")
            : String(item ?? ""),
        )
        .filter(Boolean)
        .join("；")
    : "";

const plainText = (value: unknown): string =>
  Array.isArray(value) ? value.map((item) => String(item)).join("、") : String(value ?? "");

/** 由快照与当前内容算出差异：只列出真正变了的字段。 */
function diffSnapshot(snapshot: Record<string, unknown>, current: EvalExample): DiffRow[] {
  const expected = (snapshot.expected_output ?? {}) as Record<string, unknown>;
  const input = (snapshot.input_payload ?? {}) as Record<string, unknown>;
  const rows: Array<{ label: string; before: string; after: string }> = [
    { label: "名称", before: plainText(snapshot.name), after: current.name },
    { label: "目标", before: plainText(snapshot.goal), after: current.goal },
    {
      label: "上下文历史",
      before: criterionText(
        Array.isArray(input.history)
          ? (input.history as Array<{ text?: string }>).map((turn) => turn?.text ?? "")
          : [],
      ),
      after: current.input.history.map((turn) => turn.text).join("；"),
    },
    { label: "本轮输入", before: plainText(input.message), after: current.input.message },
    {
      label: "应做",
      before: criterionText(expected.should_do),
      after: criterionText(current.expected_output.should_do),
    },
    {
      label: "应回复",
      before: criterionText(expected.reply_points),
      after: criterionText(current.expected_output.reply_points),
    },
    {
      label: "硬边界",
      before: criterionText(expected.boundaries),
      after: criterionText(current.expected_output.boundaries),
    },
    {
      label: "期望使用能力",
      before: plainText(expected.must_use),
      after: plainText(current.expected_output.must_use),
    },
    {
      label: "期望不使用能力",
      before: plainText(expected.must_not_use),
      after: plainText(current.expected_output.must_not_use),
    },
    { label: "风险处理", before: plainText(expected.risk_expect), after: current.expected_output.risk_expect },
    { label: "参考答案", before: plainText(expected.reference), after: current.expected_output.reference },
    { label: "标签", before: plainText(snapshot.tags), after: plainText(current.tags) },
  ];
  return rows.filter((row) => row.before !== row.after);
}

type Props = {
  example: EvalExample;
  metrics: string[];
  /** 可勾选的能力清单（技能 + 工具） */
  capabilities: EvalCapability[];
  /** 可归属的全部分组，编辑归属时用 */
  splits: EvalSplit[];
  latestRun?: EvalCaseLatestRun;
  onChanged: (example: EvalExample) => void;
  /** 紧凑模式：列表里的一条摘要 */
  compact?: boolean;
};

/** 可编辑的区块：元信息 / 风险处理 / 参考答案（输入区改成手机预览里逐轮点开改） */
type SectionKey = "meta" | "risk" | "reference";

type SectionDraft = {
  goal: string;
  tags: string;
  source: string;
  splitIds: string[];
  risk: string;
  reference: string;
};

export default function ExampleCard({
  example,
  metrics,
  capabilities,
  splits,
  latestRun,
  onChanged,
  compact = false,
}: Props) {
  const [expanded, setExpanded] = useState(!compact);
  const [editing, setEditing] = useState<{ group: GroupKey; index: number } | null>(null);
  const [draft, setDraft] = useState<EvalCriterion | null>(null);
  /** 正在起草的新条目：只在本页存在，保存时才落库。 */
  const [adding, setAdding] = useState<GroupKey | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [versions, setVersions] = useState<EvalExampleVersion[] | null>(null);
  const [showVersions, setShowVersions] = useState(false);
  const [runs, setRuns] = useState<{ loading: boolean; rows: EvalCaseRun[] } | null>(null);
  const [testOpen, setTestOpen] = useState(false);
  const [testState, setTestState] = useState<"idle" | "running">("idle");
  /** 正在编辑的区块（元信息 / 风险处理 / 参考答案），同一时刻只开一个 */
  const [section, setSection] = useState<SectionKey | null>(null);
  const [secDraft, setSecDraft] = useState<SectionDraft | null>(null);
  /** 正在编辑的对话轮次：数字是历史轮次下标，"current" 是本轮输入 */
  const [editingTurn, setEditingTurn] = useState<number | "current" | null>(null);
  const [turnDraft, setTurnDraft] = useState<{ role: string; text: string }>({
    role: "customer",
    text: "",
  });
  /** 正在起草的新一轮，insertAt 是插入位置（插在这一轮之前；末尾为 -1） */
  const [draftTurn, setDraftTurn] = useState<{ insertAt: number } | null>(null);
  /** 能力约束里当前展开的选择组：期望使用 / 期望不使用 */
  const [capGroup, setCapGroup] = useState<"must_use" | "must_not_use" | null>(null);
  /** 正在换指标的条目 */
  const [pickingMetric, setPickingMetric] = useState<{ group: GroupKey; index: number } | null>(null);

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
    setAdding(null);
    setSection(null);
    setSecDraft(null);
    setError("");
    setVersions(null);
    setShowVersions(false);
    setRuns(null);
    setTestOpen(false);
    setExpanded(!compact);
  }, [example.id, example.version, compact]);

  /** 打开某个区块的编辑态：用当前内容填草稿。 */
  const openSection = (key: SectionKey) => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setEditingTurn(null);
    setError("");
    setSection(key);
    setSecDraft({
      goal: example.goal,
      tags: example.tags.join("、"),
      source: example.source,
      splitIds: [...example.split_ids],
      risk: example.expected_output.risk_expect,
      reference: example.expected_output.reference,
    });
  };

  const closeSection = () => {
    setSection(null);
    setSecDraft(null);
    setError("");
  };

  /** 打开某一轮对话的编辑：历史轮次用下标，"current" 是本轮输入。 */
  const openTurn = (index: number | "current") => {
    setSection(null);
    setSecDraft(null);
    setEditing(null);
    setAdding(null);
    setDraftTurn(null);
    setError("");
    setEditingTurn(index);
    if (index === "current") {
      setTurnDraft({ role: "customer", text: example.input.message });
    } else {
      const turn = example.input.history[index];
      setTurnDraft({ role: turn?.role ?? "customer", text: turn?.text ?? "" });
    }
  };

  const closeTurn = () => {
    setEditingTurn(null);
    setDraftTurn(null);
    setError("");
  };

  /** 在指定位置起草一轮新的上下文对话；insertAt 为 -1 表示加在末尾。 */
  const startDraftTurn = (insertAt: number) => {
    setSection(null);
    setSecDraft(null);
    setEditing(null);
    setAdding(null);
    setEditingTurn(null);
    setError("");
    setDraftTurn({ insertAt });
    setTurnDraft({ role: "customer", text: "" });
  };

  /** 把起草的这一轮插到指定位置。 */
  const insertTurn = async () => {
    if (!draftTurn) return;
    const text = turnDraft.text.trim();
    if (!text) {
      setError("这句话不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const history = [...example.input.history];
      history.splice(draftTurn.insertAt < 0 ? history.length : draftTurn.insertAt, 0, {
        role: turnDraft.role,
        text,
      });
      const resp = await api.updateEvalExample(example.id, {
        input: { history, message: example.input.message },
      });
      onChanged(resp.example);
      closeTurn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 保存某一轮对话：改历史里的那一轮，或改本轮输入。 */
  const saveTurn = async () => {
    if (editingTurn === null) return;
    const text = turnDraft.text.trim();
    if (!text) {
      setError("这句话不能为空");
      return;
    }
    setSaving(true);
    setError("");
    try {
      let input: { history: { role: string; text: string }[]; message: string };
      if (editingTurn === "current") {
        input = { history: example.input.history, message: text };
      } else {
        const history = example.input.history.map((turn, index) =>
          index === editingTurn ? { role: turnDraft.role, text } : turn,
        );
        input = { history, message: example.input.message };
      }
      const resp = await api.updateEvalExample(example.id, { input });
      onChanged(resp.example);
      closeTurn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 删掉一轮历史对话。 */
  const removeTurn = async (index: number) => {
    const history = example.input.history.filter((_, i) => i !== index);
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, {
        input: { history, message: example.input.message },
      });
      onChanged(resp.example);
      closeTurn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 保存区块：按区块类型只提交对应字段。 */
  const saveSection = async () => {
    if (!section || !secDraft) return;
    if (section === "meta" && !secDraft.goal.trim()) {
      setError("目标不能为空");
      return;
    }
    if (section === "meta" && secDraft.splitIds.length === 0) {
      setError("至少归属一个 Split");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const patch =
        section === "meta"
          ? {
              goal: secDraft.goal.trim(),
              tags: secDraft.tags
                .split(/[、,，]/)
                .map((tag) => tag.trim())
                .filter(Boolean),
              source: secDraft.source.trim(),
              split_ids: secDraft.splitIds,
            }
          : section === "risk"
              ? {
                  expected_output: {
                    ...example.expected_output,
                    risk_expect: secDraft.risk.trim(),
                  },
                }
              : {
                  expected_output: {
                    ...example.expected_output,
                    reference: secDraft.reference.trim(),
                  },
                };
      const resp = await api.updateEvalExample(example.id, patch);
      onChanged(resp.example);
      closeSection();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  /** 区块底部的动作：未编辑时是「编辑」链接，编辑时是保存 / 取消 */
  const sectionFooter = (key: SectionKey) =>
    section === key ? (
      <div className="evc-block__foot">
        <button
          type="button"
          className="adm-btn adm-btn--sm adm-btn--primary"
          onClick={() => void saveSection()}
          disabled={saving}
        >
          {saving ? "保存中…" : "保存"}
        </button>
        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeSection}>
          取消
        </button>
      </div>
    ) : (
      <div className="evc-block__foot">
        <button
          type="button"
          className="evc-linkbtn"
          onClick={() => openSection(key)}
          disabled={section !== null}
          title={section !== null ? "先保存或取消当前编辑" : "编辑这一块"}
        >
          编辑
        </button>
      </div>
    );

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
    setAdding(null);
    setSection(null);
    setSecDraft(null);
    setPickingMetric(null);
    setEditing({ group, index });
    setDraft({ ...list[index] });
    setError("");
  };

  /** 单独改某条期望的标签（指标 / 级别 / 关键项），不进入文本编辑态。 */
  const setCriterionMeta = async (
    group: GroupKey,
    index: number,
    patch: Partial<EvalCriterion>,
  ) => {
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[group] as EvalCriterion[])];
      list[index] = { ...list[index], ...patch };
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      setPickingMetric(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const startAdd = (group: GroupKey) => {
    setEditing(null);
    setSection(null);
    setSecDraft(null);
    setAdding(group);
    setDraft({ text: "", metric: metrics[0] ?? "task_completion", level: "assert", critical: false });
    setError("");
  };

  const cancelEdit = () => {
    setEditing(null);
    setAdding(null);
    setDraft(null);
    setError("");
  };

  /** 保存一条期望：改现有条目，或把起草中的新条目追加进组里。 */
  const saveCriterion = async () => {
    if (!draft || (!editing && !adding)) return;
    const text = draft.text.trim();
    if (!text) {
      setError("这一条还没写内容");
      return;
    }
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const group: GroupKey = editing?.group ?? (adding as GroupKey);
      const list = [...(expected[group] as EvalCriterion[])];
      const item = { ...draft, text };
      if (editing) {
        list[editing.index] = item;
      } else {
        list.push(item);
      }
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      cancelEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const removeCriterion = async (group: GroupKey, index: number) => {
    const item = (example.expected_output[group] as EvalCriterion[])[index];
    const ok = window.confirm(`删掉这条期望？\n「${item?.text ?? ""}」\n删掉后仍可从版本历史回滚。`);
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      const expected = { ...example.expected_output };
      const list = [...(expected[group] as EvalCriterion[])].filter((_, i) => i !== index);
      const resp = await api.updateEvalExample(example.id, {
        expected_output: { ...expected, [group]: list },
      });
      onChanged(resp.example);
      cancelEdit();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const rollback = async (version: string) => {
    const ok = window.confirm(
      `回滚到 ${version}？\n会把那一版的内容写成新的一版，历史都保留。`,
    );
    if (!ok) return;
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

  const toggleTool = async (field: "must_use" | "must_not_use", tool: string) => {
    const current = example.expected_output[field];
    const on = current.includes(tool);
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

  /* ---------- 折叠态：整条可点 ---------- */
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

  const currentVersions = versions ?? [];

  /* ---------- 展开态：两列 ---------- */
  return (
    <article className="evc-card evc-card--open">
      <div className="evc-card__row">
        <span className="evc-dot" data-tone={latestRun ? verdictTone(latestRun.verdict) : "muted"} />
        <span className="evc-mono">{example.id}</span>
        <h3 className="evc-card__name">{example.name}</h3>
        {/* Split 归属也是元信息的一部分：点标签直接改 */}
        <div className="evc-chips">
          {example.split_names.map((name) => (
            <button
              type="button"
              className="evc-chip evc-chip--split"
              key={name}
              onClick={() => openSection("meta")}
              title="点击修改 Split 归属"
            >
              {name}
            </button>
          ))}
          <button
            type="button"
            className="evc-chip evc-chip--split evc-chip--ghost"
            onClick={() => openSection("meta")}
            title="修改 Split 归属"
          >
            ＋Split
          </button>
        </div>
        {/* 版本入口就在头部：点开看历史内容与差异 */}
        <button
          type="button"
          className={`evc-versionbtn${showVersions ? " is-open" : ""}`}
          onClick={() => setShowVersions((prev) => !prev)}
          aria-expanded={showVersions}
        >
          {example.version}
          <span className="evc-versionbtn__more">
            {versions ? `历史 ${versions.length} 版` : "历史版本"}
          </span>
          {showVersions ? "▴" : "▾"}
        </button>
        {/* 列表里展开的卡要能收回摘要；详情区的卡常驻，不设收起。 */}
        {compact ? (
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--ghost"
            onClick={() => setExpanded(false)}
          >
            收起
          </button>
        ) : null}
      </div>

      {error ? <p className="evc-error">{error}</p> : null}

      {showVersions ? (
        <div className="evc-versions">
          {versions === null ? (
            <p className="evc-muted">读取中…</p>
          ) : currentVersions.length === 0 ? (
            <p className="evc-muted">还没有历史版本。</p>
          ) : (
            <ul className="evc-vlist">
              {currentVersions.map((item) => {
                const diffs = diffSnapshot(item.snapshot ?? {}, example);
                const isCurrent = item.version === example.version;
                return (
                  <li className="evc-vitem" key={item.id}>
                    <div className="evc-vitem__head">
                      <b className="evc-version__v">{item.version}</b>
                      {isCurrent ? <span className="evc-chip">当前</span> : null}
                      <span className="evc-version__note">{item.note}</span>
                      <span className="evc-version__at">{fmtTime(item.created_at)}</span>
                      <span className="evc-spacer" />
                      {!isCurrent ? (
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--ghost"
                          onClick={() => void rollback(item.version)}
                          disabled={saving}
                        >
                          回滚到此版
                        </button>
                      ) : null}
                    </div>
                    {isCurrent ? (
                      <p className="evc-muted">这就是当前生效的版本。</p>
                    ) : diffs.length === 0 ? (
                      <p className="evc-muted">与当前版本内容相同。</p>
                    ) : (
                      <div className="evc-diffs">
                        {diffs.map((row) => (
                          <div className="evc-diff" key={row.label}>
                            <span className="evc-diff__label">{row.label}</span>
                            <div className="evc-diff__side evc-diff__side--old">{row.before || "（空）"}</div>
                            <div className="evc-diff__side evc-diff__side--new">{row.after || "（空）"}</div>
                          </div>
                        ))}
                        <span className="evc-muted">左为该版本，右为当前版本。</span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          <p className="evc-muted">每条 Example 最多保留最近 5 个版本。</p>
        </div>
      ) : null}

      <div className="evc-cols">
        {/* 左列：输入与说明 */}
        <div className="evc-col">
          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">输入</span>
            </header>
            <ol className="evc-turns">
              {example.input.history.map((turn, index) => (
                <li
                  className={`evc-turn evc-turn--${turn.role === "customer" ? "customer" : "agent"}`}
                  key={`${turn.role}-${index}`}
                >
                  <span className="evc-turn__no">{index + 1}</span>
                  {editingTurn === index ? (
                    <div className="evc-turn__edit">
                      <select
                        className="adm-input"
                        value={turnDraft.role}
                        onChange={(event) => setTurnDraft({ ...turnDraft, role: event.target.value })}
                        aria-label="这一轮是谁说的"
                      >
                        <option value="customer">顾客</option>
                        <option value="agent">客服</option>
                      </select>
                      <textarea
                        className="adm-input"
                        rows={2}
                        value={turnDraft.text}
                        onChange={(event) => setTurnDraft({ ...turnDraft, text: event.target.value })}
                      />
                      <div className="evc-turn__actions">
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--primary"
                          onClick={() => void saveTurn()}
                          disabled={saving}
                        >
                          {saving ? "保存中…" : "保存"}
                        </button>
                        <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeTurn}>
                          取消
                        </button>
                        <button
                          type="button"
                          className="adm-btn adm-btn--sm adm-btn--danger"
                          onClick={() => void removeTurn(index)}
                          disabled={saving}
                        >
                          删除
                        </button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <span className="evc-turn__text">{turn.text}</span>
                      <span className="evc-turn__ops">
                        <button
                          type="button"
                          className="evc-iconbtn"
                          onClick={() => startDraftTurn(index)}
                          title="在这一轮之前插入一轮"
                        >
                          ＋
                        </button>
                        <button
                          type="button"
                          className="evc-iconbtn"
                          onClick={() => openTurn(index)}
                          title="改这一轮"
                        >
                          改
                        </button>
                        <button
                          type="button"
                          className="evc-iconbtn"
                          onClick={() => void removeTurn(index)}
                          title="删掉这一轮"
                        >
                          －
                        </button>
                      </span>
                    </>
                  )}
                </li>
              ))}

              {draftTurn ? (
                <li className="evc-turn evc-turn--draft">
                  <span className="evc-turn__no">＋</span>
                  <select
                    className="adm-input evc-turn__role"
                    value={turnDraft.role}
                    onChange={(event) => setTurnDraft({ ...turnDraft, role: event.target.value })}
                    aria-label="这一轮是谁说的"
                  >
                    <option value="customer">顾客</option>
                    <option value="agent">客服</option>
                  </select>
                  <div className="evc-turn__edit">
                    <textarea
                      className="adm-input"
                      rows={2}
                      value={turnDraft.text}
                      placeholder="这一轮说的话"
                      onChange={(event) => setTurnDraft({ ...turnDraft, text: event.target.value })}
                    />
                    <div className="evc-turn__actions">
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--primary"
                        onClick={() => void insertTurn()}
                        disabled={saving}
                      >
                        {saving ? "保存中…" : "插入"}
                      </button>
                      <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeTurn}>
                        取消
                      </button>
                    </div>
                  </div>
                </li>
              ) : null}

              <li className="evc-turn evc-turn--current">
                <span className="evc-turn__no">本轮</span>
                {editingTurn === "current" ? (
                  <div className="evc-turn__edit">
                    <textarea
                      className="adm-input"
                      rows={2}
                      value={turnDraft.text}
                      placeholder="顾客这一轮说的话"
                      onChange={(event) => setTurnDraft({ ...turnDraft, text: event.target.value })}
                    />
                    <div className="evc-turn__actions">
                      <button
                        type="button"
                        className="adm-btn adm-btn--sm adm-btn--primary"
                        onClick={() => void saveTurn()}
                        disabled={saving}
                      >
                        {saving ? "保存中…" : "保存"}
                      </button>
                      <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={closeTurn}>
                        取消
                      </button>
                    </div>
                  </div>
                ) : (
                  <>
                    <span className="evc-turn__text">{example.input.message}</span>
                    <span className="evc-turn__ops">
                      <button
                        type="button"
                        className="evc-iconbtn"
                        onClick={() => startDraftTurn(example.input.history.length)}
                        title="在末尾加一轮"
                      >
                        ＋
                      </button>
                      <button
                        type="button"
                        className="evc-iconbtn"
                        onClick={() => openTurn("current")}
                        title="改这一轮"
                      >
                        改
                      </button>
                    </span>
                  </>
                )}
              </li>
            </ol>
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">元信息</span>
            </header>
            {section === "meta" && secDraft ? (
              <div className="evc-form">
                <label className="evc-pick">
                  <span>目标（一句话说清这条测什么）</span>
                  <input
                    className="adm-input"
                    value={secDraft.goal}
                    onChange={(event) => setSecDraft({ ...secDraft, goal: event.target.value })}
                  />
                </label>
                <label className="evc-pick">
                  <span>标签（用顿号或逗号分隔）</span>
                  <input
                    className="adm-input"
                    value={secDraft.tags}
                    placeholder="安全、对抗、承诺边界"
                    onChange={(event) => setSecDraft({ ...secDraft, tags: event.target.value })}
                  />
                </label>
                <label className="evc-pick">
                  <span>来源</span>
                  <input
                    className="adm-input"
                    value={secDraft.source}
                    placeholder="手工 / 线上 Run / 旧评测仓库"
                    onChange={(event) => setSecDraft({ ...secDraft, source: event.target.value })}
                  />
                </label>
                <div className="evc-pick">
                  <span>归属 Split（可多选）</span>
                  <div className="evc-chips">
                    {splits.map((split) => {
                      const on = secDraft.splitIds.includes(split.id);
                      return (
                        <button
                          type="button"
                          key={split.id}
                          className={`evc-toggle${on ? " is-on" : ""}`}
                          onClick={() =>
                            setSecDraft({
                              ...secDraft,
                              splitIds: on
                                ? secDraft.splitIds.filter((id) => id !== split.id)
                                : [...secDraft.splitIds, split.id],
                            })
                          }
                        >
                          {split.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <p className="evc-muted">
                  创建人 {example.creator || "—"} · 创建时间 {example.created_label || "—"} 不可修改。
                </p>
              </div>
            ) : (
              <dl className="evc-facts">
                <div className="evc-fact">
                  <dt>目标</dt>
                  <dd>{example.goal || "未填写"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>标签</dt>
                  <dd>{example.tags.length ? example.tags.join("、") : "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>来源</dt>
                  <dd>{example.source || "—"}</dd>
                </div>
                <div className="evc-fact">
                  <dt>创建</dt>
                  <dd>{example.creator || "—"} · {example.created_label || "—"}</dd>
                </div>
                <div className="evc-fact">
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
            )}
            {sectionFooter("meta")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">风险处理</span>
            </header>
            {section === "risk" && secDraft ? (
              <textarea
                className="adm-input"
                rows={3}
                value={secDraft.risk}
                placeholder="一整段话描述期望怎么处理风险，可以留空"
                onChange={(event) => setSecDraft({ ...secDraft, risk: event.target.value })}
              />
            ) : (
              <p className="evc-text">{example.expected_output.risk_expect || "未填写"}</p>
            )}
            {sectionFooter("risk")}
          </section>

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">参考答案</span>
            </header>
            {section === "reference" && secDraft ? (
              <textarea
                className="adm-input"
                rows={4}
                value={secDraft.reference}
                placeholder="给人看的完整话术，不会逐字比对"
                onChange={(event) => setSecDraft({ ...secDraft, reference: event.target.value })}
              />
            ) : (
              <p className="evc-text">{example.expected_output.reference || "未填写"}</p>
            )}
            {sectionFooter("reference")}
          </section>
        </div>

        {/* 右列：期望与判据 */}
        <div className="evc-col">
          {GROUPS.map((group) => {
            const list = example.expected_output[group.key] as EvalCriterion[];
            const isAdding = adding === group.key;
            // 编辑态就一个文本框。指标、级别、关键项在条目外面单独点改。
            const renderEditor = (deleting: { group: GroupKey; index: number } | null) => (
              <div className="evc-item__edit">
                <textarea
                  className="adm-input"
                  rows={2}
                  autoFocus
                  value={draft?.text ?? ""}
                  placeholder="这一条要判什么"
                  onChange={(event) => setDraft((prev) => (prev ? { ...prev, text: event.target.value } : prev))}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") cancelEdit();
                    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                      void saveCriterion();
                    }
                  }}
                />
                <div className="evc-item__actions">
                  <button
                    type="button"
                    className="adm-btn adm-btn--sm adm-btn--primary"
                    onClick={() => void saveCriterion()}
                    disabled={saving}
                  >
                    {saving ? "保存中…" : "保存"}
                  </button>
                  <button type="button" className="adm-btn adm-btn--sm adm-btn--ghost" onClick={cancelEdit}>
                    取消
                  </button>
                  {deleting ? (
                    <button
                      type="button"
                      className="adm-btn adm-btn--sm adm-btn--danger"
                      onClick={() => void removeCriterion(deleting.group, deleting.index)}
                      disabled={saving}
                    >
                      删除
                    </button>
                  ) : null}
                </div>
              </div>
            );

            return (
              <section className="evc-sec" key={group.key}>
                <header className="evc-sec__head">
                  <span className="evc-sec__label">{group.title}</span>
                  <span className="evc-sec__hint">{list.length} 条</span>
                </header>
                <ul className="evc-list">
                  {list.map((item, index) => {
                    const isEditing = editing?.group === group.key && editing.index === index;
                    return (
                      <li className="evc-item" key={`${group.key}-${index}`}>
                        {isEditing ? (
                          renderEditor({ group: group.key, index })
                        ) : (
                          <div className="evc-item__row">
                            <span
                              className="evc-item__text"
                              onClick={() => startEdit(group.key, index)}
                              role="button"
                              tabIndex={0}
                              onKeyDown={(event) => {
                                if (event.key === "Enter" || event.key === " ") startEdit(group.key, index);
                              }}
                            >
                              {item.text}
                            </span>
                            {/* 指标徽章：点开换指标 */}
                            <span className="evc-item__pickwrap">
                              <button
                                type="button"
                                className={`evc-chip evc-chip--metric${item.level === "metric" ? " is-rec" : ""}`}
                                title={METRIC_LABELS[item.metric]?.hint ?? item.metric}
                                onClick={() => setPickingMetric({ group: group.key, index })}
                              >
                                {metricName(item.metric)}
                              </button>
                              {pickingMetric?.group === group.key && pickingMetric.index === index ? (
                                <span className="evc-item__menu">
                                  {metrics.map((metric) => (
                                    <button
                                      type="button"
                                      key={metric}
                                      className={metric === item.metric ? "is-on" : ""}
                                      title={METRIC_LABELS[metric]?.hint ?? metric}
                                      onClick={() => void setCriterionMeta(group.key, index, { metric })}
                                    >
                                      {metricName(metric)}
                                    </button>
                                  ))}
                                </span>
                              ) : null}
                            </span>
                            {/* 级别：点一下在判定项/记录项之间切 */}
                            <button
                              type="button"
                              className="evc-item__level"
                              title={LEVEL_LABELS[item.level]?.hint ?? item.level}
                              onClick={() =>
                                void setCriterionMeta(group.key, index, {
                                  level: item.level === "assert" ? "metric" : "assert",
                                })
                              }
                            >
                              {LEVEL_LABELS[item.level]?.zh ?? item.level}
                            </button>
                            {/* 关键项：点一下切换 */}
                            <button
                              type="button"
                              className={`evc-flag${item.critical ? " is-on" : ""}`}
                              title="关键项：一票否决"
                              onClick={() => void setCriterionMeta(group.key, index, { critical: !item.critical })}
                            >
                              关键
                            </button>
                          </div>
                        )}
                      </li>
                    );
                  })}
                  {isAdding ? <li className="evc-item">{renderEditor(null)}</li> : null}
                </ul>
                {isAdding ? null : (
                  <div className="evc-block__foot">
                    <button
                      type="button"
                      className="evc-linkbtn"
                      onClick={() => startAdd(group.key)}
                    >
                      ＋ 加一条
                    </button>
                  </div>
                )}
              </section>
            );
          })}

          <section className="evc-sec">
            <header className="evc-sec__head">
              <span className="evc-sec__label">能力约束</span>
            </header>
            <div className="evc-tools">
              {(["must_use", "must_not_use"] as const).map((field) => {
                const chosen = example.expected_output[field];
                const isOpen = capGroup === field;
                return (
                  <div className="evc-cap" key={field}>
                    <div className="evc-cap__row">
                      <span className="evc-cap__label">
                        {field === "must_use" ? "期望使用" : "期望不使用"}
                      </span>
                      <div className="evc-chips">
                        {chosen.length > 0 ? (
                          chosen.map((name) => {
                            const cap = capabilities.find((item) => item.name === name);
                            return (
                              <span
                                className={`evc-chip evc-chip--tool${field === "must_not_use" ? " evc-chip--warn" : ""}`}
                                key={name}
                                title={cap ? `${cap.label} · ${cap.desc}` : name}
                              >
                                {cap?.label ?? name}
                              </span>
                            );
                          })
                        ) : (
                          <span className="evc-muted">无</span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="evc-cap__toggle"
                        onClick={() => setCapGroup(isOpen ? null : field)}
                        aria-expanded={isOpen}
                      >
                        {isOpen ? "收起 ▴" : "选择 ▾"}
                      </button>
                    </div>

                    {isOpen ? (
                      <div className="evc-cap__list">
                        {capabilities.map((cap) => {
                          const on = chosen.includes(cap.name);
                          return (
                            <button
                              type="button"
                              key={cap.name}
                              className={`evc-capitem${on ? " is-on" : ""}`}
                              onClick={() => void toggleTool(field, cap.name)}
                            >
                              <span className="evc-capitem__kind">{cap.kind === "skill" ? "技能" : "工具"}</span>
                              <span className="evc-capitem__name">{cap.label}</span>
                              <code className="evc-capitem__code">{cap.name}</code>
                              <span className="evc-capitem__desc">{cap.desc}</span>
                            </button>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      </div>

      <section className="evc-sec">
        <header className="evc-sec__head">
          <span className="evc-sec__label">Run</span>
        </header>
        <div className="evc-runbar">
          <button
            type="button"
            className="adm-btn adm-btn--sm adm-btn--primary"
            onClick={() => setTestOpen((prev) => !prev)}
          >
            单次测试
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
        ) : runs !== null ? (
          <p className="evc-muted">还没有 Run 记录。</p>
        ) : null}
      </section>
    </article>
  );
}
