"""Dialogue policy tables: what each task needs and in which order to ask."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

REQUIRED_SLOTS: Dict[str, List[str]] = {
    "receive_stock": ["item_id", "quantity"],
    "create_request": ["location_id", "item_id", "quantity"],
}

RELEVANT: Dict[str, List[str]] = {
    "check_stock": ["item"],
    "receive_stock": ["item", "quantity"],
    "create_request": ["item", "location", "quantity"],
    "allocate": ["item", "location", "quantity"],
    "list_requests": ["item"],
    "cancel_request": [],
}

MAX_REPROMPTS = 3

def first_missing(intent: str, slots: Dict[str, Any]) -> Optional[str]:
    """The next slot to ask for, or None when the task is ready to run."""
    for name in REQUIRED_SLOTS.get(intent, []):
        if slots.get(name) is None:
            return name
    return None
