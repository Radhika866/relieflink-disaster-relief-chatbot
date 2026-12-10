from __future__ import annotations

import sqlite3
from typing import Any, Callable, Dict

from src.db import repository as repo
from src.models import ActionResult, Status
from src.services import allocation, inventory, requests

_ACTIONS: Dict[str, Callable[..., ActionResult]] = {
    "check_stock": inventory.check_stock,
    "receive_stock": inventory.receive_stock,
    "create_request": requests.create_request,
    "get_request": requests.get_request,
    "find_active_request": requests.find_active_request,
    "list_requests": requests.list_requests,
    "waitlist_request": requests.waitlist_request,
    "cancel_request": requests.cancel_request,
    "allocate_request": allocation.allocate_request,
    "allocate_pending": allocation.allocate_pending,
}


class ActionExecutor:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def execute(self, action: str, **params: Any) -> ActionResult:
        handler = _ACTIONS.get(action)
        if handler is None:
            return ActionResult(Status.FAILED, action, "unknown_action", {"action": action})
        try:
            conn = repo.connect(self.db_path)
        except sqlite3.Error as exc:
            return ActionResult(
                Status.FAILED, action, "backend_error",
                {"action": action, "error": "{}: {}".format(type(exc).__name__, exc)},
            )
        try:
            return handler(conn, **params)
        except sqlite3.Error as exc:  # anything a service did not catch itself
            return ActionResult(
                Status.FAILED, action, "backend_error",
                {"action": action, "error": "{}: {}".format(type(exc).__name__, exc)},
            )
        finally:
            conn.close()
