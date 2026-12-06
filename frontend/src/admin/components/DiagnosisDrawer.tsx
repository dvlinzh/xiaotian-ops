// 诊断工单抽屉：问题诊断（自动保存，修改留痕）+ 会话回放 + 打回 + 内嵌转评测集。
//
// 诊断结论是主信息：每次改动自动落一条快照，谁在什么时候改了什么都能倒查。
// 不再需要「保存 / 完成 / 重新打开」：有诊断即视为已处理，主管不满意可直接打回。
// 参考答案不在这里写 —— 只有转评测用例时才需要，内嵌在同一个抽屉里。
import { useEffect, useMemo, useRef, useState } from "react";

import { api } from "../../api";
import type {
  DiagnosisAgent,
  DiagnosisReturnInfo,
  DiagnosisTicket,
  EvalDataset,
  ObserveAnnotation,
  ObserveSessionDetail,
  ObserveTag,
} from "../../types";
import type { ExampleFormInvalid, ExampleFormValue } from "../pages/ExampleForm";
import ExampleForm, { emptyExampleForm, toExamplePayload } from "../pages/ExampleForm";
import FieldTip from "./FieldTip";
import SessionTrace from "./SessionTrace";
import Drawer from "./Drawer";

type Flash = { text: string; tone: "ok" | "bad" } | null;

const flatText = (text: string) => (text ?? "").replace(/\s+/g, " ").trim();
const clip = (text: string, max: number) => {
  const flat = flatText(text);
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat;
};

const stampOf = (iso: string | null) => {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
};

const sessionText = (messages: ObserveSessionDetail["messages"]) =>
  messages
    .filter((message) => message.role !== "tool")
    .map((message) => `${message.role === "user" ? "顾客" : "客服"}：${flatText(message.content)}`)
    .join("\n");

const splitContext = (text: string) => {
  const lines = text.split("\n").map((line) => line.trim()).filter(Boolean);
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

const autoName = (detail: ObserveSessionDetail) => {
  const first = detail.messages.find((message) => message.role === "user");
  return clip(first?.content || detail.session.request_summary || "", 24);
};

const draftFromSession = (detail: ObserveSessionDetail): ExampleFormValue => ({
  ...emptyExampleForm(),
  name: autoName(detail),
  source: "诊断工单",
  isRegression: true,
  datasetId: "",
});

/** 问题诊断的快捷归因：点一下把「分类：原因」带到结论里，细节还得自己补。 */
const DIAGNOSIS_GROUPS: Array<{ label: string; items: string[] }> = [
  { label: "知识", items: ["没查到知识", "知识过期", "口径不对", "知识缺失"] },
  { label: "理解", items: ["意图理解错", "漏问关键信息", "重复追问"] },
  { label: "回复", items: ["答非所问", "重复回答", "表达生硬"] },
  { label: "流程", items: ["该用工具没用", "工具参数错", "该转人工没转", "乱转人工"] },
  { label: "规则", items: ["金额算错", "时效说错", "越权承诺"] },
  { label: "非模型", items: ["顾客自身原因", "非本店问题", "信息不足"] },
];

const STATUS_LABELS: Record<string, string> = {
  online: "在线",
  busy: "忙碌",
  away: "暂时离开",
  offline: "离线",
};

const STATUS_TEXT: Record<string, string> = {
  pending: "待处理",
  done: "已处理",
  dismissed: "无需处理",
};

type HistoryItem = {
  key: string;
  at: string | null;
  actor: string;
  kind: "edit" | "return";
  text: string;
};

export default function DiagnosisDrawer({
  ticket,
  tagByKey,
  detail,
  detailError,
  agents,
  canAnnotate,
  canPromote,
  canReturn,
  userName,
  returnInfo,
  returnEvents,
  index,
  total,
  onClose,
  onPrev,
  onNext,
  onChanged,
}: {
  ticket: DiagnosisTicket;
  tagByKey: Map<string, ObserveTag>;
  detail: ObserveSessionDetail | null;
  detailError: string;
  agents: DiagnosisAgent[];
  canAnnotate: boolean;
  canPromote: boolean;
  canReturn: boolean;
  userName: string;
  returnInfo: DiagnosisReturnInfo | null;
  returnEvents: Array<DiagnosisReturnInfo & { id: number }>;
  index: number;
  total: number;
  onClose: () => void;
  onPrev: () => void;
  onNext: () => void;
  onChanged: (ticket: DiagnosisTicket) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [flash, setFlash] = useState<Flash>(null);
  const [reassignTo, setReassignTo] = useState("");
  const [note, setNote] = useState("");
  const [savedNote, setSavedNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState<string>("");
  const [savedBy, setSavedBy] = useState<string>("");
  const [history, setHistory] = useState<ObserveAnnotation[]>([]);
  const [localReturn, setLocalReturn] = useState<DiagnosisReturnInfo | null>(null);
  const noteRef = useRef<HTMLTextAreaElement | null>(null);

  const [caseOpen, setCaseOpen] = useState(false);
  const [caseDraft, setCaseDraft] = useState<ExampleFormValue | null>(null);
  const [caseDatasets, setCaseDatasets] = useState<EvalDataset[]>([]);
  const [caseInvalid, setCaseInvalid] = useState<ExampleFormInvalid | null>(null);
  const [caseError, setCaseError] = useState("");
  const [caseSaving, setCaseSaving] = useState(false);

  const annotations = detail?.annotations;
  const loadedIdRef = useRef<number | null>(null);
  const loadedRef = useRef(false);
  const failedNoteRef = useRef("");
  const draftKey = `ttzm_diagnosis_draft_${ticket.id}`;

  // 切到另一张工单：先用列表带回的最新诊断把输入框灌满，不等会话详情。
  // 会话详情只负责补「修改记录」，避免详情慢/失败时看到空框、误以为没诊断。
  useEffect(() => {
    if (loadedIdRef.current === ticket.id) return;
    loadedIdRef.current = ticket.id;
    const saved =
      ticket.diagnosis_note || (ticket.status === "dismissed" ? ticket.dismiss_reason : "");
    let next = saved;
    try {
      const raw = localStorage.getItem(draftKey);
      if (raw) {
        const draft = JSON.parse(raw) as { note?: string; at?: number };
        const latestAt = ticket.diagnosis_at ? Date.parse(ticket.diagnosis_at) : 0;
        if (draft.note && (draft.at ?? 0) > latestAt) next = draft.note;
        else localStorage.removeItem(draftKey);
      }
    } catch {
      localStorage.removeItem(draftKey);
    }
    setNote(next);
    setSavedNote(saved);
    setSavedAt(ticket.diagnosis_at ?? "");
    setSavedBy(ticket.diagnosis_by ?? "");
    setHistory([]);
    setLocalReturn(null);
    setReassignTo("");
    setCaseOpen(false);
    setFlash(null);
    failedNoteRef.current = "";
    loadedRef.current = true;
  }, [
    draftKey,
    ticket.diagnosis_at,
    ticket.diagnosis_by,
    ticket.diagnosis_note,
    ticket.dismiss_reason,
    ticket.id,
    ticket.status,
  ]);

  // 会话详情到了再补修改记录；不拿它覆盖输入框，防止慢请求把刚打的字冲掉。
  // 合并而不是替换：详情请求在途时刚保存的那条快照也要留在列表里。
  useEffect(() => {
    if (!detail || loadedIdRef.current !== ticket.id) return;
    setHistory((prev) => {
      const merged = new Map<number, ObserveAnnotation>();
      for (const item of annotations ?? []) merged.set(item.id, item);
      for (const item of prev) if (!merged.has(item.id)) merged.set(item.id, item);
      return [...merged.values()].sort(
        (a, b) => Date.parse(b.created_at ?? "") - Date.parse(a.created_at ?? ""),
      );
    });
  }, [annotations, detail, ticket.id]);

  // 自动保存：停手 700ms 落一条快照；内容没变、正在保存、刚失败过就不重试。
  useEffect(() => {
    if (!loadedRef.current) return;
    const trimmed = note.trim();
    if (!trimmed || trimmed === savedNote.trim() || saving) return;
    if (failedNoteRef.current === trimmed) return;
    const timer = window.setTimeout(() => {
      void saveNote(true);
    }, 700);
    return () => window.clearTimeout(timer);
  }, [note, savedNote, saving]);

  const targets = useMemo(
    () => agents.filter((agent) => agent.id !== ticket.assignee?.id),
    [agents, ticket.assignee?.id],
  );

  const hasNote = Boolean(note.trim());
  const dirty = note.trim() !== savedNote.trim();
  const canPromoteNow =
    canPromote && ticket.status === "done" && hasNote && !ticket.promoted;

  const promoteHint = ticket.promoted
    ? ""
    : ticket.status === "dismissed"
      ? "已标记无需处理，不能转评测集"
      : ticket.status !== "done"
        ? "先写问题诊断，自动保存后就能转评测集"
        : !hasNote
          ? "先补上问题诊断，才能转评测集"
          : "";

  const activeReturn = ticket.status === "pending" ? localReturn ?? returnInfo : null;

  const historyItems = useMemo<HistoryItem[]>(() => {
    const notes: HistoryItem[] = history
      .filter((item) => (item.note || "").trim())
      .map((item) => ({
        key: `note-${item.id}`,
        at: item.created_at,
        actor: item.annotator_name || "",
        kind: "edit",
        text: item.note || "",
      }));
    const returns: HistoryItem[] = returnEvents.map((item) => ({
      key: `return-${item.id}`,
      at: item.created_at,
      actor: item.actor || "",
      kind: "return",
      text: "打回重写",
    }));
    if (localReturn && !returnEvents.some((item) => item.reason === localReturn.reason)) {
      returns.unshift({
        key: "return-local",
        at: localReturn.created_at,
        actor: localReturn.actor,
        kind: "return",
        text: "打回重写",
      });
    }
    return [...notes, ...returns].sort((a, b) => {
      const left = a.at ? Date.parse(a.at) : 0;
      const right = b.at ? Date.parse(b.at) : 0;
      return right - left;
    });
  }, [history, localReturn, returnEvents]);

  const saveNote = async (silent = false): Promise<boolean> => {
    if (saving) return false;
    const value = note.trim();
    if (!value) return false;
    if (value === savedNote.trim()) {
      localStorage.removeItem(draftKey);
      return true;
    }
    setSaving(true);
    if (!silent) setFlash(null);
    try {
      const res = await api.postDiagnosisAnnotation(ticket.id, {
        note: value,
        reference: "",
      });
      setSavedNote(value);
      setSavedAt(res.annotation.created_at ?? "");
      setSavedBy(res.annotation.annotator_name ?? "");
      setHistory((prev) => [
        {
          id: res.annotation.id,
          scores: {},
          note: res.annotation.note,
          reference: res.annotation.reference,
          annotator_name: res.annotation.annotator_name,
          created_at: res.annotation.created_at,
        } as ObserveAnnotation,
        ...prev.filter((item) => item.id !== res.annotation.id),
      ]);
      onChanged(res.ticket);
      localStorage.removeItem(draftKey);
      failedNoteRef.current = "";
      if (!silent) setFlash({ text: "问题诊断已保存。", tone: "ok" });
      return true;
    } catch (err) {
      failedNoteRef.current = value;
      localStorage.setItem(draftKey, JSON.stringify({ note: value, at: Date.now() }));
      setFlash({
        text: err instanceof Error ? err.message : "自动保存失败，草稿还在本机",
        tone: "bad",
      });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const act = async (payload: Parameters<typeof api.patchDiagnosisTicket>[1]) => {
    if (busy) return;
    setBusy(true);
    setFlash(null);
    try {
      const res = await api.patchDiagnosisTicket(ticket.id, payload);
      onChanged(res.ticket);
      if (payload.action === "return") {
        setLocalReturn({
          reason: "",
          actor: userName,
          created_at: new Date().toISOString(),
        });
        // 工单已经离开当前「已处理 / 无需处理」列表，收起抽屉回到列表。
        onClose();
        return;
      }
      if (payload.action === "dismiss") {
        setSavedNote(note.trim());
        if (res.ticket.diagnosis_at) setSavedAt(res.ticket.diagnosis_at);
        if (res.ticket.diagnosis_by) setSavedBy(res.ticket.diagnosis_by);
      }
      const assigneeName = res.ticket.assignee?.name;
      setFlash({
        text:
          payload.action === "dismiss"
            ? "已标记无需处理。"
            : `已改派给 ${res.ticket.assignee?.name ?? "客服"}。`,
        tone: "ok",
      });
      setReassignTo("");
    } catch (err) {
      setFlash({ text: err instanceof Error ? err.message : "操作失败", tone: "bad" });
    } finally {
      setBusy(false);
    }
  };

  const closeDrawer = async () => {
    if (loadedRef.current && dirty && note.trim()) await saveNote(true);
    onClose();
  };

  const flushThen = async (action: () => void) => {
    if (loadedRef.current && dirty && note.trim()) await saveNote(true);
    action();
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (caseOpen) setCaseOpen(false);
        else void closeDrawer();
        return;
      }
      if (caseOpen || event.isComposing || event.defaultPrevented) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (target.isContentEditable || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
          return;
        }
      }
      const key = event.key.toLowerCase();
      if (key === "arrowup" || key === "w") {
        event.preventDefault();
        if (index > 0) void flushThen(onPrev);
      } else if (key === "arrowdown" || key === "s") {
        event.preventDefault();
        if (index >= 0 && index < total - 1) void flushThen(onNext);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  });

  const appendDiagnosis = (group: string, item: string) => {
    const snippet = `【${group}】${item}：`;
    const next = note.trim() ? `${note.trimEnd()}\n${snippet}` : snippet;
    setNote(next);
    localStorage.setItem(draftKey, JSON.stringify({ note: next, at: Date.now() }));
    failedNoteRef.current = "";
    window.requestAnimationFrame(() => noteRef.current?.focus());
  };

  const dismiss = async () => {
    if (!hasNote) {
      setFlash({ text: "无需处理也要写清问题诊断。", tone: "bad" });
      noteRef.current?.focus();
      return;
    }
    await act({ action: "dismiss", note: note.trim() });
  };

  const openCase = async () => {
    if (!canPromoteNow) return;
    if (!detail) {
      setFlash({ text: "会话详情还没加载出来，先重开这张工单再试。", tone: "bad" });
      return;
    }
    setCaseError("");
    setCaseInvalid(null);
    setCaseSaving(false);
    let datasets: EvalDataset[] = [];
    try {
      const datasetRes = await api.getEvalDatasets();
      datasets = datasetRes.datasets ?? [];
    } catch (err) {
      setCaseError(err instanceof Error ? err.message : "读取评测集失败");
    }
    const text = sessionText(detail.messages);
    const { message, historyText } = splitContext(text);
    const value = draftFromSession(detail);
    value.message = message;
    value.historyText = historyText;
    setCaseDatasets(datasets);
    setCaseDraft(value);
    setCaseOpen(true);
  };

  const saveCase = async () => {
    if (!caseDraft) return;
    if (!caseDraft.name.trim()) {
      setCaseInvalid({ field: "name", text: "请填写用例名称" });
      return;
    }
    if (!caseDraft.message.trim()) {
      // 这段会话里没有顾客发言，没有可挂提示卡的控件，兜底一行说明
      setCaseError("这段会话里没有顾客发言，换一条再转。");
      return;
    }
    if (!caseDraft.datasetId) {
      setCaseInvalid({
        field: "datasetId",
        text: caseDatasets.length > 0 ? "请选择归属的评测集" : "还没有评测集，先去「评测集」页建一个",
      });
      return;
    }
    if (!caseDraft.goal.trim()) {
      setCaseInvalid({ field: "goal", text: "请填写正确做法" });
      return;
    }
    setCaseInvalid(null);
    setCaseSaving(true);
    setCaseError("");
    try {
      const payload = toExamplePayload(caseDraft, {
        source: "诊断工单",
        source_session_id: String(ticket.id),
      });
      const res = await api.promoteDiagnosisTicket(ticket.id, payload);
      setCaseOpen(false);
      setCaseDraft(null);
      onChanged(res.ticket);
      setFlash({
        text: `已加入评测集：${res.example.dataset_name || res.example.dataset_id}。`,
        tone: "ok",
      });
    } catch (err) {
      setCaseError(err instanceof Error ? err.message : "保存用例失败");
    } finally {
      setCaseSaving(false);
    }
  };

  return (
    <Drawer
      onClose={() => void closeDrawer()}
      width="wide"
      headless
      flush
      closeOnEsc={false}
      className="ops-drawer ops-drawer--ticket"
      ariaLabel="诊断工单详情"
    >
        <div className="ops-ticketbar">
          <span className="ops-ticketbar__no">{ticket.ticket_no}</span>
          <span className={`ops-status ops-status--${ticket.status}`}>
            {STATUS_TEXT[ticket.status] ?? ticket.status}
          </span>
          {ticket.problem_tags.map((key) => {
            const tag = tagByKey.get(key);
            return tag ? (
              <span className={`ops-tag ops-tag--${tag.group}`} key={key}>
                {tag.label}
              </span>
            ) : null;
          })}
          {ticket.promoted ? (
            <span className="ops-tag ops-tag--eval" title={ticket.eval_example_id}>
              已入集 · {ticket.eval_dataset_name || ticket.eval_dataset_id}
            </span>
          ) : null}
          <span className="ops-ticketbar__who">
            {ticket.assignee ? `指派给 ${ticket.assignee.name}` : "未指派"}
          </span>
          <span className="ops-ticketbar__spacer" />
          <button className="adm-drawer__close" aria-label="关闭" onClick={() => void closeDrawer()}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
              <path d="m6 6 12 12M18 6 6 18" />
            </svg>
          </button>
        </div>

        <div className="ops-drawer__split">
          <SessionTrace detail={detail} detailError={detailError} />

          {canAnnotate ? (
            <aside className="ops-panel ops-review ops-review--drawer" aria-label="问题诊断">
              <div className="ops-review__scroll">
                {caseOpen && caseDraft ? (
                  <section className="ops-case-inline">
                    <div className="ops-case-inline__head">
                      <button type="button" className="ops-linkbtn" onClick={() => setCaseOpen(false)}>
                        ← 返回诊断
                      </button>
                      <h2 className="ops-rblock__title">转评测用例</h2>
                    </div>
                    <div className="ops-case-inline__form">
                      <ExampleForm
                        value={caseDraft}
                        onChange={(next) => {
                          setCaseDraft(next);
                          setCaseInvalid(null);
                        }}
                        datasets={caseDatasets}
                        omit={["message", "historyText", "source"]}
                        invalid={caseInvalid}
                      />
                    </div>
                    {caseError ? <p className="ops-flash is-bad">{caseError}</p> : null}
                    <div className="ops-case-inline__actions">
                      <button type="button" className="ops-btn ops-btn--sm" onClick={() => setCaseOpen(false)}>
                        取消
                      </button>
                      <button
                        type="button"
                        className="ops-btn ops-btn--primary ops-btn--sm"
                        disabled={caseSaving}
                        onClick={() => void saveCase()}
                      >
                        {caseSaving ? "创建中…" : "创建用例"}
                      </button>
                    </div>
                  </section>
                ) : (
                  <>
                    <section className="ops-rblock">
                      <div className="ops-rblock__head">
                        <h2 className="ops-rblock__title">问题诊断</h2>
                        <span className="ops-rblock__hint">坏在哪一步、为什么</span>
                      </div>

                      {activeReturn ? (
                        <div className="ops-return-banner">
                          <strong>被打回</strong>
                          <span>{activeReturn.actor} 打回，等重写诊断</span>
                          <em>{stampOf(activeReturn.created_at)}</em>
                        </div>
                      ) : null}

                      <div className="ops-quick">
                        {DIAGNOSIS_GROUPS.map((group) => (
                          <div className="ops-quick__row" key={group.label}>
                            <span className="ops-quick__label">{group.label}</span>
                            <div className="ops-quick__items">
                              {group.items.map((item) => (
                                <button
                                  type="button"
                                  className="ops-quick__chip"
                                  key={item}
                                  onClick={() => appendDiagnosis(group.label, item)}
                                >
                                  {item}
                                </button>
                              ))}
                            </div>
                          </div>
                        ))}
                      </div>
                      <textarea
                        ref={noteRef}
                        className="ops-textarea ops-diagnosis__input"
                        rows={9}
                        placeholder="例：【流程】该转人工没转：顾客连续施压要求承诺退款，机器人继续解释规则，没有交人工。"
                        value={note}
                        onChange={(event) => {
                          const value = event.target.value;
                          setNote(value);
                          failedNoteRef.current = "";
                          localStorage.setItem(draftKey, JSON.stringify({ note: value, at: Date.now() }));
                        }}
                      />
                      <p className="ops-hint">
                        自动保存，刷新不丢；有诊断即视为已处理。参考回复转评测用例时再写。
                      </p>

                      {historyItems.length ? (
                        <details className="ops-history">
                          <summary>
                            <span>修改记录（{historyItems.length}）</span>
                            <span className="ops-history__latest">
                              最近 {historyItems[0]?.actor || "—"} · {stampOf(historyItems[0]?.at) || "—"}
                            </span>
                          </summary>
                          <ol className="ops-history__list">
                            {historyItems.map((item) => (
                              <li className="ops-history__item" key={item.key}>
                                <div className="ops-history__meta">
                                  <span>{stampOf(item.at)}</span>
                                  <span>{item.actor || "—"}</span>
                                  {item.kind === "return" ? (
                                    <span className="ops-history__badge">打回</span>
                                  ) : null}
                                </div>
                                <p title={item.text}>{clip(item.text, 90) || "（空）"}</p>
                              </li>
                            ))}
                          </ol>
                        </details>
                      ) : null}
                    </section>

                    {canPromote ? (
                      <section className="ops-rblock ops-rblock--promote">
                        <h2 className="ops-rblock__title">评测用例</h2>
                        <p className="ops-rblock__text">
                          把这次翻车变成一道回归题。只有已处理、写完问题诊断的工单才能转。
                        </p>
                        <button
                          type="button"
                          className="ops-btn ops-btn--primary ops-promote__btn"
                          disabled={!canPromoteNow}
                          title={promoteHint || undefined}
                          onClick={() => void openCase()}
                        >
                          {ticket.promoted ? "已加入评测集" : "转评测集"}
                        </button>
                        {promoteHint ? <p className="ops-hint">{promoteHint}</p> : null}
                        {ticket.promoted ? (
                          <p className="ops-hint">
                            已加入：{ticket.eval_dataset_name || ticket.eval_dataset_id}
                          </p>
                        ) : null}
                      </section>
                    ) : null}
                  </>
                )}
              </div>

              {!caseOpen ? (
                <div className="ops-review__foot">
                  {flash ? (
                    <p className={`ops-flash is-${flash.tone}`}>{flash.text}</p>
                  ) : saving ? (
                    <p className="ops-hint">正在保存…</p>
                  ) : dirty ? (
                    <p className="ops-hint ops-hint--warn">有改动，稍后自动保存</p>
                  ) : savedAt ? (
                    <p className="ops-hint">
                      已保存 · {stampOf(savedAt)}
                      {savedBy ? ` · ${savedBy}` : ""}
                    </p>
                  ) : null}
                </div>
              ) : null}
            </aside>
          ) : null}
        </div>

        {!caseOpen ? (
          <div className="ops-drawer__foot ops-diagnosis-foot">
            <div className="ops-diagnosis-bar">
              <div className="ops-drawer__left">
                {ticket.status === "pending" && targets.length ? (
                  <span className="ops-ticketbar__reassign">
                    <select
                      className="adm-input ops-select"
                      aria-label="改派给"
                      value={reassignTo}
                      onChange={(event) => setReassignTo(event.target.value)}
                    >
                      <option value="">改派给…</option>
                      {targets.map((agent) => (
                        <option value={agent.id} key={agent.id}>
                          {agent.name}（{STATUS_LABELS[agent.status] ?? agent.status} · 待处理 {agent.pending}）
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="ops-btn ops-btn--sm"
                      disabled={!reassignTo || busy}
                      onClick={() => void act({ action: "reassign", assignee_id: Number(reassignTo) })}
                    >
                      改派
                    </button>
                    <button
                      type="button"
                      className="ops-btn ops-btn--sm"
                      disabled={!reassignTo || busy}
                      onClick={() => setReassignTo("")}
                    >
                      取消
                    </button>
                  </span>
                ) : null}
                <div className="ops-drawer__nav">
                  <button
                    type="button"
                    className="ops-btn ops-btn--icon"
                    disabled={index <= 0}
                    onClick={() => void flushThen(onPrev)}
                    title="上一条（↑ / W）"
                    aria-label="上一条"
                    aria-keyshortcuts="ArrowUp W"
                  >
                    ↑
                  </button>
                  <span className="ops-list__page">
                    {index >= 0 ? index + 1 : "—"} / {total}
                  </span>
                  <button
                    type="button"
                    className="ops-btn ops-btn--icon"
                    disabled={index < 0 || index >= total - 1}
                    onClick={() => void flushThen(onNext)}
                    title="下一条（↓ / S）"
                    aria-label="下一条"
                    aria-keyshortcuts="ArrowDown S"
                  >
                    ↓
                  </button>
                </div>
              </div>

              <div className="ops-drawer__right">
                <button type="button" className="ops-btn ops-btn--sm" onClick={() => void closeDrawer()}>
                  取消
                </button>
                {ticket.status !== "dismissed" ? (
                  <button
                    type="button"
                    className="ops-btn ops-btn--sm"
                    disabled={!hasNote || busy}
                    title={hasNote ? "这张工单不是机器人的问题" : "先写清问题诊断"}
                    onClick={() => void dismiss()}
                  >
                    无需处理
                  </button>
                ) : null}
                {canReturn && ticket.status !== "pending" ? (
                  <button
                    type="button"
                    className="ops-btn ops-btn--sm"
                    disabled={busy}
                    title="退回系统原派处理人，等重写诊断"
                    onClick={() => void act({ action: "return" })}
                  >
                    打回
                  </button>
                ) : null}
              </div>
            </div>
          </div>
        ) : null}
    </Drawer>
  );
}
