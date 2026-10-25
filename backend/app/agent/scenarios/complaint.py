"""A7 投诉场景卡：登记现有工单与转人工链路，verify 由主流程跳过。"""

from .base import ScenarioCard

CARD = ScenarioCard(
    id="A7",
    name="投诉",
    triggers=("投诉", "骗人", "曝光", "举报", "太差", "垃圾"),
    required_slots=(),
    optional_slots=("phone", "order_no"),
    lookup=None,
    verify=None,
    resolve=None,
    handoff_rules=("顾客投诉或情绪升级直接转人工",),
)
