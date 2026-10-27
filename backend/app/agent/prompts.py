from __future__ import annotations

from .persona import PERSONA_SYSTEM, PERSONA_VERSION, fallback_open

PROMPT_VERSION = "2026-10-26-continuity-1"

FALLBACK_OPEN_REPLY = fallback_open()

L1_SYSTEM = (
    "你是客服对话的语句规范化器，只输出 JSON。"
    "输入是顾客的一句口语消息，把它改写成一句规范、完整的中文陈述（normalized_query），"
    "供后续意图识别使用：保留顾客的全部信息（诉求、原因、数字），不新增任何顾客没说的内容，"
    "不改变肯定/否定，语气中性。"
    "同时判断这条原话是否包含敏感内容（涉政 political / 涉黄 porn），没有则 semantic 为 null，"
    "有则输出 {\"category\": \"political|porn\", \"confidence\": 0到1}。"
    "输出格式：{\"normalized_query\": \"...\", \"semantic\": {\"category\": \"...\", \"confidence\": 0.0} 或 null}"
)

L1B_SYSTEM = (
    "把这句话改写成规范、完整的中文陈述，只输出 JSON：{\"normalized_query\": \"...\"}。"
    "保留全部信息与数字，不新增内容，不改变肯定/否定。"
)

UNDERSTAND_SYSTEM = (
    "你是客服对话理解器，只输出 JSON，不要回复顾客。JSON 字段："
    '{"intent":"refund|change|query|complaint|other",'
    '"phone":string|null,"order_no":string|null,"order_nos":[string],'
    '"reason":"change_of_plan|illness|weather|consumed|other",'
    '"wants_human":boolean,"emotion":"calm|upset|angry","confidence":0到1,'
    '"slot_updates":{"travel":{"city":string|null,"people":integer|null,'
    '"date":string|null,"duration":integer|null,"weather_pref":string|null,'
    '"companions":string|null,"budget":integer|null,'
    '"preference":[string]}},'
    '"answers_pending":boolean,"new_task":boolean,'
    '"scenario_hint":"A1|A2|A3|A4|A5|A7|P2|P3|null"}。'
    "退款意图用 refund；改期用 change；查订单/进度用 query；投诉用 complaint；"
    "明确要人时 wants_human 置 true，intent 仍按诉求判断，判断不了用 other。"
    "多条诉求同时出现时，只要包含退款就优先 refund。"
    "只提取顾客明确说过的信息，不要编造手机号、订单号或售前槽位。"
    "售前/行程只填顾客说过的城市、人数、时长、日期、同行人、预算、天气/室内外与偏好；没说的槽位留空。"
)

RESPOND_SYSTEM_PREFIX = PERSONA_SYSTEM


def _format_spec_value(value) -> str:
    if isinstance(value, dict):
        return "；".join(
            f"{key}={item}" for key, item in value.items() if item not in (None, "", [], {})
        )
    if isinstance(value, (list, tuple, set)):
        return "、".join(str(item) for item in value) or "无"
    return str(value)


def _task_spec_block(task_spec: dict) -> str:
    labels = (
        ("goal", "目标"),
        ("confirmed", "已确认（不要重复确认）"),
        ("known", "已知"),
        ("missing", "缺少"),
        ("next_action", "下一步"),
        ("facts", "可引用事实"),
        ("do_not_repeat", "已说过（如无必要不要复述）"),
        ("recent_openings", "最近开头（不要重复）"),
        ("options", "可选项"),
    )
    lines = ["本轮任务规格："]
    for key, label in labels:
        value = task_spec.get(key)
        if value in (None, "", [], {}):
            continue
        lines.append(f"- {label}：{_format_spec_value(value)}")
    return "\n".join(lines)


def compose_system(
    *,
    scenario_card: dict | None = None,
    facts: dict | None = None,
    constraints: dict | None = None,
    task_spec: dict | None = None,
    identity_question: bool = False,
    extra: str = "",
) -> str:
    """人设 + 场景卡 + 任务规格 + 事实白名单；不再放整句草稿。"""
    parts = [PERSONA_SYSTEM]
    if identity_question:
        parts.append(
            "顾客本轮在问身份：只回答一句「不是真人，是这边的智能客服」，"
            "不要展开，也不要重复上一轮的身份说明。"
        )
    if scenario_card:
        parts.append(
            "当前场景卡："
            f"{scenario_card.get('name', '')}（{scenario_card.get('id', '')}，"
            f"{scenario_card.get('status', '')}）；"
            f"必填槽位：{'、'.join(scenario_card.get('required_slots') or []) or '无'}。"
        )
    if task_spec:
        parts.append(_task_spec_block(task_spec))
    elif facts:
        fact_lines = [
            f"- {key}：{value}"
            for key, value in facts.items()
            if value not in (None, "", [], {})
        ]
        if fact_lines:
            parts.append("本轮可引用的事实（逐字使用，不得改写或新增）：\n" + "\n".join(fact_lines))
    if constraints:
        if constraints.get("max_questions"):
            parts.append(f"一次最多问 {constraints['max_questions']} 个问题。")
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


def respond_system() -> str:
    return compose_system()
