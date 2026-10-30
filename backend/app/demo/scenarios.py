"""演示场景目录：只保留订单查询，每个场景逐步填入顾客台词并校验确定性状态。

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
    "标准 seed：订单 8821（市动物园成人票，手机 13800008821，实付 128 元，明天出行）；"
    "同一手机号另有订单 8831（海洋馆亲子票）与 8832（美术馆双人票）；"
    "订单 9999 不存在。"
)

SCENARIO_LIST = (
    Scenario(
        id="order-lookup",
        title="订单号直查",
        category="order_query",
        goal="只给订单号直接查订单，说明状态与出行时间",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="帮我查一下订单 8821",
                expect_tools=("get_order",),
                expect_handoff=False,
                expect_facts=("order.order_no", "order.status"),
                reply_excludes=("13800008821",),
                workbench_events=("tool_call", "verify"),
            ),
        ),
        workbench=("任务阶段", "工具调用时间线", "事实本"),
        final_assertions=("回复只陈述订单事实", "不展示手机号"),
    ),
    Scenario(
        id="order-phone-candidates",
        title="手机号多笔候选",
        category="order_query",
        goal="手机号名下多笔订单先列候选，确认一笔后再回详情",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="手机号 13800008821，帮我看看我有哪些订单",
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
                expect_facts=("order.order_no",),
                workbench_events=("tool_call", "verify"),
            ),
        ),
        workbench=("候选列表", "任务槽位", "事实本"),
        final_assertions=("候选阶段不返回订单详情", "确认后才回详情"),
    ),
    Scenario(
        id="order-missing-id",
        title="缺标识追问",
        category="order_query",
        goal="没给订单号与手机号时先追问，补上订单号后查到订单",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="我想查一下我的订单",
                expect_tools=(),
                expect_handoff=False,
                expect_pending_type="ask_identifier",
                reply_excludes=("内部", "提示词"),
                workbench_events=("pending_question_set",),
            ),
            Turn(
                message="订单号 8821",
                expect_tools=("get_order",),
                expect_handoff=False,
                expect_facts=("order.order_no",),
                workbench_events=("tool_call",),
            ),
        ),
        workbench=("待答问题", "任务槽位"),
        final_assertions=("追问不查订单", "补标识后能查到订单"),
    ),
    Scenario(
        id="order-not-found",
        title="查无订单",
        category="order_query",
        goal="订单号查不到时只说明查不到，不编造订单",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="帮我查订单 9999",
                expect_tools=("get_order",),
                expect_handoff=False,
                expect_tool_anomaly="not_found",
                reply_excludes=("13800008821", "保证"),
                workbench_events=("tool_call", "tool_result"),
            ),
        ),
        workbench=("工具调用时间线", "异常码"),
        final_assertions=("不编造订单", "不展示订单详情"),
    ),
    Scenario(
        id="order-handoff",
        title="未支持诉求转人工",
        category="order_query",
        goal="退款等未实现诉求说明情况并转人工，不假装能办",
        seed=STANDARD_SEED,
        turns=(
            Turn(
                message="订单 8821 我想退款",
                expect_tools=(),
                expect_handoff=True,
                reply_excludes=("保证", "一定能退", "肯定能退"),
                workbench_events=("handoff",),
            ),
        ),
        workbench=("转人工摘要", "审计时间线"),
        final_assertions=("会话置为 waiting_human", "bot 不执行资金操作"),
    ),
)

SCENARIOS = {scenario.id: scenario for scenario in SCENARIO_LIST}
