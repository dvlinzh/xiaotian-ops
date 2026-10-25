"""上下文包：把会话、任务、槽位、待答问题、事实、场景卡与安检结果组装给模型。"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..models import ConversationTask, Order, RefundRule, Ticket
from ..services import summaries
from ..services import tasks as task_service
from .scenarios.registry import card_for
from .text import IDENTITY_HINTS, history_message, mask_phone

MAX_ROUNDS = 40
RECENT_MESSAGES = 20
# 约 8k tokens 的保守字符预算（中文约 2 字符/token）；超限时从最早消息开始省略。
TOKEN_CHAR_BUDGET = 16_000
MIN_RECENT_MESSAGES = 4


def _mask_value(value):
    if isinstance(value, str):
        return mask_phone(value)
    if isinstance(value, dict):
        return {key: _mask_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_mask_value(item) for item in value]
    return value


@dataclass
class ContextPacket:
    conversation: dict
    tasks: dict
    facts: dict
    policy: dict
    safety: dict
    human: dict
    used_facts: list[dict] = field(default_factory=list)
    message_ids: list[int] = field(default_factory=list)
    summary_range: tuple[int, int] | None = None

    def context_prompt(self) -> str:
        """给模型看的紧凑上下文；长度可控，关键状态不截断。"""
        lines: list[str] = []
        current = self.tasks.get("current_task")
        if current:
            lines.append(
                f"当前任务：{current['scenario']}（{current['status']}/{current['stage']}）"
            )
        open_tasks = self.tasks.get("open_tasks") or []
        if open_tasks:
            lines.append(
                "未结任务："
                + "；".join(
                    f"{item['scenario']}({item['status']})" for item in open_tasks
                )
            )
        slots = self.tasks.get("slots") or {}
        if slots:
            lines.append("已知槽位：" + "；".join(f"{key}={value}" for key, value in slots.items()))
        pending = self.tasks.get("pending_question") or {}
        if pending.get("question"):
            lines.append(
                f"正在等顾客回答：{pending['question']}"
                f"（槽位：{'、'.join(pending.get('slots') or [])}）"
            )
        facts = {key: value for key, value in self.facts.items() if value not in (None, "", [], {})}
        if facts:
            lines.append("本轮事实（只能引用，不得改写或新增）：" + "；".join(f"{k}={v}" for k, v in facts.items()))
        card = self.policy.get("scenario_card")
        if card:
            lines.append(
                f"场景卡：{card['name']}（{card['id']}，{card['status']}）；"
                f"必填槽位：{'、'.join(card.get('required_slots') or []) or '无'}"
            )
        safety = self.safety or {}
        if safety.get("identity_question"):
            lines.append("顾客在问身份：如实说明不是真人，是这边的智能客服。")
        if safety.get("blocked"):
            lines.append("本轮已被安全策略拦截：只使用固定安全文案。")
        lines.append(
            "回复要求：像真人客服简短口语；不承诺退款；不使用内部称谓；"
            "不重复询问已知槽位；一次最多问两个问题。"
        )
        return "\n".join(lines)

    def to_model_messages(self, system_prompt: str) -> list[dict]:
        messages: list[dict] = [{"role": "system", "content": system_prompt}]
        summary = self.conversation.get("summary")
        if summary:
            messages.append({"role": "system", "content": f"较早会话摘要：\n{summary}"})
        for item in self.human.get("older_messages") or []:
            messages.append({"role": "assistant", "content": item["model_content"]})
        for item in self.conversation.get("recent_messages") or []:
            messages.append(
                {"role": item["model_role"], "content": item["model_content"]}
            )
        messages.append(
            {"role": "user", "content": mask_phone(self.conversation["current_message"])}
        )
        return messages

    def to_meta(self) -> dict:
        return {
            "used_facts": list(self.used_facts),
            "context_message_ids": list(self.message_ids),
            "summary_range": list(self.summary_range) if self.summary_range else None,
        }


def _transcript_entry(item: dict, index: int) -> dict:
    mapped = history_message(item)
    entry = {
        "id": item.get("id", index),
        "role": item.get("role") or "user",
        "model_role": mapped["role"],
        "model_content": mask_phone(mapped["content"]),
    }
    return entry


def _local_summary(older: list[dict], open_tasks: list) -> str:
    if not older:
        return ""
    lines = [f"较早对话 {len(older)} 条"]
    if open_tasks:
        lines.append(
            "任务："
            + "；".join(
                f"{task.scenario} {task.status}/{task.stage}" for task in open_tasks
            )
        )
    recent = older[-6:]
    parts = []
    for item in recent:
        role = "顾客" if item.get("role") == "user" else "客服"
        content = mask_phone((item.get("content") or "").replace("\n", " "))
        parts.append(f"{role}：{corpus_truncate(content, 60)}")
    lines.append(" / ".join(parts))
    return "\n".join(lines)


def corpus_truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _trim_note(items: list[dict]) -> str:
    if not items:
        return ""
    parts = [f"另有 {len(items)} 条较早消息因长度省略"]
    for item in items[-4:]:
        role = "顾客" if item.get("role") == "user" else "客服"
        parts.append(f"{role}：{corpus_truncate(item['model_content'], 60)}")
    return "\n".join(parts)


def _task_entries(db: Session, session_id: str, state: dict) -> tuple[dict, list]:
    open_tasks = task_service.list_open_tasks(db, session_id) if session_id else []
    current_id = state.get("task_id")
    current = next((task for task in open_tasks if task.id == current_id), None)
    if current is None and current_id:
        current = db.get(ConversationTask, current_id)

    def describe(task) -> dict:
        return {
            "id": task.id,
            "scenario": task.scenario,
            "status": task.status,
            "stage": task.stage,
            "slots": _mask_value(task.slots or {}),
            "pending_question": _mask_value(task.pending_question or {}),
        }

    pending = {}
    if current is not None:
        pending = _mask_value(current.pending_question or {})
    elif state.get("pending_question"):
        pending = _mask_value(state["pending_question"])
    slots = _mask_value((state.get("session_state") or {}).get("slots") or {})
    return (
        {
            "current_task": describe(current) if current is not None else None,
            "open_tasks": [describe(task) for task in open_tasks],
            "slots": slots,
            "pending_question": pending,
        },
        open_tasks,
    )


def _add_fact(facts: dict, used: list[dict], field_name: str, value, source: str) -> None:
    if value in (None, "", [], {}):
        return
    facts[field_name] = value
    entry = {"field": field_name, "value": value, "source": source}
    if entry not in used:
        used.append(entry)


def _collect_facts(db: Session, state: dict, slots: dict) -> tuple[dict, list[dict]]:
    facts: dict = {}
    used: list[dict] = []
    order_no = slots.get("order_no")
    if order_no:
        _add_fact(facts, used, "order_no", str(order_no), "conversation_task.slots")
    order_nos = [str(item) for item in slots.get("order_nos") or []]
    if order_nos:
        facts.setdefault("order_nos", order_nos)

    order = db.get(Order, state["order_id"]) if state.get("order_id") else None
    if order is not None:
        _add_fact(facts, used, "order_no", order.order_no, "orders.order_no")
        _add_fact(facts, used, "order_status", order.status, "orders.status")
        _add_fact(facts, used, "paid_amount", round(order.paid_amount, 2), "orders.paid_amount")
        if order.product is not None:
            _add_fact(facts, used, "product", order.product.name, "products.name")

    quote = state.get("quote") or {}
    if quote:
        _add_fact(
            facts,
            used,
            "refundable_amount",
            round(float(quote.get("refundable_amount") or 0), 2),
            "rules_engine.quote",
        )
        _add_fact(facts, used, "rule_version", quote.get("rule_version"), "refund_rules.version")
        _add_fact(facts, used, "policy_text", quote.get("policy_text"), "refund_rules.policy_text")
    elif state.get("rule_id"):
        rule = db.get(RefundRule, state["rule_id"])
        if rule is not None:
            _add_fact(facts, used, "rule_version", rule.version, "refund_rules.version")

    ticket = db.get(Ticket, state["ticket_id"]) if state.get("ticket_id") else None
    if ticket is not None:
        _add_fact(facts, used, "ticket_no", ticket.ticket_no, "tickets.ticket_no")
        _add_fact(facts, used, "ticket_status", ticket.status, "tickets.status")

    card_facts = state.get("card_facts") or {}
    products = card_facts.get("products") or []
    if products:
        fact_products = [
            {"name": item.get("name"), "category": item.get("category_label")}
            for item in products
        ]
        _add_fact(facts, used, "products", fact_products, "products.name")
    return facts, used


def build_context_packet(db: Session, state: dict) -> ContextPacket:
    session_id = state.get("session_id") or ""
    history = list(state.get("history") or [])
    rounds = sum(1 for item in history if item.get("role") == "user")
    if rounds > MAX_ROUNDS:
        recent_raw = history[-RECENT_MESSAGES:]
        older_raw = history[:-RECENT_MESSAGES]
    else:
        recent_raw = history
        older_raw = []

    recent = [_transcript_entry(item, index) for index, item in enumerate(recent_raw)]
    trimmed: list[dict] = []
    # 无论轮次是否超过 40，都按约 8k tokens 的字符预算从最早消息开始省略，至少保留 4 条。
    while len(recent) > MIN_RECENT_MESSAGES:
        total = sum(len(item["model_content"]) for item in recent) + len(
            state.get("message") or ""
        )
        if total <= TOKEN_CHAR_BUDGET:
            break
        trimmed.insert(0, recent.pop(0))
    recent_ids = {item["id"] for item in recent}

    summary_text = ""
    summary_range = None
    if older_raw:
        summary_row = summaries.latest_summary(db, session_id, "session")
        if summary_row is not None:
            summary_text = mask_phone(summary_row.content)
            summary_range = (summary_row.message_id_start, summary_row.message_id_end)
        else:
            summary_text = _local_summary(older_raw, [])

    older_agents = [
        _transcript_entry(item, index)
        for index, item in enumerate(history)
        if item.get("role") == "agent"
        and item.get("id", index) not in recent_ids
    ]

    tasks, open_tasks = _task_entries(db, session_id, state)
    if older_raw and not summary_text:
        summary_text = _local_summary(older_raw, open_tasks)
    if trimmed:
        note = _trim_note(trimmed)
        summary_text = f"{summary_text}\n{note}".strip() if summary_text else note
        if summary_range is None:
            trimmed_ids = [item["id"] for item in trimmed if isinstance(item["id"], int)]
            if trimmed_ids:
                summary_range = (trimmed_ids[0], trimmed_ids[-1])
    slots = (state.get("session_state") or {}).get("slots") or {}
    facts, used = _collect_facts(db, state, slots)
    card = card_for(state.get("scenario"))
    policy = {
        "scenario": state.get("scenario") or "",
        "scenario_card": (
            {
                "id": card.id,
                "name": card.name,
                "status": card.status,
                "required_slots": list(card.required_slots),
                "handoff_rules": list(card.handoff_rules),
            }
            if card is not None
            else None
        ),
    }
    message = state.get("message") or ""
    safety = {
        "screening": state.get("screening") or {},
        "semantic": state.get("semantic_screen") or {},
        "blocked": bool(state.get("blocked") or state.get("screening_stop")),
        "identity_question": any(hint in message.lower() for hint in IDENTITY_HINTS),
    }
    message_ids = [item["id"] for item in recent if isinstance(item["id"], int)]
    message_ids.extend(
        item["id"]
        for item in older_agents
        if isinstance(item["id"], int) and item["id"] not in message_ids
    )
    return ContextPacket(
        conversation={
            "summary": summary_text,
            "recent_messages": recent,
            "current_message": message,
            "normalized_query": state.get("normalized_query") or message,
        },
        tasks=tasks,
        facts=facts,
        policy=policy,
        safety=safety,
        human={"older_messages": older_agents},
        used_facts=used,
        message_ids=message_ids,
        summary_range=summary_range,
    )
