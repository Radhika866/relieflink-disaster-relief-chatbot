"""Pure helper functions for the Streamlit page.

Everything here is plain Python with no Streamlit import, so it can be unit
tested. ``app.py`` only arranges the results on the page.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

# label text as produced by src/responses/templates.py -> (badge text, css class, meaning)
STATUS_BADGES: Dict[str, Tuple[str, str, str]] = {
    "SUCCESS": ("SUCCESS", "rl-success", "A real database read or write completed"),
    "SIMULATED": ("SIMULATED", "rl-simulated",
                  "Reserved in the system; nothing was physically dispatched"),
    "FAILED": ("FAILED", "rl-failed", "Nothing was changed"),
    "PENDING APPROVAL": ("PENDING APPROVAL", "rl-pending", "Waiting for your decision"),
}

_LABEL = re.compile(r"^\[(SUCCESS|SIMULATED|FAILED|PENDING APPROVAL)\]\s*")

EXAMPLES: List[str] = [
    "How many water cans do we have?",
    "We received 200 blankets",
    "Riverside camp needs supplies",
    "Allocate pending requests for water cans",
    "Allocate 500 tents to Hilltop shelter",
    "Show requests",
]


def split_label(text: str) -> Tuple[Optional[str], str]:
    """Separate the leading status label from a reply.

    ``"[FAILED] Not created"`` -> ``("FAILED", "Not created")``. Replies with
    no label (questions, help) return ``(None, text)``.
    """
    match = _LABEL.match(text or "")
    if not match:
        return None, text or ""
    return match.group(1), text[match.end():]


def badge_html(label: str) -> str:
    """Static HTML for a status badge. Contains no user-supplied text."""
    title, css, meaning = STATUS_BADGES[label]
    return '<span class="rl-badge {}" title="{}">{}</span>'.format(css, meaning, title)


def dashboard_metrics(stock: List[Dict[str, Any]], requests: List[Dict[str, Any]]) -> Dict[str, int]:
    """The four headline numbers shown at the top of the page."""
    waiting = [r for r in requests if r["status"] in ("OPEN", "PARTIAL", "WAITLISTED")]
    return {
        "active_requests": len(requests),
        "awaiting_allocation": len(waiting),
        "allocated": sum(1 for r in requests if r["status"] == "ALLOCATED"),
        "units_reserved": sum(row["reserved"] for row in stock),
        "items_out_of_stock": sum(1 for row in stock if row["available"] <= 0),
    }


def stock_levels(stock: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per-item share of stock still available, with a level for colouring.

    level: "out" when nothing is available, "low" below 25% of stock on hand,
    otherwise "ok".
    """
    levels = []
    for row in stock:
        on_hand, available = row["on_hand"], max(row["available"], 0)
        percent = round(100 * available / on_hand) if on_hand else 0
        if available <= 0:
            level = "out"
        elif percent < 25:
            level = "low"
        else:
            level = "ok"
        levels.append({"item": row["item"], "available": available, "on_hand": on_hand,
                       "percent": percent, "level": level})
    return levels


UNSERVED_STATUSES = ("OPEN", "PARTIAL", "WAITLISTED")


def demand_vs_supply(stock: List[Dict[str, Any]],
                     requests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per item: stock still available against demand not yet served.

    Demand is the remaining quantity of requests that are open, partly
    allocated or wait-listed. ``gap`` is how much more stock would be needed
    to serve all of it (0 when there is enough).
    """
    demand: Dict[str, int] = {}
    for request in requests:
        if request["status"] in UNSERVED_STATUSES:
            remaining = request.get("remaining", request["quantity"] - request["allocated"])
            demand[request["item"]] = demand.get(request["item"], 0) + max(remaining, 0)
    rows = []
    for row in stock:
        wanted, available = demand.get(row["item"], 0), max(row["available"], 0)
        rows.append({"item": row["item"], "unit": row["unit"], "demand": wanted,
                     "available": available, "gap": max(wanted - available, 0)})
    return rows


def stock_rows(stock: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    for row in stock:
        committed = round(100 * row["reserved"] / row["on_hand"]) if row["on_hand"] else 0
        rows.append({
            "Item": row["item"], "Unit": row["unit"], "On hand": row["on_hand"],
            "Reserved": row["reserved"], "Available": row["available"], "Committed": committed,
        })
    return rows


def request_rows(requests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{
        "Request": r["code"], "Priority": r["priority"], "Location": r["location"],
        "Item": r["item"], "Asked": r["quantity"], "Allocated": r["allocated"],
        "Status": r["status"],
    } for r in requests]


def audit_rows(audit: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    for entry in audit:
        try:
            detail = json.loads(entry.get("detail") or "{}")
        except ValueError:
            detail = {}
        rows.append({
            "Time (UTC)": entry["timestamp"].replace("T", " ").replace("Z", ""),
            "Action": entry["action"], "Status": entry["status"],
            "Detail": ", ".join("{}={}".format(k, v) for k, v in detail.items()),
        })
    return rows


def quick_replies(pending: Optional[Dict[str, Any]]) -> List[Tuple[str, str]]:
    """Buttons offered while a decision is waiting: (button text, message sent)."""
    if not pending:
        return []
    if pending.get("type") == "cancel":
        return [("Yes, cancel {}".format(pending["code"]), "yes"), ("No, keep it", "no")]
    replies = []
    if pending.get("can_partial"):
        replies.append(("Allocate {} now".format(pending["available"]), "partial"))
    replies.append(("Wait-list {}".format(pending["code"]), "waitlist"))
    replies.append(("Leave it open", "no"))
    return replies


def transcript_markdown(messages: List[Dict[str, Any]]) -> str:
    """The conversation as Markdown, for the download button."""
    lines = ["# ReliefLink conversation", ""]
    for message in messages:
        speaker = "User" if message["role"] == "user" else "ReliefLink"
        lines.append("**{}:** {}".format(speaker, message["text"]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
