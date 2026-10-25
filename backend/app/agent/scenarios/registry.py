"""场景卡注册表：按任务场景取卡，新增任务组只加卡与适配器。"""

from __future__ import annotations

from . import complaint, itinerary, presale, query, refund, reschedule
from .base import ScenarioCard

CARDS: dict[str, ScenarioCard] = {
    card.id: card
    for card in (
        refund.CARD,
        query.CARD,
        query.REFUND_STATUS_CARD,
        reschedule.CARD,
        presale.CARD,
        itinerary.CARD,
        complaint.CARD,
    )
}


def card_for(scenario: str | None) -> ScenarioCard | None:
    if not scenario:
        return None
    return CARDS.get(str(scenario).upper())


def scenarios() -> list[ScenarioCard]:
    return list(CARDS.values())
