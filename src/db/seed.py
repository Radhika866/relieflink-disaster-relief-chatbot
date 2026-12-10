"""Synthetic demo data.

Author: Karicharla GNV Swamy Naidu
ID: 2025ab05038
"""
from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

from src.db import repository as repo

SEED_VERSION = "2026-12-phase1-v1"

ITEMS = [
    ("water cans", "cans", 500,
     "water can, water cans, water, drinking water, water bottles, water containers, jerry cans"),
    ("food packets", "packets", 400,
     "food packet, food packets, food, meal packets, ration packets, rations, meals, food parcels"),
    ("blankets", "pieces", 150, "blanket, blankets"),
    ("tents", "pieces", 120, "tent, tents"),
    ("medical kits", "kits", 60,
     "medical kit, medical kits, first aid kits, first aid kit, med kits, medicine kits, "
     "medicines, medicine"),
    ("hygiene kits", "kits", 80,
     "hygiene kit, hygiene kits, sanitation kits, sanitary kits, hygiene packs"),
]

LOCATIONS = [
    ("Riverside camp", 1, "riverside camp, riverside"),
    ("Hilltop shelter", 2, "hilltop shelter, hilltop"),
    ("Lakeside school", 2, "lakeside school, lakeside"),
    ("Market Road centre", 3, "market road centre, market road center, market road"),
]
REQUESTS = [
    ("Market Road centre", "water cans", 200, "2026-12-01T08:00:00Z"),
    ("Riverside camp", "water cans", 250, "2026-12-01T09:30:00Z"),
    ("Lakeside school", "water cans", 100, "2026-12-01T10:15:00Z"),
    ("Hilltop shelter", "blankets", 100, "2026-12-01T11:00:00Z"),
    ("Lakeside school", "medical kits", 30, "2026-12-01T11:45:00Z"),
    ("Market Road centre", "hygiene kits", 40, "2026-12-01T12:30:00Z"),
]


def seed(conn: sqlite3.Connection) -> None:
    """Create the schema and insert the demo rows (expects an empty database)."""
    repo.init_schema(conn)
    with repo.transaction(conn):
        for name, unit, stock, aliases in ITEMS:
            cur = conn.execute(
                "INSERT INTO items (name, unit, aliases) VALUES (?, ?, ?)", (name, unit, aliases)
            )
            conn.execute(
                "INSERT INTO inventory (item_id, on_hand, reserved) VALUES (?, ?, 0)",
                (cur.lastrowid, stock),
            )
        for name, priority, aliases in LOCATIONS:
            conn.execute(
                "INSERT INTO locations (name, priority, aliases) VALUES (?, ?, ?)",
                (name, priority, aliases),
            )
        for location, item, quantity, created in REQUESTS:
            conn.execute(
                """
                INSERT INTO requests (location_id, item_id, quantity, status, created_at, updated_at)
                VALUES ((SELECT location_id FROM locations WHERE name = ?),
                        (SELECT item_id FROM items WHERE name = ?), ?, 'OPEN', ?, ?)
                """,
                (location, item, quantity, created, created),
            )
        repo.write_audit(conn, "seed_database", "SUCCESS", {"version": SEED_VERSION}, actor="system")


def reset_database(db_path: str) -> None:
    """Empty the database and build a fresh seeded one.

    The file is cleared in place rather than deleted, because Windows refuses
    to delete a file that another session (another browser tab, say) still
    has open. Only a file that is not a readable database is deleted.
    """
    conn = repo.connect(db_path)
    try:
        try:
            _drop_everything(conn)
        except sqlite3.DatabaseError:  # not a database at all: start a new file
            conn.close()
            _delete_files(db_path)
            conn = repo.connect(db_path)
        seed(conn)
    finally:
        conn.close()


def _drop_everything(conn: sqlite3.Connection) -> None:
    """Drop every table (their indexes and triggers go with them) and restart
    the id counters, so a reset database numbers requests from R-0001 again."""
    conn.execute("PRAGMA foreign_keys = OFF")  # cannot change inside a transaction
    try:
        with repo.transaction(conn):
            tables = [row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
            for table in tables:
                conn.execute('DROP TABLE IF EXISTS "{}"'.format(table.replace('"', '""')))
            if conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'").fetchone():
                conn.execute("DELETE FROM sqlite_sequence")
    finally:
        conn.execute("PRAGMA foreign_keys = ON")


def _delete_files(db_path: str) -> None:
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            os.remove(candidate)


def ensure_database(db_path: str) -> bool:
    """Create and seed the database only if it does not exist yet.

    Returns True when a new database was created.
    """
    if Path(db_path).exists() and Path(db_path).stat().st_size > 0:
        return False
    reset_database(db_path)
    return True


def main() -> None:
    from src.config import load_settings

    parser = argparse.ArgumentParser(description="Create the ReliefLink demo database.")
    parser.add_argument("--reset", action="store_true", help="delete existing data first")
    parser.add_argument("--db", default=None, help="database file (default: from settings)")
    args = parser.parse_args()

    db_path = args.db or load_settings().db_path
    if args.reset:
        reset_database(db_path)
        print("Database reset and seeded:", db_path)
    elif ensure_database(db_path):
        print("Database created and seeded:", db_path)
    else:
        print("Database already exists (use --reset to rebuild):", db_path)


if __name__ == "__main__":
    main()
