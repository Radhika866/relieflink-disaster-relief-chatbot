"""Module 3 tests: database rules, inventory, requests and the allocation engine."""
from __future__ import annotations

import sqlite3

import pytest
from conftest import BLANKETS, FOOD, HILLTOP, LAKESIDE, MARKET, RIVERSIDE, TENTS, WATER, count, stock_of

from src.db import repository as repo
from src.models import Status
from src.services import allocation, inventory, requests
from src.services.executor import ActionExecutor


# ------------------------------------------------------------ inventory --
def test_seed_data_is_as_documented(conn):
    assert stock_of(conn, WATER)["available"] == 500
    assert stock_of(conn, TENTS)["available"] == 120
    assert count(conn, "requests") == 6
    assert all(r["status"] == "OPEN" for r in repo.list_requests(conn))


def test_check_stock_reads_the_database(conn):
    result = inventory.check_stock(conn, WATER)
    assert result.status is Status.SUCCESS
    assert result.data["rows"][0]["on_hand"] == 500


def test_receive_stock_adds_exactly_the_quantity_and_audits(conn):
    before = count(conn, "audit_log")
    result = inventory.receive_stock(conn, BLANKETS, 200)
    assert result.status is Status.SUCCESS
    assert stock_of(conn, BLANKETS)["on_hand"] == 350
    assert count(conn, "audit_log") == before + 1


@pytest.mark.parametrize("bad", [0, -5, 1.5, True, "20", 10_000_000, None])
def test_receive_stock_rejects_invalid_quantities(conn, bad):
    result = inventory.receive_stock(conn, BLANKETS, bad)
    assert result.status is Status.FAILED
    assert stock_of(conn, BLANKETS)["on_hand"] == 150


# ------------------------------------------------------------- requests --
def test_create_request_is_open_and_reserves_nothing(conn):
    result = requests.create_request(conn, RIVERSIDE, FOOD, 150)
    assert result.status is Status.SUCCESS
    assert result.data["request"]["code"] == "R-0007"
    assert result.data["request"]["status"] == "OPEN"
    assert stock_of(conn, FOOD)["reserved"] == 0


def test_duplicate_request_is_refused_and_names_the_existing_one(conn):
    requests.create_request(conn, RIVERSIDE, FOOD, 150)
    rows_before = count(conn, "requests")
    result = requests.create_request(conn, RIVERSIDE, FOOD, 150)
    assert result.status is Status.FAILED
    assert result.message_key == "duplicate_request"
    assert result.data["existing"]["code"] == "R-0007"
    assert count(conn, "requests") == rows_before


def test_database_index_blocks_a_duplicate_even_without_the_service(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO requests (location_id, item_id, quantity, status, created_at, updated_at)"
            " VALUES (?, ?, 10, 'OPEN', 'x', 'x')", (MARKET, WATER))


def test_a_new_request_is_allowed_once_the_old_one_is_cancelled(conn):
    requests.cancel_request(conn, 1)  # Market Road centre, water cans
    result = requests.create_request(conn, MARKET, WATER, 80)
    assert result.status is Status.SUCCESS


# ----------------------------------------------------------- allocation --
def test_full_allocation_is_simulated_and_reserves_stock(conn):
    result = allocation.allocate_request(conn, 4)  # 100 blankets for Hilltop
    assert result.status is Status.SIMULATED
    assert result.data["request"]["status"] == "ALLOCATED"
    assert stock_of(conn, BLANKETS)["reserved"] == 100
    assert stock_of(conn, BLANKETS)["on_hand"] == 150  # nothing left the warehouse


def test_second_allocation_of_the_same_request_is_refused(conn):
    allocation.allocate_request(conn, 4)
    result = allocation.allocate_request(conn, 4)
    assert result.status is Status.FAILED
    assert result.message_key == "already_allocated"
    assert stock_of(conn, BLANKETS)["reserved"] == 100
    assert count(conn, "allocations") == 1


def test_two_sessions_cannot_both_allocate_the_same_request(db_path, conn):
    first, second = ActionExecutor(db_path), ActionExecutor(db_path)
    assert first.execute("allocate_request", request_id=4).status is Status.SIMULATED
    assert second.execute("allocate_request", request_id=4).status is Status.FAILED
    assert stock_of(conn, BLANKETS)["reserved"] == 100


def test_database_trigger_blocks_allocating_more_than_requested(conn):
    allocation.allocate_request(conn, 4)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute(
            "INSERT INTO allocations (request_id, quantity, execution_status, created_at)"
            " VALUES (4, 1, 'SIMULATED', 'x')")


def test_database_check_blocks_reserving_more_than_on_hand(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE inventory SET reserved = on_hand + 1 WHERE item_id = ?", (TENTS,))


def test_shortage_reserves_nothing_and_asks_for_a_decision(conn):
    created = requests.create_request(conn, HILLTOP, TENTS, 500)
    request_id = created.data["request"]["request_id"]
    result = allocation.allocate_request(conn, request_id)
    assert result.status is Status.PENDING_APPROVAL
    assert result.data["available"] == 120 and result.data["remaining"] == 500
    assert stock_of(conn, TENTS)["reserved"] == 0
    assert repo.get_request(conn, request_id)["status"] == "OPEN"
    assert count(conn, "allocations") == 0


def test_partial_allocation_only_when_approved(conn):
    request_id = requests.create_request(conn, HILLTOP, TENTS, 500).data["request"]["request_id"]
    result = allocation.allocate_request(conn, request_id, allow_partial=True)
    assert result.status is Status.SIMULATED
    assert result.data["allocated"] == 120 and result.data["still_needed"] == 380
    assert repo.get_request(conn, request_id)["status"] == "PARTIAL"
    assert stock_of(conn, TENTS)["available"] == 0


def test_partial_request_is_topped_up_when_stock_arrives(conn):
    request_id = requests.create_request(conn, HILLTOP, TENTS, 500).data["request"]["request_id"]
    allocation.allocate_request(conn, request_id, allow_partial=True)
    inventory.receive_stock(conn, TENTS, 400)
    result = allocation.allocate_request(conn, request_id)
    assert result.status is Status.SIMULATED and result.data["allocated"] == 380
    request = repo.get_request(conn, request_id)
    assert request["status"] == "ALLOCATED" and request["allocated"] == 500
    assert stock_of(conn, TENTS)["reserved"] == 500


def test_partial_with_no_stock_at_all_fails(conn):
    request_id = requests.create_request(conn, HILLTOP, TENTS, 120).data["request"]["request_id"]
    allocation.allocate_request(conn, request_id)  # takes all 120
    other = requests.create_request(conn, LAKESIDE, TENTS, 10).data["request"]["request_id"]
    result = allocation.allocate_request(conn, other, allow_partial=True)
    assert result.status is Status.FAILED and result.message_key == "no_stock"


def test_waitlisted_request_is_served_after_stock_arrives(conn):
    request_id = requests.create_request(conn, HILLTOP, TENTS, 500).data["request"]["request_id"]
    assert requests.waitlist_request(conn, request_id).status is Status.SUCCESS
    assert repo.get_request(conn, request_id)["status"] == "WAITLISTED"
    inventory.receive_stock(conn, TENTS, 400)
    batch = allocation.allocate_pending(conn, TENTS)
    assert batch.status is Status.SIMULATED
    assert repo.get_request(conn, request_id)["status"] == "ALLOCATED"


def test_batch_serves_most_urgent_location_first_not_the_oldest(conn):
    batch = allocation.allocate_pending(conn, WATER)
    order = [(line["request"]["code"], line["outcome"]) for line in batch.data["lines"]]
    # R-0001 is the oldest request but its location has the lowest priority.
    assert order == [("R-0002", "allocated"), ("R-0003", "allocated"), ("R-0001", "shortage")]
    assert stock_of(conn, WATER)["reserved"] == 350
    assert repo.get_request(conn, 1)["status"] == "OPEN"


def test_batch_holds_less_urgent_requests_when_an_urgent_one_is_short(conn):
    requests.create_request(conn, RIVERSIDE, TENTS, 500)  # priority 1, cannot be met
    requests.create_request(conn, MARKET, TENTS, 50)      # priority 3, could be met
    batch = allocation.allocate_pending(conn, TENTS)
    outcomes = [line["outcome"] for line in batch.data["lines"]]
    assert outcomes == ["shortage", "held"]
    assert batch.status is Status.PENDING_APPROVAL
    assert stock_of(conn, TENTS)["reserved"] == 0


def test_batch_with_nothing_waiting_changes_nothing(conn):
    result = allocation.allocate_pending(conn, FOOD)
    assert result.status is Status.SUCCESS and result.message_key == "no_pending_requests"


# --------------------------------------------------------------- cancel --
def test_cancel_releases_reserved_stock(conn):
    allocation.allocate_request(conn, 4)
    result = requests.cancel_request(conn, 4)
    assert result.status is Status.SUCCESS and result.data["released"] == 100
    assert stock_of(conn, BLANKETS)["reserved"] == 0
    assert repo.get_request(conn, 4)["status"] == "CANCELLED"


def test_cancel_twice_and_unknown_request_fail_cleanly(conn):
    requests.cancel_request(conn, 4)
    assert requests.cancel_request(conn, 4).message_key == "request_already_cancelled"
    assert requests.cancel_request(conn, 999).message_key == "request_not_found"
    assert allocation.allocate_request(conn, 999).status is Status.FAILED


def test_cancelled_request_cannot_be_allocated(conn):
    requests.cancel_request(conn, 4)
    result = allocation.allocate_request(conn, 4)
    assert result.status is Status.FAILED and result.message_key == "request_not_allocatable"


# ------------------------------------------------- failure and recovery --
def test_failure_in_the_middle_of_an_allocation_rolls_everything_back(conn, monkeypatch):
    """T9. The stock has already been reserved when the write fails; the
    transaction must undo it and the result must say FAILED."""

    def broken(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error (simulated for this test)")

    monkeypatch.setattr(allocation, "_record_allocation", broken)
    result = allocation.allocate_request(conn, 4)

    assert result.status is Status.FAILED
    assert result.message_key == "backend_error"
    assert stock_of(conn, BLANKETS)["reserved"] == 0          # reservation undone
    assert repo.get_request(conn, 4)["status"] == "OPEN"      # status unchanged
    assert count(conn, "allocations") == 0
    assert repo.list_audit(conn, 1)[0]["status"] == "FAILED"  # and it is on record


def test_executor_reports_unknown_actions_and_unreachable_databases(tmp_path):
    assert ActionExecutor(":memory:").execute("launch_rocket").message_key == "unknown_action"
    broken = ActionExecutor(str(tmp_path))  # a directory is not a database file
    result = broken.execute("check_stock")
    assert result.status is Status.FAILED and result.message_key == "backend_error"


def test_every_committed_allocation_is_audited(conn):
    allocation.allocate_request(conn, 4)
    newest = repo.list_audit(conn, 1)[0]
    assert newest["action"] == "allocate_request" and newest["status"] == "SIMULATED"


def test_reset_works_while_another_connection_is_open(tmp_path):
    """Windows cannot delete an open file, so reset must clear it in place."""
    from src.db.seed import reset_database
    path = str(tmp_path / "reset.db")
    reset_database(path)
    other = repo.connect(path)  # another session keeps the file open
    try:
        other.execute("UPDATE inventory SET on_hand = 1")
        other.execute("DELETE FROM requests WHERE request_id > 2")
        reset_database(path)
        assert other.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 6
        assert other.execute("SELECT MIN(on_hand) FROM inventory").fetchone()[0] == 60
        created = other.execute(
            "INSERT INTO requests (location_id, item_id, quantity, status, created_at, updated_at)"
            " VALUES (1, 4, 5, 'OPEN', 't', 't')").lastrowid
        assert created == 7  # id counters restarted
    finally:
        other.close()


def test_reset_replaces_a_file_that_is_not_a_database(tmp_path):
    from src.db.seed import reset_database
    path = tmp_path / "broken.db"
    path.write_bytes(b"this is not sqlite" * 100)
    reset_database(str(path))
    conn = repo.connect(str(path))
    try:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 6
    finally:
        conn.close()
