// 会话列表的一行：序号 / 会话号 / 来源 / 摘要 / 回复方 / 轮数 / 时间 / 标签。
// 会话历史与会话问题诊断共用回复方文案，保证两个页面的口径一致。
import type { ObserveSession, ObserveTag } from "../../types";
import SessionSource from "./SessionSource";

/** 行上最多显示几个标签，多了折成 +N */
const MAX_ROW_TAGS = 3;

const pad = (value: number) => String(value).padStart(2, "0");

/** 列表右侧时间：当天只给时分，跨天带月日 */
export const fmtWhen = (iso: string | null) => {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}`;
  const today = new Date();
  const sameDay =
    date.getFullYear() === today.getFullYear() &&
    date.getMonth() === today.getMonth() &&
    date.getDate() === today.getDate();
  return sameDay ? `今天 ${clock}` : `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${clock}`;
};

/** 回复方：谁在回这个会话 */
export const REPLY_MODE_LABEL: Record<string, string> = {
  ai: "AI",
  human: "人工",
  mixed: "AI+人工",
  none: "—",
};

/** 最后一条回复来自谁，用于悬停提示 */
export function lastReplyText(role: string, name: string): string {
  if (role === "bot") return "最后回复：AI";
  if (role === "human") return `最后回复：${name || "人工客服"}`;
  return "还没有回复";
}

/** 回复方单元格：模式 + 参与的人工客服 */
export function ReplyCell({
  mode,
  names,
  lastRole,
  lastName,
  ownerName,
  ownerNo,
}: {
  mode: string;
  names: string[];
  lastRole: string;
  lastName: string;
  ownerName?: string;
  ownerNo?: string;
}) {
  // 负责人没在回复名单里时单独标出来：AI 回完、等他接手的会话也看得到人。
  const showOwner = Boolean(ownerName && !names.includes(ownerName));
  return (
    <span className="ops-reply" title={lastReplyText(lastRole, lastName)}>
      <span className={`ops-reply__mode ops-reply__mode--${mode || "none"}`}>
        {REPLY_MODE_LABEL[mode] ?? "—"}
      </span>
      {names.length ? (
        <span className="ops-reply__names" title={names.join("、")}>
          {names.slice(0, 2).join("、")}
          {names.length > 2 ? ` 等 ${names.length} 人` : ""}
        </span>
      ) : null}
      {showOwner ? (
        <span
          className="ops-reply__owner"
          title={`负责人：${ownerName}${ownerNo ? ` · 工号 ${ownerNo}` : ""}`}
        >
          负责 {ownerName}
        </span>
      ) : null}    </span>
  );
}

/** 命中片段的前缀：顾客原话 / 回复原话 / 摘要 / 意图；会话号和客服名靠列本身表达。 */
const MATCH_LABEL: Record<string, string> = {
  customer: "顾客原话",
  reply: "回复原话",
  summary: "摘要",
  intent: "意图",
};

export default function SessionRow({
  item,
  tagByKey,
  active,
  seq,
  onClick,
}: {
  item: ObserveSession;
  tagByKey: Map<string, ObserveTag>;
  active: boolean;
  seq: number;
  onClick: () => void;
}) {
  const tags = item.problem_tags
    .map((key) => tagByKey.get(key))
    .filter((tag): tag is ObserveTag => Boolean(tag));

  // 带关键词检索时，摘要列换成命中片段，并标出来源。
  const match = item.match ?? null;
  const matchLabel = match ? MATCH_LABEL[match.kind] : "";
  const showMatch = Boolean(match && matchLabel);

  const open = () => onClick();

  return (
    <tr
      className={`adm-lm__trow${active ? " is-active" : ""}`}
      onClick={open}
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          open();
        }
      }}
      aria-label={`${item.conversation_no || "无编号"} ${item.request_summary || "（无摘要）"}`}
    >
      <td className="adm-lm__seq">{seq}</td>
      <td>
        <span className="adm-lm__row-no">{item.conversation_no || "无编号"}</span>
      </td>
      <td>
        <SessionSource channel={item.channel} />
      </td>
      <td
        className="ops-cell--summary"
        title={showMatch ? `${matchLabel}：${match?.text}` : item.request_summary || "（无摘要）"}
      >
        {showMatch ? (
          <>
            <span className="ops-match">{matchLabel}</span>
            {match?.text}
          </>
        ) : (
          item.request_summary || "（无摘要）"
        )}
      </td>
      <td>
        <ReplyCell
          mode={item.reply_mode}
          names={item.human_reply_names ?? []}
          lastRole={item.last_reply_role}
          lastName={item.last_reply_name}
          ownerName={item.owner_name}
          ownerNo={item.owner_employee_no}
        />
      </td>
      <td className="ops-cell--num">{item.turn_count}</td>
      <td className="ops-cell--when">{fmtWhen(item.last_message_at ?? item.created_at)}</td>
      <td>
        <span className="ops-tagline">
          {item.annotated ? <span className="ops-tag ops-tag--pass">已标注</span> : null}
          {tags.slice(0, MAX_ROW_TAGS).map((tag) => (
            <span className={`ops-tag ops-tag--${tag.group}`} key={tag.key}>
              {tag.label}
            </span>
          ))}
          {tags.length > MAX_ROW_TAGS ? (
            <span className="ops-tag ops-tag--more">+{tags.length - MAX_ROW_TAGS}</span>
          ) : null}
        </span>
      </td>
    </tr>
  );
}
