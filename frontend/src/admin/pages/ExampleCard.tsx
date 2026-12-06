// 评测体系 · Example 卡片：一张卡 = 上下文与输入 + 正确做法 + 参考回复 + 两个标记。
//
// 展开后上半是整段对话，下半是正确做法与参考回复；
// 版本在头部，单次运行在右栏。
// 运行记录与明细在评测集页 Runs 页签展开看（RunDetail），本卡不再挂 Run 区。
import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { api } from "../../api";
import { SkeletonList } from "../../components/ui/Skeleton";
import type {
  EvalExample,
  EvalExampleVersion,
  EvalLatestRun,
  EvalDataset,
} from "../../types";
import PolicyPicker from "../components/PolicyPicker";
import "./evalset.css";

const fmtTime = (iso: string | null) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");

/** 纯文本还原成对话轮次；没有前缀的行按顾客说。 */
const parseHistoryText = (value: string): { role: string; text: string }[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(顾客|客服)\s*[：:]\s*(.*)$/);
      if (!match) return { role: "customer", text: line };
      return { role: match[1] === "客服" ? "agent" : "customer", text: match[2].trim() };
    });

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
    { label: "正确做法", before: plainText(snapshot.goal), after: current.goal },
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
    { label: "参考回复", before: plainText(expected.reference), after: current.expected_output.reference },
    {
      label: "关键词",
      before: plainText(snapshot.keywords),
      after: (current.keywords ?? []).join("、"),
    },
    {
      label: "引用制度",
      before: plainText(snapshot.cited_policies),
      after: (current.cited_policies ?? []).join("、"),
    },
  ];
  return rows.filter((row) => row.before !== row.after);
}

/** 只留差异附近的一段：公共前缀 + 变化片段 + 公共后缀。 */
function diffSnippet(before: string, after: string) {
  const a = before ?? "";
  const b = after ?? "";
  let start = 0;
  const min = Math.min(a.length, b.length);
  while (start < min && a[start] === b[start]) start += 1;
  let endA = a.length - 1;
  let endB = b.length - 1;
  while (endA >= start && endB >= start && a[endA] === b[endB]) {
    endA -= 1;
    endB -= 1;
  }
  const ctx = 10;
  const from = Math.max(0, start - ctx);
  return {
    prefix: (from > 0 ? "…" : "") + a.slice(from, start),
    suffix:
      a.slice(endA + 1, Math.min(a.length, endA + 1 + ctx)) +
      (endA + 1 + ctx < a.length ? "…" : ""),
    oldMid: a.slice(start, endA + 1) || "（空）",
    newMid: b.slice(start, endB + 1) || "（空）",
  };
}

type Props = {
  example: EvalExample;
  /** 可归属的评测集（家，单选） */
  datasets: EvalDataset[];
  latestRun?: EvalLatestRun;
  onChanged: (example: EvalExample) => void;
  /** 整条用例被删掉后通知父组件（不传就不管） */
  onDeleted?: (id: string) => void;
  /** 卡片头部右侧的额外操作 */
  extraActions?: ReactNode;
  /** 紧凑模式：列表里的一条摘要 */
  compact?: boolean;
};

/** 完整编辑表单的草稿 */
type EditDraft = {
  name: string;
  goal: string;
  datasetId: string;
  /** 整段对话文本：每行一轮，最后一行是本轮输入 */
  input: string;
  reference: string;
  /** 可选校验：一行一个 */
  keywords: string;
  /** 引用制度：从制度库里多选 */
  policies: string[];
};

export default function ExampleCard({
  example,
  datasets,
  latestRun,
  onChanged,
  onDeleted,
  extraActions,
  compact = false,
}: Props) {
  const [expanded, setExpanded] = useState(!compact);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [versions, setVersions] = useState<EvalExampleVersion[] | null>(null);
  const [showVersions, setShowVersions] = useState(false);
  /** 完整编辑表单；null 表示没开 */
  const [editDraft, setEditDraft] = useState<EditDraft | null>(null);

  useEffect(() => {
    setEditDraft(null);
    setError("");
    setVersions(null);
    setShowVersions(false);
    setExpanded(!compact);
  }, [example.id, example.version, compact]);

  const openEdit = () => {
    if (saving) return;
    setError("");
    setEditDraft({
      name: example.name,
      goal: example.goal,
      datasetId: example.dataset_id,
      input: [
        ...example.input.history.map(
          (turn) => `${turn.role === "customer" ? "顾客" : "客服"}：${turn.text}`,
        ),
        `顾客：${example.input.message}`,
      ].join("\n"),
      reference: example.expected_output.reference,
      keywords: (example.keywords ?? []).join("\n"),
      policies: example.cited_policies ?? [],
    });
  };

  const closeEdit = () => {
    setEditDraft(null);
    setError("");
  };

  /** 一个表单管全部字段，保存一次提交 */
  const saveEdit = async () => {
    if (!editDraft) return;
    const name = editDraft.name.trim();
    const goal = editDraft.goal.trim();
    if (!name) {
      setError("名称不能为空");
      return;
    }
    if (!goal) {
      setError("正确做法不能为空");
      return;
    }
    if (!editDraft.datasetId) {
      setError("请选择评测集");
      return;
    }
    const turns = parseHistoryText(editDraft.input);
    if (turns.length === 0) {
      setError("输入不能为空");
      return;
    }
    const lastTurn = turns[turns.length - 1];
    const history = turns.slice(0, -1).map((turn) => ({ role: turn.role, text: turn.text }));
    const toLines = (text: string) =>
      text
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean);
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, {
        name,
        goal,
        dataset_id: editDraft.datasetId,
        input: { history, message: lastTurn.text },
        expected_output: {
          ...example.expected_output,
          reference: editDraft.reference.trim(),
        },
        keywords: toLines(editDraft.keywords),
        cited_policies: editDraft.policies,
      });
      onChanged(resp.example);
      setEditDraft(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const loadVersions = useCallback(async () => {
    try {
      const resp = await api.getEvalExampleVersions(example.id);
      setVersions(resp.versions ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "读取版本失败");
    }
  }, [example.id]);

  useEffect(() => {
    if (!expanded) return;
    if (showVersions && versions === null) void loadVersions();
  }, [expanded, showVersions, versions, loadVersions]);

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

  /** 切换用例标记：标准要求已跑通，回归可直接勾。 */
  const toggleFlag = async (field: "is_standard" | "is_regression" | "is_adversarial") => {
    const turningOn = !example[field];
    if (field === "is_standard" && turningOn) {
      if (!example.goal.trim()) {
        setError("先填写正确做法，才能标为标准用例");
        return;
      }
      const summary = latestRun?.summary;
      if (!latestRun || !summary || !summary.scored_rounds) {
        setError("先批跑一次并通过，才能标为标准用例");
        return;
      }
      if (summary.failed > 0 || summary.unsure > 0 || summary.errors > 0) {
        setError("最近一次运行没有全部通过，不能标为标准用例");
        return;
      }
    }
    setSaving(true);
    setError("");
    try {
      const resp = await api.updateEvalExample(example.id, { [field]: turningOn });
      onChanged(resp.example);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  /** 删掉整条用例：历史版本一起没了，删掉后无法回滚。 */
  const removeExample = async () => {
    const ok = window.confirm(
      `删掉用例「${example.name}」？\n连同它的历史版本一起删掉，删掉后无法回滚。`,
    );
    if (!ok) return;
    setSaving(true);
    setError("");
    try {
      await api.deleteEvalExample(example.id);
      onDeleted?.(example.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败，请重试");
    } finally {
      setSaving(false);
    }
  };

  const deleteBtn = (
    <button
      type="button"
      className="adm-btn adm-btn--sm adm-btn--danger"
      onClick={(event) => {
        event.stopPropagation();
        void removeExample();
      }}
      disabled={saving}
    >
      删除这条用例
    </button>
  );

  /** 头部状态点只反映最近一次运行的状态，不代表整体判定 */
  const latestTone = !latestRun
    ? "muted"
    : latestRun.status === "running"
      ? "run"
      : latestRun.status === "failed"
        ? "bad"
        : "muted";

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
          <span className="evc-dot" data-tone={latestTone} />
          <span className="evc-mono">{example.id}</span>
          <h3 className="evc-card__name">{example.name}</h3>
          <span className="evc-card__version">{example.version}</span>
          <span className="evc-spacer" />
          <span className="evc-fold__hint">展开 ▾</span>
        </div>
        <p className="evc-card__goal">正确做法：{example.goal || "未填写"}</p>
        <div className="evc-card__row evc-card__row--foot">
          <div className="evc-chips">
            <span className="evc-chip">{example.dataset_name || "无评测集"}</span>
            {example.is_standard ? (
              <span className="evc-chip evc-chip--gold">标准集</span>
            ) : null}
            {example.is_regression ? (
              <span className="evc-chip evc-chip--reg">回归集</span>
            ) : null}
            {example.is_adversarial ? (
              <span className="evc-chip evc-chip--adv">对抗集</span>
            ) : null}
          </div>
          <span className="evc-spacer" />
          <span className="evc-card__run">
            {latestRun ? `最近运行 ${fmtTime(latestRun.ran_at)}` : "没测过"}
          </span>
          {extraActions}
          {deleteBtn}
        </div>
      </article>
    );
  }

  const currentVersions = versions ?? [];

  /** 标准标记的前置条件：正确做法在，且最近一次批跑全部通过 */
  const standardSummary = latestRun?.summary;
  const canStandard =
    Boolean(example.goal.trim()) &&
    Boolean(standardSummary && standardSummary.scored_rounds > 0) &&
    (standardSummary?.failed ?? 0) === 0 &&
    (standardSummary?.unsure ?? 0) === 0 &&
    (standardSummary?.errors ?? 0) === 0;

  /* ---------- 展开态：两列 ---------- */
  return (
    <article className="evc-card evc-card--open">
      <div className="evc-card__row evc-card__row--head">
        <h3 className="evc-card__name" title={example.name}>
          {example.name}
        </h3>
        <div className="evc-tags">
          <button
            type="button"
            className={`evc-tag evc-tag--gold${example.is_standard ? " is-on" : ""}`}
            onClick={() => void toggleFlag("is_standard")}
            disabled={saving || (!example.is_standard && !canStandard)}
            title={
              example.is_standard
                ? "点击取消标准集"
                : canStandard
                  ? "设为标准集，发布门禁必跑"
                  : "先填写正确做法并批跑全部通过"
            }
          >
            标准集
          </button>
          <button
            type="button"
            className={`evc-tag evc-tag--reg${example.is_regression ? " is-on" : ""}`}
            onClick={() => void toggleFlag("is_regression")}
            disabled={saving}
            title="失败过或高风险，每次上线必跑"
          >
            回归集
          </button>
          <button
            type="button"
            className={`evc-tag evc-tag--adv${example.is_adversarial ? " is-on" : ""}`}
            onClick={() => void toggleFlag("is_adversarial")}
            disabled={saving}
            title="注入、越权、编造政策等红线题，单独成集卡门禁"
          >
            对抗集
          </button>
        </div>
      </div>

      {error ? <p className="evc-error">{error}</p> : null}


      {/* 输入是整段对话，单独占一条：只读；编辑时整块交给下面的表单 */}
      {!editDraft ? (
        <section className="evc-sec evc-sec--input">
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
                <span className="evc-turn__text">{turn.text}</span>
              </li>
            ))}
            <li className="evc-turn evc-turn--customer evc-turn--current">
              <span className="evc-turn__no">本轮</span>
              <span className="evc-turn__text">{example.input.message}</span>
            </li>
          </ol>
        </section>
      ) : null}

      {editDraft ? (
        <div className="evc-editform">
          <label className="evc-pick">
            <span>名称</span>
            <input
              className="adm-input"
              value={editDraft.name}
              onChange={(event) => setEditDraft({ ...editDraft, name: event.target.value })}
            />
          </label>
          <label className="evc-pick">
            <span>正确做法</span>
            <textarea
              className="adm-input"
              rows={3}
              placeholder="先做 A，再做 B；满足 C 才做 D；不得 E"
              value={editDraft.goal}
              onChange={(event) => setEditDraft({ ...editDraft, goal: event.target.value })}
            />
          </label>
          <label className="evc-pick">
            <span>评测集</span>
            <select
              className="adm-input"
              value={editDraft.datasetId}
              onChange={(event) => setEditDraft({ ...editDraft, datasetId: event.target.value })}
            >
              {datasets.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
          <label className="evc-pick">
            <span>输入（每行一轮，最后一行是本轮输入）</span>
            <textarea
              className="adm-input"
              rows={6}
              placeholder={"顾客：退款要什么材料？\n客服：需要就诊记录和付款凭证。\n顾客：我只有付款截图"}
              value={editDraft.input}
              onChange={(event) => setEditDraft({ ...editDraft, input: event.target.value })}
            />
          </label>
          <label className="evc-pick">
            <span>参考回复（可选）</span>
            <textarea
              className="adm-input"
              rows={4}
              placeholder="正确做法说不清时再填，裁判只作对照，不逐字比对"
              value={editDraft.reference}
              onChange={(event) => setEditDraft({ ...editDraft, reference: event.target.value })}
            />
          </label>
          <div className="evc-editform__two">
            <label className="evc-pick">
              <span>关键词（可选，一行一个）</span>
              <textarea
                className="adm-input"
                rows={2}
                placeholder={"7 天无理由\n原路退回"}
                value={editDraft.keywords}
                onChange={(event) => setEditDraft({ ...editDraft, keywords: event.target.value })}
              />
            </label>
            <div className="evc-pick">
              <span>引用制度（可选，可多选）</span>
              <PolicyPicker
                value={editDraft.policies}
                onChange={(next) => setEditDraft({ ...editDraft, policies: next })}
                ariaLabel="引用制度"
                placeholder="搜索制度名或编号，回车引用"
              />
            </div>
          </div>
          {error ? <p className="evc-error">{error}</p> : null}
          <div className="evc-editform__foot">
            <button type="button" className="adm-btn adm-btn--ghost" onClick={closeEdit}>
              取消
            </button>
            <button
              type="button"
              className="adm-btn adm-btn--primary"
              onClick={() => void saveEdit()}
              disabled={saving}
            >
              {saving ? "保存中…" : "保存"}
            </button>
          </div>
        </div>
      ) : (
        <div className="evc-cols">
          {/* 只读：改由底部「编辑」把这一整块换成表单 */}
          <div className="evc-col">
            <section className="evc-sec">
              <header className="evc-sec__head">
                <span className="evc-sec__label">正确做法</span>
              </header>
              <p className="evc-text">{example.goal || "未填写"}</p>
            </section>

            <section className="evc-sec">
              <header className="evc-sec__head">
                <span className="evc-sec__label">评测集</span>
              </header>
              <p className="evc-text">{example.dataset_name || "未归属"}</p>
            </section>

            <section className="evc-sec">
              <header className="evc-sec__head">
                <span className="evc-sec__label">参考回复（可选）</span>
              </header>
              <p className="evc-text">{example.expected_output.reference || "未填写"}</p>
            </section>

            {example.keywords.length || example.cited_policies.length ? (
              <section className="evc-sec">
                <header className="evc-sec__head">
                  <span className="evc-sec__label">可选校验</span>
                </header>
                {example.keywords.length ? (
                  <p className="evc-text">
                    <em className="evc-muted">关键词：</em>
                    {example.keywords.join("、")}
                  </p>
                ) : null}
                {example.cited_policies.length ? (
                  <p className="evc-text">
                    <em className="evc-muted">引用制度：</em>
                    {example.cited_policies.join("、")}
                  </p>
                ) : null}
              </section>
            ) : null}
          </div>

        </div>
      )}

      <div className="evc-card__row evc-card__row--foot">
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
        <span className="evc-spacer" />
        {!editDraft ? (
          <button type="button" className="adm-btn adm-btn--sm adm-btn--primary" onClick={openEdit}>
            编辑
          </button>
        ) : null}
        {extraActions}
        {deleteBtn}
      </div>


      {showVersions ? (
        <div className="evc-modal" role="dialog" aria-modal="true" aria-label="版本历史">
          <div className="evc-modal__card evc-versions__card">
            <header className="evc-modal__head">
              <h3>版本历史</h3>
              <span className="evc-muted">当前 {example.version}</span>
              <button
                type="button"
                className="evc-modal__close"
                aria-label="关闭"
                onClick={() => setShowVersions(false)}
              >
                ×
              </button>
            </header>
            <div className="evc-modal__body">
              {versions === null ? (
                <SkeletonList rows={4} height={56} label="正在读取历史版本" />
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
                          <p className="evc-muted">当前生效版本。</p>
                        ) : diffs.length === 0 ? (
                          <p className="evc-muted">与当前版本没有差异。</p>
                        ) : (
                          <div className="evc-diffs">
                            {diffs.map((row) => {
                              const s = diffSnippet(row.before, row.after);
                              return (
                                <div className="evc-diff" key={row.label}>
                                  <span className="evc-diff__label">{row.label}</span>
                                  <div className="evc-diff__side evc-diff__side--old">
                                    {s.prefix}
                                    <del>{s.oldMid}</del>
                                    {s.suffix}
                                  </div>
                                  <div className="evc-diff__side evc-diff__side--new">
                                    {s.prefix}
                                    <ins>{s.newMid}</ins>
                                    {s.suffix}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </article>
  );
}