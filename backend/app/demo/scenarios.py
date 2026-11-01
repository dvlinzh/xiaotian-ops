"""演示场景目录：订单查询问答、退款办理两个多轮场景。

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
    expect_fact_values: tuple[tuple[str, object], ...] = ()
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
    "refund_apply": "退款办理",
}

STANDARD_SEED = (
    "手机号 13800008821 名下有 3 笔订单：8821 市动物园成人票 2 张（明天出行，实付 128 元）、"
    "8831 海洋馆亲子票、8832 美术馆双人票；8821 已提交过一笔退款申请，正在处理中；"
    "平台规则包含退款到账时长与退回方式。"
)

REFUND_SEED = (
    "手机号 13800008821 名下有订单 8831（海洋馆亲子票，实付 158 元，未出行）与 8821、8832；"
    "8831 目前没有未结退款申请，可按产品退款规则线上申请退款；"
    "退款规则与到账/退回方式已入库。"
)

SCENARIO_LIST = (
    Scenario(
        id="order-full-flow",
        title="订单查询与售后问答全流程",
        category="order_query",
        goal="顾客临时去不了市动物园，先查订单，再咨询退款金额与到账、改期费用、入园方式、退款进度，最后催办转人工",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="你好，我前两天在你们这儿买了市动物园的票，手机号 13800008821，帮我看看我名下有哪些订单？",
                expect_tools=("list_orders",),
                expect_handoff=False,
                expect_facts=("order.candidates",),
                expect_pending_type="confirm_candidate",
                reply_contains_any=("8821",),
                reply_excludes=("13800008821",),
                workbench_events=("tool_call", "pending_question_set"),
            ),
            Turn(
                message="第一笔就行，订单 8821。",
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
                message="我之前提交过退款，现在到哪一步了？",
                expect_tools=("get_ticket_status",),
                expect_handoff=False,
                expect_facts=(
                    "after_sales_ticket.ticket_no",
                    "after_sales_ticket.status_text",
                    "after_sales_ticket.updated_at",
                ),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="那按你们的规则，这单还能退吗？",
                expect_tools=("quote_refund",),
                expect_handoff=False,
                expect_facts=("refund.can_refund", "refund.rule_text", "refund.window_hours"),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="那能退我多少钱？手续费怎么扣？大概多久能到账，退到哪儿？",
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
                message="如果退款还要等，能不能直接改到 11 月 5 日？改期要补多少钱？",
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
                message="行，我先考虑下。对了，如果改期成功，到时候怎么入园？需要提前预约吗？",
                expect_tools=("get_product",),
                expect_handoff=False,
                expect_facts=("product.entry_method", "product.needs_reservation"),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="都等好几天了，麻烦你帮我催一下吧。",
                expect_tools=(),
                expect_handoff=True,
                expect_handling_mode="waiting_human",
                reply_excludes=("保证", "一定能退", "肯定能退"),
                workbench_events=("handoff",),
            ),
        ),
        workbench=("候选列表", "任务槽位", "事实本", "退款/改期规则", "退款进度"),
        final_assertions=(
            "8 轮覆盖候选、详情、退款、改期、使用、进度与催办",
            "最后一步办理类转人工并置 waiting_human",
            "bot 不执行资金操作",
        ),
    ),
    Scenario(
        id="refund-apply-flow",
        title="退款办理与撤回全流程",
        category="refund_apply",
        goal="顾客申请退款：报价、确认、建退款申请单、查进度，最后在客服处理前撤销申请",
        seed=REFUND_SEED,
        turns=(
            Turn(
                message="我临时有事，之前买的海洋馆亲子票去不了了，想申请退款。",
                expect_tools=(),
                expect_handoff=False,
                expect_pending_type="ask_identifier",
                workbench_events=("pending_question_set",),
            ),
            Turn(
                message="手机号 13800008821，订单号 8831。",
                expect_tools=("get_order", "quote_refund"),
                expect_handoff=False,
                expect_facts=(
                    "order.order_no",
                    "refund.can_refund",
                    "refund.refundable_amount",
                    "refund.fee_amount",
                    "refund.arrival_text",
                    "refund.destination_text",
                ),
                expect_pending_type="confirm_apply",
                workbench_events=("tool_call",),
            ),
            Turn(
                message="确认退款，就按这个金额帮我提交申请吧。",
                expect_tools=("create_refund_ticket",),
                expect_handoff=False,
                expect_facts=(
                    "after_sales_ticket.ticket_no",
                    "after_sales_ticket.kind_text",
                    "after_sales_ticket.status_text",
                ),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="这个退款申请现在处理到哪一步了？",
                expect_tools=("get_ticket_status",),
                expect_handoff=False,
                expect_facts=(
                    "after_sales_ticket.ticket_no",
                    "after_sales_ticket.status_text",
                    "after_sales_ticket.updated_at",
                ),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="算了，我不退了，帮我确认取消退款吧。",
                expect_tools=("cancel_refund_ticket",),
                expect_handoff=False,
                expect_facts=(
                    "after_sales_ticket.ticket_no",
                    "after_sales_ticket.status_text",
                ),
                expect_fact_values=(("after_sales_ticket.status_text", "已取消"),),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="确定已经取消了吗？再帮我确认一下申请状态。",
                expect_tools=("get_ticket_status",),
                expect_handoff=False,
                expect_facts=("after_sales_ticket.ticket_no", "after_sales_ticket.status_text"),
                expect_fact_values=(("after_sales_ticket.status_text", "已取消"),),
                reply_excludes=("保证", "一定能退"),
                workbench_events=("tool_call", "verify"),
            ),
        ),
        workbench=("任务确认", "退款申请单", "退款进度", "工单状态"),
        final_assertions=(
            "6 轮覆盖申请、报价、确认、建单、进度与撤回",
            "撤回后工单置 closed、close_reason=customer_withdrew",
            "bot 不执行资金操作",
        ),
    ),
)

SCENARIOS = {scenario.id: scenario for scenario in SCENARIO_LIST}
