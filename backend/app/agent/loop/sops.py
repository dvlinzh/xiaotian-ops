"""SOP 注册表：每条 SOP 声明目标、槽位、允许工具、门禁、成功与转人工条件。

planner 只从注册表选择 SOP；新增 SOP 只新增注册项与工具，不修改节点。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SOP:
    id: str
    category: str  # after_sales / presales / non_sales
    goal: str
    slots: dict = field(default_factory=dict)
    tools: tuple[str, ...] = ()
    gates: tuple[str, ...] = ()
    success: str = ""
    handoff: tuple[str, ...] = ()


SOPS = {
    "order_query": SOP(
        id="order_query",
        category="after_sales",
        goal="查询订单状态、出票与出行时间",
        slots={"phone": "phone", "order_no": "order_no"},
        tools=("list_orders", "get_order"),
        gates=("order_verified",),
        success="说明订单状态与下一步",
    ),
    "refund_apply": SOP(
        id="refund_apply",
        category="after_sales",
        goal="核对规则并申请退款",
        slots={
            "phone": "phone",
            "order_no": "order_no",
            "reason": "text",
            "material": "text",
        },
        tools=(
            "list_orders",
            "get_order",
            "get_policy",
            "quote_refund",
            "create_refund_ticket",
            "get_ticket_status",
        ),
        gates=("order_verified", "quote_ready", "customer_confirmed"),
        success="工单、报价与规则快照齐全",
        handoff=("无规则", "核验不一致", "材料问题", "例外", "顾客明确要求"),
    ),
    "reschedule": SOP(
        id="reschedule",
        category="after_sales",
        goal="说明改期规则、目标日期余位与入口",
        slots={"phone": "phone", "order_no": "order_no", "date": "date"},
        tools=("get_order", "get_policy", "check_availability"),
        gates=("order_verified", "date_confirmed"),
        success="规则、余位与下一步入口",
        handoff=("无规则", "余位不明", "超时限", "无位"),
    ),
    "product_query": SOP(
        id="product_query",
        category="presales",
        goal="介绍产品、价格、余位与适合人群",
        slots={"product_name": "text", "region": "text", "users": "text"},
        tools=("get_product", "search_knowledge", "check_availability"),
        gates=("product_found",),
        success="产品事实与文档出处",
    ),
    "platform_faq": SOP(
        id="platform_faq",
        category="presales",
        goal="回答平台介绍、营业时间、优惠券、发票等文档问题",
        slots={},
        tools=("search_knowledge",),
        gates=("doc_found",),
        success="说明与出处",
    ),
    "refund_policy_intro": SOP(
        id="refund_policy_intro",
        category="presales",
        goal="说明不同产品的退改规则",
        slots={"product_name": "text", "order_no": "order_no"},
        tools=("get_policy", "get_product", "search_knowledge"),
        gates=("policy_found",),
        success="规则原文与来源",
    ),
    "itinerary": SOP(
        id="itinerary",
        category="presales",
        goal="按需求给出 2 到 3 个行程方案",
        slots={
            "date": "date",
            "city": "city",
            "people": "people",
            "days": "number",
            "budget": "budget",
            "preference": "text",
        },
        tools=("get_product", "search_knowledge", "check_availability"),
        gates=("requirements_collected",),
        success="方案含景点、活动、安排、适合人群与预算",
        handoff=("团队定制", "两次信息不齐", "顾客明确要求"),
    ),
    "complaint": SOP(
        id="complaint",
        category="non_sales",
        goal="听清投诉、整理情况并提交",
        slots={"order_no": "order_no", "issue": "text", "evidence": "text"},
        tools=("get_order", "get_product", "search_knowledge", "handoff"),
        gates=(),
        success="解释或提交摘要",
        handoff=("赔偿", "争议", "证据", "情绪升级"),
    ),
    "emotional_support": SOP(
        id="emotional_support",
        category="non_sales",
        goal="先安抚并弄清诉求，必要时提交",
        slots={},
        tools=("handoff",),
        gates=(),
        success="安抚并明确下一步",
    ),
    "cooperation": SOP(
        id="cooperation",
        category="non_sales",
        goal="从文档取出合作联系方式并告知",
        slots={"company": "text", "contact": "text", "need": "text"},
        tools=("search_knowledge",),
        gates=("doc_found",),
        success="联系方式与出处",
    ),
    "feedback": SOP(
        id="feedback",
        category="non_sales",
        goal="记录改进意见，需要跟进时提交",
        slots={"content": "text"},
        tools=("handoff",),
        gates=(),
        success="已记录或已提交",
    ),
    "rating": SOP(
        id="rating",
        category="non_sales",
        goal="记录服务评分并回应",
        slots={"score": "number", "reason": "text"},
        tools=(),
        gates=(),
        success="评分已记录",
    ),
    "progress_sync": SOP(
        id="progress_sync",
        category="non_sales",
        goal="告知处理阶段、预计完成时间与优先级",
        slots={"order_no": "order_no", "ticket_no": "text"},
        tools=("get_ticket_status", "bump_priority"),
        gates=("ticket_found",),
        success="阶段与预计完成时间",
    ),
}

SOP_LIST = tuple(SOPS.values())


def get_sop(sop_id: str) -> SOP | None:
    return SOPS.get(sop_id)


def sop_prompt() -> str:
    lines = []
    for sop in SOP_LIST:
        slots = "、".join(f"{name}({kind})" for name, kind in sop.slots.items()) or "无"
        tools = "、".join(sop.tools) or "无"
        lines.append(
            f"- {sop.id}｜{sop.category}｜{sop.goal}｜槽位：{slots}｜允许工具：{tools}"
        )
    return "\n".join(lines)
