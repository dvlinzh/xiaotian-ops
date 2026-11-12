// Observe · 会话审阅工作台：左队列（可折叠）/ 中会话原文（气泡）/ 右评分标注。
// 数据全部来自后端 Observe 接口（/api/observe/*），没有前端假数据。
// 工作流：↑ 通过 · ↓ 不通过 · ← 上一条 · → 下一条（焦点在输入框或弹窗打开时不劫持）。
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import type { ReactNode } from "react";

import { api, loadUser } from "../../api";
import type {
  EvalCapability,
  EvalDataset,
  ObserveMessage,
  ObserveModelCall,
  ObserveRubric,
  ObserveRubricOption,
  ObserveSession,
  ObserveSessionDetail,
  ObserveTrace,
  ObserveTraceEvent,
  ObserveTraceSnapshot,
} from "../../types";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "./ExampleForm";
import type { ExampleFormValue } from "./ExampleForm";
import "./ops.css";

type Filter = "" | "pending" | "annotated" | "failed" | "waiting_human";
type Verdict = "pass" | "fail" | "none";

interface RubricDraft {
  mode: "create" | "edit";
  key: string;
  nameZh: string;
  description: string;
  required: boolean;
  optionsText: string;
}

const fmtClock = (iso: string | null) => {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

const fmtMs = (ms: number) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`);

const fmtTokens = (tokens: number | undefined) => {
  if (!tokens) return "0";
  if (tokens >= 10000) return `${(tokens / 1000).toFixed(1)}k`;
  return tokens.toLocaleString("en-US");
};

const fmtValue = (value: unknown): string => {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
};

/** 工具参数：后端给 tool_args 就用，没有就从 content 里解析（get_order({"order_no": "8821"})）。 */
const toolArgs = (message: { tool_args?: Record<string, unknown> | null; content: string }) => {
  if (message.tool_args && typeof message.tool_args === "object") {
    return Object.entries(message.tool_args).map(([key, value]) => ({ key, value: fmtValue(value) }));
  }
  const matched = /\(([\s\S]*)\)\s*$/.exec(message.content ?? "");
  if (!matched) return [];
  try {
    const parsed: unknown = JSON.parse(matched[1]);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return Object.entries(parsed as Record<string, unknown>).map(([key, value]) => ({
        key,
        value: fmtValue(value),
      }));
    }
  } catch {
    return [];
  }
  return [];
};

/** 工具调用名与结果摘要：内容形如「get_order → 订单号 8821, 产品 1」。 */
const toolCall = (message: { tool_name?: string | null; tool_result_summary?: string | null; content: string }) => {
  const content = message.content ?? "";
  const [head, ...rest] = content.split("→");
  return {
    name: message.tool_name || head.trim() || "工具调用",
    summary: message.tool_result_summary ?? rest.join("→").trim(),
  };
};

/** 模型调用的三段全文：后端可能给扁平字段，也可能给 messages 数组。 */
const callTexts = (call: ObserveModelCall) => {
  if (call.system || call.user || call.assistant) {
    return { system: call.system ?? "", user: call.user ?? "", assistant: call.assistant ?? "" };
  }
  const out = { system: "", user: "", assistant: "" };
  (call.messages ?? []).forEach((message) => {
    const slot = message.role === "system" ? "system" : message.role === "user" ? "user" : "assistant";
    out[slot] = out[slot] ? `${out[slot]}\n\n${message.content}` : message.content;
  });
  return out;
};

const callsOf = (trace: ObserveTrace): ObserveModelCall[] => trace.calls ?? trace.model_calls ?? [];

/** 通过 / 不通过 对应的选项：优先取 pass / fail，取不到就取第一个 tone=ok / tone=bad */
const verdictOption = (rubric: ObserveRubric, kind: "ok" | "bad"): ObserveRubricOption | undefined => {
  const wanted = kind === "ok" ? "pass" : "fail";
  return (
    rubric.options.find((item) => item.value === wanted) ??
    rubric.options.find((item) => item.tone === kind)
  );
};

/** 快照分组：后端是扁平 dict，按用途分组展示，未知键归到「其他」。 */
const SNAPSHOT_GROUPS: { title: string; short: string; keys: string[] }[] = [
  { title: "理解 Understanding", short: "理解", keys: ["understanding"] },
  { title: "思考 Thinking", short: "思考", keys: ["thought", "think_decision", "turn_run"] },
  { title: "计划 Plan", short: "计划", keys: ["plan", "plan_step", "ready_to_reply"] },
  { title: "路由判定 Routing", short: "路由", keys: ["route", "route_assessment"] },
  { title: "安全判定 Safety", short: "安全", keys: ["safety_action", "safety_assessment"] },
  { title: "转人工 Handoff", short: "转人工", keys: ["handoff", "handoff_reason", "handoff_packet"] },
  {
    title: "回复 Reply",
    short: "回复",
    keys: ["reply_mode", "reply_intent", "handling_mode", "tool_result", "verify_result", "material_pack"],
  },
];

/** trace 里已经单独展示、不进快照分组的字段 */
const TRACE_OWN_FIELDS = [
  "id",
  "created_at",
  "reply",
  "nodes",
  "tool_used",
  "elapsed_ms",
  "steps",
  "tokens_total",
  "model",
  "prompt_version",
  "calls",
  "model_calls",
  "snapshots",
  "events",
];

/** 折叠条右侧的一句话摘要 */
const snapshotSummary = (trace: ObserveTrace) => {
  const merged: Record<string, unknown> = { ...trace, ...(trace.snapshots ?? {}) };
  const shorts = SNAPSHOT_GROUPS.filter((group) =>
    group.keys.some((key) => !isEmpty(merged[key])),
  ).map((group) => group.short);
  return shorts.slice(0, 3).join(" / ") || "无";
};

const callsSummary = (trace: ObserveTrace) => {
  const names = Array.from(
    new Set(callsOf(trace).map((call) => call.node_id).filter(Boolean)),
  );
  return names.slice(0, 3).join(" / ") || "无";
};

const eventsSummary = (trace: ObserveTrace) => {
  const events = trace.events ?? [];
  return events[events.length - 1]?.type || "无";
};

const isEmpty = (value: unknown) =>
  value === null ||
  value === undefined ||
  value === "" ||
  (typeof value === "object" && Object.keys(value as object).length === 0);

const parseOptions = (text: string): ObserveRubricOption[] =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [value, label, tone] = line.split("|").map((part) => part.trim());
      const toneValue: ObserveRubricOption["tone"] =
        tone === "ok" || tone === "bad" || tone === "muted" ? tone : "muted";
      return { value: value ?? "", label_zh: label || value || "", tone: toneValue };
    })
    .filter((option) => option.value);

const optionsToText = (options: ObserveRubricOption[]) =>
  options.map((option) => `${option.value}|${option.label_zh}|${option.tone}`).join("\n");

/** 任意值：对象/数组用 JSON 展开，其余直接显示 */
function ValueView({ value }: { value: unknown }) {
  if (value === null || value === undefined || value === "") {
    return <span className="ops-snap__none">—</span>;
  }
  if (typeof value === "object") {
    return <pre className="ops-snap__json">{JSON.stringify(value, null, 2)}</pre>;
  }
  return <span className="ops-snap__text">{String(value)}</span>;
}

/** ---------- 存为用例：会话 → 用例初稿 ---------- */

/** 一轮：顾客提问 + 其后的客服/bot 答；history 是这一轮之前的顾客/客服消息 */
type DraftTurn = {
  question: string;
  answer: string;
  /** 这一轮的答复来自谁 */
  answerRole: "bot" | "agent";
  /** 这一轮里有 bot 答（用来挑默认轮次） */
  hasBot: boolean;
  history: { role: "customer" | "agent"; text: string }[];
};

/** 压成一行：历史按行拼，多行内容不能占两行 */
const flatText = (text: string) => (text ?? "").replace(/\s+/g, " ").trim();

/** 截断：总长不超过 max（省略号算在内） */
const clip = (text: string, max: number) => {
  const flat = flatText(text);
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat;
};

/** 会话原文 → 轮次；tool 行是 trace 的一部分，不算对话 */
const buildTurns = (messages: ObserveMessage[]): DraftTurn[] => {
  const turns: DraftTurn[] = [];
  const seen: { role: "customer" | "agent"; text: string }[] = [];
  let current: DraftTurn | null = null;
  messages.forEach((message) => {
    if (message.role === "tool") return;
    if (message.role === "user") {
      current = {
        question: message.content,
        answer: "",
        answerRole: "bot",
        hasBot: false,
        history: [...seen],
      };
      turns.push(current);
      seen.push({ role: "customer", text: message.content });
      return;
    }
    if (current) {
      if (!current.answer) {
        current.answer = message.content;
        current.answerRole = message.role === "agent" ? "agent" : "bot";
      }
      if (message.role === "bot") current.hasBot = true;
    }
    seen.push({ role: "agent", text: message.content });
  });
  return turns;
};

/** 会话原文：每行一轮，「顾客：」「客服：」开头，tool 行不算对话 */
const sessionText = (messages: ObserveMessage[]) =>
  messages
    .filter((message) => message.role !== "tool")
    .map((message) => `${message.role === "user" ? "顾客" : "客服"}：${flatText(message.content)}`)
    .join("\n");

/** 原文拆成两段：最后一条顾客发言是本轮输入，其余是上下文 */
const splitContext = (text: string) => {
  const lines = text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  let cut = -1;
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    if (lines[index].startsWith("顾客")) {
      cut = index;
      break;
    }
  }
  if (cut < 0) return { message: "", historyText: lines.join("\n") };
  const match = lines[cut].match(/^顾客\s*[：:]\s*(.*)$/);
  return {
    message: match ? match[1].trim() : lines[cut],
    historyText: lines.slice(0, cut).join("\n"),
  };
};

/** intent → 初稿猜测：目标、难度、风险、候选数据集关键词 */
const INTENT_GUESSES: {
  match: string;
  goal: string;
  difficulty: string;
  risk: string;
  dataset: string;
}[] = [
  { match: "refund", goal: "退款窗口判断", difficulty: "中", risk: "高", dataset: "退款" },
  { match: "reschedule", goal: "改期条件判断", difficulty: "中", risk: "中", dataset: "改期" },
  { match: "invoice", goal: "发票开具处理", difficulty: "易", risk: "低", dataset: "查单" },
  { match: "order", goal: "订单信息查询", difficulty: "易", risk: "低", dataset: "查单" },
  { match: "complaint", goal: "投诉转人工处理", difficulty: "难", risk: "高", dataset: "" },
  { match: "presale", goal: "售前推荐匹配", difficulty: "中", risk: "低", dataset: "售前" },
  { match: "inquiry", goal: "一般咨询答复", difficulty: "易", risk: "低", dataset: "" },
];

/** 按 intent 猜初值；认不出来就留空，交给人填 */
const guessByIntent = (intent: string) =>
  INTENT_GUESSES.find((item) => (intent ?? "").includes(item.match)) ?? null;

/** 猜家（数据集）：名字命中关键词的那一个，人再确认 */
const guessDatasetId = (datasets: EvalDataset[], keyword: string) => {
  if (!keyword) return "";
  const hit = datasets.find((dataset) => dataset.name.includes(keyword));
  return hit ? hit.id : "";
};

/** 名称初稿：会话第一句顾客提问截断，≤24 字 */
const autoName = (detail: ObserveSessionDetail) => {
  const firstQuestion = detail.messages.find((message) => message.role === "user");
  return clip(firstQuestion?.content || detail.session.request_summary || "", 24);
};

/** 从会话抽一份初稿；期望值不自动生成 */
const draftFromSession = (
  detail: ObserveSessionDetail,
  datasets: EvalDataset[],
  reference: string,
): ExampleFormValue => {
  const guess = guessByIntent(detail.session.intent);
  return {
    ...emptyExampleForm(),
    name: autoName(detail),
    goal: guess?.goal ?? "",
    datasetId: guessDatasetId(datasets, guess?.dataset ?? ""),
    difficulty: guess?.difficulty ?? "",
    risk: guess?.risk ?? "",
    reference,
  };
};

export default function Ops() {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<Filter>("");
  const [queueOpen, setQueueOpen] = useState(true);
  const [sessions, setSessions] = useState<ObserveSession[]>([]);
  const [counts, setCounts] = useState({ pending: 0, annotated: 0, failed: 0 });
  const [listError, setListError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ObserveSessionDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [rubrics, setRubrics] = useState<ObserveRubric[]>([]);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [scores, setScores] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [reference, setReference] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [flash, setFlash] = useState<{ text: string; tone: "ok" | "bad" } | null>(null);
  // 从用例卡点「来源会话」跳过来时带着 ?session=xxx，直接选中那条会话。
  const [searchParams] = useSearchParams();
  const deepLinkSession = searchParams.get("session") ?? "";
  const [draft, setDraft] = useState<RubricDraft | null>(null);
  const [draftError, setDraftError] = useState("");
  const [draftSaving, setDraftSaving] = useState(false);
  // 存为用例：从会话抽初稿，人逐字段确认后才落库
  /** 会话原文：完整的一整段对话，人可直接改 */
  const [caseContext, setCaseContext] = useState("");
  const [caseStep, setCaseStep] = useState<"auto" | "fill">("auto");
  const [caseDraft, setCaseDraft] = useState<ExampleFormValue | null>(null);
  const [caseDatasets, setCaseDatasets] = useState<EvalDataset[]>([]);
  const [caseCaps, setCaseCaps] = useState<EvalCapability[]>([]);
  const [caseError, setCaseError] = useState("");
  const [caseSaving, setCaseSaving] = useState(false);

  const loadSessions = useCallback(async (status: Filter) => {
    try {
      const res = await api.getObserveSessions(status, 50);
      setSessions(res.sessions);
      setCounts(res.counts);
      setListError("");
      return res.sessions;
    } catch (err) {
      setListError(err instanceof Error ? err.message : "会话列表加载失败");
      return null;
    }
  }, []);

  const loadRubrics = useCallback(async () => {
    try {
      const res = await api.getObserveRubrics();
      setRubrics(res.rubrics);
    } catch {
      setRubrics([]);
    }
  }, []);

  useEffect(() => {
    void loadSessions(filter);
  }, [filter, loadSessions]);

  useEffect(() => {
    void loadRubrics();
  }, [loadRubrics]);

  // 队列加载完默认选中第一条；带了 ?session= 就优先选那一条。
  useEffect(() => {
    if (selectedId) return;
    if (deepLinkSession) {
      setSelectedId(deepLinkSession);
      return;
    }
    if (sessions.length) setSelectedId(sessions[0].session_id);
  }, [sessions, selectedId, deepLinkSession]);

  // 换会话：拉原文 + 每轮 trace，并把已有标注回填到右栏
  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let alive = true;
    setDetailError("");
    setOpen({});
    api
      .getObserveSession(selectedId)
      .then((res) => {
        if (!alive) return;
        setDetail(res);
        const last = res.annotations[0];
        setScores({ ...(last?.scores ?? res.session.scores ?? {}) });
        setNote(last?.note ?? res.session.note ?? "");
        setReference(last?.reference ?? res.session.reference ?? "");
        setDirty(false);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setDetail(null);
        setDetailError(err instanceof Error ? err.message : "会话详情加载失败");
      });
    return () => {
      alive = false;
    };
  }, [selectedId]);

  const traceById = useMemo(() => {
    const map = new Map<string, ObserveTrace>();
    (detail?.traces ?? []).forEach((trace) => map.set(String(trace.id), trace));
    return map;
  }, [detail]);

  const activeRubrics = useMemo(() => rubrics.filter((rubric) => rubric.enabled), [rubrics]);

  /** 队列项三态：未标注 / 已确认通过 / 已确认不通过 */
  const verdictOf = (session: ObserveSession): Verdict => {
    const value = session.scores?.correctness;
    if (!value) return "none";
    const option = rubrics
      .find((rubric) => rubric.key === "correctness")
      ?.options.find((item) => item.value === value);
    if (option?.tone === "ok") return "pass";
    if (option?.tone === "bad") return "fail";
    if (value === "pass") return "pass";
    if (value === "fail") return "fail";
    return "none";
  };

  const verdictLabel = (session: ObserveSession): string => {
    const value = session.scores?.correctness;
    if (!value) return "";
    const option = rubrics
      .find((rubric) => rubric.key === "correctness")
      ?.options.find((item) => item.value === value);
    return option?.label_zh ?? (verdictOf(session) === "pass" ? "通过" : "不通过");
  };

  /** 可展开的折叠项：tool 行 + bot 行的 trace + trace 内三块分组 + 每个模型调用 */
  const collapsible = useMemo(() => {
    const keys: string[] = [];
    (detail?.messages ?? []).forEach((message) => {
      if (message.role === "tool") keys.push(`tool:${message.seq}`);
      if (message.role === "bot" && message.trace_id != null && traceById.has(String(message.trace_id))) {
        const trace = traceById.get(String(message.trace_id));
        const id = message.trace_id;
        keys.push(`trace:${id}`);
        keys.push(`group:snap:${id}`);
        keys.push(`group:calls:${id}`);
        keys.push(`group:events:${id}`);
        callsOf(trace!).forEach((_, index) => keys.push(`call:${id}:${index}`));
      }
    });
    return keys;
  }, [detail, traceById]);

  const allOpen = collapsible.length > 0 && collapsible.every((key) => open[key]);

  const toggle = (key: string) => setOpen((prev) => ({ ...prev, [key]: !prev[key] }));

  const toggleAll = () => {
    if (allOpen) {
      setOpen({});
      return;
    }
    setOpen(Object.fromEntries(collapsible.map((key) => [key, true])));
  };

  const saveNow = useCallback(
    async (
      nextScores: Record<string, string>,
      nextNote: string,
      nextReference: string,
      sessionId: string | null = selectedId,
    ): Promise<boolean> => {
      if (!sessionId) return false;
      setSaving(true);
      try {
        await api.postObserveAnnotation(sessionId, {
          scores: nextScores,
          note: nextNote,
          reference: nextReference,
        });
        setFlash({ text: "已标注", tone: "ok" });
        setDirty(false);
        await loadSessions(filter);
        return true;
      } catch (err) {
        setFlash({ text: err instanceof Error ? err.message : "保存失败", tone: "bad" });
        return false;
      } finally {
        setSaving(false);
      }
    },
    [selectedId, filter, loadSessions],
  );

  /** 快速判定：把 correctness 设为 pass/fail 并立刻保存；再点一次同一个 = 取消选择 */
  const judge = useCallback(
    async (kind: "ok" | "bad") => {
      if (!selectedId) return;
      const rubric = rubrics.find((item) => item.key === "correctness") ?? rubrics[0];
      if (!rubric) return;
      const option = verdictOption(rubric, kind);
      if (!option) return;
      const nextScores = { ...scores };
      if (nextScores[rubric.key] === option.value) {
        delete nextScores[rubric.key];
      } else {
        nextScores[rubric.key] = option.value;
      }
      setScores(nextScores);
      await saveNow(nextScores, note, reference);
    },
    [selectedId, rubrics, scores, note, reference, saveNow],
  );

  /** 上一条 / 下一条：切换会话；有未保存修改时先自动保存 */
  const step = useCallback(
    async (delta: number) => {
      if (!sessions.length) return;
      const index = sessions.findIndex((item) => item.session_id === selectedId);
      const target = sessions[index + delta];
      if (!target) return;
      if (dirty) {
        const ok = await saveNow(scores, note, reference);
        if (!ok) return;
      }
      setSelectedId(target.session_id);
    },
    [sessions, selectedId, dirty, scores, note, reference, saveNow],
  );

  // 快捷键：焦点在输入框或弹窗打开时不劫持
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (draft || caseDraft) return;
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || target?.isContentEditable) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "ArrowUp") {
        event.preventDefault();
        void judge("ok");
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        void judge("bad");
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        void step(-1);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        void step(1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [draft, caseDraft, judge, step]);

  const submitDraft = async () => {
    if (!draft) return;
    const options = parseOptions(draft.optionsText);
    if (!draft.key.trim() || !options.length) {
      setDraftError("key 不能为空，至少写一条选项（值|中文标签）");
      return;
    }
    setDraftSaving(true);
    setDraftError("");
    try {
      if (draft.mode === "create") {
        await api.createObserveRubric({
          key: draft.key.trim(),
          name_zh: draft.nameZh.trim(),
          description: draft.description.trim(),
          options,
          required: draft.required,
          order: rubrics.reduce((max, item) => Math.max(max, item.order), 0) + 1,
        });
      } else {
        await api.updateObserveRubric(draft.key.trim(), {
          name_zh: draft.nameZh.trim(),
          description: draft.description.trim(),
          options,
          required: draft.required,
        });
      }
      await loadRubrics();
      setDraft(null);
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : "保存评分项失败");
    } finally {
      setDraftSaving(false);
    }
  };

  const openDraft = (rubric?: ObserveRubric) => {
    setDraftError("");
    setDraft(
      rubric
        ? {
            mode: "edit",
            key: rubric.key,
            nameZh: rubric.name_zh,
            description: rubric.description,
            required: rubric.required,
            optionsText: optionsToText(rubric.options),
          }
        : { mode: "create", key: "", nameZh: "", description: "", required: false, optionsText: "" },
    );
  };

  const session = detail?.session;

  /** 通过 / 不通过 按钮的选中态（再点一次同一个 = 取消） */
  const verdictRubric = rubrics.find((item) => item.key === "correctness") ?? rubrics[0];
  const passOption = verdictRubric ? verdictOption(verdictRubric, "ok") : undefined;
  const failOption = verdictRubric ? verdictOption(verdictRubric, "bad") : undefined;
  const passOn = Boolean(
    verdictRubric && passOption && scores[verdictRubric.key] === passOption.value,
  );
  const failOn = Boolean(
    verdictRubric && failOption && scores[verdictRubric.key] === failOption.value,
  );
  const nodeMax = useMemo(() => {
    const nodes = detail?.traces.flatMap((trace) => trace.nodes) ?? [];
    return nodes.reduce((max, node) => Math.max(max, node.ms), 0);
  }, [detail]);

  /** 会话里的轮次：顾客提问 + 其后的客服/bot 答 */
  const sessionTurns = useMemo(() => buildTurns(detail?.messages ?? []), [detail]);

  /** 打开「新建用例」面板：拉一次数据集与能力清单，再把会话抽成初稿 */
  const openCasePanel = async () => {
    if (!detail || !selectedId) return;
    setCaseError("");
    setCaseSaving(false);
    setCaseStep("auto");
    let datasets: EvalDataset[] = [];
    let capabilities: EvalCapability[] = [];
    try {
      const [datasetRes, toolRes] = await Promise.all([api.getEvalDatasets(), api.getEvalTools()]);
      datasets = datasetRes.datasets ?? [];
      capabilities = toolRes.capabilities ?? [];
    } catch (err) {
      setCaseError(err instanceof Error ? err.message : "读取数据集与能力清单失败");
    }
    const value = draftFromSession(detail, datasets, reference);
    // 会话原文完整带进来；本轮输入与上下文从原文里拆
    const text = sessionText(detail.messages);
    const { message, historyText } = splitContext(text);
    value.message = message;
    value.historyText = historyText;
    value.creator = loadUser()?.name ?? "";
    setCaseDatasets(datasets);
    setCaseCaps(capabilities);
    setCaseContext(text);
    setCaseDraft(value);
  };

  /** 改原文：本轮输入与上下文跟着重算，其余字段保留人改过的 */
  const changeCaseContext = (text: string) => {
    setCaseContext(text);
    const { message, historyText } = splitContext(text);
    setCaseDraft((prev) => (prev ? { ...prev, message, historyText } : prev));
  };

  /** 第 1 步 → 第 2 步：名称与本轮输入必填 */
  const goCaseFill = () => {
    if (!caseDraft) return;
    if (!caseDraft.name.trim() || !caseDraft.message.trim()) {
      setCaseError("名称和顾客发言都要有。");
      return;
    }
    setCaseError("");
    setCaseStep("fill");
  };

  /** 存为用例：落库后跳到 Dataset 页并选中它 */
  const saveCase = async () => {
    if (!caseDraft || !selectedId) return;
    setCaseSaving(true);
    setCaseError("");
    try {
      const res = await api.createEvalExample(
        toExamplePayload(caseDraft, { source: "线上 Run", source_session_id: selectedId }),
      );
      setCaseDraft(null);
      navigate(`/admin/evalset?example=${res.example.id}`);
    } catch (err) {
      setCaseError(err instanceof Error ? err.message : "保存用例失败");
    } finally {
      setCaseSaving(false);
    }
  };

  const snapshotGroups = (trace: ObserveTrace) => {
    const merged: ObserveTraceSnapshot = { ...trace, ...(trace.snapshots ?? {}) };
    const used = new Set<string>();
    const groups = SNAPSHOT_GROUPS.map((group) => {
      const rows = group.keys
        .filter((key) => !isEmpty(merged[key]))
        .map((key) => ({ key, value: merged[key] }));
      rows.forEach((row) => used.add(row.key));
      return { title: group.title, rows };
    }).filter((group) => group.rows.length > 0);
    const rest = Object.keys(merged)
      .filter((key) => !used.has(key) && !isEmpty(merged[key]) && !TRACE_OWN_FIELDS.includes(key))
      .map((key) => ({ key, value: merged[key] }));
    if (rest.length) groups.push({ title: "其他 Other", rows: rest });
    return groups;
  };

  return (
    <div className={`adm-page ops-page${queueOpen ? "" : " is-collapsed"}`}>
      <header className="ops-head">
        <h1 className="adm-page-title">Observe</h1>
        <span className="ops-head__meta">队列共 {sessions.length} 条会话</span>
      </header>

      {/* ---------- 左栏：队列 ---------- */}
      <aside className="ops-panel ops-queue" aria-label="会话队列">
        <div className="ops-queue__stats">
          {(
            [
              { key: "pending" as Filter, label: "待标注", count: counts.pending },
              { key: "annotated" as Filter, label: "已标注", count: counts.annotated },
              { key: "failed" as Filter, label: "有问题", count: counts.failed },
            ]
          ).map((item) => (
            <button
              key={item.key}
              type="button"
              className={`ops-queue__stat${filter === item.key ? " is-on" : ""}`}
              onClick={() => setFilter(filter === item.key ? "" : item.key)}
              title={`只看${item.label}的会话`}
            >
              <b>{item.count}</b>
              <span>{item.label}</span>
            </button>
          ))}
        </div>

        <div className="ops-queue__filters">
          <button
            type="button"
            className={`ops-chip${filter === "" ? " is-on" : ""}`}
            onClick={() => setFilter("")}
          >
            全部
          </button>
          <button
            type="button"
            className={`ops-chip${filter === "waiting_human" ? " is-on" : ""}`}
            onClick={() => setFilter(filter === "waiting_human" ? "" : "waiting_human")}
          >
            转人工
          </button>
        </div>

        <div className="ops-queue__list">
          {listError ? <p className="ops-empty">{listError}</p> : null}
          {!listError && sessions.length === 0 ? (
            <p className="ops-empty">这个筛选下没有会话。</p>
          ) : null}
          {sessions.map((item) => {
            const isActive = item.session_id === selectedId;
            const handoff = item.has_human_reply || item.handling_mode === "waiting_human";
            const verdict = verdictOf(item);
            return (
              <button
                key={item.session_id}
                type="button"
                className={`ops-qitem${isActive ? " is-active" : ""}`}
                onClick={() => setSelectedId(item.session_id)}
              >
                <span className="ops-qitem__top">
                  <span className="ops-qitem__no">{item.conversation_no || "无编号"}</span>
                  {handoff ? <span className="ops-tag ops-tag--handoff">转人工</span> : null}
                  {verdict === "pass" ? (
                    <span className="ops-tag ops-tag--pass">{verdictLabel(item)}</span>
                  ) : null}
                  {verdict === "fail" ? (
                    <span className="ops-tag ops-tag--fail">{verdictLabel(item)}</span>
                  ) : null}
                </span>
                <span className="ops-qitem__sum">{item.request_summary || "（无摘要）"}</span>
                <span className="ops-qitem__meta">
                  {item.turn_count} 轮 · {item.trace_count} trace · {item.last_message_at?.slice(5, 16).replace("T", " ") ?? "—"}
                </span>
              </button>
            );
          })}
        </div>
      </aside>

      {/* ---------- 中栏：会话原文 ---------- */}
      <section className="ops-panel ops-main" aria-label="会话原文">
        <div className="ops-main__head">
          <button
            type="button"
            className="ops-btn ops-btn--quiet"
            onClick={() => setQueueOpen((open) => !open)}
            title={queueOpen ? "收起左侧队列" : "展开左侧队列"}
          >
            {queueOpen ? "⟨ 收起队列" : "展开队列 ⟩"}
          </button>
          <span className="ops-main__no">{session?.conversation_no || "—"}</span>
          <span className="ops-main__count">{session?.turn_count ?? 0} 轮</span>
          <div className="ops-main__actions">
            <button
              type="button"
              className="ops-btn"
              onClick={toggleAll}
              disabled={collapsible.length === 0}
            >
              {allOpen ? "收起全部" : "展开全部"}
            </button>
          </div>
        </div>

        <div className="ops-thread">
          <div className="ops-thread__inner">
            {detailError ? <p className="ops-empty">{detailError}</p> : null}
            {!detailError && !detail ? <p className="ops-empty">正在加载会话…</p> : null}
            {detail?.messages.map((message) => {
              const isTool = message.role === "tool";
              const trace =
                message.role === "bot" && message.trace_id != null
                  ? traceById.get(String(message.trace_id))
                  : undefined;
              const key = isTool ? `tool:${message.seq}` : `trace:${message.trace_id}`;
              const expanded = Boolean(open[key]);
              const call = isTool ? toolCall(message) : null;
              const args = isTool ? toolArgs(message) : [];
              const bubbleClass =
                message.role === "user"
                  ? "user"
                  : message.role === "agent"
                    ? "agent"
                    : "bot";
              return (
                <div key={message.seq} className="ops-item">
                  {isTool ? null : (
                    <div className={`ops-bubble-row ops-bubble-row--${bubbleClass}`}>
                      <div className={`ops-bubble ops-bubble--${bubbleClass}`}>
                        {message.content}
                      </div>
                      {fmtClock(message.created_at) ? (
                        <span className="ops-bubble__time">{fmtClock(message.created_at)}</span>
                      ) : null}
                    </div>
                  )}

                  {isTool ? (
                    <div className="ops-fold ops-fold--tool">
                      <button
                        type="button"
                        className="ops-fold__head"
                        aria-expanded={expanded}
                        onClick={() => toggle(key)}
                      >
                        <span className="ops-fold__caret" />
                        <span className="ops-fold__role">工具</span>
                        <span className="ops-fold__title">{call?.name}</span>
                        {call?.summary ? (
                          <span className="ops-fold__hint">→ {call.summary}</span>
                        ) : null}
                      </button>
                      {expanded ? (
                        <div className="ops-fold__body">
                          {args.length ? (
                            <div className="ops-kv">
                              <span className="ops-kv__k">参数</span>
                              {args.map((item) => (
                                <span className="ops-kv__row" key={item.key}>
                                  <b>{item.key}</b>
                                  <span>{item.value}</span>
                                </span>
                              ))}
                            </div>
                          ) : null}
                          {call?.summary ? (
                            <p className="ops-fold__result">结果：{call.summary}</p>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  {trace ? (
                    <div className="ops-fold ops-fold--trace">
                      <button
                        type="button"
                        className="ops-fold__head"
                        aria-expanded={expanded}
                        onClick={() => toggle(key)}
                      >
                        <span className="ops-fold__caret" />
                        <span className="ops-fold__title">本轮 trace</span>
                        <span className="ops-fold__hint">
                          {trace.nodes.map((node) => `${node.name} ${Math.round(node.ms)}ms`).join(" · ") ||
                            fmtMs(trace.elapsed_ms)}
                        </span>
                      </button>
                      {expanded ? (
                        <div className="ops-fold__body">
                          <div className="ops-nodes">
                            {trace.nodes.length === 0 ? (
                              <p className="ops-fold__none">这一轮没有节点耗时记录。</p>
                            ) : (
                              trace.nodes.map((node, index) => (
                                <div className="ops-node" key={`${node.name}-${index}`}>
                                  <span className="ops-node__name">{node.name}</span>
                                  <span className="ops-node__bar">
                                    <i
                                      style={{
                                        width: `${Math.max(
                                          4,
                                          Math.min(100, (node.ms / Math.max(nodeMax, 1)) * 100),
                                        )}%`,
                                      }}
                                    />
                                  </span>
                                  <span className="ops-node__ms">{fmtMs(node.ms)}</span>
                                </div>
                              ))
                            )}
                          </div>

                          <div className="ops-trace__grid">
                            <TraceGroup
                              title="快照 Snapshots"
                              count={snapshotGroups(trace).length}
                              summary={snapshotSummary(trace)}
                              open={Boolean(open[`group:snap:${trace.id}`])}
                              onToggle={() => toggle(`group:snap:${trace.id}`)}
                            >
                              <TraceSnapshots groups={snapshotGroups(trace)} />
                            </TraceGroup>

                            <TraceGroup
                              title="模型调用 Model Calls"
                              count={callsOf(trace).length}
                              summary={callsSummary(trace)}
                              open={Boolean(open[`group:calls:${trace.id}`])}
                              onToggle={() => toggle(`group:calls:${trace.id}`)}
                            >
                              <TraceCalls trace={trace} open={open} toggle={toggle} />
                            </TraceGroup>

                            <TraceGroup
                              title="事件 Events"
                              count={(trace.events ?? []).length}
                              summary={eventsSummary(trace)}
                              open={Boolean(open[`group:events:${trace.id}`])}
                              onToggle={() => toggle(`group:events:${trace.id}`)}
                            >
                              <TraceEvents events={trace.events ?? []} />
                            </TraceGroup>
                          </div>

                          <div className="ops-fold__meta">
                            <span>合计 {fmtMs(trace.elapsed_ms)}</span>
                            <span>tokens {fmtTokens(trace.tokens_total)}</span>
                            <span>工具 {trace.tool_used.join("、") || "无"}</span>
                            <span>模型 {trace.model || "—"}</span>
                            <span>prompt {trace.prompt_version || "—"}</span>
                            <span>模式 {trace.reply_mode || "—"}</span>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>

        <div className="ops-main__foot">
          <div className="ops-main__footinner">
            {session ? (
              <>
                <span>轮次 {session.turn_count}</span>
                <span>tokens {fmtTokens(session.tokens_total)}</span>
                <span>模型 {session.model || "—"}</span>
                <span>prompt {session.prompt_version || "—"}</span>
                <span>节点耗时合计 {fmtMs(session.elapsed_ms)}</span>
              </>
            ) : (
              <span>选择左侧队列里的一条会话。</span>
            )}
          </div>
        </div>

        {/* 判定按钮贴在会话正文下方：整行 680 居中，最显眼的位置 */}
        <div className="ops-decide">
          <div className="ops-decide__row">
            <button
              type="button"
              className={`ops-btn ops-btn--ok${passOn ? " is-on" : ""}`}
              disabled={!selectedId || saving}
              onClick={() => void judge("ok")}
            >
              通过
            </button>
            <button
              type="button"
              className={`ops-btn ops-btn--bad${failOn ? " is-on" : ""}`}
              disabled={!selectedId || saving}
              onClick={() => void judge("bad")}
            >
              不通过
            </button>
            <button
              type="button"
              className="ops-btn"
              disabled={!selectedId || saving}
              onClick={() => void step(-1)}
            >
              上一条
            </button>
            <button
              type="button"
              className="ops-btn"
              disabled={!selectedId || saving}
              onClick={() => void step(1)}
            >
              下一条
            </button>
          </div>
          <p className="ops-shortcut">↑ 通过　↓ 不通过　← 上一条　→ 下一条</p>
        </div>
      </section>

      {/* ---------- 右栏：评分与标注 ---------- */}
      <aside className="ops-panel ops-review" aria-label="评分与标注">
        <div className="ops-review__scroll">
          <section className="ops-rblock">
            <div className="ops-rblock__head">
              <h2 className="ops-rblock__title">评分项 Feedback</h2>
              <button type="button" className="ops-linkbtn" onClick={() => openDraft()}>
                ＋添加评分项
              </button>
            </div>

            {activeRubrics.length === 0 ? (
              <p className="ops-rblock__text">还没有评分项，先添加一条。</p>
            ) : null}

            {activeRubrics.map((rubric) => (
              <div className="ops-rubric" key={rubric.key}>
                <div className="ops-rubric__head">
                  <span className="ops-rubric__key">{rubric.key}</span>
                  <span className="ops-rubric__name">{rubric.name_zh}</span>
                  <button
                    type="button"
                    className="ops-linkbtn ops-rubric__edit"
                    onClick={() => openDraft(rubric)}
                  >
                    编辑
                  </button>
                </div>
                {rubric.description ? <p className="ops-rubric__desc">{rubric.description}</p> : null}
                <div className="ops-opts">
                  {rubric.options.map((option) => {
                    const on = scores[rubric.key] === option.value;
                    return (
                      <button
                        key={option.value}
                        type="button"
                        className={`ops-opt ops-opt--${option.tone}${on ? " is-on" : ""}`}
                        onClick={() => {
                          setScores((prev) => ({ ...prev, [rubric.key]: option.value }));
                          setDirty(true);
                        }}
                      >
                        {option.label_zh}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </section>

          <section className="ops-rblock">
            <h2 className="ops-rblock__title">评审备注 Reviewer Notes</h2>
            <textarea
              className="ops-textarea"
              rows={3}
              placeholder="这条会话整体上有什么问题或亮点？"
              value={note}
              onChange={(event) => {
                setNote(event.target.value);
                setDirty(true);
              }}
            />
          </section>

          <section className="ops-rblock">
            <h2 className="ops-rblock__title">参考答案 Expected Answer</h2>
            <textarea
              className="ops-textarea"
              rows={3}
              placeholder="这一条应该怎么答？写下来作为下一步判据"
              value={reference}
              onChange={(event) => {
                setReference(event.target.value);
                setDirty(true);
              }}
            />
          </section>

          <section className="ops-rblock">
            <h2 className="ops-rblock__title">标注 Annotation</h2>
            <div className="ops-review__row">
              <button
                type="button"
                className="ops-btn ops-btn--primary"
                disabled={!selectedId || saving}
                onClick={() => void saveNow(scores, note, reference)}
              >
                {saving ? "保存中…" : "保存标注"}
              </button>
            </div>
          </section>
        </div>

        <div className="ops-review__foot">
          {flash ? (
            <p className={`ops-flash is-${flash.tone}`}>{flash.text}</p>
          ) : dirty ? (
            <p className="ops-hint">有未保存的修改</p>
          ) : (
            <p className="ops-hint">细项、备注可留空；先判通过 / 不通过也行。</p>
          )}
          <div className="ops-review__row">
            <button
              type="button"
              className="ops-btn"
              disabled={!selectedId || sessionTurns.length === 0}
              onClick={() => void openCasePanel()}
            >
              存为用例
            </button>
          </div>
        </div>
      </aside>

      {draft ? (
        <div className="ops-modal" role="dialog" aria-modal="true" aria-label="评分项">
          <div className="ops-modal__card">
            <header className="ops-modal__head">
              <h3>{draft.mode === "create" ? "添加评分项" : "编辑评分项"}</h3>
              <button
                type="button"
                className="ops-iconbtn"
                onClick={() => setDraft(null)}
                aria-label="关闭"
              >
                ×
              </button>
            </header>
            <div className="ops-modal__body">
              <label className="ops-field">
                <span className="ops-field__label">英文 key</span>
                <input
                  className="ops-input"
                  value={draft.key}
                  disabled={draft.mode === "edit"}
                  placeholder="例如：tone_match"
                  onChange={(event) => setDraft({ ...draft, key: event.target.value })}
                />
              </label>
              <label className="ops-field">
                <span className="ops-field__label">中文名</span>
                <input
                  className="ops-input"
                  value={draft.nameZh}
                  placeholder="例如：语气匹配"
                  onChange={(event) => setDraft({ ...draft, nameZh: event.target.value })}
                />
              </label>
              <label className="ops-field">
                <span className="ops-field__label">说明</span>
                <input
                  className="ops-input"
                  value={draft.description}
                  placeholder="这一项在判断什么"
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })}
                />
              </label>
              <label className="ops-field">
                <span className="ops-field__label">选项（每行：值|中文标签|tone）</span>
                <textarea
                  className="ops-textarea"
                  rows={4}
                  placeholder={"pass|通过|ok\nfail|不通过|bad"}
                  value={draft.optionsText}
                  onChange={(event) => setDraft({ ...draft, optionsText: event.target.value })}
                />
                <span className="ops-field__hint">tone 可省略，取 ok / bad / muted；编辑时选项整份覆盖。</span>
              </label>
              {draftError ? <p className="ops-error">{draftError}</p> : null}
            </div>
            <footer className="ops-modal__foot">
              <button type="button" className="ops-btn" onClick={() => setDraft(null)}>
                取消
              </button>
              <button
                type="button"
                className="ops-btn ops-btn--primary"
                disabled={draftSaving || !draft.key.trim()}
                onClick={() => void submitDraft()}
              >
                {draftSaving ? "保存中…" : draft.mode === "create" ? "创建" : "保存"}
              </button>
            </footer>
          </div>
        </div>
      ) : null}

      {caseDraft ? (
        <div className="ops-modal ops-modal--case" role="dialog" aria-modal="true" aria-label="新建用例">
          <div className="ops-modal__card ops-case__card">
            <header className="ops-modal__head ops-case__head">
              <h3>新建用例</h3>
              <span className="ops-case__sub">
                来源会话 {session?.conversation_no || selectedId}
              </span>
              <span className="ops-case__spacer" />
              <span className="ops-case__steps">
                <span className={caseStep === "auto" ? "is-on" : ""}>① 会话内容</span>
                <span className={caseStep === "fill" ? "is-on" : ""}>② 期望</span>
              </span>
              <button
                type="button"
                className="ops-iconbtn"
                aria-label="关闭"
                onClick={() => setCaseDraft(null)}
              >
                ×
              </button>
            </header>

            <div className="ops-modal__body ops-case__body">
              {caseStep === "auto" ? (
                <div className="ops-case__context">
                  <span
                    className="ops-case__contextlabel"
                    title="最后一条顾客发言作为本轮输入，其余作为上下文"
                  >
                    会话原文
                  </span>
                  <textarea
                    className="adm-input"
                    rows={8}
                    value={caseContext}
                    onChange={(event) => changeCaseContext(event.target.value)}
                  />
                </div>
              ) : null}
              {caseStep === "fill" ? (
                <div className="ops-case__context">
                  <span className="ops-case__contextlabel" title="回到上一步可改会话原文">
                    本轮输入
                  </span>
                  <p className="ops-case__current">{caseDraft?.message || "（还没有本轮输入）"}</p>
                </div>
              ) : null}
              <ExampleForm
                value={caseDraft}
                onChange={setCaseDraft}
                datasets={caseDatasets}
                capabilities={caseCaps}
                layout="steps"
                step={caseStep}
                omit={caseStep === "auto" ? ["message", "historyText"] : undefined}
              />
            </div>

            {caseError ? <p className="ops-error ops-case__error">{caseError}</p> : null}

            <footer className="ops-modal__foot">
              {caseStep === "auto" ? (
                <>
                  <button type="button" className="adm-btn" onClick={() => setCaseDraft(null)}>
                    取消
                  </button>
                  <button type="button" className="adm-btn adm-btn--primary" onClick={goCaseFill}>
                    下一步：写期望
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="adm-btn"
                    onClick={() => {
                      setCaseError("");
                      setCaseStep("auto");
                    }}
                  >
                    上一步
                  </button>
                  <button
                    type="button"
                    className="adm-btn adm-btn--primary"
                    disabled={caseSaving}
                    onClick={() => void saveCase()}
                  >
                    {caseSaving ? "保存中…" : "保存"}
                  </button>
                </>
              )}
            </footer>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** trace 里的可折叠分组：快照 / 模型调用 / 事件 */
function TraceGroup({
  title,
  count,
  summary,
  open,
  onToggle,
  children,
}: {
  title: string;
  count: number;
  summary: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  return (
    <div className="ops-tgroup">
      <button
        type="button"
        className="ops-tgroup__head"
        aria-expanded={open}
        onClick={onToggle}
      >
        <span className="ops-fold__caret" />
        <span className="ops-tgroup__title">
          {title}（{count}）
        </span>
        <span className="ops-tgroup__sum">{summary}</span>
      </button>
      {open ? <div className="ops-tgroup__body">{children}</div> : null}
    </div>
  );
}

/** trace 快照：理解 / 思考 / 计划 / 路由 / 安全 / 转人工 / 回复 */
function TraceSnapshots({
  groups,
}: {
  groups: { title: string; rows: { key: string; value: unknown }[] }[];
}) {
  if (!groups.length) return <p className="ops-fold__none">这一轮没有快照。</p>;
  return (
    <>
      {groups.map((group) => (
        <div className="ops-snapgroup" key={group.title}>
          <div className="ops-snapgroup__title">{group.title}</div>
          {group.rows.map((row) => (
            <div className="ops-snap__row" key={row.key}>
              <span className="ops-snap__k">{row.key}</span>
              <ValueView value={row.value} />
            </div>
          ))}
        </div>
      ))}
    </>
  );
}

/** 模型调用：每张卡再折叠一层，展开看 system / user / assistant 全文 */
function TraceCalls({
  trace,
  open,
  toggle,
}: {
  trace: ObserveTrace;
  open: Record<string, boolean>;
  toggle: (key: string) => void;
}) {
  const calls = callsOf(trace);
  if (!calls.length) return <p className="ops-fold__none">这一轮没有模型调用记录。</p>;
  return (
    <>
      {calls.map((call, index) => {
        const key = `call:${trace.id}:${index}`;
        const expanded = Boolean(open[key]);
        const texts = callTexts(call);
        const total =
          call.total_tokens ?? (call.prompt_tokens ?? 0) + (call.completion_tokens ?? 0);
        return (
          <div className="ops-call" key={key}>
            <button
              type="button"
              className="ops-call__head"
              aria-expanded={expanded}
              onClick={() => toggle(key)}
            >
              <span className="ops-fold__caret" />
              <span className="ops-call__node">{call.node_id || "model"}</span>
              <span className="ops-call__ms">{fmtMs(call.ms)}</span>
              <span className="ops-call__tokens">
                tokens {fmtTokens(total)}
                {call.prompt_tokens != null || call.completion_tokens != null
                  ? `（${fmtTokens(call.prompt_tokens)} / ${fmtTokens(call.completion_tokens)}）`
                  : ""}
              </span>
            </button>
            {expanded ? (
              <div className="ops-call__body">
                {(["system", "user", "assistant"] as const).map((slot) =>
                  texts[slot] ? (
                    <div className="ops-call__slot" key={slot}>
                      <div className="ops-call__slotlabel">{slot}</div>
                      <pre className="ops-call__text">{texts[slot]}</pre>
                    </div>
                  ) : null,
                )}
                {call.error ? (
                  <div className="ops-call__slot">
                    <div className="ops-call__slotlabel">error</div>
                    <pre className="ops-call__text is-error">{call.error}</pre>
                  </div>
                ) : null}
                {call.raw && !texts.assistant ? (
                  <div className="ops-call__slot">
                    <div className="ops-call__slotlabel">raw</div>
                    <pre className="ops-call__text">{call.raw}</pre>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        );
      })}
    </>
  );
}

/** trace 事件：type + summary + payload */
function TraceEvents({ events }: { events: ObserveTraceEvent[] }) {
  if (!events.length) return <p className="ops-fold__none">这一轮没有事件记录。</p>;
  return (
    <>
      {events.map((event, index) => (
        <div className="ops-event" key={event.id ?? index}>
          <div className="ops-event__head">
            <span className="ops-event__type">{event.type || "event"}</span>
            {event.summary ? <span className="ops-event__sum">{event.summary}</span> : null}
          </div>
          {isEmpty(event.payload) ? null : (
            <div className="ops-event__payload">
              <ValueView value={event.payload} />
            </div>
          )}
        </div>
      ))}
    </>
  );
}
