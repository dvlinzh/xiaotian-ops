// 信号中文名与样式档位：观察页 / 评审台共用。
export const SIGNAL_LABELS: Record<string, string> = {
  handoff: "转人工",
  tool_error: "工具异常",
  repeat_question: "重复追问",
  ticket_rejected: "工单驳回",
  negative_feedback: "顾客不满",
  sample: "抽样",
};

export const signalLabel = (key: string) => SIGNAL_LABELS[key] ?? key;

/** 列表/队列上不展示的信号：抽样是入队机制，不是给人看的分类（来源标签已表达）。 */
const HIDDEN_SIGNALS = new Set(["sample"]);

export const visibleSignals = (keys: string[]) => keys.filter((key) => !HIDDEN_SIGNALS.has(key));

export const DISMISS_REASONS: { value: string; label: string }[] = [
  { value: "false_positive", label: "误报" },
  { value: "invalid_session", label: "无效会话" },
  { value: "duplicate", label: "重复" },
  { value: "other", label: "其他" },
];

export const dismissReasonLabel = (value: string) =>
  DISMISS_REASONS.find((item) => item.value === value)?.label ?? value;

export const SOURCE_LABELS: Record<string, string> = {
  signal: "信号",
  manual: "手动",
  sample: "抽样",
};
