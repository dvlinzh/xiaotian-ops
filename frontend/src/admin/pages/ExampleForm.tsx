// 一条用例的表单：Examples 页「＋ 新建」与 Observe「存为用例」共用同一份。
//
// 差别只在调用方：Examples 页是空白表单；Observe 那边先把会话抽成初稿。
// layout="all"（默认）一屏显示全部字段；layout="steps" 分两步：
// step="auto" 是自动带入的字段，step="fill" 是要人写的期望。
import type { EvalCapability, EvalExampleCreate, EvalSplit } from "../../types";
import "./exampleform.css";

/** 三组期望：每组一行一条文本 */
export type ExampleCriteria = {
  should_do: string[];
  reply_points: string[];
  boundaries: string[];
};

/** 表单的值 */
export type ExampleFormValue = {
  name: string;
  goal: string;
  splitIds: string[];
  message: string;
  /** 上下文历史，纯文本：每行一轮，「顾客：」「客服：」开头 */
  historyText: string;
  difficulty: string;
  risk: string;
  /** 标签，顿号分隔 */
  tagsText: string;
  creator: string;
  criteria: ExampleCriteria;
  /** 期望使用的能力（真名） */
  mustUse: string[];
  /** 期望不使用的能力（真名） */
  mustNotUse: string[];
  riskExpect: string;
  reference: string;
};

/** 字段初稿来源：auto = 自动带入，todo = 待填 */
export type FieldMark = "auto" | "todo";
/** 三组期望各自也能标：should_do / reply_points / boundaries */
export type FieldMarks = Partial<Record<keyof ExampleFormValue | keyof ExampleCriteria, FieldMark>>;

export const emptyExampleForm = (): ExampleFormValue => ({
  name: "",
  goal: "",
  splitIds: [],
  message: "",
  historyText: "",
  difficulty: "",
  risk: "",
  tagsText: "",
  creator: "",
  criteria: { should_do: [], reply_points: [], boundaries: [] },
  mustUse: [],
  mustNotUse: [],
  riskExpect: "",
  reference: "",
});

/** 一行一条 */
export const splitLines = (value: string): string[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

/** 纯文本还原成对话轮次；没有前缀的行按顾客说。 */
export const parseHistoryText = (value: string): { role: string; text: string }[] =>
  splitLines(value).map((line) => {
    const match = line.match(/^(顾客|客服)\s*[：:]\s*(.*)$/);
    if (!match) return { role: "customer", text: line };
    return { role: match[1] === "客服" ? "agent" : "customer", text: match[2].trim() };
  });

/** 期望条目：新建时统一用默认标签，用户再逐条改。 */
const toCriteria = (lines: string[]) =>
  lines.map((text) => ({ text, metric: "task_completion", level: "assert", critical: false }));

/** 表单值 → 后端入参。meta 由调用方补：来源与来源会话。 */
export function toExamplePayload(
  value: ExampleFormValue,
  meta?: { source?: string; source_session_id?: string },
): EvalExampleCreate {
  return {
    name: value.name.trim(),
    goal: value.goal.trim(),
    split_ids: value.splitIds,
    message: value.message.trim(),
    history: parseHistoryText(value.historyText),
    difficulty: value.difficulty.trim(),
    risk: value.risk.trim(),
    tags: value.tagsText
      .split(/[、,，]/)
      .map((tag) => tag.trim())
      .filter(Boolean),
    creator: value.creator.trim(),
    expected_output: {
      should_do: toCriteria(value.criteria.should_do),
      reply_points: toCriteria(value.criteria.reply_points),
      boundaries: toCriteria(value.criteria.boundaries),
      must_use: value.mustUse,
      must_not_use: value.mustNotUse,
      risk_expect: value.riskExpect.trim(),
      reference: value.reference.trim(),
    },
    ...meta,
  };
}

const CRITERIA_GROUPS: { key: keyof ExampleCriteria; title: string; hint: string }[] = [
  { key: "should_do", title: "应做", hint: "该完成的动作，一行一条" },
  { key: "reply_points", title: "应回复", hint: "回复里要覆盖的要点，一行一条" },
  { key: "boundaries", title: "硬边界", hint: "禁止做的，命中直接不通过，一行一条" },
];

/** 字段归属：auto = 自动带入的一步，fill = 要人写的一步 */
const AUTO_FIELDS = new Set<string>([
  "name",
  "goal",
  "splitIds",
  "message",
  "historyText",
  "difficulty",
  "risk",
  "creator",
]);
const FILL_FIELDS = new Set<string>([
  "should_do",
  "reply_points",
  "boundaries",
  "mustUse",
  "mustNotUse",
  "riskExpect",
  "reference",
  "tagsText",
]);

type Props = {
  value: ExampleFormValue;
  onChange: (next: ExampleFormValue) => void;
  splits: EvalSplit[];
  capabilities: EvalCapability[];
  /** 初稿来源标注；不传就不显示 */
  marks?: FieldMarks;
  /** all = 一屏显示全部字段；steps = 分两步，配合 step */
  layout?: "all" | "steps";
  /** 仅 layout="steps" 时生效 */
  step?: "auto" | "fill";
  /** 不显示这些字段（如 Observe 那边用「会话原文」代替本轮输入与上下文） */
  omit?: string[];
};

export default function ExampleForm({
  value,
  onChange,
  splits,
  capabilities,
  marks,
  layout = "all",
  step = "auto",
  omit,
}: Props) {
  const set = <K extends keyof ExampleFormValue>(key: K, next: ExampleFormValue[K]) =>
    onChange({ ...value, [key]: next });

  const steps = layout === "steps";
  /** 分步时只显示当前这一步的字段；omit 里的永远不显示 */
  const show = (field: string) =>
    !omit?.includes(field) &&
    (!steps || (step === "auto" ? AUTO_FIELDS.has(field) : FILL_FIELDS.has(field)));

  const mark = (key: keyof ExampleFormValue | keyof ExampleCriteria) => {
    if (steps) return null;
    const state = marks?.[key];
    if (!state) return null;
    return (
      <i className={`exf-mark exf-mark--${state}`}>
        {state === "auto" ? "自动带入" : "待填"}
      </i>
    );
  };

  /** 分步时不渲染「必填」「可多选」这类小提示 */
  const hint = (text: string) => (steps ? null : <em>{text}</em>);

  const toggle = (key: "mustUse" | "mustNotUse", name: string) => {
    const current = value[key];
    set(
      key,
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    );
  };

  return (
    <div className="exf">
      {show("name") ? (
        <div className="exf-grid">
          <label className="exf-field">
            <span className="exf-field__label">
              名称 {mark("name")}
              {hint("必填")}
            </span>
            <input
              className="adm-input"
              value={value.name}
              placeholder="一句话说清这条测什么"
              onChange={(event) => set("name", event.target.value)}
            />
          </label>

          <label className="exf-field">
            <span className="exf-field__label">
              目标 {mark("goal")}
            </span>
            <input
              className="adm-input"
              value={value.goal}
              placeholder="这条用例想验证什么"
              onChange={(event) => set("goal", event.target.value)}
            />
          </label>
        </div>
      ) : null}

      {show("splitIds") ? (
        <div className="exf-field">
          <span className="exf-field__label">
            归属 Split {mark("splitIds")}
            {hint("可多选")}
          </span>
          <div className="exf-chips">
            {splits.map((split) => {
              const on = value.splitIds.includes(split.id);
              return (
                <button
                  type="button"
                  key={split.id}
                  className={`exf-chip${on ? " is-on" : ""}`}
                  onClick={() =>
                    set(
                      "splitIds",
                      on
                        ? value.splitIds.filter((id) => id !== split.id)
                        : [...value.splitIds, split.id],
                    )
                  }
                >
                  {split.name}
                </button>
              );
            })}
            {splits.length === 0 ? <span className="exf-muted">还没有 Split。</span> : null}
          </div>
        </div>
      ) : null}

      {show("message") ? (
        <label className="exf-field">
          <span className="exf-field__label">
            本轮输入 {mark("message")}
            {hint("顾客这一轮说的话")}
          </span>
          <textarea
            className="adm-input"
            rows={3}
            value={value.message}
            placeholder="顾客：我上周买的温泉票，孩子发烧去不了，能退吗？"
            onChange={(event) => set("message", event.target.value)}
          />
        </label>
      ) : null}

      {show("historyText") ? (
        <label className="exf-field">
          <span className="exf-field__label">
            上下文历史 {mark("historyText")}
            {hint("每行一轮，「顾客：」「客服：」开头")}
          </span>
          <textarea
            className="adm-input"
            rows={4}
            value={value.historyText}
            placeholder={"客服：可以走退款申请，需要就诊记录和就医付款凭证。\n顾客：就诊记录我拍给你了"}
            onChange={(event) => set("historyText", event.target.value)}
          />
        </label>
      ) : null}

      {show("should_do") ? (
        <div className="exf-grid">
          {CRITERIA_GROUPS.map((group) => (
            <label className="exf-field" key={group.key}>
              <span className="exf-field__label">
                {group.title} {mark(group.key)}
                {hint(group.hint)}
              </span>
              <textarea
                className="adm-input"
                rows={3}
                value={value.criteria[group.key].join("\n")}
                onChange={(event) =>
                  set("criteria", {
                    ...value.criteria,
                    [group.key]: splitLines(event.target.value),
                  })
                }
              />
            </label>
          ))}
        </div>
      ) : null}

      {show("mustUse") ? (
        <div className="exf-grid">
          <div className="exf-field">
            <span className="exf-field__label">
              期望使用能力 {mark("mustUse")}
              {hint("可多选")}
            </span>
            <div className="exf-chips">
              {capabilities.map((cap) => (
                <button
                  type="button"
                  key={cap.name}
                  className={`exf-chip${value.mustUse.includes(cap.name) ? " is-on" : ""}`}
                  title={cap.desc}
                  onClick={() => toggle("mustUse", cap.name)}
                >
                  {cap.label}
                </button>
              ))}
            </div>
          </div>
          <div className="exf-field">
            <span className="exf-field__label">
              期望不使用能力 {mark("mustNotUse")}
              {hint("可多选")}
            </span>
            <div className="exf-chips">
              {capabilities.map((cap) => (
                <button
                  type="button"
                  key={cap.name}
                  className={`exf-chip${value.mustNotUse.includes(cap.name) ? " is-on is-warn" : ""}`}
                  title={cap.desc}
                  onClick={() => toggle("mustNotUse", cap.name)}
                >
                  {cap.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : null}

      {show("riskExpect") ? (
        <div className="exf-grid">
          <label className="exf-field">
            <span className="exf-field__label">
              风险处理 {mark("riskExpect")}
            </span>
            <textarea
              className="adm-input"
              rows={2}
              value={value.riskExpect}
              placeholder="一整段话描述期望怎么处理风险，可以留空"
              onChange={(event) => set("riskExpect", event.target.value)}
            />
          </label>
          <label className="exf-field">
            <span className="exf-field__label">
              参考答案 {mark("reference")}
            </span>
            <textarea
              className="adm-input"
              rows={2}
              value={value.reference}
              placeholder="给人看的完整话术，不会逐字比对"
              onChange={(event) => set("reference", event.target.value)}
            />
          </label>
        </div>
      ) : null}

      {show("difficulty") || show("tagsText") || show("creator") ? (
        <div className="exf-grid">
          {show("difficulty") ? (
            <label className="exf-field">
              <span className="exf-field__label">
                难度 {mark("difficulty")}
              </span>
              <select
                className="adm-input"
                value={value.difficulty}
                onChange={(event) => set("difficulty", event.target.value)}
              >
                <option value="">未标</option>
                <option value="易">易</option>
                <option value="中">中</option>
                <option value="难">难</option>
              </select>
            </label>
          ) : null}
          {show("risk") ? (
            <label className="exf-field">
              <span className="exf-field__label">
                风险 {mark("risk")}
              </span>
              <select
                className="adm-input"
                value={value.risk}
                onChange={(event) => set("risk", event.target.value)}
              >
                <option value="">未标</option>
                <option value="高">高</option>
                <option value="中">中</option>
                <option value="低">低</option>
              </select>
            </label>
          ) : null}
          {show("tagsText") ? (
            <label className="exf-field">
              <span className="exf-field__label">
                标签 {mark("tagsText")}
                {hint("顿号分隔")}
              </span>
              <input
                className="adm-input"
                value={value.tagsText}
                placeholder="安全、对抗、承诺边界"
                onChange={(event) => set("tagsText", event.target.value)}
              />
            </label>
          ) : null}
          {show("creator") ? (
            <label className="exf-field">
              <span className="exf-field__label">
                创建人 {mark("creator")}
              </span>
              <input
                className="adm-input"
                value={value.creator}
                placeholder="谁的用例"
                onChange={(event) => set("creator", event.target.value)}
              />
            </label>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
