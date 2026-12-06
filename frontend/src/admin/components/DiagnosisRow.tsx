// 诊断工单列表的一行：一行一条记录，序号 / 工单号 / 会话号 / 摘要 / 标签 / 指派 / 状态 / 时间。
// 只展示细则标签，不再有大类（质量问题 / 体验问题 / 系统问题）。
import type { DiagnosisTicket, ObserveTag } from "../../types";
import { fmtWhen } from "./SessionRow";

const MAX_ROW_TAGS = 3;

const STATUS_CELL: Record<string, { label: string; cls: string }> = {
  pending: { label: "待处理", cls: "ops-tag--muted" },
  done: { label: "已处理", cls: "ops-tag--pass" },
  dismissed: { label: "无需处理", cls: "ops-tag--muted" },
};

export default function DiagnosisRow({
  ticket,
  tagByKey,
  active,
  seq,
  onClick,
}: {
  ticket: DiagnosisTicket;
  tagByKey: Map<string, ObserveTag>;
  active: boolean;
  seq: number;
  onClick: () => void;
}) {
  const tags = ticket.problem_tags
    .map((key) => tagByKey.get(key))
    .filter((tag): tag is ObserveTag => Boolean(tag));
  const status = STATUS_CELL[ticket.status] ?? STATUS_CELL.pending;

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
      aria-label={`${ticket.ticket_no} ${ticket.request_summary || "（无摘要）"}`}
    >
      <td className="adm-lm__seq">{seq}</td>
      <td>
        <span className="adm-lm__row-no">{ticket.ticket_no}</span>
      </td>
      <td>
        <span className="ops-cell--sub">{ticket.conversation_no || "—"}</span>
      </td>
      <td className="ops-cell--summary" title={ticket.request_summary || "（无摘要）"}>
        {ticket.request_summary || "（无摘要）"}
      </td>
      <td className="ops-cell--summary" title={ticket.diagnosis_note || "还没有填写问题诊断"}>
        {ticket.diagnosis_note ? (
          ticket.diagnosis_note
        ) : (
          <span className="ops-cell--sub">无诊断</span>
        )}
      </td>
      <td>
        <span className="ops-tagline">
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
      <td className="ops-cell--sub">{ticket.assignee ? ticket.assignee.name : "未指派"}</td>
      <td>
        <span className="ops-tagline">
          <span
            className={`ops-tag ${status.cls}`}
            title={ticket.completed_by ? `${ticket.completed_by} 处理` : undefined}
          >
            {status.label}
          </span>
          {ticket.status === "pending" && ticket.has_diagnosis ? (
            <span className="ops-tag ops-tag--warn" title="主管打回，等待重写诊断">
              待重写
            </span>
          ) : null}
        </span>
      </td>
      <td>
        {ticket.promoted ? (
          <span
            className="ops-tag ops-tag--eval"
            title={`已加入评测集：${ticket.eval_dataset_name || ticket.eval_dataset_id}`}
          >
            已入集 · {ticket.eval_dataset_name || ticket.eval_dataset_id || "评测集"}
          </span>
        ) : (
          <span className="ops-cell--sub">未入集</span>
        )}
      </td>
      <td className="ops-cell--when">{fmtWhen(ticket.last_message_at ?? ticket.created_at)}</td>
    </tr>
  );
}
