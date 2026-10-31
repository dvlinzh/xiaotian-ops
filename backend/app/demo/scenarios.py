"""演示场景目录：只保留一个「订单查询与售后信息问答」多轮场景。

断言只检查工具调用、任务本、事实本与审计事件，不比对模型具体措辞；
演示时任一断言失败，演示器停在当前步骤。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Turn:
    message: str
    expect_tools: tuple[str, ...] = ()
    expect_handoff: bool | None = None
    expect_handling_mode: str | None = None
    expect_facts: tuple[str, ...] = ()
    expect_tool_anomaly: str | None = None
    expect_pending_slot: str | None = None
    expect_pending_type: str | None = None
    reply_contains_any: tuple[str, ...] = ()
    reply_excludes: tuple[str, ...] = ()
    workbench_events: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    category: str
    goal: str
    seed: str
    turns: tuple[Turn, ...]
    workbench: tuple[str, ...] = ()
    final_assertions: tuple[str, ...] = field(default_factory=tuple)


CATEGORY_LABELS = {
    "order_query": "订单查询",
}

STANDARD_SEED = (
    "标准 seed：手机号 13800008821 名下有订单 8821（市动物园成人票 2 张，实付 128 元，明天出行）、"
    "8831（海洋馆亲子票）、8832（美术馆双人票）；订单 8821 已提交一条退款工单（处理中），"
    "平台规则含退款到账时长与退回方式。"
)

SCENARIO_LIST = (
    Scenario(
        id="order-full-flow",
        title="订单查询与售后问答全流程",
        category="order_query",
        goal="查订单后连续问退款、改期、入园与退款进度，最后办理类转人工",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="帮我查手机号 13800008821 下的订单",
                expect_tools=("list_orders",),
                expect_handoff=False,
                expect_facts=("order.candidates",),
                expect_pending_type="confirm_candidate",
                reply_contains_any=("8821",),
                reply_excludes=("13800008821",),
                workbench_events=("tool_call", "pending_question_set"),
            ),
            Turn(
                message="第一笔，订单 8821",
                expect_tools=("get_order",),
                expect_handoff=False,
                expect_facts=(
                    "order.order_no",
                    "order.status",
                    "order.paid_amount",
                    "order.ticket_count",
                ),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="这个能退吗？",
                expect_tools=("quote_refund",),
                expect_handoff=False,
                expect_facts=("refund.can_refund", "refund.rule_text", "refund.window_hours"),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="能退多少？多久到账？退到哪？",
                expect_handoff=False,
                expect_facts=(
                    "refund.refundable_amount",
                    "refund.fee_amount",
                    "refund.arrival_text",
                    "refund.destination_text",
                ),
                workbench_events=("verify",),
            ),
            Turn(
                message="能改到 11 月 5 日吗？改期费多少？",
                expect_tools=("quote_reschedule",),
                expect_handoff=False,
                expect_facts=(
                    "reschedule.can_reschedule",
                    "reschedule.fee_amount",
                    "reschedule.target_available",
                    "reschedule.remaining",
                ),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="怎么入园？要预约吗？",
                expect_tools=("get_product",),
                expect_handoff=False,
                expect_facts=("product.entry_method", "product.needs_reservation"),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="退款到哪一步了？",
                expect_tools=("get_ticket_status",),
                expect_handoff=False,
                expect_facts=(
                    "refund_ticket.ticket_no",
                    "refund_ticket.status_text",
                    "refund_ticket.updated_at",
                ),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="那帮我退了吧",
                expect_tools=(),
                expect_handoff=True,
                expect_handling_mode="waiting_human",
                reply_excludes=("保证", "一定能退", "肯定能退"),
                workbench_events=("handoff",),
            ),
        ),
        workbench=("候选列表", "任务槽位", "事实本", "退款/改期规则", "退款进度"),
        final_assertions=(
            "8 轮覆盖候选、详情、退款、改期、使用、进度",
            "最后一步办理类转人工并置 waiting_human",
            "bot 不执行资金操作",
        ),
    ),
)

SCENARIOS = {scenario.id: scenario for scenario in SCENARIO_LIST}
