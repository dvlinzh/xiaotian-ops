import { useEffect, useState } from "react";

import type { AgentActivity, AgentWatchStep } from "../../types";

interface Props {
  activity: AgentActivity;
  busy: boolean;
  readOnly: boolean;
  onTakeover: () => Promise<boolean>;
  onRetryTurn: () => Promise<boolean>;
}

const SCENE_LABELS: Record<string, string> = {
  order_query: "订单查询",
  refund: "退款",
  refund_apply: "退款办理",
  change_booking: "换票引导",
  reschedule: "改期",
  invoice: "开票",
  complaint: "投诉",
  presale: "售前咨询",
  presale_recommend: "售前推荐",
  after_sales_info: "售后咨询",
  inquiry: "咨询",
  multi: "多诉求",
  other: "咨询",
};

/** 秒数留给「刚刚」这类短等待；分钟以上换成客服读得快的单位 */
function formatWait(seconds: number): string {
  if (seconds <= 0) return "0 秒";
  if (seconds < 60) return `${seconds} 秒`;
  if (seconds < 3600) {
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    return rest ? `${minutes} 分 ${String(rest).padStart(2, "0")} 秒` : `${minutes} 分`;
  }
  if (seconds < 86400) {
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    return minutes ? `${hours} 小时 ${minutes} 分` : `${hours} 小时`;
  }
  return `${Math.floor(seconds / 86400)} 天`;
}

function formatMs(ms: number): string {
  if (!ms) return "";
  const seconds = ms / 1000;
  // 毫秒级的工具调用显示「0 秒」会让人以为没跑，统一压成「不到 1 秒」。
  if (seconds < 1) return "<1 秒";
  if (seconds < 10) return `${seconds.toFixed(1).replace(/\.0$/, "")} 秒`;
  return `${Math.round(seconds)} 秒`;
}

interface Headline {
  title: string;
  sub: string;
  meta: string;
}

function headlineOf(activity: AgentActivity): Headline {
  const {
    status,
    current_index: index,
    total_steps: total,
    turn_elapsed_text: turn,
    waited_seconds: waited,
    elapsed_ms: elapsed,
  } = activity;
  switch (status) {
    case "running":
      return {
        title: "AI 正在处理",
        sub: total ? `第 ${index || 1} 步 · 共 ${total} 步` : "正在理解顾客这句话",
        meta: `本轮已用 ${formatMs(elapsed) || "0 秒"}`,
      };
    case "queued":
      return {
        title: "AI 待回复",
        sub: "顾客的话还没回，等 AI 接这一轮",
        meta: `顾客已等 ${formatWait(waited)}`,
      };
    case "waiting":
      return {
        title: "待处理",
        sub: "AI 做完了，等你确认",
        meta: waited ? `已等 ${formatWait(waited)}` : `上一轮用时 ${turn} 秒`,
      };
    case "failed":
      return {
        title: "本轮没跑完",
        sub: "AI 没能回复顾客，等你接手",
        meta: index ? `卡在第 ${index} 步 · 已用 ${turn} 秒` : `已用 ${turn} 秒`,
      };
    case "done":
      return {
        title: "AI 已回复",
        sub: "这是上一轮的做法",
        meta: `上一轮用时 ${turn} 秒`,
      };
    case "closed":
      return {
        title: "会话已结束",
        sub: "只读回放最后一轮",
        meta: turn && turn !== "0" ? `最后一轮用时 ${turn} 秒` : "",
      };
    default:
      return {
        title: "还没有记录",
        sub: "这条会话 AI 还没跑过",
        meta: "",
      };
  }
}

function nodeText(step: AgentWatchStep, index: number): string {
  if (step.state === "done") return "✓";
  if (step.state === "failed") return "!";
  if (step.state === "active") return String(index + 1);
  return String(index + 1);
}

export default function AgentWatch({
  activity,
  busy,
  readOnly,
  onTakeover,
  onRetryTurn,
}: Props) {
  const headline = headlineOf(activity);
  const status = activity.status;
  // 进行中时本地每秒走一格，2 秒一次的轮询回来再校准，避免秒数一顿一顿地跳。
  const [ticking, setTicking] = useState(activity.elapsed_ms);

  useEffect(() => {
    setTicking(activity.elapsed_ms);
    if (activity.status !== "running") return;
    const timer = window.setInterval(() => setTicking((prev) => prev + 1000), 1000);
    return () => window.clearInterval(timer);
  }, [activity.elapsed_ms, activity.status]);

  const meta =
    status === "running" ? `本轮已用 ${formatMs(ticking) || "0 秒"}` : headline.meta;
  const canTakeover = activity.can_takeover && !readOnly && !busy;
  const canRetry = activity.can_retry && !readOnly && !busy;
  // 只在进行中把等待时间放到最下面；待回复的等待已经写在标题右侧，车一次就够了。
  const showWait = status === "running" && activity.waited_seconds > 0;
  const sceneLabel = activity.scene ? SCENE_LABELS[activity.scene] || "" : "";

  return (
    <section className={`wb-watch is-${status}`} aria-label="Agent 工作状态">
      <header className="wb-watch__head">
        <span className="wb-watch__dot" aria-hidden="true" />
        <b className="wb-watch__title">{headline.title}</b>
        <span className="wb-watch__sub">{headline.sub}</span>
        <span className="wb-watch__grow" />
        {meta ? <span className="wb-watch__meta">{meta}</span> : null}
        {activity.can_takeover && !readOnly ? (
          <button
            type="button"
            className="wb-btn primary wb-watch__takeover"
            disabled={!canTakeover}
            onClick={() => void onTakeover()}
          >
            人工接管
          </button>
        ) : null}
      </header>

      {activity.goal ? (
        <div className="wb-watch__goal">
          <span className="wb-watch__k">
            {activity.goal_source === "task" ? "目的" : "顾客诉求"}
          </span>
          <span className="wb-watch__goal-text" title={activity.goal}>
            {activity.goal}
          </span>
          {sceneLabel ? <span className="wb-watch__chip">{sceneLabel}</span> : null}
          {activity.confidence !== null ? (
            <span className="wb-watch__chip is-quiet">把握 {activity.confidence}%</span>
          ) : null}
        </div>
      ) : null}

      {activity.steps.length > 0 ? (
        <ol className="wb-watch__steps">
          {activity.steps.map((step, index) => (
            <li className={`wb-watch__step is-${step.state}`} key={step.key}>
              <span className="wb-watch__node" aria-hidden="true">
                {nodeText(step, index)}
              </span>
              <span className="wb-watch__step-text">
                <span className="wb-watch__step-label">{step.label}</span>
                <span className="wb-watch__step-ms">
                  {step.ms
                    ? formatMs(step.ms)
                    : step.state === "todo"
                      ? "未执行"
                      : step.state === "active"
                        ? "进行中"
                        : ""}
                </span>
              </span>
              {index < activity.steps.length - 1 ? (
                <span className="wb-watch__link" aria-hidden="true" />
              ) : null}
            </li>
          ))}
        </ol>
      ) : null}

      {activity.current ? (
        <div className="wb-watch__now">
          <span className="wb-watch__k">正在做</span>
          <span className="wb-watch__now-text">{activity.current.text}</span>
          <span className="wb-watch__grow" />
          {activity.current.ms ? (
            <span className="wb-watch__now-ms">{formatMs(activity.current.ms)}</span>
          ) : null}
        </div>
      ) : null}

      {activity.note ? (
        <div className={`wb-watch__note is-${activity.note.kind}`}>
          <span className="wb-watch__k">{activity.note.title}</span>
          <span className="wb-watch__note-text">
            {activity.note.text}
            {activity.note.hint ? <em>{activity.note.hint}</em> : null}
          </span>
        </div>
      ) : null}

      {showWait || canRetry ? (
        <footer className="wb-watch__foot">
          {showWait ? (
            <span className="wb-watch__wait">
              顾客已等 {formatWait(activity.waited_seconds)}
            </span>
          ) : null}
          <span className="wb-watch__grow" />
          {activity.can_retry && !readOnly ? (
            <button
              type="button"
              className="wb-btn wb-watch__retry"
              disabled={!canRetry}
              onClick={() => void onRetryTurn()}
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <path d="M21 12a9 9 0 1 1-2.64-6.36" />
                <polyline points="21 3 21 9 15 9" />
              </svg>
              重试这一轮
            </button>
          ) : null}
        </footer>
      ) : null}
    </section>
  );
}
