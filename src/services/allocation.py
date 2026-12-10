"""
The allocation engine.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from src.db import repository as repo
from src.models import ActionResult, Status
from src.services.common import backend_error, failed


def _reserve_stock(conn: sqlite3.Connection, item_id: int, quantity: int) -> None:
    conn.execute(
        "UPDATE inventory SET reserved = reserved + ? WHERE item_id = ?", (quantity, item_id)
    )


def _record_allocation(conn: sqlite3.Connection, request_id: int, quantity: int) -> None:
    conn.execute(
        """
        INSERT INTO allocations (request_id, quantity, execution_status, created_at)
        VALUES (?, ?, 'SIMULATED', ?)
        """,
        (request_id, quantity, repo.now_iso()),
    )


def _set_status(conn: sqlite3.Connection, request_id: int, status: str) -> None:
    conn.execute(
        "UPDATE requests SET status = ?, updated_at = ? WHERE request_id = ?",
        (status, repo.now_iso(), request_id),
    )


def allocate_request(
    conn: sqlite3.Connection, request_id: int, allow_partial: bool = False
) -> ActionResult:
    """Reserve stock for one request inside a single transaction.

    Stock is read and reserved inside the same ``BEGIN IMMEDIATE`` block, so
    the figure used for the decision cannot change before the write. If any
    step raises, everything is rolled back and the result is FAILED.
    """
    action = "allocate_request"
    try:
        with repo.transaction(conn):
            request = repo.get_request(conn, request_id)
            if request is None:
                return failed(action, "request_not_found", {"request_id": request_id})
            if request["status"] == "ALLOCATED":
                return failed(action, "already_allocated", {"request": request})
            if request["status"] not in repo.ALLOCATABLE_STATUSES:
                return failed(action, "request_not_allocatable", {"request": request})

            stock = repo.get_stock(conn, request["item_id"])
            available = stock["available"]
            remaining = request["remaining"]

            if available >= remaining:
                _reserve_stock(conn, request["item_id"], remaining)
                _record_allocation(conn, request_id, remaining)
                _set_status(conn, request_id, "ALLOCATED")
                repo.write_audit(
                    conn, action, Status.SIMULATED.value,
                    {"request": request["code"], "quantity": remaining, "kind": "full"},
                )
                return ActionResult(
                    Status.SIMULATED, action, "allocated",
                    {
                        "request": repo.get_request(conn, request_id),
                        "allocated": remaining,
                        "available_after": available - remaining,
                    },
                )

            if allow_partial and available > 0:
                _reserve_stock(conn, request["item_id"], available)
                _record_allocation(conn, request_id, available)
                _set_status(conn, request_id, "PARTIAL")
                repo.write_audit(
                    conn, action, Status.SIMULATED.value,
                    {"request": request["code"], "quantity": available, "kind": "partial",
                     "still_needed": remaining - available},
                )
                return ActionResult(
                    Status.SIMULATED, action, "allocated_partial",
                    {
                        "request": repo.get_request(conn, request_id),
                        "allocated": available,
                        "still_needed": remaining - available,
                    },
                )

            if allow_partial:  # the user chose "partial" but nothing is left
                return failed(action, "no_stock", {"request": request})

            # Shortage: change nothing except the audit trail, and ask.
            repo.write_audit(
                conn, "shortage_flagged", Status.PENDING_APPROVAL.value,
                {"request": request["code"], "available": available, "needed": remaining},
            )
            return ActionResult(
                Status.PENDING_APPROVAL, action, "shortage",
                {"request": request, "available": available, "remaining": remaining,
                 "can_partial": available > 0},
            )
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)


def allocate_pending(conn: sqlite3.Connection, item_id: Optional[int] = None) -> ActionResult:
    """Work through waiting requests: most urgent location first, then oldest.

    Priority protection: when a request cannot be fully served, later (less
    urgent) requests for the *same item* are held rather than served, so a
    low-priority location never takes the stock a high-priority one is short
    of. The coordinator then decides what to do with the short request.
    """
    action = "allocate_pending"
    try:
        queue = repo.list_requests(conn, repo.ALLOCATABLE_STATUSES, item_id)
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)

    item_name = None
    if item_id is not None:
        try:
            stock = repo.get_stock(conn, item_id)
        except sqlite3.Error as exc:
            return backend_error(conn, action, exc)
        if stock is None:
            return failed(action, "unknown_item", {"item_id": item_id})
        item_name = stock["item"]

    if not queue:
        return ActionResult(Status.SUCCESS, action, "no_pending_requests", {"item": item_name})

    lines: List[Dict[str, Any]] = []
    short_items = set()
    for request in queue:
        if request["item_id"] in short_items:
            lines.append({"outcome": "held", "request": request})
            continue
        result = allocate_request(conn, request["request_id"])
        if result.status is Status.SIMULATED:
            lines.append({"outcome": "allocated", "request": result.data["request"],
                          "allocated": result.data["allocated"]})
        elif result.status is Status.PENDING_APPROVAL:
            short_items.add(request["item_id"])
            lines.append({"outcome": "shortage", "request": request,
                          "available": result.data["available"],
                          "remaining": result.data["remaining"]})
        else:
            lines.append({"outcome": "failed", "request": request,
                          "reason": result.message_key, "detail": result.data})

    counts = {name: sum(1 for line in lines if line["outcome"] == name)
              for name in ("allocated", "shortage", "held", "failed")}
    if counts["allocated"]:
        status = Status.SIMULATED
    elif counts["shortage"] or counts["held"]:
        status = Status.PENDING_APPROVAL
    else:
        status = Status.FAILED
    return ActionResult(
        status, action, "batch_allocation", {"lines": lines, "counts": counts, "item": item_name}
    )
