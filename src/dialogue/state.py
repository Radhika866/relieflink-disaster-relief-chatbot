"""Dialogue state: everything the assistant remembers within one chat session.

The state is a small "frame": the task in progress (``active_intent``) and
the details collected for it so far (``slots``). It lives in memory for the
session (Streamlit keeps it in ``st.session_state``); durable facts such as
stock and requests live in SQLite, not here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

HISTORY_LIMIT = 20

@dataclass
class DialogueState:

    active_intent: Optional[str] = None

    slots: Dict[str, Any] = field(default_factory=dict)

    awaiting: Optional[str] = None

    pending: Optional[Dict[str, Any]] = None

    last_request_id: Optional[int] = None
    last_item_id: Optional[int] = None
    last_location_id: Optional[int] = None

    reprompts: int = 0
    history: List[Dict[str, str]] = field(default_factory=list)

    def reset_frame(self) -> None:
        """Forget the task in progress but keep the conversational context."""
        self.active_intent = None
        self.slots = {}
        self.awaiting = None
        self.reprompts = 0

    def remember(self, role: str, text: str) -> None:
        self.history.append({"role": role, "text": text})
        if len(self.history) > HISTORY_LIMIT:
            del self.history[: len(self.history) - HISTORY_LIMIT]

    def snapshot(self) -> Dict[str, Any]:
        """A JSON-friendly copy for logs and debugging."""
        return {
            "active_intent": self.active_intent,
            "slots": dict(self.slots),
            "awaiting": self.awaiting,
            "pending": dict(self.pending) if self.pending else None,
            "last_request_id": self.last_request_id,
            "last_item_id": self.last_item_id,
            "last_location_id": self.last_location_id,
            "reprompts": self.reprompts,
        }
