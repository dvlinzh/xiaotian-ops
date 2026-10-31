"""SOP 注册表：只声明能力契约（工具、展示白名单、状态字段、核对项、候选上限），不写话术与分支。

本阶段只注册 ``order_query``；``think`` 不能选择注册表之外的 SOP，
其他诉求统一交 ``handoff``。新增 SOP 只新增注册项与工具，不改节点与主链：
``verify`` 按注册项的 ``checks`` 逐个执行命名检查，并读取``status_field_map``
判断当前订单状态允许的状态入口字段。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 基础展示白名单（07 §2.2）：不随订单状态变化。
ORDER_QUERY_DISPLAY_FIELDS = (
    "order_no",
    "product_name",
    "booking_date",
    "travel_time",
    "status",
    "customer_name",
    "amount",
)
# 状态入口字段全集；具体某状态允许哪些由 status_field_map 决定。
ORDER_QUERY_STATUS_FIELDS = (
    "pay_entry",
    "after_sale_entry",
    "refund_status",
)
# 状态 → 允许追加的状态入口字段（07 §2.2 / 02.7 §3.4）。
ORDER_QUERY_STATUS_FIELD_MAP = {
    "待支付": ("pay_entry",),
    "已支付未使用": (),
    "已完成": ("after_sale_entry",),
    "已取消": (),
    "退款中": ("refund_status",),
    "已退款": ("refund_status",),
}
# verify 的命名核对项；新增 SOP 通过声明 checks 接入，不改 verify 代码。
ORDER_QUERY_CHECKS = (
    "order_identity",
    "customer_source",
    "whitelist",
    "status_fields",
    "fact_backed",
)

# 回复字段 → 事实本 key；verify 按这张表确定性核对。
DISPLAY_FACT_KEYS = {
    "order_no": "order.order_no",
    "product_name": "order.product_name",
    "booking_date": "order.booking_date",
    "travel_time": "order.travel_time",
    "status": "order.status",
    "customer_name": "order.customer_name",
    "amount": "order.amount",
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
    # 状态 → 入口字段；verify 按此判断当前订单状态允许引用的状态事实。
    status_field_map: dict = field(
        default_factory=lambda: dict(ORDER_QUERY_STATUS_FIELD_MAP)
    )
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
        status_field_map=dict(ORDER_QUERY_STATUS_FIELD_MAP),
        checks=ORDER_QUERY_CHECKS,
        max_candidates=15,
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
    """当前订单状态允许的状态入口字段；未知状态返回空。"""
    return tuple((sop.status_field_map or {}).get((status or "").strip(), ()))


def status_fields_for(sop: SOP, status: str | None) -> tuple[str, ...]:
    """当前订单状态允许的状态入口字段；未知状态返回空。"""
    return tuple((sop.status_field_map or {}).get((status or "").strip(), ()))
