"""
SQLite access: connections, transactions and queries.
Author: Karicharla GNV Swamy Naidu
ID: 2025ab05038

"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence

from src.models import Catalog, CatalogItem, CatalogLocation, format_request_code

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

ACTIVE_STATUSES = ("OPEN", "PARTIAL", "WAITLISTED", "ALLOCATED")
ALLOCATABLE_STATUSES = ("OPEN", "PARTIAL", "WAITLISTED")


def now_iso() -> str:
    """Current UTC time."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: str) -> sqlite3.Connection:
    """
    Open a connection in autocommit mode.
    """
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run a block as one atomic unit.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


# --------------------------------------------------------------------------
# Catalogue
# --------------------------------------------------------------------------
def _split_aliases(text: str) -> tuple:
    return tuple(part.strip().lower() for part in text.split(",") if part.strip())


def load_catalog(conn: sqlite3.Connection) -> Catalog:
    items = [
        CatalogItem(row["item_id"], row["name"], row["unit"], _split_aliases(row["aliases"]))
        for row in conn.execute("SELECT * FROM items ORDER BY item_id")
    ]
    locations = [
        CatalogLocation(
            row["location_id"], row["name"], row["priority"], _split_aliases(row["aliases"])
        )
        for row in conn.execute("SELECT * FROM locations ORDER BY location_id")
    ]
    return Catalog(items=items, locations=locations)


# --------------------------------------------------------------------------
# Inventory
# --------------------------------------------------------------------------
_STOCK_SQL = """
    SELECT i.item_id, i.name AS item, i.unit,
           COALESCE(v.on_hand, 0)  AS on_hand,
           COALESCE(v.reserved, 0) AS reserved,
           COALESCE(v.on_hand, 0) - COALESCE(v.reserved, 0) AS available
    FROM items i
    LEFT JOIN inventory v ON v.item_id = i.item_id
"""


def list_stock(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    return [dict(row) for row in conn.execute(_STOCK_SQL + " ORDER BY i.item_id")]


def get_stock(conn: sqlite3.Connection, item_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute(_STOCK_SQL + " WHERE i.item_id = ?", (item_id,)).fetchone()
    return dict(row) if row else None

# Requests
_REQUEST_SQL = """
    SELECT r.request_id, r.location_id, l.name AS location, l.priority,
           r.item_id, i.name AS item, i.unit, r.quantity, r.status,
           r.created_at, r.updated_at,
           COALESCE((
               SELECT SUM(a.quantity) FROM allocations a
               WHERE a.request_id = r.request_id AND a.execution_status = 'SIMULATED'
           ), 0) AS allocated
    FROM requests r
    JOIN locations l ON l.location_id = r.location_id
    JOIN items i ON i.item_id = r.item_id
"""


def _request_dict(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    data["code"] = format_request_code(data["request_id"])
    data["remaining"] = data["quantity"] - data["allocated"]
    return data


def get_request(conn: sqlite3.Connection, request_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute(_REQUEST_SQL + " WHERE r.request_id = ?", (request_id,)).fetchone()
    return _request_dict(row) if row else None


def find_active_request(
    conn: sqlite3.Connection, location_id: int, item_id: int
) -> Optional[Dict[str, Any]]:
    marks = ",".join("?" for _ in ACTIVE_STATUSES)
    row = conn.execute(
        _REQUEST_SQL
        + " WHERE r.location_id = ? AND r.item_id = ? AND r.status IN ({})".format(marks),
        (location_id, item_id) + ACTIVE_STATUSES,
    ).fetchone()
    return _request_dict(row) if row else None


def list_requests(
    conn: sqlite3.Connection,
    statuses: Sequence[str] = ACTIVE_STATUSES,
    item_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Requests in allocation order: most urgent location first, then oldest."""
    marks = ",".join("?" for _ in statuses)
    sql = _REQUEST_SQL + " WHERE r.status IN ({})".format(marks)
    params: List[Any] = list(statuses)
    if item_id is not None:
        sql += " AND r.item_id = ?"
        params.append(item_id)
    sql += " ORDER BY l.priority ASC, r.created_at ASC, r.request_id ASC"
    return [_request_dict(row) for row in conn.execute(sql, params)]


# Audit log
def write_audit(
    conn: sqlite3.Connection,
    action: str,
    status: str,
    detail: Optional[Dict[str, Any]] = None,
    actor: str = "coordinator",
) -> None:
    conn.execute(
        "INSERT INTO audit_log (timestamp, actor, action, status, detail) VALUES (?, ?, ?, ?, ?)",
        (now_iso(), actor, action, status, json.dumps(detail or {}, sort_keys=True)),
    )


def list_audit(conn: sqlite3.Connection, limit: int = 50) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM audit_log ORDER BY log_id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(row) for row in rows]
