"""Inventory services: read stock and record incoming stock."""
from __future__ import annotations

import sqlite3
from typing import Optional

from src.db import repository as repo
from src.models import ActionResult, Status
from src.services.common import backend_error, failed, valid_quantity


def check_stock(conn: sqlite3.Connection, item_id: Optional[int] = None) -> ActionResult:
    """Report stock for one item, or for every item when ``item_id`` is None."""
    action = "check_stock"
    try:
        if item_id is None:
            rows = repo.list_stock(conn)
        else:
            row = repo.get_stock(conn, item_id)
            if row is None:
                return failed(action, "unknown_item", {"item_id": item_id})
            rows = [row]
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    return ActionResult(
        Status.SUCCESS, action, "stock_report", {"rows": rows, "single": item_id is not None}
    )


def receive_stock(conn: sqlite3.Connection, item_id: int, quantity: int) -> ActionResult:
    """Add newly arrived stock to the warehouse."""
    action = "receive_stock"
    if not valid_quantity(quantity):
        return failed(action, "invalid_quantity", {"quantity": quantity})
    try:
        with repo.transaction(conn):
            before = repo.get_stock(conn, item_id)
            if before is None:
                return failed(action, "unknown_item", {"item_id": item_id})
            conn.execute(
                """
                INSERT INTO inventory (item_id, on_hand, reserved) VALUES (?, ?, 0)
                ON CONFLICT(item_id) DO UPDATE SET on_hand = on_hand + excluded.on_hand
                """,
                (item_id, quantity),
            )
            after = repo.get_stock(conn, item_id)
            waiting = len(repo.list_requests(conn, repo.ALLOCATABLE_STATUSES, item_id))
            repo.write_audit(
                conn,
                action,
                Status.SUCCESS.value,
                {"item": after["item"], "quantity": quantity, "on_hand": after["on_hand"]},
            )
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    return ActionResult(
        Status.SUCCESS,
        action,
        "stock_received",
        {"stock": after, "quantity": quantity, "waiting_requests": waiting},
    )
