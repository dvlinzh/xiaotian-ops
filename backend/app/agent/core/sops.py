"""SOP 注册表：只声明能力契约（工具、展示白名单、核对项、候选上限），不写话术与分支。

本变更只注册 ``order_query``；``think`` 不能选择注册表之外的 SOP，
其他诉求统一交 ``handoff``。新增 SOP 只新增注册项与工具，不改节点与主链：
``verify`` 按注册项的 ``checks`` 逐个执行命名检查。
"""

from __future__ import annotations

from dataclasses import dataclass

# 展示白名单（order-query spec 2.2）：只允许这 7 个字段做对客展示。
ORDER_QUERY_DISPLAY_FIELDS = (
    "order_no",
    "product_name",
    "booking_date",
    "status",
    "quantity",
    "customer_name",
    "amount",
)
# 状态事实（order-query spec 2.4）：按订单状态返回的可读事实字段。
ORDER_QUERY_STATUS_FIELDS = (
    "travel_time",
    "pay_entry",
    "after_sale_entry",
    "refund_status",
)
# verify 的命名核对项；新增 SOP 通过声明 checks 接入，不改 verify 代码。
ORDER_QUERY_CHECKS = (
    "whitelist",
    "fact_backed",
    "order_identity",
    "customer_source",
)

# 回复字段 → 事实本 key；verify 按这张表确定性核对。
DISPLAY_FACT_KEYS = {
    "order_no": "order.order_no",
    "product_name": "order.product_name",
    "booking_date": "order.booking_date",
    "status": "order.status",
    "quantity": "order.quantity",
    "customer_name": "order.customer_name",
    "amount": "order.amount",
    "travel_time": "order.travel_time",
    "pay_entry": "order.pay_entry",
    "after_sale_entry": "order.after_sale_entry",
    "refund_status": "order.refund_status",
}


@dataclass(frozen=True)
class SOP:
    id: str
    goal: str
    tools: tuple[str, ...]
    allowed_fields: tuple[str, ...] = ORDER_QUERY_DISPLAY_FIELDS
    status_fields: tuple[str, ...] = ORDER_QUERY_STATUS_FIELDS
    checks: tuple[str, ...] = ORDER_QUERY_CHECKS
    # 候选总展示量上限（不是每批大小）；超过后引导顾客直接给订单号。
    max_candidates: int = 15


SOPS: dict[str, SOP] = {
    "order_query": SOP(
        id="order_query",
        goal="按手机号或订单号定位订单，返回订单事实与异常码",
        tools=("get_order", "list_orders"),
        allowed_fields=ORDER_QUERY_DISPLAY_FIELDS,
        status_fields=ORDER_QUERY_STATUS_FIELDS,
        checks=ORDER_QUERY_CHECKS,
        max_candidates=15,
    ),
}

SOP_IDS = tuple(SOPS)


def get_sop(sop_id: str | None) -> SOP | None:
    if not sop_id:
        return None
    return SOPS.get(sop_id)


def reply_fields_for(sop: SOP) -> tuple[str, ...]:
    """回复里允许出现的字段：展示白名单 + 状态事实。"""
    return sop.allowed_fields + sop.status_fields


def sop_prompt_lines() -> str:
    """注入 think 提示词的注册表摘要（只注入已注册能力）。"""
    lines = []
    for sop in SOPS.values():
        lines.append(
            f"- {sop.id}：{sop.goal}；允许工具：{'、'.join(sop.tools)}；"
            f"可展示字段：{'、'.join(sop.allowed_fields)}；"
            f"状态事实字段：{'、'.join(sop.status_fields)}；"
            f"候选总展示上限 {sop.max_candidates} 笔"
        )
    return "\n".join(lines)
