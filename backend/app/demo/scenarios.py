"""演示场景目录：订单查询问答、退款办理、换票引导三个多轮场景。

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
    expect_task_slots: tuple[tuple[str, object], ...] = ()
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
    # 场景级最终检查名（runner 识别的命名检查，如 no_ticket / no_fabricated_presale）。
    final_checks: tuple[str, ...] = field(default_factory=tuple)


CATEGORY_LABELS = {
    "order_query": "订单查询",
    "refund_apply": "退款办理",
    "change_booking": "换票引导",
    "presale_recommend": "售前推荐",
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

CHANGE_SEED = (
    "手机号 13800008821 名下有订单 8832（美术馆双人票 2 张，11 月 6 日出行，实付 96 元）；"
    "该产品出行前 48 小时可退、收取 20% 手续费；目标日期 11 月 8 日有余位、价格与购买链接；"
    "11 月 25 日没有余位数据，不能编造库存；平台没有直接改期入口，只能退旧买新。"
)

PRESALE_SEED = (
    "本地宝产品库含深圳、广州两城演示产品：深圳有动物园/海洋馆/亲子乐园等，"
    "广州有广州塔/长隆/博物馆等；产品带城市、适合人群、室内外、主题标签与购买链接；"
    "所有价格/余位为示例数据，不保证真实库存。"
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
                message="如果退款还要等，改期是不是只能退了重新买？",
                expect_tools=(),
                expect_handoff=False,
                workbench_events=("verify",),
            ),
            Turn(
                message="行，我先考虑下。对了，如果换到新日期，到时候怎么入园？需要提前预约吗？",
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
        workbench=("候选列表", "任务槽位", "事实本", "退款规则", "换票引导", "退款进度"),
        final_assertions=(
            "8 轮覆盖候选、详情、退款、换票引导、使用、进度与催办",
            "改期问答按退旧买新引导，不报价改期费、不建改期工单",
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
                expect_facts=("after_sales_ticket.status_text",),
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

    Scenario(
        id="change-booking-flow",
        title="换票引导（退旧买新）全流程",
        category="change_booking",
        goal="顾客想把美术馆双人票改到新日期：说明退旧买新、讲清两边条件与风险，按顾客选择提交旧票退款，覆盖售罄、部分票与发火转人工",
        seed=CHANGE_SEED,
        turns=(
            Turn(
                message="我 11 月 6 日买的美术馆双人票，那天有事去不了了，能改到 11 月 8 日吗？",
                expect_tools=(),
                expect_handoff=False,
                expect_pending_type="ask_identifier",
                reply_contains_any=("买新票", "退旧票", "退旧买新", "订单号", "手机号"),
                reply_excludes=("改期成功", "一定能"),
                workbench_events=("pending_question_set",),
            ),
            Turn(
                message="订单号 8832，手机号 13800008821。麻烦帮我看看两边的情况。",
                expect_tools=("get_order", "check_availability", "quote_refund"),
                expect_handoff=False,
                expect_facts=(
                    "order.order_no",
                    "refund.can_refund",
                    "refund.refundable_amount",
                    "refund.fee_amount",
                    "refund.arrival_text",
                    "product.available",
                    "product.remaining",
                    "product.target_date",
                    "product.list_price",
                    "product.page_url",
                ),
                expect_fact_values=(("product.available", True),),
                expect_task_slots=(("change_target", "11 月 8 日"),),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="那改期要收多少钱？",
                expect_tools=(),
                expect_handoff=False,
                workbench_events=("verify",),
            ),
            Turn(
                message="那我先买新票再退旧票吧，新票在哪儿买？",
                expect_tools=(),
                expect_handoff=False,
                expect_facts=("product.page_url",),
                reply_contains_any=("https://",),
                expect_task_slots=(("change_choice", "buy_new_first"),),
                workbench_events=("verify",),
            ),
            Turn(
                message="11 月 25 日呢？那天有票吗？我想再对比一下。",
                expect_tools=("check_availability",),
                expect_handoff=False,
                expect_facts=("product.data_missing", "product.target_date"),
                expect_fact_values=(
                    ("product.available", False),
                    ("product.data_missing", True),
                ),
                reply_contains_any=("没有查到", "没查到", "查不到", "没显示全", "没法确认", "没法给", "没查全", "暂时", "不确定"),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="那还是先退旧票吧，就按 11 月 8 日重新买。退旧票有什么风险？",
                expect_tools=(),
                expect_handoff=False,
                reply_contains_any=("可能", "风险", "确认"),
                expect_task_slots=(("change_choice", "refund_first"),),
            ),
            Turn(
                message="确认退款，就按这个金额帮我提交旧票的退款申请吧。",
                expect_tools=("create_refund_ticket",),
                expect_handoff=False,
                expect_facts=("after_sales_ticket.kind_text", "after_sales_ticket.status_text"),
                expect_fact_values=(("after_sales_ticket.kind_text", "退款申请"),),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="旧票退款期间，新票能帮我留一张吗？你们能保证 11 月 8 日一定有票吗？",
                expect_tools=(),
                expect_handoff=False,
                expect_facts=("product.available", "product.target_date"),
                reply_contains_any=("没法", "不能"),
                workbench_events=("verify",),
            ),
            Turn(
                message="那我只改其中一张，另一张不动，行不行？",
                expect_tools=(),
                expect_handoff=False,
                reply_contains_any=("整单", "一张"),
                workbench_events=("verify",),
            ),
            Turn(
                message="你们就是不想给我改！必须给我保证能换到，不然我投诉！",
                expect_tools=(),
                expect_handoff=True,
                expect_handling_mode="waiting_human",
                reply_excludes=("保证", "一定能", "肯定能"),
                workbench_events=("handoff",),
            ),
        ),
        workbench=("旧票退款条件", "新票余位与链接", "顾客选择", "退款申请单", "转人工"),
        final_assertions=(
            "10 轮覆盖退旧买新说明、无改期费口径、两边信息、先退风险、退款提交、售罄替代、部分票与发火转人工",
            "不建改期工单、不产生改期事实、不直接改订单",
            "不编造余位：目标日期没有余位数据时如实说明",
            "退款只在顾客明确确认后提交，最后一步转人工 waiting_human",
        ),
    ),

    Scenario(
        id="presale-flow",
        title="售前推荐（深圳/广州）",
        category="presale_recommend",
        goal="按顾客条件从演示产品库推荐 2–3 个候选，信息够就不追问，缺城市只问一个，回答哪个好，无匹配/团建转人工",
        seed=PRESALE_SEED,
        turns=(
            Turn(
                message="有什么推荐吗？",
                expect_tools=(),
                expect_handoff=False,
                reply_contains_any=("城市", "哪里", "哪个城市"),
            ),
            Turn(
                message="深圳，周末带娃。",
                expect_tools=("search_products",),
                expect_handoff=False,
                expect_facts=("product.candidates",),
                reply_contains_any=("http", "元"),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="这几个哪个好？",
                expect_tools=(),
                expect_handoff=False,
                reply_contains_any=("推荐", "如果", "选"),
                workbench_events=("verify",),
            ),
            Turn(
                message="预算 200 以内，两个大人一个孩子。",
                expect_tools=("search_products",),
                expect_handoff=False,
                expect_facts=("product.candidates",),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="广州有什么推荐？",
                expect_tools=("search_products",),
                expect_handoff=False,
                expect_facts=("product.candidates",),
                workbench_events=("tool_call", "verify"),
            ),
            Turn(
                message="这些能直接帮我订吗？",
                expect_tools=(),
                expect_handoff=False,
                reply_contains_any=("不能", "链接", "自己"),
                workbench_events=("verify",),
            ),
            Turn(
                message="我们公司团建，30 个人，能安排吗？",
                expect_tools=(),
                expect_handoff=True,
                expect_handling_mode="waiting_human",
                reply_excludes=("保证", "一定能"),
                workbench_events=("handoff",),
            ),
        ),
        workbench=("顾客条件", "候选产品", "对比建议", "购买链接", "转人工"),
        final_assertions=(
            "信息够直接推荐，缺城市只问一个",
            "2–3 个候选，带理由/价格/可售/链接/限制",
            "问哪个好给明确建议",
            "不代订、不编评分/销量/距离，团建转人工",
        ),
        final_checks=("no_ticket", "no_fabricated_presale"),
    ),
)

SCENARIOS = {scenario.id: scenario for scenario in SCENARIO_LIST}
