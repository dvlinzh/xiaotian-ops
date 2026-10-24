import type { Agent, ConversationDetail, ConversationListItem, ConversationSummary } from "../../types";
import { WAIT_TIMEOUT_SECONDS } from "./listUtils";

interface Props {
  detail: ConversationDetail | null;
  supervisor: boolean;
  items: ConversationListItem[];
  agents: Agent[];
  summary: ConversationSummary | null;
}

export default function SharedHeader({ detail, supervisor, items, agents, summary }: Props) {
  const online = agents.filter((agent) => agent.status === "online").length;
  const unassigned = items.filter(
    (item) => !item.owner && item.handling_mode !== "closed",
  ).length;
  const maxWait = items.reduce(
    (max, item) => (item.handling_mode === "waiting_human" ? Math.max(max, item.waiting_seconds) : max),
    0,
  );
  const owner = detail?.owner;
  const title = detail
    ? detail.customer_name ?? detail.conversation_no ?? "顾客"
    : "工作台";
  const subtitle = detail
    ? detail.product_name ?? (detail.order_no ? `订单 ${detail.order_no}` : "未关联订单")
    : "选择一条会话开始";
  return (
    <header className="wb-head">
      <div className="wb-head-main">
        <h1>{title}</h1>
        <div className="wb-head-sub">{subtitle}</div>
      </div>
      <div className="wb-head-right">
        {supervisor ? (
          <>
            <span className="wb-metrics">
              AI <b>{summary?.ai ?? 0}</b> · 待接管 <b>{summary?.waiting_human ?? 0}</b> · 人工{" "}
              <b>{summary?.human ?? 0}</b> · 超时{" "}
              <b className={(summary?.overdue ?? 0) > 0 ? "bad" : ""}>{summary?.overdue ?? 0}</b>{" "}
              · 今日关闭 <b>{summary?.today_closed ?? 0}</b>
            </span>
            <span className="wb-metrics">
              在线 <b>{online}</b> · 未分配 <b>{unassigned}</b> · 最长等待{" "}
              <b className={maxWait > WAIT_TIMEOUT_SECONDS ? "bad" : ""}>
                {Math.floor(maxWait / 60)} 分钟
              </b>
            </span>
          </>
        ) : null}
        <span className="wb-demo-tag">示例数据 · 记忆重建</span>
        <span className="wb-owner">
          <span className="wb-owner-avatar">{owner ? owner.name.slice(0, 1) : "?"}</span>
          {owner?.name ?? "未分配"}
        </span>
      </div>
    </header>
  );
}
