from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from ...models import ConversationTask
    from ..state import ChatState

LookupHandler = Callable[["ScenarioTurn"], None]
VerifyHandler = Callable[["ScenarioTurn"], None]
ResolveHandler = Callable[["ScenarioTurn"], None]


@dataclass
class ScenarioTurn:
    """一次场景卡调用的输入：库会话、本轮状态、任务账本行与任务级槽位。"""

    db: Session
    state: "ChatState"
    task: "ConversationTask | None"
    session_state: dict
    slots: dict
    message: str

    @property
    def task_slots(self) -> dict:
        if self.task is not None:
            return dict(self.task.slots or {})
        return dict(self.slots or {})


@dataclass(frozen=True)
class ScenarioCard:
    id: str
    name: str
    triggers: tuple[str, ...] = ()
    required_slots: tuple[str, ...] = ()
    optional_slots: tuple[str, ...] = ()
    lookup: LookupHandler | None = None
    verify: VerifyHandler | None = None
    resolve: ResolveHandler | None = None
    handoff_rules: tuple[str, ...] = ()
    status: str = "implemented"


def set_session(turn: ScenarioTurn, mode: str, **extra) -> dict:
    data = {"mode": mode, "slots": turn.slots}
    data.update(extra)
    turn.state["session_state"] = data
    return data


def attach_ticket(turn: ScenarioTurn, ticket) -> None:
    from ..tools import mark_reused_ticket

    turn.state["ticket_id"] = ticket.id
    turn.state["ticket_status"] = ticket.status
    if not mark_reused_ticket(turn.state, ticket):
        turn.state["handoff"] = True
