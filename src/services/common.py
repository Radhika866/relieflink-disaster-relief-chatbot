"""Helpers shared by the service functions."""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, Optional

from src.db import repository as repo
from src.models import ActionResult, Status

MAX_QUANTITY = 100_000


def valid_quantity(value: Any) -> bool:
    """A quantity is a whole number from 1 to MAX_QUANTITY (bool is rejected)."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_QUANTITY


def failed(action: str, message_key: str, data: Optional[Dict[str, Any]] = None) -> ActionResult:
    return ActionResult(Status.FAILED, action, message_key, data or {})


def audit_failure(conn: sqlite3.Connection, action: str, detail: Dict[str, Any]) -> None:
    """Record a failed action. Runs after the rollback, in its own statement.

    If even this write fails (for example the database is unreachable) the
    error is swallowed: the user still gets the FAILED reply, and the turn
    log on disk still records it.
    """
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        repo.write_audit(conn, action, Status.FAILED.value, detail)
    except sqlite3.Error:
        pass


def backend_error(conn: sqlite3.Connection, action: str, exc: Exception) -> ActionResult:
    """Turn a database exception into an honest FAILED result."""
    detail = {"error": "{}: {}".format(type(exc).__name__, exc)}
    audit_failure(conn, action, detail)
    return failed(action, "backend_error", {"action": action, **detail})
