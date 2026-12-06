import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { api } from "../api";
import { SkeletonList } from "./ui/Skeleton";
import type {
  ChatDebugResponse,
  DebugEvent,
  DebugModelCall,
  DebugObservation,
  DebugTurn,
  DebugTurnRun,
  DebugUnderstanding,
  ShowcaseCheck,
  ShowcaseScenarioTurn,
} from "../types";

interface Props {
  open: boolean;
  onClose: () => void;
  sessionId: string | null;
  refreshToken: number;
  showcaseChecks: ShowcaseCheck[];
  showcaseTurn: ShowcaseScenarioTurn | null;
  showcaseStep: number | null;
  showcaseMessage: string;
  showcaseReply: string;
}

type TabId = "run" | "loop" | "assert" | "think" | "tools" | "state" | "raw";

const TABS: { id: TabId; label: string }[] = [
  { id: "run", label: "运行" },
  { id: "loop", label: "推理" },
  { id: "assert", label: "断言" },
  { id: "think", label: "think" },
  { id: "tools", label: "工具" },
  { id: "state", label: "状态" },
  { id: "raw", label: "原始" },
];

const NODE_TONES: Record<string, string> = {
  safety: "teal",
  route: "indigo",
  think: "violet",
  act: "blue",
  verify: "amber",
  respond: "green",
  handoff: "red",
};

const NODE_LABELS: Record<string, string> = {
  safety: "safety",
  route: "route",
  think: "think",
  act: "act",
  verify: "verify",
  respond: "respond",
  handoff: "handoff",
};

const SNAPSHOT_KEYS = [
  "turn_run",
  "think_decision",
  "reply_intent",
  "ask_intent",
  "plan",
  "problems",
  "material_pack",
  "verify_result",
  "route",
  "route_assessment",
  "safety",
  "safety_assessment",
];

function fmtMs(ms: number | undefined): string {
  if (ms == null || Number.isNaN(ms)) return "—";
  if (ms < 1) return "<1 ms";
  return `${Math.round(ms)} ms`;
}

function shortText(text: string | undefined, limit = 44): string {
  const value = (text || "").replace(/\s+/g, " ").trim();
  if (!value) return "—";
  return value.length > limit ? `${value.slice(0, limit)}…` : value;
}

function timeLabel(value: string | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleTimeString("zh-CN", { hour12: false });
}

function pretty(value: unknown): string {
  if (value === undefined || value === null) return "—";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function eventOf(turn: DebugTurn | null, types: string[]): DebugEvent | undefined {
  const events = turn?.events ?? [];
  for (let index = events.length - 1; index >= 0; index -= 1) {
    if (types.includes(events[index].type)) return events[index];
  }
  return undefined;
}

function snapshotOf(turn: DebugTurn | null, keys: string[]): { key: string; value: unknown } | null {
  const snapshots = turn?.snapshots ?? {};
  for (const key of keys) {
    if (snapshots[key] !== undefined) return { key, value: snapshots[key] };
  }
  return null;
}

function turnRunOf(turn: DebugTurn | null): DebugTurnRun | null {
  const snapshot = turn?.snapshots?.turn_run;
  if (snapshot && typeof snapshot === "object" && !Array.isArray(snapshot)) {
    return snapshot as DebugTurnRun;
  }
  if (turn?.turn_run && typeof turn.turn_run === "object") {
    return turn.turn_run;
  }
  return null;
}

function confidenceText(value: number | undefined): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`;
}

function expectedFor(name: string, turn: ShowcaseScenarioTurn | null): string {
  if (!turn) return "";
  switch (name) {
    case "expected_tools":
      return turn.expect_tools.length ? `包含工具：${turn.expect_tools.join("、")}` : "不调用改动类工具";
    case "facts":
      return turn.expect_facts.length ? `事实本包含：${turn.expect_facts.join("、")}` : "不写事实";
    case "pending_question_type":
      return turn.expect_pending_type ? `待答问题类型：${turn.expect_pending_type}` : "无待答问题";
    case "pending_question_slot":
      return turn.expect_pending_slot ? `待答槽位：${turn.expect_pending_slot}` : "无待答槽位";
    case "handoff":
      return turn.expect_handoff ? "handoff = true" : "handoff = false";
    case "handling_mode":
    case "session_handling_mode":
      return turn.expect_handling_mode ? `会话状态：${turn.expect_handling_mode}` : "会话状态不变";
    case "tool_anomaly":
      return turn.expect_tool_anomaly ? `工具异常码：${turn.expect_tool_anomaly}` : "无异常码";
    case "workbench_events":
      return turn.workbench_events.length
        ? `审计事件包含：${turn.workbench_events.join("、")}`
        : "";
    case "reply_contains_any":
      return turn.reply_contains_any.length
        ? `回复包含其一：${turn.reply_contains_any.join("、")}`
        : "";
    case "reply_excludes":
      return turn.reply_excludes.length
        ? `回复不包含：${turn.reply_excludes.join("、")}`
        : "不泄露敏感信息";
    case "bot_no_money_operation":
      return "本会话没有退款工单";
    default:
      return "";
  }
}

function nodeClass(name: string): string {
  return `node-${NODE_TONES[name] ?? "slate"}`;
}

function NodeChip({ name }: { name: string }) {
  const tone = NODE_TONES[name] ?? "slate";
  return (
    <span className={`debug-node-chip node-${tone}`} title={NODE_LABELS[name] ?? name}>
      {name}
    </span>
  );
}

function JsonBlock({
  value,
  label,
  tone = "",
}: {
  value: unknown;
  label?: string;
  tone?: string;
}) {
  if (value === undefined || value === null) return null;
  return (
    <pre className={`debug-json${tone ? ` ${tone}` : ""}`} aria-label={label}>
      {pretty(value)}
    </pre>
  );
}

function SectionTitle({ children, meta }: { children: ReactNode; meta?: ReactNode }) {
  return (
    <div className="debug-section-title">
      <span>{children}</span>
      {meta ? <em>{meta}</em> : null}
    </div>
  );
}

function Hint({ children }: { children: ReactNode }) {
  return <p className="debug-hint">{children}</p>;
}

function AssertionList({
  checks,
  showcaseTurn,
}: {
  checks: ShowcaseCheck[];
  showcaseTurn: ShowcaseScenarioTurn | null;
}) {
  if (!checks.length) {
    return <Hint>本步还没有断言结果，跑完一个演示步骤后显示。</Hint>;
  }
  return (
    <ul className="debug-asserts">
      {checks.map((check, index) => {
        const expected = expectedFor(check.name, showcaseTurn);
        return (
          <li
            key={`${check.name}-${index}`}
            className={`debug-assert ${check.ok ? "ok" : "fail"}`}
          >
            <span className="debug-assert-mark">{check.ok ? "✓" : "✗"}</span>
            <div className="debug-assert-main">
              <code className="debug-assert-name">{check.name}</code>
              {expected ? (
                <div className="debug-assert-line">
                  <span>expected</span>
                  <p>{expected}</p>
                </div>
              ) : null}
              <div className="debug-assert-line">
                <span>actual</span>
                <p>{check.detail || "—"}</p>
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Timeline({ turn }: { turn: DebugTurn }) {
  const nodes = turn.nodes ?? [];
  const maxMs = Math.max(...nodes.map((node) => node.ms || 0), 1);
  const total = nodes.reduce((sum, node) => sum + (node.ms || 0), 0);
  if (!nodes.length) return <Hint>本轮还没有节点轨迹。</Hint>;
  return (
    <>
      <ol className="debug-timeline">
        {nodes.map((node, index) => (
          <li key={`${node.name}-${index}`} className="debug-timeline-row">
            <span className="debug-timeline-dot" />
            <NodeChip name={node.name} />
            <span className="debug-timeline-bar">
              <i style={{ width: `${Math.max((node.ms / maxMs) * 100, 4)}%` }} />
            </span>
            <span className="debug-ms">{fmtMs(node.ms)}</span>
          </li>
        ))}
      </ol>
      <p className="debug-timeline-total">节点合计 {fmtMs(total)}</p>
    </>
  );
}

function ThinkTab({ turn }: { turn: DebugTurn | null }) {
  const snapshots = turn?.snapshots ?? {};
  const thinkEvent = eventOf(turn, ["think_decision"]);
  const thinkSnapshot = snapshotOf(turn, ["think_decision"]);
  const thinkValue = thinkEvent?.payload ?? thinkSnapshot?.value ?? turn?.think_decision;
  const thinkAction = String(
    (thinkValue as Record<string, unknown> | null)?.action ?? turn?.think_decision ?? "",
  );
  const route =
    snapshotOf(turn, ["route_assessment", "route"]) ??
    (eventOf(turn, ["route_decision"])
      ? { key: "route_decision", value: eventOf(turn, ["route_decision"])?.payload }
      : null);
  const safety =
    snapshotOf(turn, ["safety_assessment", "safety_action", "safety"]) ?? null;
  const verify =
    snapshotOf(turn, ["verify_result"]) ??
    (eventOf(turn, ["verify"])
      ? { key: "verify", value: eventOf(turn, ["verify"])?.payload }
      : null);
  const material = snapshotOf(turn, ["material_pack"]);
  const decisionBits = {
    plan: snapshots.plan,
    ask_intent: snapshots.ask_intent,
    reply_intent: snapshots.reply_intent,
    tool_result: snapshots.tool_result,
    reply_mode: snapshots.reply_mode,
    handoff_reason: snapshots.handoff_reason,
  };
  const visibleBits = Object.fromEntries(
    Object.entries(decisionBits).filter(([, value]) => value !== undefined && value !== null),
  );
  const extras = Object.fromEntries(
    Object.entries(snapshots).filter(([key]) => !SNAPSHOT_KEYS.includes(key)),
  );
  if (
    !thinkValue &&
    !route &&
    !safety &&
    !verify &&
    !material &&
    !Object.keys(visibleBits).length &&
    !Object.keys(extras).length
  ) {
    return <Hint>本轮没有 think / route / verify 快照。</Hint>;
  }
  const verifyPassed = verify
    ? Boolean((verify.value as Record<string, unknown> | null)?.passed)
    : null;
  return (
    <>
      {thinkValue ? (
        <section className="debug-section">
          <SectionTitle meta={thinkAction || undefined}>think 决策</SectionTitle>
          <JsonBlock value={thinkValue} label="think 决策 JSON" />
        </section>
      ) : null}
      {Object.keys(visibleBits).length ? (
        <section className="debug-section">
          <SectionTitle>裁决字段</SectionTitle>
          <JsonBlock value={visibleBits} label="plan / ask_intent / reply_intent" />
        </section>
      ) : null}
      {verify ? (
        <section className="debug-section">
          <SectionTitle
            meta={
              verifyPassed == null ? undefined : (
                <span className={`debug-badge ${verifyPassed ? "ok" : "fail"}`}>
                  {verifyPassed ? "通过" : "打回"}
                </span>
              )
            }
          >
            核对结果 verify
          </SectionTitle>
          <JsonBlock value={verify.value} label="verify JSON" />
        </section>
      ) : null}
      {material ? (
        <section className="debug-section">
          <SectionTitle>素材包 material_pack</SectionTitle>
          <JsonBlock value={material.value} label="material_pack JSON" />
        </section>
      ) : null}
      <div className="debug-duo">
        {route ? (
          <details className="debug-fold" open>
            <summary>route 快照</summary>
            <JsonBlock value={route.value} />
          </details>
        ) : null}
        {safety ? (
          <details className="debug-fold">
            <summary>safety 快照</summary>
            <JsonBlock value={safety.value} />
          </details>
        ) : null}
      </div>
      {Object.keys(extras).length ? (
        <details className="debug-fold">
          <summary>其他快照（{Object.keys(extras).join("、")}）</summary>
          <JsonBlock value={extras} />
        </details>
      ) : null}
    </>
  );
}

function ToolChip({ name }: { name: string }) {
  return <span className="debug-tool-chip">{name || "—"}</span>;
}

function LoopTab({ turn }: { turn: DebugTurn | null }) {
  const run = turnRunOf(turn);
  if (!run) {
    return (
      <Hint>
        本轮没有 ReAct 运行快照（理解 / 计划 / 观察）。旧轨迹或后端未开启
        turn_run 时会出现该状态。
      </Hint>
    );
  }
  const understanding: DebugUnderstanding | null = run.understanding ?? null;
  const plan = run.plan ?? {};
  const steps = Array.isArray(plan.steps) ? plan.steps : [];
  const current = typeof plan.current === "number" ? plan.current : -1;
  const done = new Set(Array.isArray(plan.done) ? plan.done : []);
  const observations: DebugObservation[] = run.observations ?? [];
  const thinkEvent = eventOf(turn, ["think_decision"]);
  const thought =
    run.thought ||
    String(
      ((thinkEvent?.payload as Record<string, unknown> | undefined)?.thought as
        | string
        | undefined) ?? "",
    );
  return (
    <>
      <section className="debug-section">
        <SectionTitle
          meta={
            run.ready_to_reply ? (
              <span className="debug-badge ok">已就绪</span>
            ) : (
              <span className="debug-badge info">循环中</span>
            )
          }
        >
          理解
        </SectionTitle>
        {understanding ? (
          <>
            <div className="debug-loop-grid">
              <div className="debug-loop-kv">
                <span>意图</span>
                <b className="debug-badge indigo">{understanding.intent || "—"}</b>
              </div>
              <div className="debug-loop-kv">
                <span>置信度</span>
                <b>{confidenceText(understanding.confidence)}</b>
              </div>
            </div>
            <p className="debug-loop-goal">{understanding.goal || "—"}</p>
            <div className="debug-chips">
              <span className="debug-chips-label">缺失</span>
              {Array.isArray(understanding.missing) && understanding.missing.length ? (
                understanding.missing.map((item) => (
                  <span key={item} className="debug-badge fail">
                    {item}
                  </span>
                ))
              ) : (
                <span className="debug-badge slate">无</span>
              )}
            </div>
            <div className="debug-chips">
              <span className="debug-chips-label">能力</span>
              {Array.isArray(understanding.capabilities_needed) &&
              understanding.capabilities_needed.length ? (
                understanding.capabilities_needed.map((item) => (
                  <span key={item} className="debug-badge ok">
                    {item}
                  </span>
                ))
              ) : (
                <span className="debug-badge slate">无（不调工具）</span>
              )}
            </div>
            {understanding.ambiguity ? <Hint>歧义：{understanding.ambiguity}</Hint> : null}
            <details className="debug-fold">
              <summary>实体与判断依据</summary>
              <JsonBlock
                value={{
                  entities: understanding.entities ?? {},
                  reason: understanding.reason ?? "",
                }}
              />
            </details>
          </>
        ) : (
          <Hint>本轮缺少 understanding。</Hint>
        )}
        {thought ? <p className="debug-thought">思考：{thought}</p> : null}
      </section>

      <section className="debug-section">
        <SectionTitle
          meta={`${steps.length ? Math.min(current + 1, steps.length) : 0}/${steps.length} 步`}
        >
          计划
        </SectionTitle>
        {steps.length ? (
          <ol className="debug-plan">
            {steps.map((step, index) => {
              const isCurrent = index === current;
              const isDone = done.has(step) || index < current;
              return (
                <li
                  key={`${step}-${index}`}
                  className={isCurrent ? "current" : isDone ? "done" : ""}
                >
                  <span className="debug-plan-index">{index + 1}</span>
                  <ToolChip name={step} />
                  <span className="debug-plan-state">
                    {isCurrent ? "当前" : isDone ? "完成" : "待办"}
                  </span>
                </li>
              );
            })}
          </ol>
        ) : (
          <Hint>本轮没有显式多步计划（单步或模型未给 plan.steps）。</Hint>
        )}
        <p className="debug-loop-meta">
          attempts {run.attempts ?? 0} · ready_to_reply {String(run.ready_to_reply ?? false)}
        </p>
      </section>

      <section className="debug-section">
        <SectionTitle meta={`${observations.length} 条`}>观察</SectionTitle>
        {observations.length ? (
          <ol className="debug-observations">
            {observations.map((item, index) => {
              const failed = item.ok === false || Boolean(item.anomaly);
              return (
                <li key={`${item.tool ?? "step"}-${index}`} className={failed ? "fail" : ""}>
                  <header>
                    <span className="debug-plan-index">{item.step ?? index + 1}</span>
                    <ToolChip name={item.tool ?? ""} />
                    <span className={`debug-badge ${failed ? "fail" : "ok"}`}>
                      {failed ? "失败" : "成功"}
                    </span>
                    {item.anomaly ? (
                      <span className="debug-badge fail">{String(item.anomaly)}</span>
                    ) : null}
                  </header>
                  <JsonBlock
                    value={{
                      args: item.args_summary ?? item.args,
                      facts: item.facts,
                      summary: item.summary,
                    }}
                  />
                </li>
              );
            })}
          </ol>
        ) : (
          <Hint>还没有执行工具步骤（本轮无需取数或已从事实本复用）。</Hint>
        )}
      </section>
    </>
  );
}

function LoopOverview({ run }: { run: DebugTurnRun }) {
  const understanding = run.understanding ?? null;
  const plan = run.plan ?? {};
  const steps = Array.isArray(plan.steps) ? plan.steps : [];
  const current = typeof plan.current === "number" ? plan.current : -1;
  const observations = run.observations ?? [];
  return (
    <section className="debug-section">
      <SectionTitle
        meta={
          run.ready_to_reply ? (
            <span className="debug-badge ok">已就绪</span>
          ) : (
            <span className="debug-badge info">循环中</span>
          )
        }
      >
        本轮 ReAct
      </SectionTitle>
      <p className="debug-loop-goal">
        {understanding
          ? `${understanding.intent || "—"} · ${understanding.goal || "—"}`
          : "没有理解快照"}
      </p>
      {steps.length ? (
        <div className="debug-plan-strip">
          {steps.map((step, index) => (
            <span
              key={`${step}-${index}`}
              className={`debug-plan-strip-item${
                index === current ? " current" : index < current ? " done" : ""
              }`}
            >
              {index + 1}. {step}
            </span>
          ))}
        </div>
      ) : null}
      <p className="debug-loop-meta">
        {observations.length} 条观察 · attempts {run.attempts ?? 0}
      </p>
    </section>
  );
}

function ToolsTab({ turn }: { turn: DebugTurn | null }) {
  const events = (turn?.events ?? []).filter(
    (event) => event.type === "tool_call" || event.type === "tool_result",
  );
  if (!events.length) return <Hint>本轮没有工具调用。</Hint>;
  return (
    <ol className="debug-calls">
      {events.map((event, index) => {
        const payload = event.payload ?? {};
        const failed =
          event.type === "tool_result" &&
          (payload.ok === false || Boolean(payload.anomaly));
        return (
          <li key={`${event.type}-${index}`} className="debug-call">
            <header>
              <span
                className={`debug-badge ${
                  event.type === "tool_call" ? "info" : failed ? "fail" : "ok"
                }`}
              >
                {event.type === "tool_result" ? (failed ? "tool_result · 失败" : "tool_result") : "tool_call"}
              </span>
              <strong>{String(payload.tool ?? "—")}</strong>
              {payload.anomaly ? (
                <span className="debug-badge fail">{String(payload.anomaly)}</span>
              ) : null}
            </header>
            <JsonBlock value={payload} />
          </li>
        );
      })}
    </ol>
  );
}

function StateTab({ turn }: { turn: DebugTurn | null }) {
  const tasks = Array.isArray(turn?.tasks) ? (turn?.tasks as Record<string, unknown>[]) : [];
  const facts = turn?.facts ?? [];
  const events = turn?.events ?? [];
  return (
    <>
      <section className="debug-section">
        <SectionTitle meta={`${tasks.length} 条`}>任务本</SectionTitle>
        {tasks.length ? (
          <div className="debug-task-list">
            {tasks.map((task, index) => (
              <article key={String(task.id ?? index)} className="debug-task">
                <header>
                  <strong>#{String(task.id ?? "—")}</strong>
                  <span className="debug-badge slate">{String(task.sop ?? "—")}</span>
                  <span className="debug-badge info">{String(task.stage ?? "—")}</span>
                  <span className="debug-badge ok">{String(task.status ?? "—")}</span>
                </header>
                <JsonBlock value={task} />
              </article>
            ))}
          </div>
        ) : (
          <Hint>本轮没有任务快照。</Hint>
        )}
      </section>
      <section className="debug-section">
        <SectionTitle meta={`${facts.length} 条`}>事实本</SectionTitle>
        {facts.length ? (
          <ul className="debug-facts">
            {facts.map((fact) => (
              <li key={fact.key}>
                <code>{fact.key}</code>
                <span className="debug-fact-value">{shortText(pretty(fact.value), 60)}</span>
                <span className="debug-badge slate">{fact.source_type ?? "—"}</span>
              </li>
            ))}
          </ul>
        ) : (
          <Hint>本轮没有事实快照。</Hint>
        )}
      </section>
      <section className="debug-section">
        <SectionTitle meta={`${events.length} 条`}>审计事件</SectionTitle>
        {events.length ? (
          <ol className="debug-events">
            {events.map((event, index) => (
              <li key={`${event.id ?? "e"}-${index}`} className="debug-event">
                <div className="debug-event-head">
                  <span className="debug-event-type">{event.type}</span>
                  <span className="debug-event-summary">
                    {shortText(event.summary || event.after || event.before, 52)}
                  </span>
                  {event.payload && Object.keys(event.payload).length ? (
                    <details className="debug-event-detail">
                      <summary>payload</summary>
                      <JsonBlock value={event.payload} />
                    </details>
                  ) : null}
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <Hint>本轮没有审计事件。</Hint>
        )}
      </section>
    </>
  );
}

function callErrorText(call: DebugModelCall): string {
  if (!call.error) return "";
  if (typeof call.error === "string") return call.error;
  return String(call.error.message ?? call.error.type ?? "调用失败");
}

function RawTab({ turn }: { turn: DebugTurn | null }) {
  const calls = turn?.model_calls ?? [];
  if (!calls.length) return <Hint>本轮没有模型调用记录。</Hint>;
  return (
    <ol className="debug-model-calls">
      {calls.map((call, index) => (
        <li key={`${call.node_id}-${index}`} className="debug-model-call">
          <details open={index === 0}>
            <summary>
              <NodeChip name={call.node_id} />
              <span className="debug-ms">{fmtMs(call.ms)}</span>
              {call.error ? (
                <span className="debug-badge fail">{shortText(callErrorText(call), 32)}</span>
              ) : (
                <span className="debug-badge slate">ok</span>
              )}
            </summary>
            <div className="debug-model-call-body">
              <SectionTitle>输入 messages</SectionTitle>
              <JsonBlock value={call.messages} />
              <SectionTitle>原始输出</SectionTitle>
              <pre className="debug-raw">{call.raw || "—"}</pre>
            </div>
          </details>
        </li>
      ))}
    </ol>
  );
}

export default function DebugPanel({
  open,
  onClose,
  sessionId,
  refreshToken,
  showcaseChecks,
  showcaseTurn,
  showcaseStep,
  showcaseMessage,
  showcaseReply,
}: Props) {
  const [turns, setTurns] = useState<DebugTurn[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [selected, setSelected] = useState(0);
  const [tab, setTab] = useState<TabId>("run");
  const [localTick, setLocalTick] = useState(0);
  const [copied, setCopied] = useState("");

  useEffect(() => {
    if (!sessionId) {
      setTurns([]);
      setEnabled(false);
      setLoadError("");
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .getChatDebug(sessionId, 10)
      .then((data: ChatDebugResponse) => {
        if (cancelled) return;
        setTurns(Array.isArray(data.turns) ? data.turns : []);
        setEnabled(Boolean(data.enabled));
        setLoadError("");
        setSelected(0);
      })
      .catch(() => {
        if (cancelled) return;
        setTurns([]);
        setEnabled(false);
        setLoadError("过程轨迹接口未就绪");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, refreshToken, localTick]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (
        event.key === "Escape" &&
        window.matchMedia("(max-width: 1099px)").matches
      ) {
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  // 后端 turns 最新在前：selected=0 即最新一轮。
  const selectedTurn: DebugTurn | null = turns[selected] ?? turns[0] ?? null;
  const isLatest = selected === 0;
  const showcaseActive = showcaseChecks.length > 0 || Boolean(showcaseTurn);
  const tabs = showcaseActive ? TABS : TABS.filter((item) => item.id !== "assert");

  useEffect(() => {
    if (!tabs.some((item) => item.id === tab)) setTab("run");
  }, [tabs, tab]);

  const summaryMessage = selectedTurn?.message || (isLatest ? showcaseMessage : "");
  const summaryReply = selectedTurn?.reply || (isLatest ? showcaseReply : "");

  const payload = useMemo(
    () => ({
      ...(selectedTurn ?? {}),
      showcase: showcaseActive
        ? { step: showcaseStep, checks: showcaseChecks, message: showcaseMessage, reply: showcaseReply }
        : undefined,
    }),
    [selectedTurn, showcaseActive, showcaseStep, showcaseChecks, showcaseMessage, showcaseReply],
  );

  const writeClipboard = async (text: string): Promise<boolean> => {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // 无剪贴板权限时退化为 execCommand，保证复制按钮可用。
      try {
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        area.remove();
        return ok;
      } catch {
        return false;
      }
    }
  };

  const copy = async () => {
    const ok = await writeClipboard(JSON.stringify(payload, null, 2));
    setCopied(ok ? "已复制" : "复制失败");
    window.setTimeout(() => setCopied(""), 1600);
  };

  const download = () => {
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `debug-turn-${Math.max(turns.length - selected, 1)}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const renderBody = () => {
    if (tab === "assert") {
      return (
        <section className="debug-section">
          <SectionTitle meta={showcaseStep ? `演示第 ${showcaseStep} 步` : undefined}>
            本步断言（expected / actual）
          </SectionTitle>
          {isLatest ? (
            <AssertionList checks={showcaseChecks} showcaseTurn={showcaseTurn} />
          ) : (
            <Hint>演示断言跟随最近一次演示步骤，切换回「最新一轮」查看。</Hint>
          )}
        </section>
      );
    }
    if (loading && !turns.length) {
      return (
        <SkeletonList
          rows={4}
          height={54}
          label="加载中"
          className="debug-skeleton"
        />
      );
    }
    if (!turns.length) {
      const disabled = !enabled && Boolean(sessionId) && !loadError;
      const title = loadError
        ? loadError
        : disabled
          ? "过程记录已关闭"
          : "等待本轮轨迹";
      const desc = loadError
        ? "暂无过程数据"
        : disabled
          ? "后端以 DEBUG_CONSOLE=0 启动时不记录过程轨迹。"
          : "发送一条消息或演示步骤完成后，右侧会出现本轮轨迹。";
      return (
        <section className="debug-empty">
          <span className="debug-empty-icon">◌</span>
          <strong>{title}</strong>
          <p>{desc}</p>
          {showcaseChecks.length ? (
            <div className="debug-empty-asserts">
              <AssertionList checks={showcaseChecks} showcaseTurn={showcaseTurn} />
            </div>
          ) : null}
        </section>
      );
    }
    switch (tab) {
      case "loop":
        return <LoopTab turn={selectedTurn} />;
      case "think":
        return <ThinkTab turn={selectedTurn} />;
      case "tools":
        return <ToolsTab turn={selectedTurn} />;
      case "state":
        return <StateTab turn={selectedTurn} />;
      case "raw":
        return <RawTab turn={selectedTurn} />;
      default:
        return (
          <>
            {showcaseChecks.length && isLatest ? (
              <section className="debug-section">
                <SectionTitle meta={showcaseStep ? `演示第 ${showcaseStep} 步` : undefined}>
                  本步断言
                </SectionTitle>
                <AssertionList checks={showcaseChecks} showcaseTurn={showcaseTurn} />
              </section>
            ) : null}
            <section className="debug-section">
              <SectionTitle>节点时间线</SectionTitle>
              <Timeline turn={selectedTurn ?? {}} />
            </section>
            {turnRunOf(selectedTurn) ? <LoopOverview run={turnRunOf(selectedTurn)!} /> : null}
            {selectedTurn?.snapshots?.problems ? (
              <section className="debug-section">
                <SectionTitle>verify 打回原因</SectionTitle>
                <JsonBlock value={selectedTurn.snapshots.problems} />
              </section>
            ) : null}
          </>
        );
    }
  };

  return (
    <aside
      className={`debug-panel${open ? " open" : ""}`}
      aria-label="对话过程面板"
      aria-hidden={!open}
    >
      <header className="debug-head">
        <div className="debug-brand">
          <span className="debug-pulse" />
          <div>
            <strong>对话过程</strong>
            <small>
              {turns.length ? `${turns.length} 轮轨迹` : "等待轨迹"}
              {showcaseStep ? ` · 演示第 ${showcaseStep} 步` : ""}
            </small>
          </div>
        </div>
        <div className="debug-head-actions">
          {copied ? <span className="debug-copied">{copied}</span> : null}
          <button
            type="button"
            className="debug-icon-button"
            title="刷新轨迹"
            onClick={() => setLocalTick((value) => value + 1)}
          >
            ↻
          </button>
          <button type="button" className="debug-icon-button" title="复制当前轮 JSON" onClick={() => void copy()}>
            复制
          </button>
          <button type="button" className="debug-icon-button" title="下载当前轮 JSON" onClick={download}>
            下载
          </button>
          <button
            type="button"
            className="debug-icon-button debug-close"
            title="收起过程面板"
            onClick={onClose}
          >
            ×
          </button>
        </div>
      </header>

      <div className="debug-toolbar">
        <select
          className="debug-turn-select"
          value={turns.length ? selected : 0}
          disabled={!turns.length}
          onChange={(event) => setSelected(Number(event.target.value))}
          aria-label="选择轮次"
        >
          {turns.length ? null : <option value={0}>暂无轨迹</option>}
          {turns.map((turn, index) => (
            <option key={`${turn.message_id ?? "t"}-${index}`} value={index}>
              {index === 0 ? "最新一轮" : `第 ${turns.length - index} 轮`} ·{" "}
              {shortText(turn.reply, 16)}
            </option>
          ))}
        </select>
        <div className="debug-badges">
          {!isLatest ? <span className="debug-badge slate">历史轮次</span> : null}
          {selectedTurn?.route ? (
            <span className="debug-badge indigo">route {selectedTurn.route}</span>
          ) : null}
          {selectedTurn?.handling_mode ? (
            <span className="debug-badge slate">mode {selectedTurn.handling_mode}</span>
          ) : null}
          {selectedTurn?.handoff ? <span className="debug-badge fail">handoff</span> : null}
          {selectedTurn?.created_at ? (
            <span className="debug-time">{timeLabel(selectedTurn.created_at)}</span>
          ) : null}
        </div>
      </div>

      {summaryMessage || summaryReply ? (
        <div className="debug-summary">
          <div className="debug-quote user">
            <span>顾客</span>
            <p>{shortText(summaryMessage, 120)}</p>
          </div>
          <div className="debug-quote bot">
            <span>回复</span>
            <p>{shortText(summaryReply, 200)}</p>
          </div>
        </div>
      ) : null}

      {showcaseActive || turns.length ? (
        <nav className="debug-tabs" aria-label="过程分区">
          {tabs.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`debug-tab${tab === item.id ? " active" : ""}`}
              onClick={() => setTab(item.id)}
            >
              {item.label}
              {item.id === "assert" && showcaseChecks.some((check) => !check.ok) ? (
                <i className="debug-tab-dot" />
              ) : null}
            </button>
          ))}
        </nav>
      ) : null}

      <div className="debug-body">{renderBody()}</div>
      <footer className="debug-foot">
        <span>只读 · 最近 10 轮</span>
        <span>{showcaseActive ? "演示会话" : "普通会话"}</span>
      </footer>
    </aside>
  );
}
