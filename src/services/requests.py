"""Supply-request services: create, look up, list, wait-list and cancel."""
from __future__ import annotations

import sqlite3
from typing import Optional

from src.db import repository as repo
from src.models import ActionResult, Status
from src.services.common import audit_failure, backend_error, failed, valid_quantity


def create_request(
    conn: sqlite3.Connection, location_id: int, item_id: int, quantity: int
) -> ActionResult:
    """Create an OPEN request unless a live one already covers it.

    The duplicate rule is checked twice: here, to give a helpful message that
    names the existing request, and by the unique index ``ux_one_active_request``
    in case two sessions race each other.
    """
    action = "create_request"
    if not valid_quantity(quantity):
        return failed(action, "invalid_quantity", {"quantity": quantity})
    duplicate = None
    try:
        with repo.transaction(conn):
            if repo.get_stock(conn, item_id) is None:
                return failed(action, "unknown_item", {"item_id": item_id})
            if conn.execute(
                "SELECT 1 FROM locations WHERE location_id = ?", (location_id,)
            ).fetchone() is None:
                return failed(action, "unknown_location", {"location_id": location_id})

            duplicate = repo.find_active_request(conn, location_id, item_id)
            if duplicate is None:
                stamp = repo.now_iso()
                cur = conn.execute(
                    """
                    INSERT INTO requests (location_id, item_id, quantity, status, created_at, updated_at)
                    VALUES (?, ?, ?, 'OPEN', ?, ?)
                    """,
                    (location_id, item_id, quantity, stamp, stamp),
                )
                request = repo.get_request(conn, cur.lastrowid)
                repo.write_audit(
                    conn,
                    action,
                    Status.SUCCESS.value,
                    {"request": request["code"], "location": request["location"],
                     "item": request["item"], "quantity": quantity},
                )
    except sqlite3.IntegrityError:
        # The unique index refused the insert: another session created the
        # same request between our check and our insert.
        duplicate = repo.find_active_request(conn, location_id, item_id)
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)

    if duplicate is not None:
        audit_failure(
            conn, action, {"reason": "duplicate", "existing": duplicate["code"], "quantity": quantity}
        )
        return failed(
            action, "duplicate_request", {"existing": duplicate, "requested_quantity": quantity}
        )
    return ActionResult(Status.SUCCESS, action, "request_created", {"request": request})


def get_request(conn: sqlite3.Connection, request_id: int) -> ActionResult:
    action = "get_request"
    try:
        request = repo.get_request(conn, request_id)
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    if request is None:
        return failed(action, "request_not_found", {"request_id": request_id})
    return ActionResult(Status.SUCCESS, action, "request_detail", {"request": request})


def find_active_request(conn: sqlite3.Connection, location_id: int, item_id: int) -> ActionResult:
    """Look up the live request for a location and item (``request`` may be None)."""
    action = "find_active_request"
    try:
        request = repo.find_active_request(conn, location_id, item_id)
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    return ActionResult(Status.SUCCESS, action, "request_lookup", {"request": request})


def list_requests(conn: sqlite3.Connection, item_id: Optional[int] = None) -> ActionResult:
    action = "list_requests"
    try:
        requests = repo.list_requests(conn, repo.ACTIVE_STATUSES, item_id)
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    return ActionResult(Status.SUCCESS, action, "request_list", {"requests": requests})


def waitlist_request(conn: sqlite3.Connection, request_id: int) -> ActionResult:
    """Park a request that cannot be fully served yet. Reserves nothing."""
    action = "waitlist_request"
    try:
        with repo.transaction(conn):
            request = repo.get_request(conn, request_id)
            if request is None:
                return failed(action, "request_not_found", {"request_id": request_id})
            if request["status"] not in repo.ALLOCATABLE_STATUSES:
                return failed(action, "request_not_allocatable", {"request": request})
            conn.execute(
                "UPDATE requests SET status = 'WAITLISTED', updated_at = ? WHERE request_id = ?",
                (repo.now_iso(), request_id),
            )
            request = repo.get_request(conn, request_id)
            repo.write_audit(conn, action, Status.SUCCESS.value, {"request": request["code"]})
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    return ActionResult(Status.SUCCESS, action, "request_waitlisted", {"request": request})


def cancel_request(conn: sqlite3.Connection, request_id: int) -> ActionResult:
    """Cancel a request and give back any stock that was reserved for it."""
    action = "cancel_request"
    try:
        with repo.transaction(conn):
            request = repo.get_request(conn, request_id)
            if request is None:
                return failed(action, "request_not_found", {"request_id": request_id})
            if request["status"] == "CANCELLED":
                return failed(action, "request_already_cancelled", {"request": request})
            released = request["allocated"]
            if released:
                conn.execute(
                    "UPDATE inventory SET reserved = reserved - ? WHERE item_id = ?",
                    (released, request["item_id"]),
                )
                conn.execute(
                    """
                    UPDATE allocations SET execution_status = 'REVERSED'
                    WHERE request_id = ? AND execution_status = 'SIMULATED'
                    """,
                    (request_id,),
                )
            conn.execute(
                "UPDATE requests SET status = 'CANCELLED', updated_at = ? WHERE request_id = ?",
                (repo.now_iso(), request_id),
            )
            request = repo.get_request(conn, request_id)
            repo.write_audit(
                conn, action, Status.SUCCESS.value, {"request": request["code"], "released": released}
            )
    except sqlite3.Error as exc:
        return backend_error(conn, action, exc)
    return ActionResult(
        Status.SUCCESS, action, "request_cancelled", {"request": request, "released": released}
    )
