from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from ...state import ChatState
from ...tools import mark_reused_ticket


@dataclass
class ResolveContext:
    db: Session
    state: ChatState
    session_state: dict
    slots: dict
    message: str

    def set_session(self, mode: str, **extra) -> dict:
        data = {"mode": mode, "slots": self.slots}
        data.update(extra)
        self.state["session_state"] = data
        return data

    def attach_ticket(self, ticket) -> None:
        self.state["ticket_id"] = ticket.id
        self.state["ticket_status"] = ticket.status
        if not mark_reused_ticket(self.state, ticket):
            self.state["handoff"] = True
