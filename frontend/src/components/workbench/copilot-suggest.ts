import type { ConversationDetail } from "../../types";

export type CopilotSuggestionMode = "normal" | "refund_pending" | "post_refund";

export interface CopilotSuggestion {
  replies: string[];
  mode: CopilotSuggestionMode;
}

function money(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  return `¥${value.toFixed(2)}`;
}

function dateOnly(value: string | null | undefined): string {
  if (!value) return "";
  return value.slice(0, 10);
}

/**
 * 工作台的 Copilot 建议装配层。
 *
 * 这里只把「会话里已经发生的事实」整理成回复建议，不编造订单和规则；
 * 后续 think / respond 直接产出建议时，替换这个装配函数即可，卡片协议不变。
 */
export function buildCopilotSuggestion(detail: ConversationDetail): CopilotSuggestion {
  const order = detail.order ?? detail.orders?.[0] ?? null;
  const quote = order?.quote ?? null;
  const orderNo = order?.no || detail.order_no || "";
  const product = order?.product_name || detail.product_name || "这笔订单";
  const travelDate = dateOnly(order?.travel_date);
  const policy = quote?.policy_text?.trim() || "";
  const amount = money(quote?.suggested_amount);
  const reason = quote?.reason?.trim() || "";
  const tickets = detail.tickets ?? [];
  const refunded = tickets.length > 0 && tickets.every((item) => item.status === "refunded");
  const refundPending = tickets.some((item) => item.status === "refund_pending");

  // 人工已经退完款：这里不再给“退款前确认”，而是给坐席的售后快捷表达。
  if (refunded) {
    return {
      mode: "post_refund",
      replies: [
        "已经帮您处理退款了，亲。审核通过后，资金将在 1~3 个工作日内原路返回。",
        "退款已经帮您提交好了，审核通过后 1~3 个工作日内原路退回，请您留意账户。",
      ],
    };
  }

  if (refundPending) {
    return {
      mode: "refund_pending",
      replies: [
        "退款已经帮您提交，正在审核中；审核通过后 1~3 个工作日内原路返回，请您留意账户。",
        "已经帮您提交退款申请，当前在审核中，审核通过后资金会在 1~3 个工作日内原路退回。",
      ],
    };
  }

  if (quote) {
    const amountText = amount || "按规则测算的金额";
    if (quote.eligible) {
      return {
        mode: "normal",
        replies: [
          `您好，已帮您核对订单 ${orderNo || ""}（${product}）。` +
            `按当前退款规则，可退 ${amountText}${reason ? `，${reason}` : ""}。` +
            "审核通过后会原路退回，您确认的话，我这边帮您提交退款。",
          `您好，订单 ${orderNo || ""} 的退款规则是：${policy} ` +
            `按规则可退 ${amountText}。您确认后我帮您提交，退款会原路退回。`,
        ],
      };
    }
    return {
      mode: "normal",
      replies: [
        `您好，已帮您核对订单 ${orderNo || ""}（${product}）。` +
          `当前规则是：${policy} 这笔订单暂时不能直接退款` +
          `${quote.manual_allowed ? "，我先帮您申请人工审批" : "，我先帮您说明情况"}。`,
        `您好，订单 ${orderNo || ""} 目前按规则不能直接退款${quote.manual_allowed ? "，我帮您走人工审批试试" : ""}。` +
          `规则是：${policy}`,
      ],
    };
  }

  if (order) {
    return {
      mode: "normal",
      replies: [
        `您好，我这边看到您的订单 ${orderNo}（${product}${travelDate ? `，出行日期 ${travelDate}` : ""}）。` +
          "我先帮您核对退款 / 改期规则，请稍等。",
        `您好，订单 ${orderNo} 我先帮您查一下当前状态和可用规则，确认后马上回复您。`,
      ],
    };
  }

  return {
    mode: "normal",
    replies: [
      "您好，我先帮您确认一下具体诉求，马上为您查询处理。",
      "您好，收到。我先核对相关信息，确认后给您答复。",
    ],
  };
}
