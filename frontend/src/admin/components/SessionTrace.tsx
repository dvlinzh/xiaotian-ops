// 会话回溯视图：中栏原文（气泡）+ 工具调用 + 每轮 trace（节点耗时 / 快照 / 模型调用 / 事件）。
// 从 Ops.tsx 抽出共用：Observe 观察页与 Review 评审台都渲染它，自己管理折叠状态。
import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import type {
  ObserveMessage,
  ObserveModelCall,
  ObserveSessionDetail,
  ObserveTrace,
  ObserveTraceEvent,
  ObserveTraceSnapshot,
} from "../../types";
import "../pages/ops.css";
import { SkeletonList } from "../../components/ui/Skeleton";
import SessionSource from "./SessionSource";

const fmtClock = (iso: string | null) => {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
};

const fmtMs = (ms: number) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`);

/** 这句话谁回的：AI，或客服姓名 + 工号；老数据没记人就明确标出来 */
const whoReply = (message: ObserveMessage): string => {
  if (message.role === "bot") return "AI 回复";
  if (message.role !== "agent") return "";
  const name = message.actor?.name || "";
  const no = message.actor?.employee_no || "";
  if (!name) return "人工客服 · 未登记工号";
  return no ? `客服 ${name} · 工号 ${no}` : `客服 ${name}`;
};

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

const isEmpty = (value: unknown) =>
  value === null ||
  value === undefined ||
  value === "" ||
  (typeof value === "object" && Object.keys(value as object).length === 0);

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

type Props = {
  detail: ObserveSessionDetail | null;
  detailError?: string;
  /** 检索命中的消息 id：打开后滚到这句并高亮 */
  focusMessageId?: number | null;
  /** 左栏收起态：传入才显示「收起/展开队列」按钮 */
  queueOpen?: boolean;
  onToggleQueue?: () => void;
  /** 头部额外动作（如「加入评审」），排在展开全部按钮旁边 */
  actions?: ReactNode;
  /** 会话正文下方的附加内容（如评审快捷判定行、空态提示） */
  children?: ReactNode;
};

export default function SessionTrace({
  detail,
  detailError = "",
  focusMessageId,
  queueOpen,
  onToggleQueue,
  actions,
  children,
}: Props) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const session = detail?.session;

  // 检索命中后打开抽屉：等详情渲染完，滚到那句。
  useEffect(() => {
    if (!focusMessageId || !detail) return;
    const node = document.getElementById(`ops-msg-${focusMessageId}`);
    if (node) node.scrollIntoView({ block: "center" });
  }, [focusMessageId, detail]);

  const traceById = useMemo(() => {
    const map = new Map<string, ObserveTrace>();
    (detail?.traces ?? []).forEach((trace) => map.set(String(trace.id), trace));
    return map;
  }, [detail]);

  const toggle = (key: string) => setOpen((prev) => ({ ...prev, [key]: !prev[key] }));

  const nodeMax = useMemo(() => {
    const nodes = detail?.traces.flatMap((trace) => trace.nodes) ?? [];
    return nodes.reduce((max, node) => Math.max(max, node.ms), 0);
  }, [detail]);

  return (
    <section className="ops-panel ops-main" aria-label="会话原文">
      <div className="ops-main__head">
        {onToggleQueue ? (
          <button
            type="button"
            className="ops-btn ops-btn--quiet"
            onClick={onToggleQueue}
            title={queueOpen ? "收起左侧队列" : "展开左侧队列"}
          >
            {queueOpen ? "⟨ 收起队列" : "展开队列 ⟩"}
          </button>
        ) : null}
        <span className="ops-main__no">{session?.conversation_no || "—"}</span>
        <SessionSource channel={session?.channel} />
        <span className="ops-main__count">{session?.turn_count ?? 0} 轮</span>
        {actions ? <div className="ops-main__actions">{actions}</div> : null}
      </div>

      {detail ? (
        <div className="ops-participants" aria-label="参与客服">
          <span className="ops-participants__label">参与客服</span>
          {detail.participants?.length ? (
            detail.participants.map((person, index) => (
              <span className="ops-participants__item" key={person.id ?? `unknown-${index}`}>
                <b>{person.name}</b>
                <span className="ops-participants__no">
                  {person.employee_no ? `工号 ${person.employee_no}` : "工号未登记"}
                </span>
                <span className="ops-participants__count">
                  {person.reply_count > 0 ? `回复 ${person.reply_count} 条` : "未回复"}
                </span>
                {person.owner ? <span className="ops-participants__owner">负责人</span> : null}
              </span>
            ))
          ) : (
            <span className="ops-participants__none">仅 AI，无人工介入</span>
          )}
        </div>
      ) : null}

      <div className="ops-thread">
        <div className="ops-thread__inner">
          {detailError ? <p className="ops-empty">{detailError}</p> : null}
          {!detailError && !detail ? (
            <SkeletonList rows={6} height={54} label="正在加载会话" />
          ) : null}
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
              <div
                key={message.seq}
                id={message.id != null ? `ops-msg-${message.id}` : undefined}
                className={`ops-item${
                  message.id != null && message.id === focusMessageId ? " is-focus" : ""
                }`}
              >
                {isTool ? null : (
                  <div className={`ops-bubble-row ops-bubble-row--${bubbleClass}`}>
                    {message.role !== "user" ? (
                      <span className={`ops-bubble__who ops-bubble__who--${bubbleClass}`}>
                        {whoReply(message)}
                      </span>
                    ) : null}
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

      {children}
    </section>
  );
}
