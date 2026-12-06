// 一条用例的表单：评测集页「＋ 新建」与诊断工单「转评测集」共用同一份。
//
// 字段：名称、正确做法、评测集、来源、标准/回归/对抗标记、本轮输入、上下文、参考回复（可选）。
// 标准标记在这里勾要先填齐必填；卡片上再按最近一次运行是否通过卡一道。
import type { ReactNode } from "react";
import { useState } from "react";

import { loadUser } from "../../api";
import type { EvalDataset, EvalExampleCreate } from "../../types";
import FieldTip from "../components/FieldTip";
import PolicyPicker from "../components/PolicyPicker";
import "./exampleform.css";

/** 表单的值 */
export type ExampleFormValue = {
  name: string;
  /** 一句话说清这条用例的正确做法 */
  goal: string;
  /** 家（一例一集） */
  datasetId: string;
  /** 来源：线上会话 / 诊断工单 / 手写 */
  source: string;
  message: string;
  /** 上下文历史，纯文本：每行一轮，「顾客：」「客服：」开头 */
  historyText: string;
  reference: string;
  /** 可选校验：回复里应出现的关键词，一行一个 */
  keywordsText: string;
  /** 可选校验：应引用的制度，从制度库里多选 */
  policies: string[];
  /** 标准用例：人工确认过正确做法，发布门禁必跑 */
  isStandard: boolean;
  /** 回归用例：线上或批跑失败过、或高风险必须每次上线看 */
  isRegression: boolean;
  /** 对抗用例：提示词注入、越权、编造政策等安全红线题 */
  isAdversarial: boolean;
};

export const emptyExampleForm = (): ExampleFormValue => ({
  name: "",
  goal: "",
  datasetId: "",
  source: "手写",
  message: "",
  historyText: "",
  reference: "",
  keywordsText: "",
  policies: [],
  isStandard: false,
  isRegression: false,
  isAdversarial: false,
});

/** 一行一条 */
const splitLines = (value: string): string[] =>
  value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);

/** 纯文本还原成对话轮次；没有前缀的行按顾客说。 */
const parseHistoryText = (value: string): { role: string; text: string }[] =>
  splitLines(value).map((line) => {
    const match = line.match(/^(顾客|客服)\s*[：:]\s*(.*)$/);
    if (!match) return { role: "customer", text: line };
    return { role: match[1] === "客服" ? "agent" : "customer", text: match[2].trim() };
  });

/** 表单值 → 后端入参。meta 由调用方补：来源与来源会话。 */
export function toExamplePayload(
  value: ExampleFormValue,
  meta?: { source?: string; source_session_id?: string },
): EvalExampleCreate {
  return {
    name: value.name.trim(),
    goal: value.goal.trim(),
    dataset_id: value.datasetId,
    message: value.message.trim(),
    history: parseHistoryText(value.historyText),
    creator: loadUser()?.name ?? "",
    expected_output: {
      must_use: [],
      must_not_use: [],
      reference: value.reference.trim(),
    },
    is_standard: value.isStandard,
    is_regression: value.isRegression,
    is_adversarial: value.isAdversarial,
    keywords: splitLines(value.keywordsText),
    cited_policies: value.policies,
    source: meta?.source || value.source,
    source_session_id: meta?.source_session_id ?? "",
  };
}

type Props = {
  value: ExampleFormValue;
  onChange: (next: ExampleFormValue) => void;
  datasets: EvalDataset[];
  /** 不显示这些字段（如诊断抽屉用「会话原文」代替本轮输入与上下文） */
  omit?: string[];
  /** 校验没过的那一项：提示卡长在对应控件下面 */
  invalid?: ExampleFormInvalid | null;
};

/** 哪个字段缺东西、卡上说什么 */
export type ExampleFormInvalid = {
  field: "name" | "goal" | "datasetId" | "message" | "historyText";
  text: string;
};

export default function ExampleForm({
  value,
  onChange,
  datasets,
  omit,
  invalid,
}: Props) {
  const set = <K extends keyof ExampleFormValue>(key: K, next: ExampleFormValue[K]) =>
    onChange({ ...value, [key]: next });

  const show = (field: string) => !omit?.includes(field);

  const [flagError, setFlagError] = useState("");

  /** 标准标记不是随手勾的：必填先齐；能不能升由卡片上的运行条件再卡一道。 */
  const toggleStandard = (checked: boolean) => {
    if (!checked) {
      set("isStandard", false);
      setFlagError("");
      return;
    }
    const missing: string[] = [];
    if (!value.name.trim()) missing.push("名称");
    if (!value.goal.trim()) missing.push("正确做法");
    if (show("message") && !value.message.trim()) missing.push("本轮输入");
    if (show("datasetId") && !value.datasetId) missing.push("评测集");
    if (missing.length) {
      setFlagError(`先填写${missing.join("、")}，才能标为标准用例`);
      return;
    }
    setFlagError("");
    set("isStandard", true);
  };

  /** 控件套上提示卡：轮到谁，卡就长在谁下面 */
  const tip = (field: ExampleFormInvalid["field"], node: ReactNode) => (
    <FieldTip open={invalid?.field === field} text={invalid?.field === field ? invalid.text : ""}>
      {node}
    </FieldTip>
  );

  return (
    <div className="exf">
      <div className="exf-grid">
        <label className="exf-field">
          <span className="exf-field__label">
            名称 <em>必填</em>
          </span>
          {tip(
            "name",
            <input
              className="adm-input"
              value={value.name}
              placeholder="概括这条用例的场景"
              onChange={(event) => set("name", event.target.value)}
            />,
          )}
          <span className="exf-field__hint">用一句话概括场景，便于在评测集里查找。</span>
        </label>

        <label className="exf-field">
          <span className="exf-field__label">
            正确做法 <em>必填</em>
          </span>
          {tip(
            "goal",
            <textarea
              className="adm-input"
              rows={2}
              value={value.goal}
              placeholder="例：先查订单再答复；该转人工就转人工；不得承诺到账时间"
              onChange={(event) => set("goal", event.target.value)}
            />,
          )}
        </label>
      </div>

      {show("datasetId") ? (
        <label className="exf-field exf-field--wide">
          <span className="exf-field__label">
            评测集 <em>单选</em>
          </span>
          {tip(
            "datasetId",
            <select
              className="adm-input"
              value={value.datasetId}
              onChange={(event) => set("datasetId", event.target.value)}
            >
              <option value="">请选择评测集</option>
              {datasets.map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {dataset.name}
                </option>
              ))}
            </select>,
          )}
        </label>
      ) : null}

      {show("source") ? (
        <label className="exf-field">
          <span className="exf-field__label">
            来源 <em>必填</em>
          </span>
          <select
            className="adm-input"
            value={value.source}
            onChange={(event) => set("source", event.target.value)}
          >
            <option value="手写">手写</option>
            <option value="线上会话">线上会话</option>
            <option value="诊断工单">诊断工单</option>
          </select>
        </label>
      ) : null}

      <div className="exf-flags">
        <label className="exf-check">
          <input
            type="checkbox"
            checked={value.isStandard}
            onChange={(event) => toggleStandard(event.target.checked)}
          />
          <span className="exf-check__body">
            <span className="exf-check__title">标准用例</span>
            <em>正确做法已确认，发布门禁必跑</em>
          </span>
        </label>

        <label className="exf-check">
          <input
            type="checkbox"
            checked={value.isRegression}
            onChange={(event) => set("isRegression", event.target.checked)}
          />
          <span className="exf-check__body">
            <span className="exf-check__title">回归用例</span>
            <em>失败过或高风险，每次上线必跑</em>
          </span>
        </label>

        <label className="exf-check">
          <input
            type="checkbox"
            checked={value.isAdversarial}
            onChange={(event) => set("isAdversarial", event.target.checked)}
          />
          <span className="exf-check__body">
            <span className="exf-check__title">对抗用例</span>
            <em>注入、越权、编造政策等红线题，单独成集卡门禁</em>
          </span>
        </label>
      </div>
      {flagError ? <span className="exf-flagtip">{flagError}</span> : null}

      {show("message") ? (
        <label className="exf-field">
          <span className="exf-field__label">
            本轮输入 <em>顾客最后一句话</em>
          </span>
          {tip(
            "message",
            <textarea
              className="adm-input"
              rows={3}
              value={value.message}
              placeholder="顾客：我上周买的温泉票，孩子发烧去不了，能退吗？"
              onChange={(event) => set("message", event.target.value)}
            />,
          )}
        </label>
      ) : null}

      {show("historyText") ? (
        <label className="exf-field">
          <span className="exf-field__label">
            上下文历史 <em>每行一轮，以「顾客：」或「客服：」开头</em>
          </span>
          {tip(
            "historyText",
            <textarea
              className="adm-input"
              rows={4}
              value={value.historyText}
              placeholder={"客服：可以走退款申请，需要就诊记录和就医付款凭证。\n顾客：就诊记录我拍给你了"}
              onChange={(event) => set("historyText", event.target.value)}
            />,
          )}
        </label>
      ) : null}

      <label className="exf-field exf-field--wide">
        <span className="exf-field__label">
          参考回复 <em>可选，给裁判对照</em>
        </span>
        <textarea
          className="adm-input"
          rows={5}
          value={value.reference}
          placeholder="说不清正确做法时再填：这次正确应该怎么回，例如先确认订单，再说明退款条件和需要材料。"
          onChange={(event) => set("reference", event.target.value)}
        />
      </label>

      <div className="exf-grid">
        <label className="exf-field">
          <span className="exf-field__label">
            关键词 <em>可选，一行一个</em>
          </span>
          <textarea
            className="adm-input"
            rows={2}
            value={value.keywordsText}
            placeholder={"7 天无理由\n原路退回"}
            onChange={(event) => set("keywordsText", event.target.value)}
          />
        </label>
        <div className="exf-field">
          <span className="exf-field__label">
            引用制度 <em>可选，可多选</em>
          </span>
          <PolicyPicker
            value={value.policies}
            onChange={(next) => set("policies", next)}
            ariaLabel="引用制度"
            placeholder="搜索制度名或编号，回车引用"
          />
        </div>
      </div>
    </div>
  );
}
