"""SOP 注册表：只声明能力契约（工具、展示白名单五组、状态字段、核对项、候选上限）。

注册 `order_query`（只读查询）与 `refund_apply`（退款办理/撤回）两个 skill：
- `order_query`：只读工具 7 个，白名单分基础 / 使用 / 政策 / 进度四组；
- `refund_apply`：复用只读工具，另注册写工具 `create_refund_ticket` /
  `cancel_refund_ticket`；退款确认与材料状态只写任务本，事实本只写工具产出。
`verify` 按注册项的 ``checks`` 执行命名检查，并按 ``status_field_map`` 判断当前
订单状态允许引用的状态入口事实。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 工具：定位订单 + 只读售后问答；办理类不注册只读 SOP 的写工具。
# 换票（改期）按「退旧买新」引导：改期报价 quote_reschedule 不再对客，改用 check_availability。
ORDER_QUERY_TOOLS = (
    "get_order",
    "list_orders",
    "get_product",
    "quote_refund",
    "check_availability",
    "get_ticket_status",
    "search_knowledge",
)
# 退款办理 skill：读复用（含换票引导的余位/产品查询）+ 两个写工具（撤回/建单）。
# 退款第一步经常只有手机号、没有订单号，必须能 list_orders 找候选；
# 规则口径、例外材料要查知识库，search_knowledge 也是办理链路的一部分。
REFUND_APPLY_TOOLS = (
    "get_order",
    "list_orders",
    "get_product",
    "quote_refund",
    "check_availability",
    "get_ticket_status",
    "search_knowledge",
    "create_refund_ticket",
    "cancel_refund_ticket",
)

# 售前推荐 skill：只读产品检索/详情/余位/知识库；不建工单、不代订。
PRESALE_TOOLS = (
    "search_products",
    "get_product",
    "check_availability",
    "search_knowledge",
)
# 售前展示白名单：候选列表 + 产品维度 + 推荐理由（presale.* 由下游可选产出）。
PRESALE_FIELDS = (
    "product.candidates",

    "product.product_name",
    "product.category",
    "product.description",
    "product.list_price",
    "product.page_url",
    "product.entry_method",
    "product.needs_reservation",
    "product.available",
    "product.remaining",
    "product.target_date",
    "product.data_missing",
    "product.city",
    "product.area",
    "product.indoor",
    "product.suitable_for",
    "product.tags",
    "doc.answer",
)
# 售前内部字段：候选 id/数量、产品 id 不对客。
PRESALE_INTERNAL_FIELDS = (
    "product.candidate_ids",
    "product.candidate_count",
    "product.product_id",
    "product.id",
)

# 白名单（07 §5.2，完整事实键）。
ORDER_QUERY_BASE_FIELDS = (
    "order.order_no",
    "order.status",
    "order.booked_at",
    "order.travel_time",
    "order.product_name",
    "order.paid_amount",
    "order.ticket_count",
    "order.customer_name",
)
ORDER_QUERY_USAGE_FIELDS = (
    "product.product_name",
    "product.category",
    "product.description",
    "product.list_price",
    "product.page_url",
    "product.entry_method",
    "product.needs_reservation",
    # 换票引导：新票/目标日期可售状态（check_availability 只读工具产出）。
    "product.available",
    "product.remaining",
    "product.target_date",
    "product.data_missing",
)
ORDER_QUERY_POLICY_FIELDS = (
    "refund.rule_text",
    "refund.window_hours",
    "refund.fee_rate",
    "refund.needs_evidence",
    "refund.evidence_types",
    "refund.can_refund",
    "refund.refundable_amount",
    "refund.fee_amount",
    "refund.deadline_at",
    "refund.arrival_text",
    "refund.destination_text",
)
ORDER_QUERY_PROGRESS_FIELDS = (
    # 工单事实统一 after_sales_ticket.*（05 §2.5）；refund_ticket.* 为旧前缀兼容。
    "after_sales_ticket.kind_text",
    "after_sales_ticket.status_text",
    "after_sales_ticket.updated_at",
    "refund_ticket.status_text",
    "refund_ticket.updated_at",
)
# 退款办理额外展示：材料提取/转写文字摘要给顾客确认（05 §2.5 / 08 §6.1）。
REFUND_APPLY_POLICY_FIELDS = ORDER_QUERY_POLICY_FIELDS + ("refund.evidence_text",)
# 叙述类问答：知识库命中片段拼成一条固定事实，供对客引用。
ORDER_QUERY_DOCUMENT_FIELDS = ("doc.answer",)
# 内部字段：可写事实本、不可对客展示、不在白名单内。
ORDER_QUERY_INTERNAL_FIELDS = (
    "order.product_id",
    "refund.rule_id",
    "refund.rule_version",
    "refund.reason_text",
    "refund.calculated_at",
    "refund.quote_at",
    "refund.evidence_files",
    "reschedule.rule_id",
    "reschedule.reason_text",
    # 改期=退旧买新：旧的改期报价字段不再对客（保留实现但不在白名单）。
    "reschedule.rule_text",
    "reschedule.window_hours",
    "reschedule.fee_rate",
    "reschedule.can_reschedule",
    "reschedule.fee_amount",
    "reschedule.target_available",
    "reschedule.remaining",
    "reschedule.target_date",
    "refund_ticket.status",
    "after_sales_ticket.ticket_no",
    "refund_ticket.ticket_no",
    "after_sales_ticket.kind",
    "after_sales_ticket.status",
)
ORDER_QUERY_ALLOWED_FIELDS = (
    ORDER_QUERY_BASE_FIELDS
    + ORDER_QUERY_USAGE_FIELDS
    + ORDER_QUERY_POLICY_FIELDS
    + ORDER_QUERY_PROGRESS_FIELDS
    + ORDER_QUERY_DOCUMENT_FIELDS
)

# 状态 → 允许追加的状态入口事实键（07 §5.4 / 02.7 §3.4）。
ORDER_QUERY_STATUS_FIELD_MAP = {
    "待支付": ("order.pay_entry",),
    "已支付未使用": (),
    "已完成": ("order.after_sale_entry",),
    "已取消": (),
    "退款中": ("order.refund_status",),
    "已退款": ("order.refund_status",),
}
# 全部状态入口事实键；verify 用它区分「字段不在白名单」与「当前状态不允许」。
ORDER_QUERY_STATUS_ENTRY_KEYS = frozenset(
    key for keys in ORDER_QUERY_STATUS_FIELD_MAP.values() for key in keys
)
# verify 的命名核对项；新增 SOP 通过声明 checks 接入，不改 verify 代码。
ORDER_QUERY_CHECKS = (
    "order_identity",
    "customer_source",
    "whitelist",
    "status_fields",
    "fact_backed",
)


@dataclass(frozen=True)
class SOP:
    id: str
    goal: str
    tools: tuple[str, ...]
    base_fields: tuple[str, ...] = ORDER_QUERY_BASE_FIELDS
    usage_fields: tuple[str, ...] = ORDER_QUERY_USAGE_FIELDS
    policy_fields: tuple[str, ...] = ORDER_QUERY_POLICY_FIELDS
    progress_fields: tuple[str, ...] = ORDER_QUERY_PROGRESS_FIELDS
    document_fields: tuple[str, ...] = ORDER_QUERY_DOCUMENT_FIELDS
    internal_fields: tuple[str, ...] = ORDER_QUERY_INTERNAL_FIELDS
    status_field_map: dict = field(
        default_factory=lambda: dict(ORDER_QUERY_STATUS_FIELD_MAP)
    )
    checks: tuple[str, ...] = ORDER_QUERY_CHECKS
    # 售前推荐不需要订单号：verify 跳过订单身份/来源核对。
    requires_order: bool = True
    # 候选总展示量上限（不是每批大小）；超过后引导顾客直接给订单号。
    max_candidates: int = 15

    @property
    def allowed_fields(self) -> tuple[str, ...]:
        """可对客展示的完整事实键：基础 / 使用 / 政策 / 进度 / 文档五组。"""
        return (
            tuple(self.base_fields)
            + tuple(self.usage_fields)
            + tuple(self.policy_fields)
            + tuple(self.progress_fields)
            + tuple(self.document_fields)
        )


SOPS: dict[str, SOP] = {
    "order_query": SOP(
        id="order_query",
        goal="定位订单，并回答订单、产品、退款规则与退款进度的只读询问；换票请求进入退旧买新引导",
        tools=ORDER_QUERY_TOOLS,
        checks=ORDER_QUERY_CHECKS,
        max_candidates=15,
    ),
    "refund_apply": SOP(
        id="refund_apply",
        goal="协助顾客提交退款申请、撤回未决策申请，或按退旧买新引导换票（改期=退款+买新票）",
        tools=REFUND_APPLY_TOOLS,
        policy_fields=REFUND_APPLY_POLICY_FIELDS,
        checks=ORDER_QUERY_CHECKS,
        max_candidates=15,
    ),
    "presale_recommend": SOP(
        id="presale_recommend",
        goal="按顾客城市/人群/预算/偏好从现有产品库推荐 2–3 个可买候选，不编造、不代订",
        tools=PRESALE_TOOLS,
        base_fields=(),
        usage_fields=PRESALE_FIELDS,
        policy_fields=(),
        progress_fields=(),
        document_fields=ORDER_QUERY_DOCUMENT_FIELDS,
        internal_fields=PRESALE_INTERNAL_FIELDS,
        checks=ORDER_QUERY_CHECKS,
        requires_order=False,
        max_candidates=3,
    ),
}

SOP_IDS = tuple(SOPS)


def get_sop(sop_id: str | None) -> SOP | None:
    if not sop_id:
        return None
    return SOPS.get(sop_id)


def sop_for_tool(tool: str) -> SOP | None:
    """从工具推导 SOP（本阶段恒 order_query）。"""
    for sop in SOPS.values():
        if tool in sop.tools:
            return sop
    return None


def status_fields_for(sop: SOP, status: str | None) -> tuple[str, ...]:
    """当前订单状态允许引用的状态入口事实键；未知状态返回空。"""
    return tuple((sop.status_field_map or {}).get((status or "").strip(), ()))


def display_fields_prompt(sop: SOP) -> dict:
    """注入 think 提示词的结构化白名单（五组 + 状态入口）。"""
    return {
        "base": list(sop.base_fields),
        "usage": list(sop.usage_fields),
        "policy": list(sop.policy_fields),
        "progress": list(sop.progress_fields),
        "document": list(sop.document_fields),
        "status_entry_keys": sorted(ORDER_QUERY_STATUS_ENTRY_KEYS),
        "internal": list(sop.internal_fields),
    }
