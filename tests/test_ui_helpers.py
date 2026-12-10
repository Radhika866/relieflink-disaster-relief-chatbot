"""Tests for the formatting helpers behind the Streamlit page (module 4)."""
from __future__ import annotations

from src import ui_helpers as ui
from src.db import repository as repo


def test_split_label_separates_every_status_from_the_text():
    assert ui.split_label("[SUCCESS] 200 blankets added.") == ("SUCCESS", "200 blankets added.")
    assert ui.split_label("[PENDING APPROVAL] SHORTAGE") == ("PENDING APPROVAL", "SHORTAGE")
    assert ui.split_label("Which item?") == (None, "Which item?")
    assert ui.split_label("[UNKNOWN] x") == (None, "[UNKNOWN] x")
    assert ui.split_label("") == (None, "")


def test_every_status_has_its_own_badge():
    classes = {ui.badge_html(label).split('"')[1] for label in ui.STATUS_BADGES}
    assert len(classes) == 4                      # four visually distinct styles
    assert "SIMULATED" in ui.badge_html("SIMULATED")


def test_real_replies_always_split_into_a_known_badge(chat):
    for message in ["show stock", "allocate R-0004", "allocate R-0004",
                    "Allocate 900 tents to Hilltop shelter"]:
        for reply in chat.say(message):
            label, body = ui.split_label(reply.text)
            if reply.status is not None:
                assert label == reply.status.value.replace("_", " ")
                assert not body.startswith("[")


def test_dashboard_metrics_follow_the_database(chat, conn):
    before = ui.dashboard_metrics(repo.list_stock(conn), repo.list_requests(conn))
    assert before == {"active_requests": 6, "awaiting_allocation": 6, "allocated": 0,
                      "units_reserved": 0, "items_out_of_stock": 0}
    chat.say("allocate R-0004")
    after = ui.dashboard_metrics(repo.list_stock(conn), repo.list_requests(conn))
    assert after["allocated"] == 1 and after["awaiting_allocation"] == 5
    assert after["units_reserved"] == 100


def test_table_rows(chat, conn):
    chat.say("allocate R-0004")
    blankets = [r for r in ui.stock_rows(repo.list_stock(conn)) if r["Item"] == "blankets"][0]
    assert blankets["Committed"] == 67 and blankets["Available"] == 50
    first = ui.request_rows(repo.list_requests(conn))[0]
    assert first["Priority"] == 1 and first["Request"] == "R-0002"
    newest = ui.audit_rows(repo.list_audit(conn, 5))[0]
    assert newest["Action"] == "allocate_request" and "request=R-0004" in newest["Detail"]
    assert ui.stock_rows([{"item": "x", "unit": "u", "on_hand": 0, "reserved": 0,
                           "available": 0}])[0]["Committed"] == 0


def test_quick_replies_match_the_waiting_decision(chat):
    assert ui.quick_replies(chat.state.pending) == []
    chat.say("Allocate 500 tents to Hilltop shelter")
    replies = ui.quick_replies(chat.state.pending)
    assert [answer for _, answer in replies] == ["partial", "waitlist", "no"]
    assert replies[0][0] == "Allocate 120 now"
    chat.say(replies[0][1])                       # pressing the button resolves it
    assert chat.state.pending is None

    chat.say("cancel R-0001")
    assert [answer for _, answer in ui.quick_replies(chat.state.pending)] == ["yes", "no"]


def test_transcript_download_contains_the_conversation():
    text = ui.transcript_markdown([{"role": "user", "text": "show stock"},
                                   {"role": "assistant", "text": "[SUCCESS] Current stock:"}])
    assert "**User:** show stock" in text and "**ReliefLink:** [SUCCESS] Current stock:" in text


def test_stock_levels_flag_low_and_empty_items():
    levels = ui.stock_levels([
        {"item": "tents", "unit": "pieces", "on_hand": 120, "reserved": 0, "available": 120},
        {"item": "blankets", "unit": "pieces", "on_hand": 100, "reserved": 80, "available": 20},
        {"item": "kits", "unit": "kits", "on_hand": 0, "reserved": 0, "available": 0},
    ])
    assert [row["level"] for row in levels] == ["ok", "low", "out"]
    assert levels[1]["percent"] == 20 and levels[2]["percent"] == 0


def test_demand_vs_supply_counts_only_unserved_remaining_quantity():
    stock = [{"item": "water cans", "unit": "cans", "on_hand": 500, "reserved": 100, "available": 400},
             {"item": "tents", "unit": "pieces", "on_hand": 120, "reserved": 0, "available": 120}]
    requests = [
        {"item": "water cans", "status": "OPEN", "quantity": 300, "allocated": 0, "remaining": 300},
        {"item": "water cans", "status": "PARTIAL", "quantity": 250, "allocated": 100, "remaining": 150},
        {"item": "water cans", "status": "ALLOCATED", "quantity": 100, "allocated": 100, "remaining": 0},
        {"item": "tents", "status": "WAITLISTED", "quantity": 50, "allocated": 0, "remaining": 50},
    ]
    water, tents = ui.demand_vs_supply(stock, requests)
    assert (water["demand"], water["available"], water["gap"]) == (450, 400, 50)
    assert (tents["demand"], tents["gap"]) == (50, 0)


def test_seeded_water_cans_show_a_shortage(conn):
    rows = {row["item"]: row for row in ui.demand_vs_supply(
        repo.list_stock(conn), repo.list_requests(conn, repo.ACTIVE_STATUSES))}
    assert rows["water cans"]["demand"] == 550 and rows["water cans"]["gap"] == 50
