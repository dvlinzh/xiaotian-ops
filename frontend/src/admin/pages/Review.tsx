// Review · 评审台：左评审队列（待处理 / 已评审 / 已忽略）/ 中会话回溯 / 右评分标注。
// 从观察页（/admin/observe）分流出来的会话在这里做人工评审：快速通过 / 完整评审 / 忽略。
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";

import { api, loadUser } from "../../api";
import type {
  EvalCapability,
  EvalDataset,
  ObserveMessage,
  ObserveQueueItem,
  ObserveRubric,
  ObserveRubricOption,
  ObserveSessionDetail,
} from "../../types";
import SessionTrace from "../components/SessionTrace";
import { DISMISS_REASONS, dismissReasonLabel, signalLabel, SOURCE_LABELS, visibleSignals } from "../components/signal-meta";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "./ExampleForm";
import type { ExampleFormValue } from "./ExampleForm";
import "./ops.css";

type StatusTab = "pending" | "done" | "dismissed";

interface RubricDraft {
  mode: "create" | "edit";
  key: string;
  nameZh: string;
  description: string;
  required: boolean;
  optionsText: string;
}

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

/** 通过 / 不通过 对应的选项：优先取 pass / fail，取不到就取第一个 tone=ok / tone=bad */
const verdictOption = (rubric: ObserveRubric, kind: "ok" | "bad"): ObserveRubricOption | undefined => {
  const wanted = kind === "ok" ? "pass" : "fail";
  return (
    rubric.options.find((item) => item.value === wanted) ??
    rubric.options.find((item) => item.tone === kind)
  );
};

/** ---------- 存为用例：会话 → 用例初稿 ---------- */

type DraftTurn = {
  question: string;
  answer: string;
  answerRole: "bot" | "agent";
  hasBot: boolean;
  history: { role: "customer" | "agent"; text: string }[];
};

const flatText = (text: string) => (text ?? "").replace(/\s+/g, " ").trim();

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

const guessByIntent = (intent: string) =>
  INTENT_GUESSES.find((item) => (intent ?? "").includes(item.match)) ?? null;

const guessDatasetId = (datasets: EvalDataset[], keyword: string) => {
  if (!keyword) return "";
  const hit = datasets.find((dataset) => dataset.name.includes(keyword));
  return hit ? hit.id : "";
};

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

export default function Review() {
  const navigate = useNavigate();
  const [statusTab, setStatusTab] = useState<StatusTab>("pending");
  const [sourceFilter, setSourceFilter] = useState("");
  const [items, setItems] = useState<ObserveQueueItem[]>([]);
  const [counts, setCounts] = useState({ pending: 0, done: 0, dismissed: 0 });
  const [listError, setListError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ObserveSessionDetail | null>(null);
  const [detailError, setDetailError] = useState("");
  const [queueOpen, setQueueOpen] = useState(true);
  const [rubrics, setRubrics] = useState<ObserveRubric[]>([]);
  const [scores, setScores] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [reference, setReference] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [flash, setFlash] = useState<{ text: string; tone: "ok" | "bad" } | null>(null);
  const [searchParams] = useSearchParams();
  const deepLinkSession = searchParams.get("session") ?? "";
  // 忽略弹层：选原因 + 备注
  const [dismissOpen, setDismissOpen] = useState(false);
  const [dismissReason, setDismissReason] = useState("");
  const [dismissNote, setDismissNote] = useState("");
  // 评分项管理弹层
  const [draft, setDraft] = useState<RubricDraft | null>(null);
  const [draftError, setDraftError] = useState("");
  const [draftSaving, setDraftSaving] = useState(false);
  // 存为用例弹层
  const [caseContext, setCaseContext] = useState("");
  const [caseStep, setCaseStep] = useState<"auto" | "fill">("auto");
  const [caseDraft, setCaseDraft] = useState<ExampleFormValue | null>(null);
  const [caseDatasets, setCaseDatasets] = useState<EvalDataset[]>([]);
  const [caseCaps, setCaseCaps] = useState<EvalCapability[]>([]);
  const [caseError, setCaseError] = useState("");
  const [caseSaving, setCaseSaving] = useState(false);

  const currentItem = useMemo(
    () => items.find((item) => item.session_id === selectedId) ?? null,
    [items, selectedId],
  );

  const loadQueue = useCallback(async () => {
    try {
      const res = await api.getObserveQueue(statusTab, sourceFilter);
      setItems(res.queue);
      setCounts(res.counts);
      setListError("");
    } catch (err) {
      setListError(err instanceof Error ? err.message : "评审队列加载失败");
    }
  }, [statusTab, sourceFilter]);

  const loadRubrics = useCallback(async () => {
    try {
      const res = await api.getObserveRubrics();
      setRubrics(res.rubrics);
    } catch {
      setRubrics([]);
    }
  }, []);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  useEffect(() => {
    void loadRubrics();
  }, [loadRubrics]);

  // 队列加载完默认选中第一条；带了 ?session= 就优先选那一条。
  useEffect(() => {
    if (selectedId && items.some((item) => item.session_id === selectedId)) return;
    if (deepLinkSession && statusTab === "pending") {
      setSelectedId(deepLinkSession);
      return;
    }
    if (items.length) setSelectedId(items[0].session_id);
    else setSelectedId(null);
  }, [items, selectedId, deepLinkSession, statusTab]);

  // 换会话：拉原文 + 每轮 trace，并把已有标注回填到右栏
  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let alive = true;
    setDetailError("");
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

  const activeRubrics = useMemo(() => rubrics.filter((rubric) => rubric.enabled), [rubrics]);

  const saveAnnotation = useCallback(
    async (nextScores: Record<string, string>, nextNote: string, nextReference: string): Promise<boolean> => {
      if (!selectedId) return false;
      setSaving(true);
      try {
        await api.postObserveAnnotation(selectedId, {
          scores: nextScores,
          note: nextNote,
          reference: nextReference,
        });
        setDirty(false);
        return true;
      } catch (err) {
        setFlash({ text: err instanceof Error ? err.message : "保存失败", tone: "bad" });
        return false;
      } finally {
        setSaving(false);
      }
    },
    [selectedId],
  );

  /** 提交评审：保存当前标注 + 队列项置为已评审 */
  const completeReview = useCallback(async () => {
    if (!selectedId) return;
    const ok = await saveAnnotation(scores, note, reference);
    if (!ok) return;
    setSaving(true);
    try {
      await api.patchObserveQueueItem(selectedId, { action: "complete" });
      setFlash({ text: "已提交评审。", tone: "ok" });
      await loadQueue();
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "提交评审失败", tone: "bad" });
    } finally {
      setSaving(false);
    }
  }, [selectedId, scores, note, reference, saveAnnotation, loadQueue]);

  /** 快速判定：把 correctness 设为 pass/fail，保存并直接提交评审（再点一次同一个 = 取消选择） */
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
      const ok = await saveAnnotation(nextScores, note, reference);
      if (!ok) return;
      setSaving(true);
      try {
        await api.patchObserveQueueItem(selectedId, { action: "complete" });
        setFlash({ text: kind === "ok" ? "已快速通过。" : "已判不通过并提交评审。", tone: "ok" });
        await loadQueue();
      } catch (err) {
        setFlash({ text: err instanceof Error ? err.message : "提交评审失败", tone: "bad" });
      } finally {
        setSaving(false);
      }
    },
    [selectedId, rubrics, scores, note, reference, saveAnnotation, loadQueue],
  );

  /** 忽略：带原因把队列项移出待处理 */
  const dismissItem = useCallback(async () => {
    if (!selectedId) return;
    setSaving(true);
    try {
      await api.patchObserveQueueItem(selectedId, {
        action: "dismiss",
        dismiss_reason: dismissReason,
        dismiss_note: dismissNote,
      });
      setDismissOpen(false);
      setDismissReason("");
      setDismissNote("");
      setFlash({ text: "已忽略，可在「已忽略」页签恢复。", tone: "ok" });
      await loadQueue();
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "忽略失败", tone: "bad" });
    } finally {
      setSaving(false);
    }
  }, [selectedId, dismissReason, dismissNote, loadQueue]);

  /** 恢复：已忽略 → 待处理 */
  const restoreItem = useCallback(
    async (sessionId: string) => {
      setSaving(true);
      try {
        await api.patchObserveQueueItem(sessionId, { action: "restore" });
        setFlash({ text: "已恢复为待处理。", tone: "ok" });
        await loadQueue();
      } catch (err) {
        setFlash({ text: err instanceof Error ? err.message : "恢复失败", tone: "bad" });
      } finally {
        setSaving(false);
      }
    },
    [loadQueue],
  );

  /** 上一条 / 下一条：切换队列里的会话 */
  const step = useCallback(
    async (delta: number) => {
      if (!items.length) return;
      const index = items.findIndex((item) => item.session_id === selectedId);
      const target = items[index + delta];
      if (!target) return;
      setSelectedId(target.session_id);
    },
    [items, selectedId],
  );

  // 快捷键：焦点在输入框或弹窗打开时不劫持
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (draft || caseDraft || dismissOpen) return;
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
  }, [draft, caseDraft, dismissOpen, judge, step]);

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

  const session = detail?.session;
  const passOn = (() => {
    const rubric = rubrics.find((item) => item.key === "correctness") ?? rubrics[0];
    const option = rubric ? verdictOption(rubric, "ok") : undefined;
    return Boolean(rubric && option && scores[rubric.key] === option.value);
  })();
  const failOn = (() => {
    const rubric = rubrics.find((item) => item.key === "correctness") ?? rubrics[0];
    const option = rubric ? verdictOption(rubric, "bad") : undefined;
    return Boolean(rubric && option && scores[rubric.key] === option.value);
  })();

  const statusLabel: Record<StatusTab, string> = {
    pending: "待处理",
    done: "已评审",
    dismissed: "已忽略",
  };

  return (
    <div className={`adm-page ops-page${queueOpen ? "" : " is-collapsed"}`}>
      <header className="ops-head">
        <h1 className="adm-page-title">Review · 评审台</h1>
        <span className="ops-head__meta">
          待处理 {counts.pending} · 已评审 {counts.done} · 已忽略 {counts.dismissed}
        </span>
      </header>

      {/* ---------- 左栏：评审队列 ---------- */}
      <aside className="ops-panel ops-queue" aria-label="评审队列">
        <div className="ops-queue__stats">
          {(
            [
              { key: "pending" as StatusTab, label: "待处理", count: counts.pending },
              { key: "done" as StatusTab, label: "已评审", count: counts.done },
              { key: "dismissed" as StatusTab, label: "已忽略", count: counts.dismissed },
            ]
          ).map((tab) => (
            <button
              key={tab.key}
              type="button"
              className={`ops-queue__stat${statusTab === tab.key ? " is-on" : ""}`}
              onClick={() => {
                setStatusTab(tab.key);
                setSelectedId(null);
              }}
              title={`只看${tab.label}的队列项`}
            >
              <b>{tab.count}</b>
              <span>{tab.label}</span>
            </button>
          ))}
        </div>

        <div className="ops-queue__filters">
          {[
            { key: "", label: "全部来源" },
            { key: "signal", label: "信号" },
            { key: "manual", label: "手动" },
            { key: "sample", label: "抽样" },
          ].map((chip) => (
            <button
              key={chip.key}
              type="button"
              className={`ops-chip${sourceFilter === chip.key ? " is-on" : ""}`}
              onClick={() => setSourceFilter(chip.key)}
            >
              {chip.label}
            </button>
          ))}
        </div>

        <div className="ops-queue__list">
          {listError ? <p className="ops-empty">{listError}</p> : null}
          {!listError && items.length === 0 ? (
            <p className="ops-empty">
              {statusTab === "pending" ? "待处理都清完了。观察页命中信号会自动进这里。" : "这个页签下没有记录。"}
            </p>
          ) : null}
          {items.map((item) => {
            const isActive = item.session_id === selectedId;
            return (
              <div
                key={item.id}
                className={`ops-qitem ops-qitem--review${isActive ? " is-active" : ""}`}
                role="button"
                tabIndex={0}
                onClick={() => setSelectedId(item.session_id)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") setSelectedId(item.session_id);
                }}
              >
                <span className="ops-qitem__top">
                  <span className="ops-qitem__no">
                    {item.session?.request_summary?.slice(0, 12) || item.session_id}
                  </span>
                  <span className="ops-tag ops-tag--source">{SOURCE_LABELS[item.source] ?? item.source}</span>
                  {item.status === "dismissed" ? (
                    <span className="ops-tag ops-tag--fail">{dismissReasonLabel(item.dismiss_reason)}</span>
                  ) : null}
                </span>
                <span className="ops-qitem__sum">{item.session?.request_summary || "（无摘要）"}</span>
                <span className="ops-qitem__signals">
                  {visibleSignals(item.signal_keys ?? []).map((key) => (
                    <span className="ops-tag ops-tag--signal" key={key}>
                      {signalLabel(key)}
                    </span>
                  ))}
                  {item.status === "done" && item.completed_by ? (
                    <span className="ops-tag">评审人 {item.completed_by}</span>
                  ) : null}
                </span>
                {item.status === "dismissed" ? (
                  <button
                    type="button"
                    className="ops-linkbtn"
                    onClick={(event) => {
                      event.stopPropagation();
                      void restoreItem(item.session_id);
                    }}
                  >
                    恢复为待处理
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>
      </aside>

      {/* ---------- 中栏：会话回溯 ---------- */}
      <SessionTrace
        detail={detail}
        detailError={detailError}
        queueOpen={queueOpen}
        onToggleQueue={() => setQueueOpen((open) => !open)}
        actions={
          currentItem?.status === "pending" ? (
            <button
              type="button"
              className="ops-btn"
              disabled={saving}
              onClick={() => setDismissOpen(true)}
              title="这条不需要评审时，选个原因移出队列"
            >
              忽略…
            </button>
          ) : null
        }
      >
        {currentItem ? (
          <div className="ops-decide">
            <div className="ops-decide__row">
              {currentItem.status === "pending" ? (
                <>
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
                </>
              ) : (
                <span className="ops-hint">
                  {currentItem.status === "done"
                    ? `已评审${currentItem.completed_by ? ` · ${currentItem.completed_by}` : ""}；标注可追加，仍可继续评分。`
                    : `已忽略（${dismissReasonLabel(currentItem.dismiss_reason)}）`}
                </span>
              )}
            </div>
            <p className="ops-shortcut">↑ 通过　↓ 不通过　← 上一条　→ 下一条</p>
          </div>
        ) : (
          <div className="ops-main__foot">
            <div className="ops-main__footinner">
              {statusTab === "pending" ? "待处理是空的。" : "选择左侧一条记录。"}
            </div>
          </div>
        )}
      </SessionTrace>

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
                className="ops-btn"
                disabled={!selectedId || saving || !dirty}
                onClick={() => void saveAnnotation(scores, note, reference)}
              >
                保存标注
              </button>
              <button
                type="button"
                className="ops-btn ops-btn--primary"
                disabled={!selectedId || saving || currentItem?.status !== "pending"}
                onClick={() => void completeReview()}
                title="保存当前标注，并把队列项置为已评审"
              >
                提交评审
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
            <p className="ops-hint">快速判定会直接提交评审；细项可回头补。</p>
          )}
          <div className="ops-review__row">
            <button
              type="button"
              className="ops-btn"
              disabled={!selectedId || !detail || (detail?.messages ?? []).length === 0}
              onClick={() => void openCasePanel()}
            >
              存为用例
            </button>
          </div>
        </div>
      </aside>

      {/* ---------- 弹层：评分项 ---------- */}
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

      {/* ---------- 弹层：忽略原因 ---------- */}
      {dismissOpen ? (
        <div className="ops-modal" role="dialog" aria-modal="true" aria-label="忽略这条">
          <div className="ops-modal__card">
            <header className="ops-modal__head">
              <h3>忽略这条会话</h3>
              <button
                type="button"
                className="ops-iconbtn"
                onClick={() => setDismissOpen(false)}
                aria-label="关闭"
              >
                ×
              </button>
            </header>
            <div className="ops-modal__body">
              <label className="ops-field">
                <span className="ops-field__label">原因（必选）</span>
                <select
                  className="ops-input"
                  value={dismissReason}
                  onChange={(event) => setDismissReason(event.target.value)}
                >
                  <option value="">选一个原因…</option>
                  {DISMISS_REASONS.map((reason) => (
                    <option key={reason.value} value={reason.value}>
                      {reason.label}
                    </option>
                  ))}
                </select>
                <span className="ops-field__hint">选「误报」会计入对应信号的误报统计，用来调规则。</span>
              </label>
              <label className="ops-field">
                <span className="ops-field__label">备注（可空）</span>
                <textarea
                  className="ops-textarea"
                  rows={2}
                  value={dismissNote}
                  onChange={(event) => setDismissNote(event.target.value)}
                />
              </label>
            </div>
            <footer className="ops-modal__foot">
              <button type="button" className="ops-btn" onClick={() => setDismissOpen(false)}>
                取消
              </button>
              <button
                type="button"
                className="ops-btn ops-btn--primary"
                disabled={saving || !dismissReason}
                onClick={() => void dismissItem()}
              >
                确认忽略
              </button>
            </footer>
          </div>
        </div>
      ) : null}

      {/* ---------- 弹层：存为用例 ---------- */}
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
