import type { ConversationDetail } from "../../types";

export interface CopilotEvidence {
  title: string;
  source: string;
  quote: string;
}

export interface CopilotSuggestion {
  action: string;
  replies: string[];
  evidence: CopilotEvidence[];
}

function money(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  return `¥${value.toFixed(2)}`;
}

function dateOnly(value: string | null | undefined): string {
  if (!value) return "";
  return value.slice(0, 10);
}

function trimQuote(value: string, limit = 120): string {
  const text = value.trim().replace(/\s+/g, " ");
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

/**
 * 工作台的 Copilot 建议装配层。
 *
 * 这里只把「会话里已经发生的事实」整理成动作 + 回复 + 依据，不编造订单和规则；
 * 后续 think / respond 直接产出建议时，替换这个装配函数即可，卡片协议不变。
 */
export function buildCopilotSuggestion(detail: ConversationDetail): CopilotSuggestion {
  const order = detail.order ?? detail.orders?.[0] ?? null;
  const quote = order?.quote ?? null;
  const orderNo = order?.no || detail.order_no || "";
  const product = order?.product_name || detail.product_name || "这笔订单";
  const travelDate = dateOnly(order?.travel_date);
  const lastCustomer = [...detail.messages]
    .reverse()
    .find((message) => message.role === "user" && message.content.trim());
  const customerWords = lastCustomer?.content?.trim() || detail.last_message || "";
  const request = detail.request_summary?.trim() || customerWords || "顾客当前诉求";
  const amount = money(quote?.suggested_amount);
  const paid = money(order?.paid_amount);
  const policy = quote?.policy_text?.trim() || "";
  const reason = quote?.reason?.trim() || "";
  const evidence: CopilotEvidence[] = [];

  if (quote && policy) {
    evidence.push({
      title: "退款规则",
      source: quote.rule_version ? `规则 ${quote.rule_version}` : "当前退款规则",
      quote: policy,
    });
  }
  if (orderNo) {
    evidence.push({
      title: "订单信息",
      source: `订单 ${orderNo}`,
      quote: [
        product,
        travelDate ? `出行 ${travelDate}` : "",
        paid ? `实付 ${paid}` : "",
      ]
        .filter(Boolean)
        .join(" · "),
    });
  }
  if (customerWords) {
    evidence.push({
      title: "顾客原话",
      source: "当前会话",
      quote: trimQuote(customerWords),
    });
  }
  for (const fact of detail.key_facts.slice(0, 2)) {
    if (!fact.value?.trim()) continue;
    evidence.push({
      title: fact.label || "会话信息",
      source: "会话关键信息",
      quote: trimQuote(fact.value),
    });
  }

  let action: string;
  const replies: string[] = [];

  if (quote) {
    const amountText = amount || "按规则测算的金额";
    if (quote.eligible) {
      action =
        `核对订单 ${orderNo || "（当前订单）"} 的退款规则：${policy} ` +
        `按规则可退 ${amountText}${reason ? `（${reason}）` : ""}；` +
        "先向顾客确认是否接受，再提交退款。";
      replies.push(
        `您好，已帮您核对订单 ${orderNo || ""}（${product}）。` +
          `按当前退款规则，可退 ${amountText}${reason ? `，${reason}` : ""}。` +
          "审核通过后会原路退回，您确认的话，我这边帮您提交退款。",
      );
      replies.push(
        `您好，订单 ${orderNo || ""} 的退款规则是：${policy} ` +
          `按规则可退 ${amountText}。您确认后我帮您提交，退款会原路退回。`,
      );
    } else {
      action =
        `核对订单 ${orderNo || "（当前订单）"} 的退款规则：${policy} ` +
        `当前不能直接退款${quote.manual_allowed ? "，但可以走人工审批" : ""}；` +
        "先向顾客说明原因，再判断是否需要升级处理。";
      replies.push(
        `您好，已帮您核对订单 ${orderNo || ""}（${product}）。` +
          `当前规则是：${policy} 这笔订单暂时不能直接退款` +
          `${quote.manual_allowed ? "，我先帮您申请人工审批" : "，我先帮您说明情况"}。`,
      );
    }
  } else if (order) {
    action =
      `先核对订单 ${orderNo} 的出行日期${travelDate ? `（${travelDate}）` : ""} ` +
      "与退款 / 改期规则，再回复顾客。";
    replies.push(
      `您好，我这边看到您的订单 ${orderNo}（${product}${travelDate ? `，出行日期 ${travelDate}` : ""}）。` +
        "我先帮您核对退款 / 改期规则，请稍等。",
    );
    replies.push(
      `您好，订单 ${orderNo} 我先帮您查一下当前状态和可用规则，确认后马上回复您。`,
    );
  } else {
    action = `先确认顾客诉求：${trimQuote(request, 80)}；再查询相关订单与规则。`;
    replies.push("您好，我先帮您确认一下具体诉求，马上为您查询处理。");
    replies.push("您好，收到。我先核对相关信息，确认后给您答复。");
  }

  return {
    action,
    replies: replies.filter(Boolean),
    evidence,
  };
}
